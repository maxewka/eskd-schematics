"""Topology and identity regressions for a renamed or redrawn schematic."""
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

import compare_xml as cx
import netdiff


def partitions(points):
    """Each partition of the five contacts, including singletons."""
    if not points:
        yield ()
        return
    first = (points[0],)
    for rest in partitions(points[1:]):
        yield (first,) + rest
        for index, group in enumerate(rest):
            yield rest[:index] + (first + group,) + rest[index+1:]


class Topology(unittest.TestCase):
    def test_all_partitions_of_five_contacts(self):
        points = tuple(('XP1', str(n)) for n in range(1,6))
        sets = list(partitions(points))
        self.assertEqual(len(sets), 52)
        # Independent oracle: every pair that was together and is now
        # separated, and every pair newly connected.
        def edges(gs):
            return {pair for g in gs for pair in combinations(g, 2)}
        def changed(gs, difference):
            return {g for g in gs if any(p in difference for p in combinations(g, 2))}
        for old in sets:
            before = {g:f"A{n}" for n, g in enumerate(old)}
            for new in sets:
                after = {g:f"B{n}" for n, g in enumerate(new)}
                review = cx.topology_review(before, after)
                self.assertEqual(review['equal'], edges(old) == edges(new))
                self.assertEqual(review['splits']['count'], len(changed(old, edges(old)-edges(new))))
                self.assertEqual(review['merges']['count'], len(changed(new, edges(new)-edges(old))))
                for category, left, right in [('splits', before, after), ('merges', after, before)]:
                    for case in review[category]['examples']:
                        named = {v:k for k,v in left.items()}
                        other = {v:k for k,v in right.items()}
                        proof = case['witnesses']
                        self.assertGreaterEqual(len({w['net'] for w in proof}),2)
                        for witness in proof:
                            self.assertIn(witness['pin'], named[case['net']])
                            self.assertIn(witness['pin'], other[witness['net']])

    def test_removed_and_added_are_not_rewiring_survivors(self):
        a,b,c = (('DA1',p) for p in ('01','1','A7'))
        changes = cx.topology_review({(a,b):'X'}, {(a,c):'X'})
        self.assertFalse(changes['equal'])
        self.assertEqual(changes['added']['examples'][0]['pin'], c)
        self.assertEqual(changes['missing']['examples'][0]['pin'], b)
        self.assertFalse(changes['splits']['count'] or changes['merges']['count'])

    def test_limit_is_not_a_total(self):
        pins = tuple(('X1',str(i)) for i in range(60))
        singletons = {(p,):str(i) for i,p in enumerate(pins)}
        groups = {pins[i:i+10]:str(i) for i in range(0,60,10)}
        result = cx.topology_review(singletons,groups)['merges']
        self.assertEqual(result['count'],6)
        self.assertEqual(len(result['examples']),4)
        self.assertEqual(result['examples'][0]['branches'],10)
        self.assertEqual(len(result['examples'][0]['witnesses']),4)

    def test_marker_matching_is_exact_and_directional(self):
        before, after = {}, {}
        cases = [('01','','~_01'), ('1','~_1',''), ('2','','~_1'),
                 ('3','IN','~_3'), ('4','~_4','GND'), ('A','','~_A'),
                 ('5','CLK','~CLK')]
        for k,old,new in cases:
            before['X1',k] = (old,'input')
            after['X1',k] = (new,'input+no_connect' if k=='01' else 'input')
        check = cx.pin_review(before, after)
        self.assertEqual({k:v['count'] for k,v in check.items()},
                         dict(blank_to_marker=1,marker_to_blank=1,function=5,type=1))
        self.assertEqual(check['type']['examples'][0]['pin'], ('X1','01'))


def make_xml(ref='X1', labels=('/a/EN','/b/EN'), marker='', voltage='12 V',
             dnp=False, swap=False, duplicate=False):
    doc=ET.Element("export")
    comp=ET.SubElement(ET.SubElement(doc,"components"),"comp",ref=ref)
    ET.SubElement(comp,"property",name="Voltage",value=voltage)
    if dnp:
        ET.SubElement(comp,"property",name="dnp")
    ET.SubElement(comp,"libsource",lib="Demo",part="Port")
    parts=ET.SubElement(doc,"libparts")
    for _ in range(1+duplicate):
        sym=ET.SubElement(parts,'libpart',lib="Demo",part="Port")
        pins=ET.SubElement(sym,"pins")
        for n in "1234":
            ET.SubElement(pins,'pin',num=n)
    nets=ET.SubElement(doc,'nets')
    for number,pair in enumerate(('14','32') if swap else ('12','34')):
        net=ET.SubElement(nets,'net',name=labels[number],code=str(number))
        for pin in pair:
            ET.SubElement(net,"node",ref=ref,pin=pin,pinfunction=marker+pin if marker else '',
                          pintype='passive')
    return ET.tostring(doc,encoding='utf-8')


def ports(refs=('JP1', 'JP2'), *, stamp='symbol', pins=('01', '1')):
    """Two instances of one child, including the same local symbol UUID."""
    doc = ET.Element('export', version='E')
    design = ET.SubElement(doc, 'design')
    components = ET.SubElement(doc, 'components')
    symbol = ET.SubElement(ET.SubElement(doc, 'libparts'), 'libpart', lib='Demo', part='Open')
    numbers = ET.SubElement(symbol, 'pins')
    for number in pins:
        ET.SubElement(numbers, 'pin', num=number)
    nets = ET.SubElement(doc, 'nets')
    for i, ref in enumerate(refs, 1):
        sheet = f'/child{i}/'
        ET.SubElement(design, 'sheet', name=sheet, tstamps=sheet)
        comp = ET.SubElement(components, 'comp', ref=ref)
        ET.SubElement(comp, 'value').text = 'Link'
        ET.SubElement(comp, 'libsource', lib='Demo', part='Open')
        ET.SubElement(comp, 'sheetpath', names=sheet, tstamps=sheet)
        ET.SubElement(comp, 'tstamps').text = stamp
        for number in pins:
            net = ET.SubElement(nets, 'net', name=f'unconnected-({ref}-Pad{number})',
                                code=str(len(nets) + 1))
            ET.SubElement(net, 'node', ref=ref, pin=number, pintype='passive')
    return ET.tostring(doc)


class Cli(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.base=Path(d.name)

    def check(self, code, new, *flags, old=None, mapping=None):
        a,b=self.base/'before.xml',self.base/'after.xml'
        a.write_bytes(old or make_xml())
        b.write_bytes(new)
        args=[sys.executable,'-B',cx.__file__,a,b]
        if mapping is not None:
            table=self.base/'mapping.csv'
            table.write_text(mapping,encoding='utf-8-sig')
            args.append(table)
        proc=subprocess.run([*args,*flags],capture_output=True)
        self.assertEqual(proc.returncode,code,proc.stderr or proc.stdout)
        return json.loads(proc.stderr if code==2 else proc.stdout)

    def test_silent_channel_swap_with_same_local_names(self):
        report=self.check(1,make_xml(labels=('/b/EN','/a/EN')),'--brief','--ignore-sheet-path')
        self.assertTrue(report['topology']['equal'])
        self.assertFalse(report['ok'])
        self.assertEqual(report['retained_paths'],['EN'])
        self.assertEqual(report['error_count'],2)
        self.assertEqual(len(report['signal_review']['inspect']), 2)

    def test_slash_inside_global_or_local_label(self):
        def labelled(folder, signal):
            name = folder + signal
            xml = make_xml(labels=(name, 'SUPPLY'))
            path = folder or '/'
            return xml.replace(b'<export>', f'<export><design><sheet name="{path}"/></design>'.encode())
        for folder in ('', '/', '/a/', '/a/b/'):
            with self.subTest(folder=folder):
                result = self.check(1, labelled(folder, 'DATA/CLK'), '--ignore-sheet-path',
                                    old=labelled(folder, 'ENABLE/CLK'))
                self.assertEqual(result['signal_review']['counts'], {'name_changed': 1})
        moved = self.check(0, labelled('/c/d/', 'DATA/CLK'), '--ignore-sheet-path',
                           old=labelled('/a/', 'DATA/CLK'))
        self.assertEqual(moved['signal_review']['counts'], {'path_only': 1})
        self.assertEqual(cx.kind('IN/Net-(test)', True), ('named', 'IN/Net-(test)'))
        self.assertEqual(cx.kind('Net-(X1-CLK/IN)', True), ('auto', 'Net'))

    def test_lookalike_labels_and_genuine_generated_gate_name(self):
        def labels(name):
            return make_xml(labels=(name, 'SUPPLY'))

        data = self.check(1, labels('Net-(RUN-MODE)'), '--brief', old=labels('Net-(TEST-MODE)'))
        self.assertEqual(data['signal_review']['counts'], {'name_changed': 1})
        report = self.check(0, make_xml(ref='X2', labels=('Net-(X2A-CLK/IN)', 'SUPPLY')),
                            old=labels('Net-(X1A-CLK/IN)'), mapping='old,new\nX1,X2\n')
        self.assertEqual(report['signal_review']['counts'], {'auto': 1})
        self.check(1, labels('Net-(X1-Pad4)'), old=labels('Net-(X1-Pad1)'))

    def test_alternate_keeps_node_function_and_surfaces_source_check(self):
        xml = ports().replace(b'<pin num="01"', b'<pin num="01" name="ADC"')
        xml = xml.replace(b'pin="01" pintype="passive"', b'pin="01" pinfunction="ALT" pintype="input"')
        same = self.check(0, xml, '--brief', old=xml)
        self.assertEqual(same['connection_status']['before']['library_names_checked'], 2)
        review = same['connection_status']['before']['library_name_differences']
        self.assertEqual(review['count'], 2)
        self.assertEqual(review['examples'][0], dict(pin=['JP1', '01'], library='ADC', node='ALT'))
        report = self.check(1, xml.replace(b'pinfunction="ALT"', b'pinfunction="ADC"', 1), old=xml)
        self.assertEqual(report['pin_review']['function']['count'], 1)
        incomplete = self.check(1, xml.replace(b' pintype="input"', b''), old=xml)
        self.assertEqual(incomplete['connection_status']['after']['missing_pintype'], 2)

    def test_function_swap_on_same_net(self):
        baseline = make_xml(marker='IN')
        swapped = baseline.replace(b'IN1', b'TMP').replace(b'IN2', b'IN1').replace(b'TMP', b'IN2')
        report = self.check(1, swapped, '--brief', old=baseline)
        self.assertTrue(report['topology']['equal'])
        self.assertEqual(report['pin_review']['function']['count'], 2)
        self.assertEqual(report['pin_changes']['type'], 0)

    def alternate_tree(self, name, electrical='output', refs=('JP1', 'JP2'), unused='input'):
        """One symbol with a selected alternate on a repeated leaf."""
        folder = self.base / name
        folder.mkdir()
        sheets, instances = [], []
        design = '<source>main.kicad_sch</source><sheet number="1" name="/" tstamps="/"/>'
        for i, ref in enumerate(refs, 1):
            sheets.append(f'(sheet (uuid child{i}) (property "Sheetfile" "leaf.kicad_sch") '
                          f'(instances (project "main" (path "/root" (page "{i+1}")))))')
            instances.append(f'(path "/root/child{i}" (reference "{ref}") (unit 2))')
            design += f'<sheet number="{i+1}" name="/child{i}/" tstamps="/child{i}/"/>'
        root = folder / 'main.kicad_sch'
        root.write_text('(kicad_sch (uuid root) (sheet_instances (path "/" (page "1")))'
                        + ''.join(sheets) + ')', encoding='utf-8')
        (folder / 'leaf.kicad_sch').write_text(f'''(kicad_sch (uuid leaf)
          (lib_symbols (symbol "Demo:Open"
            (symbol "Open_1_2" (pin input line (number "1") (alternate "ALT" {unused} line)))
            (symbol "Open_2_1" (pin input line (number "01") (alternate "ALT" {unused} line)))
            (symbol "Open_2_2" (pin input line (number "01") (alternate "ALT" {electrical} line)
              (alternate "OTHER" {unused} line)))))
          (symbol (lib_id "Demo:Open") (uuid symbol) (body_style 2)
            (property "Reference" "JP1") (pin "01" (alternate "ALT")) (pin "1")
            (instances (project "main" {''.join(instances)}))))''', encoding='utf-8')
        doc = ET.fromstring(ports(refs))
        doc.remove(doc.find('design'))
        doc.insert(0, ET.fromstring(f'<design>{design}</design>'))
        for pin in doc.findall('nets/net/node[@pin="01"]'):
            pin.set('pinfunction', 'ALT')
            pin.set('pintype', 'input')
        return root, ET.tostring(doc)

    def stamped_tree(self, name, revision, **kwargs):
        root, xml = self.alternate_tree(name, **kwargs)
        leaf = root.parent / 'leaf.kicad_sch'
        for path, rev in ((root, revision), (leaf, 'L')):
            body = path.read_text(encoding='utf-8')
            block = f'(title_block (rev "{rev}"))'
            path.write_text(body.replace('(kicad_sch', '(kicad_sch ' + block), encoding='utf-8')
        doc = ET.fromstring(xml)
        doc.find('design/source').text = root.resolve().as_posix()
        for sheet in doc.findall('design/sheet'):
            first = sheet.get('tstamps') == '/'
            stamp = ET.SubElement(sheet, 'title_block')
            ET.SubElement(stamp, 'source').text = root.name if first else leaf.name
            ET.SubElement(stamp, 'rev').text = revision if first else 'L'
        return root, ET.tostring(doc)

    def test_namesake_source_with_shared_uuids_cannot_mask_alternate_change(self):
        old, xml = self.stamped_tree('before', 'A')
        new, edited = self.stamped_tree('after', 'B', electrical='passive')
        other, _ = self.stamped_tree('copy', 'C')
        self.check(1, edited, '--sources', old, new, old=xml)
        error = self.check(2, edited, '--sources', old, other, old=xml)['invalid']
        self.assertIn('Ревизия', error)
        self.assertIn("'B'", error)
        self.assertIn("'C'", error)
        # A stale export also matters when the file is overwritten in place.
        self.check(2, xml.replace(b'<rev>A', b'<rev>B'), '--sources', old, old, old=xml)

    def test_check_source_covers_every_instance_and_rejects_ambiguous_stamps(self):
        root, xml = self.stamped_tree('current', 'A')
        for field, value in [('rev', 'M'), ('source', 'old.kicad_sch')]:
            doc = ET.fromstring(xml)
            doc.findall('design/sheet')[-1].find('title_block/' + field).text = value
            error = self.check(2, ET.tostring(doc), '--sources', root, root, old=xml)['invalid']
            self.assertIn('leaf.kicad_sch', error)
            self.assertIn('лист 3', error)
        for key in ('design/source', 'design/sheet/title_block', 'design/sheet/title_block/rev'):
            doc = ET.fromstring(xml)
            parent, tag = key.rsplit('/', 1)
            doc.find(parent).append(doc.find(key))
            self.check(2, ET.tostring(doc), '--sources', root, root, old=xml)

    def test_moved_project_requires_matching_fixed_revision(self):
        baseline, original = self.stamped_tree('baseline', 'A')
        for i, revision in enumerate(('A', '', '${REV}')):
            root, xml = self.stamped_tree(f'current{i}', revision)
            self.check(0, xml, '--sources', baseline, root, old=original)
            for path in (r'X:\archive\main.kicad_sch', '/old/path/main.kicad_sch'):
                doc = ET.fromstring(xml)
                doc.find('design/source').text = path
                self.check(0 if revision == 'A' else 2, ET.tostring(doc),
                           '--sources', baseline, root, old=original)

    def test_issued_contacts_keep_actual_choice_separate_from_xml(self):
        import issuecad
        root, xml = self.alternate_tree("issued")
        export = root.with_suffix(".xml")
        export.write_bytes(xml)
        parts, contacts, _ = cx.load(export)
        checked = issuecad._alternates(root, export, parts, contacts)
        self.assertTrue(checked["complete"], checked)
        self.assertEqual(len(checked["review"]), 2)
        self.assertEqual(checked["items"], [
            dict(reference=ref, pin="01", function="ALT", unit="2", type="output", shape="line")
            for ref in ("JP1", "JP2")])
        self.assertEqual(contacts["JP2","01"], ("ALT","input"))
        leaf = root.parent/"leaf.kicad_sch"
        leaf.write_text(leaf.read_text(encoding="utf-8").replace('(alternate "ALT")',''),
                        encoding="utf-8")
        incomplete = issuecad._alternates(root, export, parts, contacts)
        self.assertFalse(incomplete["complete"])
        self.assertTrue(incomplete["review"])
        self.assertEqual(incomplete["items"], [])

    def test_selected_alternate_type_can_change_with_identical_xml(self):
        old, xml = self.alternate_tree('before')
        new, edited = self.alternate_tree('after', electrical='passive')
        self.assertEqual(xml, edited)
        self.assertNotIn('alternate_review', self.check(0, edited, old=xml))
        report = self.check(1, edited, '--brief', '--sources', old, new, old=xml)
        self.assertTrue(report['topology']['equal'])
        self.assertEqual(report['pin_changes']['type'], 0)
        review = report['alternate_review']
        self.assertEqual(review['changes']['count'], 2)
        self.assertEqual(review['xml_type_differs_before']['count'], 2)
        self.assertEqual({tuple(change['pin']) for change in review['changes']['examples']},
                         {('JP1', '01'), ('JP2', '01')})
        change = review['changes']['examples'][0]
        self.assertEqual(change['before']['type'], 'output')
        self.assertEqual(change['after']['type'], 'passive')
        self.assertEqual(change['after']['unit'], '2')

    def test_unused_alternate_and_renumbering(self):
        old, xml = self.alternate_tree('before')
        new, edited = self.alternate_tree('after', refs=('X1', 'X2'), unused='open_collector')
        report = self.check(0, edited, '--sources', old, new, old=xml,
                            mapping='old,new\nJP1,X1\nJP2,X2\n')
        self.assertEqual(report['alternate_review']['changes']['count'], 0)
        self.assertEqual(report['alternate_review']['after'], 2)

    def test_removed_selection_in_both_sources_does_not_hide_xml_alternate(self):
        old, xml = self.alternate_tree('before')
        new, edited = self.alternate_tree('after', electrical='passive')
        for root in (old, new):
            leaf = root.parent / 'leaf.kicad_sch'
            text = leaf.read_text(encoding='utf-8').replace('(alternate "ALT")', '')
            leaf.write_text(text.replace('(number "01")', '(name "IN") (number "01")'),
                            encoding='utf-8')
        error = self.check(2, edited, '--sources', old, new, old=xml)['invalid']
        self.assertIn('JP1.01', error)
        self.assertIn('ALT', error)
        refreshed = xml.replace(b'pinfunction="ALT"', b'pinfunction="IN"')
        self.check(0, refreshed, '--sources', old, new, old=refreshed)

    def test_reverse_alternate_check_is_literal_and_scoped(self):
        root, xml = self.alternate_tree('current')
        leaf = root.parent / 'leaf.kicad_sch'
        source = leaf.read_text(encoding='utf-8')
        # A selected function must be confirmed by the exact node value.
        for replacement in (b'pinfunction="ALT_01"', b''):
            changed = xml.replace(b'pinfunction="ALT"', replacement)
            self.check(2, changed, '--sources', root, root, old=changed)
        unselected = source.replace('(alternate "ALT")', '')
        # A suffix can be part of a real name. A default and an alternate
        # can also share the same name. Neither proves a selected alternate.
        for primary in ('ALT_01', 'ALT'):
            text = unselected.replace('(number "01")', f'(name "{primary}") (number "01")')
            leaf.write_text(text, encoding='utf-8')
            changed = xml.replace(b'pinfunction="ALT"', f'pinfunction="{primary}"'.encode())
            self.check(0, changed, '--sources', root, root, old=changed)
        # ALT occurs on the other body style and on another unit only.
        text = unselected.replace('"ALT" output', '"TX" output')
        leaf.write_text(text, encoding='utf-8')
        changed = xml.replace(b'pin="1" pintype=', b'pin="1" pinfunction="ALT" pintype=')
        self.check(0, changed, '--sources', root, root, old=changed)
        # No function recorded and no source choice is normal for unnamed pins.
        leaf.write_text(unselected, encoding='utf-8')
        changed = xml.replace(b'pinfunction="ALT"', b'')
        self.check(0, changed, '--sources', root, root, old=changed)

    def test_alternate_requires_fresh_xml_and_unambiguous_definition(self):
        old, xml = self.alternate_tree('before')
        new, edited = self.alternate_tree('after')
        leaf = new.parent / 'leaf.kicad_sch'
        source = leaf.read_text(encoding='utf-8')
        self.check(2, edited.replace(b'main.kicad_sch', new.resolve().as_posix().encode()),
                   '--sources', new, old,
                   old=xml.replace(b'main.kicad_sch', old.resolve().as_posix().encode()))
        self.check(2, edited.replace(b'main.kicad_sch', b'other.kicad_sch'),
                   '--sources', old, new, old=xml)
        for a, b in [('(uuid symbol)', '(uuid stale)'),
                     ('Demo:Open', 'Other:Open'),
                     ('(pin "1")', '(pin "1") (pin "01")'),
                     ('(alternate "ALT")', '(alternate "OTHER")'),
                     ('"OTHER" input', '"ALT" input'),
                     ('(body_style 2)', '(body_style 3)')]:
            with self.subTest(a=a):
                leaf.write_text(source.replace(a, b), encoding='utf-8')
                self.check(2, edited, '--sources', old, new, old=xml)

    def test_mapping_checked_by_sheet_and_symbol_together(self):
        table = 'old,new\nJP1,JP2\nJP2,JP1\n'
        wrong = self.check(1, ports(), '--brief', old=ports(), mapping=table)
        self.assertTrue(wrong['topology']['equal'])
        self.assertEqual(wrong['identity_review']['common'], 2)
        conflicts = wrong['identity_review']['conflicts']
        self.assertEqual(conflicts['count'], 2)
        self.assertEqual(conflicts['examples'][0],
                         dict(before='JP1', expected='JP2', actual='JP1',
                              sheet='/child1/', symbol='symbol'))
        right = self.check(0, ports(('JP2', 'JP1')), old=ports(), mapping=table)
        self.assertEqual(right['identity_review']['conflicts']['count'], 0)
        redrawn = self.check(0, ports(stamp='new'), old=ports())
        self.assertEqual(redrawn['identity_review']['unverified_before'], 2)
        self.assertEqual(redrawn['identity_review']['unverified_after'], 2)
        # A list of unit stamps cannot be assigned to one common sheet.
        spread = self.check(0, ports(stamp='a b'), old=ports(stamp='b a'))
        self.assertEqual(spread['identity_review']['common'], 0)

    def test_jumper_changed_with_no_change_to_value_or_external_nets(self):
        result = self.check(1, ports().replace(b'part="Open"', b'part="Closed"'), '--brief',
                            old=ports())
        self.assertTrue(result['topology']['equal'])
        self.assertEqual(result['part_review']['fields']['libsource']['count'], 2)
        self.assertEqual(result['error_count'], 2)

    def test_move_between_units_and_reordering(self):
        def units(a, b, reverse=False):
            parts = [f'<unit name="{name}"><pins><pin num="{pin}"/></pins></unit>'
                     for name, pin in [('A', a), ('B', b)]]
            body = ''.join(reversed(parts) if reverse else parts)
            return ports().replace(b'</comp>', f'<units>{body}</units></comp>'.encode())
        base = units('01', '1')
        self.check(0, units('01', '1', reverse=True), old=base)
        report = self.check(1, units('1', '01'), old=base)
        self.assertTrue(report['topology']['equal'])
        self.assertEqual(report['part_review']['fields']['units']['count'], 2)
        self.check(2, base.replace(b'name="A"', b'name="B"'), old=base)

    def test_singleton_removed_added_or_missing_from_export(self):
        result = self.check(1, ports(pins=('01', 'A')), old=ports())
        self.assertEqual(result['topology']['missing']['count'], 2)
        self.assertEqual(result['topology']['added']['count'], 2)
        self.assertEqual(result['connection_status']['after']['singletons'], 4)
        self.assertFalse(result['topology']['equal'])
        broken = ET.fromstring(ports())
        nets = broken.find('nets')
        nets.remove(nets[-1])
        xml = ET.tostring(broken)
        self.assertIn('JP2', self.check(2, xml, old=ports())['invalid'])
        path = self.base / 'after.xml'
        with self.assertRaises(ValueError):
            netdiff.snapshot(path)
        proc = subprocess.run([sys.executable, '-B', netdiff.__file__, path, path],
                              text=True, capture_output=True)
        self.assertEqual(proc.returncode, 2)
        self.assertIn('JP2', proc.stderr)
        self.assertNotIn('Traceback', proc.stderr)

    def test_marker_and_pin_type_are_independent(self):
        xml = ports().replace(b'pintype="passive"', b'pintype="passive+no_connect"', 1)
        changed = xml.replace(b'passive+no_connect', b'no_connect')
        result = self.check(1, changed, '--brief', old=xml)
        before, after = (result['connection_status'][k] for k in ('before', 'after'))
        self.assertEqual((before['nc_pins'], after['nc_pins']), (1, 1))
        self.assertEqual((before['no_connect_type'], after['no_connect_type']), (0, 1))
        self.assertEqual((before['no_connect_flag'], after['no_connect_flag']), (1, 0))
        self.assertEqual(result['pin_review']['type']['examples'][0]['pin'], ['JP1', '01'])
        self.assertTrue(result['topology']['equal'])
        net = make_xml().replace(b'pintype="passive"', b'pintype="input+no_connect"', 1)
        same = self.check(0, net, old=net)
        self.assertEqual(same['connection_status']['after']['nc_on_shared_net']['count'], 1)

    def test_ambiguous_structure_rejected(self):
        xml = ports()
        for a, b in [(b'<nets>', b'<nets/><nets>'),
                     (b'<pin num="1"', b'<pin num="1"/><pin num="1"'),
                     (b'pin="1"', b'pin=" 1"'),
                     (b'<tstamps>', b'<tstamps>other</tstamps><tstamps>'),
                     (b'tstamps="/child2/"', b'tstamps="/child1/"'),
                     (b'name="/child1/"', b'name="/other/"')]:
            with self.subTest(fragment=a):
                self.check(2, xml.replace(a, b, 1), old=xml)
        self.check(2, xml.replace(b'<sheetpath names="/child2/" tstamps="/child2/"',
                                  b'<sheetpath names="/child1/" tstamps="/child1/"'), old=xml)

    def test_netdiff_reads_flag_value_and_preserves_exact_net_name(self):
        old = make_xml().replace(b'<property', b'<property name="dnp" value="no"/><property')
        new = old.replace(b'value="no"', b'value="yes"')
        self.check(1, new, old=old)
        before, after = (netdiff.snapshot(self.base / f'{name}.xml') for name in ('before', 'after'))
        self.assertEqual(len(list(netdiff.compare(before, after))), 1)
        self.assertEqual(before[1]['X1', '1'][0], '/a/EN')

    def test_tail_unique_in_both_files(self):
        report=self.check(0,make_xml(labels=('/a/CLK','/b/EN')),'--ignore-sheet-path',
                          old=make_xml(labels=('/control/CLK','EN')))
        self.assertTrue(report['ok'])
        self.assertEqual(report['signal_review']['counts'],{'path_only':2})

    def test_no_marker_amnesty(self):
        data=self.check(1,make_xml(marker='~_'),'--brief')
        self.assertEqual(data['pin_review']['blank_to_marker']['count'],4)
        self.assertEqual(data['error_count'],4)

    def test_field_and_mapped_position(self):
        data=self.check(1,make_xml(ref='XP1',voltage='16 V',dnp=True),'--brief','--field','Voltage',
                        mapping='old;new\nX1;XP1')
        self.assertEqual(data['error_count'],2)
        self.assertEqual(set(data['part_review']['fields']),{'dnp','Voltage'})
        self.assertEqual(data['part_review']['fields']['Voltage']['examples'][0],
                         dict(ref='XP1',before='12 V',after='16 V'))
        self.assertTrue(data['topology']['equal'])
        self.assertIn("Voltage",data['checked_fields'])
        self.assertIn('invalid',self.check(2,make_xml(),'--field','Vlotage'))

    def test_witnesses_in_translated_names(self):
        data=self.check(1,make_xml(ref='XP1',swap=True),'--brief',mapping='old,new\nX1,XP1\n')
        self.assertEqual(data['signal_review']['matched_groups'],0)
        self.assertFalse(data['topology']['equal'])
        self.assertEqual(data['topology']['merges']['count'],2)
        self.assertEqual(data['topology']['splits']['count'],2)
        self.assertEqual(data['topology']['splits']['examples'][0]['witnesses'][0]['pin'][0],'XP1')

    def test_empty_or_malformed_supplied_map_and_repeated_library(self):
        for text in ('','old,new\n','old,new\nX1,"XP1', 'old,new\nX1,XP1\nX1,XP2\n'):
            with self.subTest(text=text):
                self.assertIn('invalid',self.check(2,make_xml(),mapping=text))
        self.assertIn('invalid',self.check(2,make_xml(duplicate=True)))
        for text in ('old,new\nJP1,JP2\n', 'old,new\nJP1,X1\nJP2,X1\n'):
            self.check(2, ports(), old=ports(), mapping=text)


if __name__ == '__main__':
    unittest.main()
