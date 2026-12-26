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


if __name__ == '__main__':
    unittest.main()
