"""Independent CAD, terminal, text and jump checks. Only synthetic examples."""

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

import pymupdf as fitz

import sheetlinks as sl


CLOCK = {'CLK': {1: ('DD1', '2'), 2: ('DD2', '1')}}


class Routes(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.pdf = self.folder / 'circuit.pdf'

    def draw(self, lines, *, links=False, edit=None):
        with fitz.open() as doc:
            for _ in lines:
                doc.new_page(width=320, height=230)
            for i, line in enumerate(lines):
                p = doc[i]
                if not line:
                    continue
                p.insert_text((60, 65), line, fontsize=12)
                if links:
                    for m in re.finditer(r'\d+', line):
                        a = 60 + fitz.get_text_length(line[: m.start()], fontsize=12)
                        b = a + fitz.get_text_length(m[0], fontsize=12)
                        dest = int(m[0]) - 1
                        if callable(links):
                            dest = links(i + 1, dest + 1) - 1
                        p.insert_link(
                            {
                                'kind': fitz.LINK_GOTO,
                                'from': fitz.Rect(a, 52, b, 69),
                                'to': fitz.Point(0, 0),
                                'page': dest,
                            }
                        )
            if edit:
                edit(doc)
            doc.save(self.pdf)

    def verify(self, lines=('CLK (2)', '(1) CLK'), chan=CLOCK, *, links=False, edit=None, **kw):
        self.draw(lines, links=links, edit=edit)
        return sl.inspect(self.pdf, len(lines), chan, **kw)

    def test_correct_read_only_with_other_links(self):
        def extra(doc):
            doc[0].insert_link(
                {
                    'kind': fitz.LINK_GOTO,
                    'from': fitz.Rect(15, 100, 35, 125),
                    'to': fitz.Point(0, 0),
                    'page': 1,
                }
            )

        r = self.verify(links=True, require_links=True, edit=extra)
        self.assertEqual(
            (
                r['expected_signals'],
                r['connected_signals'],
                r['matched_links'],
                r['other_links'],
                r['review'],
            ),
            (1, 1, 2, 1, []),
        )

    def test_correct_click_and_text_can_still_be_wrong(self):
        r = self.verify(('CLK (3)', 'CLK (1)', ''), links=True, require_links=True)
        self.assertEqual(r['matched_links'], 2)
        err = next(e for e in r['review'] if e['code'] == 'off_route')
        self.assertEqual((err['sheet'], err['target'], err['endpoints']), (1, 3, [1, 2]))
        self.assertEqual(r['connected_signals'], 0)

    def test_link_optional_wrong_link_is_not(self):
        self.assertEqual(self.verify()['review'], [])
        self.assertEqual(self.verify(require_links=True)['reviews_by_code'], {'link_none': 2})
        bad = self.verify(links=lambda origin, target: origin)
        self.assertEqual(bad['reviews_by_code'], {'link_wrong': 2})
        self.assertEqual(bad['connected_signals'], 1)

    def test_external_and_overlapping_links(self):
        def extra(doc):
            doc[0].insert_link(
                {
                    'kind': fitz.LINK_URI,
                    'from': fitz.Rect(40, 40, 130, 75),
                    'uri': 'https://example.invalid/',
                }
            )

        self.assertEqual(self.verify(edit=extra)['reviews_by_code'], {'link_wrong': 1})
        self.assertEqual(self.verify(edit=extra, links=True)['reviews_by_code'], {'link_ambiguous': 1})

    def test_multiple_targets_and_multi_digit_cannot_borrow_one_link(self):
        channels = {'CLK': {i: ('X1', str(i)) for i in [1, 2, 10]}}
        lines = ['CLK (2, 10)', 'CLK (1)'] + [''] * 7 + ['(1) CLK']
        r = self.verify(lines, channels, links=True, require_links=True)
        self.assertEqual((r['numbers'], r['matched_links'], r['review']), (4, 4, []))

        def partial(doc):
            a = 60 + fitz.get_text_length('CLK (2, ', fontsize=12)
            doc[0].insert_link(
                {
                    'kind': fitz.LINK_GOTO,
                    'from': fitz.Rect(a, 50, a + 6, 68),
                    'page': 9,
                    'to': fitz.Point(0, 0),
                }
            )

        self.assertEqual(
            self.verify(lines, channels, edit=partial)['reviews_by_code'], {'link_ambiguous': 1}
        )

    def test_linear_chain_does_not_require_a_complete_graph(self):
        ids = {'CLK': {i: ('R1', str(i)) for i in (1, 2, 3)}}
        self.assertFalse(self.verify(('CLK (2)', 'CLK (1, 3)', 'CLK (2)'), ids)['review'])
        r = self.verify(('CLK (2)', 'CLK (3)', 'CLK (1)'), ids)
        self.assertEqual(r['reviews_by_code'], {'check_return': 1})

    def test_two_pairs_can_hide_a_split(self):
        ids = {'CLK': {i: ('DD1', str(i)) for i in (1, 2, 3, 4)}}
        r = self.verify(('CLK (2)', 'CLK (1)', 'CLK (4)', 'CLK (3)'), ids)
        self.assertEqual(r['reviews_by_code'], {'disconnected': 1})
        self.assertEqual(r['review'][0]['separate'], [3, 4])

    def test_short_names_do_not_join_two_instances(self):
        r = self.verify(chan={'/Left/CLK': CLOCK['CLK'], '/Right/CLK': {1: ('R1', '1')}})
        self.assertEqual(r['reviews_by_code']['label_uncertain'], 2)
        self.assertEqual(r['connected_signals'], 0)
        self.assertFalse(
            self.verify(
                ('/Left/CLK (2)', '/Left/CLK (1)'),
                {'/Left/CLK': CLOCK['CLK'], '/Right/CLK': {1: ('R1', '1')}},
            )['review']
        )

    def test_no_self_link_duplicate_outside_page_or_zone(self):
        for text, code in [
            ('CLK (1)', 'off_route'),
            ('CLK (2, 2)', 'duplicate_destination'),
            ('CLK (4)', 'off_route'),
            ('CLK (2, 1A)', 'address_format'),
        ]:
            with self.subTest(line=text):
                self.assertIn(code, self.verify((text, 'CLK (1)'))['reviews_by_code'])

    def test_exceptions_are_explicit_and_never_vacuous(self):
        nodes = dict(CLOCK, RET={1: ('VT1', '1'), 2: ('VT2', '1')})
        self.assertIn('missing_address', self.verify(chan=nodes)['reviews_by_code'])
        self.assertFalse(self.verify(chan=nodes, common=('RET',))['review'])
        for name in ('CLK', 'typo'):
            with self.assertRaises(ValueError):
                self.verify(common=[name])
        self.assertIn(
            'single_sheet',
            self.verify(chan={'RET': CLOCK['CLK'], 'CLK': {1: ('R1', '2')}})['reviews_by_code'],
        )

    def test_mask_and_rotation_never_pass(self):
        def cover(doc):
            doc[0].draw_rect((40, 30, 155, 73), fill=(1, 1, 1), color=None, overlay=True)

        self.assertIn('missing_address', self.verify(edit=cover, links=True)['reviews_by_code'])
        with self.assertRaises(ValueError):
            self.verify(edit=lambda d: d[1].set_rotation(90))

    def test_cad_alignment_resolves_two_candidates_without_using_digits(self):
        def extra(doc):
            doc[0].insert_text((28, 65), 'CLK', fontsize=12)
            doc[0].insert_text((84, 65), 'BUS', fontsize=12)

        lines = ('(2)', 'CLK (1)')
        ids = dict(CLOCK, BUS={1: ('C1', '2')})
        r = self.verify(lines, ids, edit=extra)
        self.assertIn('label_uncertain', r['reviews_by_code'])
        m = sl.MM
        pos = sl.Mark('(2)', 60 * m, 61 * m, 'left', 0, False)
        lab = sl.Mark('CLK', 28 * m, 61 * m, 'left', 0, False)
        mapping = {1: ([pos], [lab]), 2: ([], [])}
        r = self.verify(lines, ids, edit=extra, annotations=mapping)
        self.assertEqual((r['review'], r['addresses'][0]['association']), ([], 'cad_row'))
        bad = self.verify(('(1)', 'CLK (1)'), ids, edit=extra, annotations=mapping)
        self.assertIn('source_changed', bad['reviews_by_code'])
        self.assertIn('off_route', bad['reviews_by_code'])

    def test_authored_whole_address_and_literal_net(self):
        src = self.folder / 'sample.kicad_sch'
        src.write_text(
            '(kicad_sch (paper "A4") (text "CLK (2, 10)" (at 30 25 0)'
            ' (effects (font (face "OpenGOST type A") (size 2.5 2.5)) (justify left bottom)))'
            ' (text "(1) CLK" (at 100 25 0)) (text "(7)" (at 60 40 0))'
            ' (text "SENSOR(1)" (at 62 50 0)) (text "SENSOR(1) (2)" (at 20 85 0))'
            ' (text "NOTE (1)" (at 60 60 0)))', encoding='utf-8')
        names = sl._names(['CLK', 'SENSOR', 'SENSOR(1)'])
        sheet = dict(page=1, file=src.name)
        marks, labels = sl._annotations(self.folder, [sheet], names)[1]
        self.assertEqual([sl._inline(m, names) for m in marks],
                         [('CLK', '(2, 10)'), ('CLK', '(1)'), ('', '(7)'), ('SENSOR(1)', '(2)')])
        self.assertEqual([l.text for l in labels], ['SENSOR(1)'])
        self.assertIsNone(sl._inline(labels[0], names))
        self.assertEqual((marks[0].face, marks[0].vertical, marks[0].height),
                         ('OpenGOST type A', 'bottom', 2.5))

    def test_combined_cad_match_before_reading_numbers(self):
        mapping = {i: ([sl.Mark(t, 60*sl.MM, 61*sl.MM, 'left', 0, False)], [])
                   for i, t in enumerate(('CLK (2)', '(1) CLK'), 1)}
        ok = self.verify(links=True, annotations=mapping)
        self.assertEqual((ok['source_labels'], ok['source_matched'], ok['review']), (2, 2, []))
        bad = self.verify(('CLK (1)', '(1) CLK'), annotations=mapping)
        self.assertIn('source_changed', bad['reviews_by_code'])
        ambiguous = {'/A/CLK': CLOCK['CLK'], '/B/CLK': {2: ('X2', '1')}}
        dupe = self.verify(chan=ambiguous, annotations=mapping)
        self.assertEqual(dupe['reviews_by_code']['label_uncertain'], 2)

    def test_literal_parentheses_do_not_consume_the_click(self):
        names = {'SENSOR(1)': CLOCK['CLK']}
        def clicks(doc):
            for i, prefix in enumerate(('SENSOR(1) (', '(')):
                x = 60 + fitz.get_text_length(prefix, fontsize=12)
                doc[i].insert_link(dict(kind=fitz.LINK_GOTO, page=1-i, to=fitz.Point(0,0),
                                        **{'from': fitz.Rect(x, 52, x+7, 69)}))
        r = self.verify(('SENSOR(1) (2)', '(1) SENSOR(1)'), names, edit=clicks, require_links=True)
        self.assertEqual((r['matched_links'], r['numbers'], r['review']), (2, 2, []))

    def test_mirrored_or_rotated_cad_text_not_inferred_from_search(self):
        from outlineproof import Reader
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((60, 65), 'CLK (2)', render_mode=3)
            reader = Reader(page)
            for flag, angle in [(True, 0), (False, 90)]:
                mark = sl.Mark('CLK (2)', 60*sl.MM, 61*sl.MM, 'left', angle, False,
                               'OpenGOST type A', 2.5, 2.5, unsupported=flag)
                self.assertEqual(reader.read(mark), (None, dict(reason='unsupported_outline_style')))

    def test_selectable_address_disagrees_with_hidden_duplicate(self):
        def extra(doc):
            doc[0].insert_text((60,65), 'CLK (7)', fontsize=12, render_mode=3)
        r = self.verify(links=True, edit=extra)
        self.assertEqual(r['reviews_by_code'], {'search_mismatch': 1})
        self.assertEqual((r['labels'], r['matched_links']), (2, 2))

    def test_loss_of_one_occurrence_surfaces_even_when_route_survives(self):
        marks = [sl.Mark('(2)', 30, 50, 'left', 0, False)]
        r = self.verify(annotations={1: (marks, []), 2: ([], [])})
        self.assertEqual((r['connected_signals'], r['reviews_by_code']), (1, {'source_unread': 1}))

    def test_caption_substitution_even_if_endpoints_and_number_match(self):
        def extra(doc):
            doc[0].insert_text((28, 65), 'CLK', fontsize=12)

        m = sl.MM
        mark = sl.Mark('(2)', 60 * m, 61 * m, 'left', 0, False)
        label = sl.Mark('EN', 28 * m, 61 * m, 'left', 0, False)
        r = self.verify(('(2)', 'CLK (1)'), edit=extra, annotations={1: ([mark], [label]), 2: ([], [])})
        self.assertEqual(r['reviews_by_code'], {'caption_changed': 1})

    def test_wire_and_raised_label_need_a_real_segment(self):
        rect = fitz.Rect(100, 50, 115, 58)
        line = [(fitz.Point(80, 48), fitz.Point(126, 48), 0)]
        names = [('CLK', fitz.Rect(95, 38, 116, 46))]
        self.assertFalse(sl._nearby(rect, names, []))
        self.assertEqual(sl._nearby(rect, names, line), [('CLK', 'wire')])
        names = [('CLK', fitz.Rect(69, 41, 90, 49))]
        stub = [(fitz.Point(39, 54), fitz.Point(69, 54), 0)]
        self.assertFalse(sl._nearby(rect, names, []))
        self.assertEqual(sl._nearby(rect, names, stub), [('CLK', 'end')])

    def test_unit_pages_and_ambiguous_pin(self):
        units = {'1': {'page': '3'}, '2': {'page': '1'}}

        def element(num):
            return ET.fromstring(
                f'<comp><units><unit name="A"><pins><pin num="1"/></pins></unit>'
                f'<unit name="B"><pins><pin num="{num}"/></pins></unit></units></comp>'
            )

        self.assertEqual(sl._unit_pages('DD1', element('2'), units, {'1', '2'}), {'1': 3, '2': 1})
        with self.assertRaises(ValueError):
            sl._unit_pages('DD1', element('1'), units, {'1'})
        with self.assertRaises(ValueError):
            sl._unit_pages('DD1', element('2'), units, {'1', '2', '3'})

    def test_cli_with_project_and_wrong_snapshot(self):
        src = self.folder / 'main.kicad_sch'
        leaf = self.folder / 'child.kicad_sch'
        xml = self.folder / 'output.xml'
        src.write_text(
            """(kicad_sch (uuid root) (sheet_instances (path "/" (page "1")))
          (symbol (property "Reference" "X1") (uuid t1) (pin "1"))
          (sheet (uuid childID) (property "Sheetfile" "child.kicad_sch")
             (instances (project "main" (path "/root" (page "2"))))))""",
            encoding='utf-8',
        )
        leaf.write_text(
            """(kicad_sch (uuid second)
          (symbol (property "Reference" "X2") (uuid t2) (pin "1")))""",
            encoding='utf-8',
        )
        parts = ''.join(
            f'<comp ref="X{i}"><sheetpath tstamps="{p}"/><tstamps>t{i}</tstamps>'
            '<units><unit name="A"><pins><pin num="1"/></pins></unit></units></comp>'
            for i, p in [(1, '/'), (2, '/childID/')]
        )
        data = (
            f'<export><design><sheet number="1" tstamps="/"/>'
            f'<sheet number="2" tstamps="/childID/"/></design><components>{parts}</components>'
            '<nets><net name="CLK" code="1"><node ref="X1" pin="1"/>'
            '<node ref="X2" pin="1"/></net></nets></export>'
        )
        xml.write_text(data, encoding='utf-8')
        self.draw(('CLK (2)', 'CLK (1)'))

        def call(*args):
            return subprocess.run(
                [sys.executable, '-B', sl.__file__, src, xml, self.pdf, *args],
                capture_output=True,
                text=True,
            )

        before = {p: p.read_bytes() for p in self.folder.iterdir()}
        ok = call('--brief')
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertNotIn('addresses', json.loads(ok.stdout))
        self.assertEqual(call('--require-links').returncode, 1)
        self.assertEqual({p: p.read_bytes() for p in self.folder.iterdir()}, before)
        for old, new in [
            ('>t2<', '>stale<'),
            ('number="2"', 'number="3"'),
            ('/childID/', '/a/'),
            ('num="1"', 'num="2"'),
        ]:
            xml.write_text(data.replace(old, new), encoding='utf-8')
            self.assertEqual(call().returncode, 2)
        xml.write_text(data, encoding='utf-8')
        leaf.write_text(leaf.read_text(encoding='utf-8').replace('pin "1"', 'pin "2"'), encoding='utf-8')
        self.assertEqual(call().returncode, 2)


if __name__ == '__main__':
    unittest.main()
