"""No project files. Both documents are made in an isolated temporary folder."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pymupdf as fitz

import sheetlinks as sl
import sheetzones as sz


SHEET = {'size_mm': [320 * sl.MM, 230 * sl.MM], 'x_mm': [0, 55, 112], 'y_mm': [0, 40, 81]}
GRID = {'1': SHEET, '2': SHEET}
NET = {'CLK': {1: ('X1', '1'), 2: ('X2', '1')}}
LABELS = ('CLK (2, 4B)', '(1, 2B) CLK')


class TestGrid(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = d = Path(temp.name)
        self.pdf, self.grid = d / 'E3.pdf', d / 'grid.json'
        self.root, self.xml, self.csv = d / 'main.kicad_sch', d / 'main.xml', d / 'pe3.csv'
        self.grid.write_text(json.dumps(GRID), encoding='utf-8')
        self.draw()

    def draw(self, lines=LABELS, *, links=False, extra=None):
        with fitz.open() as doc:
            for i in range(len(lines)):
                doc.new_page(width=320, height=230)
            for i, line in enumerate(lines):
                p = doc[i]
                p.insert_text((60, 65), line, fontsize=12)
                if links:
                    x = 60 + fitz.get_text_length(line[:line.index('(')+1], fontsize=12)
                    p.insert_link({'kind': fitz.LINK_GOTO, 'from': fitz.Rect(x, 52, x+7, 69),
                                   'to': fitz.Point(0, 0), 'page': 1-i})
            if extra:
                extra(doc)
            doc.save(self.pdf)

    def verify(self, lines=LABELS, **kw):
        mapping = {i: ([sl.Mark(t, 60*sl.MM, 61*sl.MM, 'left', 0, False)], [])
                   for i, t in enumerate(lines, 1)}
        return sl.inspect(self.pdf, 2, NET, mapping, zones=self.grid, **kw)

    def test_grid_orientation_extent_and_uncertainty(self):
        with fitz.open(self.pdf) as doc:
            g = sz.load(self.grid, doc, 2)
        self.assertEqual(g[1].zone(100, 70), '1A')
        self.assertEqual(g[1].zone(10, 10), '2B')
        self.assertEqual(g[2].zone(100, 10), '3B')
        self.assertEqual(g[2].zone(10, 70), '4A')
        for x, y in ((-1, 10), (100, 40), (54.9, 41), (55.1, 41), (100, 81), (float('nan'), 40)):
            self.assertIsNone(g[1].zone(x, y))

    def test_input_rejects_mismatched_page_and_bad_grid(self):
        with fitz.open(self.pdf) as doc:
            for change in (dict(size_mm=[200, 200]), dict(y_mm=[1, 100]),
                           dict(x_mm=[55, 0, 112]), dict(x_mm=[0, 20, 20]),
                           dict(y_mm=[0, True]), dict(y_mm=[0, float('nan')]),
                           dict(y_mm=list(range(32))), dict(typo=42)):
                bad = dict(GRID, **{'2': dict(SHEET, **change)})
                self.grid.write_text(json.dumps(bad), encoding='utf-8')
                with self.subTest(change=change), self.assertRaises(ValueError):
                    sz.load(self.grid, doc, 2)
            for bad in ({}, {'1': SHEET}, dict(GRID, **{'3': SHEET})):
                self.grid.write_text(json.dumps(bad), encoding='utf-8')
                with self.assertRaises(ValueError):
                    sz.load(self.grid, doc, 2)
            self.grid.write_text('{"1":{},"1":{}}', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'два поля'):
                sz.load(self.grid, doc, 2)

    def test_zoned_page_numbers_not_columns_get_the_click(self):
        self.draw(links=True)
        result = self.verify(require_links=True)
        self.assertEqual(result['review'], [])
        self.assertEqual((result['numbers'], result['matched_zones'], result['matched_links']), (2, 2, 2))
        self.assertEqual([a['zone'] for a in result['addresses']], ['2B', '4B'])
        self.assertEqual(result['other_links'], 0)
        self.assertIn('address_format', sl.inspect(self.pdf, 2, NET)['reviews_by_code'])

    def test_missing_source_and_zone_do_not_pass(self):
        report = sl.inspect(self.pdf, 2, NET, zones=self.grid)
        self.assertEqual(report['reviews_by_code'], {'source_missing': 2})
        bare = ('CLK (2)', '(1) CLK')
        self.draw(bare)
        self.assertIn('zone_required', self.verify(bare)['reviews_by_code'])
        self.assertFalse(sl.inspect(self.pdf, 2, NET)['review'])
        self.assertIn('source_missing', sl.inspect(self.pdf, 2, NET, require_source=True)['reviews_by_code'])

    def test_require_the_independent_signal_for_a_bare_number(self):
        labels = ('(2, 4B)', LABELS[1])
        self.draw(labels, links=True, extra=lambda d: d[0].insert_text((28, 65), 'CLK', fontsize=12))
        bad = self.verify(labels, require_links=True)
        self.assertIn('source_caption_unconfirmed', bad['reviews_by_code'])
        self.assertEqual(bad['source_matched'], 1)
        mapping = {i: ([sl.Mark(t, 60*sl.MM, 61*sl.MM, 'left', 0, False)], [])
                   for i, t in enumerate(labels, 1)}
        mapping[1][1].append(sl.Mark('CLK', 28*sl.MM, 61*sl.MM, 'left', 0, False))
        ok = sl.inspect(self.pdf, 2, NET, mapping, zones=self.grid, require_links=True)
        self.assertEqual((ok['source_matched'], ok['review']), (2, []))

    def test_wrong_paper_cannot_register_at_the_unscaled_location(self):
        self.prepare()
        text = self.root.read_text(encoding='utf-8')
        self.root.write_text(text.replace(f'"User" {320 * sl.MM} {230 * sl.MM}', '"A2"'), encoding='utf-8')
        pages, nets, annotations = sl.endpoints(self.root, self.xml)
        with self.assertRaisesRegex(ValueError, 'масштаб'):
            sl.inspect(self.pdf, pages, nets, annotations, zones=self.grid)
        with self.assertRaisesRegex(ValueError, 'масштаб'):
            sz.inspect(self.root, self.xml, self.pdf, self.grid, self.csv)

    def test_translated_mediabox_is_not_a_crop(self):
        with fitz.open() as doc:
            p = doc.new_page(width=320, height=230)
            p.set_mediabox(fitz.Rect(-10, 25, 310, 255))
            mark = sl.Mark('X1', 57, 69, 'left', 0, False, paper=tuple(SHEET['size_mm']))
            self.assertAlmostEqual(sl._on_page(mark, p).x, 57)
            self.assertAlmostEqual(sl._on_page(mark, p).y, 69)
            p.set_cropbox(fitz.Rect(-5, 3, 300, 225))
            self.assertAlmostEqual(sl._on_page(mark, p).x, 57-5*sl.MM)
            self.assertAlmostEqual(sl._on_page(mark, p).y, 69-3*sl.MM)

    def test_unrelated_destination_on_zone_is_reported(self):
        def link(doc, n):
            x = 60 + fitz.get_text_length('CLK (2, ', fontsize=12)
            doc[0].insert_link({'kind': fitz.LINK_GOTO, 'from': fitz.Rect(x, 52, x+16, 69),
                                'to': fitz.Point(0, 0), 'page': n})
        self.draw(links=True, extra=lambda d: link(d, 1))
        r = self.verify(require_links=True)
        self.assertEqual((r['review'], r['numbers'], r['other_links']), ([], 2, 0))
        self.draw(links=True, extra=lambda d: link(d, 0))
        self.assertIn('zone_link_changed', self.verify()['reviews_by_code'])

    def test_extra_malformed_address_on_otherwise_complete_page(self):
        for malformed in ('CLK (7,)','CLK (7) (8)','(7,) CLK', 'CLK (7', 'CLK (2, B4)'):
            self.draw(extra=lambda d: d[0].insert_text((60, 110), malformed, fontsize=12))
            with self.subTest(malformed=malformed):
                self.assertIn('address_format', self.verify()['reviews_by_code'])

    def test_correct_destinations_can_hide_the_wrong_zone(self):
        lines = ('CLK (2, 3B)', LABELS[1])
        self.draw(lines, links=True)
        r = self.verify(lines)
        self.assertEqual((r['connected_signals'], r['matched_links'], r['matched_zones']), (1, 2, 0))
        self.assertEqual(r['reviews_by_code'], {'zone_mismatch': 2})
        self.assertIn('source_changed', self.verify()['reviews_by_code'])

    def test_invisible_peer_is_not_a_proven_zone_disagreement(self):
        self.draw(lines=(LABELS[0], ''))
        report = self.verify()
        self.assertIn('zone_no_return', report['reviews_by_code'])
        self.assertNotIn('zone_mismatch', report['reviews_by_code'])

    def test_legacy_address_requires_separate_review(self):
        lines = ('CLK (2, B4)', LABELS[1])
        self.draw(lines)
        self.assertIn('address_format', self.verify(lines)['reviews_by_code'])
        for text in ['CLK (2, 4В)', 'CLK (2, 4b)', 'CLK (2, 4B, 3, 5A)']:
            self.assertIsNone(sl._inline(sl.Mark(text, 0, 0, 'left', 0, False), sl._names(NET)))

    def test_caption_crosses_boundary(self):
        data = deepcopy(GRID)
        data['1'] = dict(SHEET, x_mm=[0, 25, 112])
        self.grid.write_text(json.dumps(data), encoding='utf-8')
        self.assertIn('zone_uncertain', self.verify()['reviews_by_code'])

    def test_duplicate_return_needs_review(self):
        self.draw(extra=lambda d: d[1].insert_text((60, 94), LABELS[1], fontsize=12))
        self.assertIn('zone_ambiguous', self.verify()['reviews_by_code'])

    def test_same_net_only_reciprocal_zone_can_supply_focus(self):
        from linkview import View
        box, other = fitz.Rect(15, 15, 25, 25), fitz.Rect(100, 40, 120, 55)
        hit = View('window', tuple(other + (-1, -1, 1, 1)))
        report = dict(zoned=True, matched_zones=0, numbers=3, require_focus=True, review=[])
        sl._verify_views(report, [
            sl.Transition(1, 'CLK', [], box, 2, hit, '2B', '4B'),
            sl.Transition(2, 'CLK', [], box, 1, None, '4B', '2B'),
            sl.Transition(2, 'CLK', [], other, 1, None, '3A', '2B'),
        ])
        self.assertEqual(report['focused_links'], 0)
        self.assertTrue(any(r['code'].startswith('view_') and r['sheet']==1 for r in report['review']))

    def prepare(self):
        paper = f'(paper "User" {320 * sl.MM} {230 * sl.MM})'
        def content(i):
            return f'''{paper}
            (lib_symbols (symbol "QA:X" (symbol "X_1_1" (pin passive line (at 4 0 0) (number "1")))))
            (text "{LABELS[i-1]}" (at {60 * sl.MM} {61 * sl.MM} 0) (effects (justify left)))
            (symbol (lib_id "QA:X") (property "Reference" "X{i}") (at {15 if i==1 else 90} 69 0)
             (uuid t{i}) (pin "1"))'''
        self.root.write_text(f'''(kicad_sch (uuid root) (sheet_instances (path "/" (page "1")))
            {content(1)}
            (sheet (uuid childID) (property "Sheetfile" "leaf.kicad_sch")
             (instances (project "main" (path "/root" (page "2"))))))''', encoding='utf-8')
        (self.folder / 'leaf.kicad_sch').write_text(f'(kicad_sch (uuid second) {content(2)})', encoding='utf-8')
        parts = ''.join(
            f'<comp ref="X{i}"><sheetpath tstamps="{p}"/><tstamps>t{i}</tstamps>'
            '<units><unit name="A"><pins><pin num="1"/></pins></unit></units></comp>'
            for i, p in ((1, '/'), (2, '/childID/')))
        self.xml.write_text(
            '<export><design><sheet number="1" tstamps="/"/><sheet number="2" tstamps="/childID/"/>'
            f'</design><components>{parts}</components><nets><net name="CLK" code="1">'
            '<node ref="X1" pin="1"/><node ref="X2" pin="1"/></net></nets></export>', encoding='utf-8')
        self.csv.write_text('Зона,Поз. обозначение,Наименование,Кол.,Примечание\n'
                            '2A,X1,Вилка,1,\n3A,X2,Розетка,1,\n', encoding='utf-8')

    def test_cli_and_stale_zone_in_list(self):
        self.prepare()
        def run(script, *args):
            return subprocess.run([sys.executable, '-B', script, self.root, self.xml, self.pdf,
                                   *args, '--brief'], capture_output=True, text=True)
        before = {p: p.read_bytes() for p in self.folder.iterdir()}
        ok = run(sl.__file__, '--zones', self.grid)
        self.assertEqual(ok.returncode, 0, ok.stderr or ok.stdout)
        self.assertEqual(json.loads(ok.stdout)['matched_zones'], 2)
        res = run(sz.__file__, self.grid, self.csv)
        self.assertEqual(res.returncode, 0, res.stderr or res.stdout)
        self.assertEqual(json.loads(res.stdout)['confirmed_positions'], 2)
        self.assertEqual(json.loads(res.stdout)['localized_pins'], 2)
        self.assertEqual(before, {p: p.read_bytes() for p in self.folder.iterdir()})
        self.csv.write_text(self.csv.read_text(encoding='utf-8').replace('3A,', '3А,'), encoding='utf-8')
        err = run(sz.__file__, self.grid, self.csv)
        self.assertEqual(err.returncode, 1, err.stderr)
        self.assertEqual(json.loads(err.stdout)['review'][0]['ref'], 'X2')
        self.grid.write_text('{}', encoding='utf-8')
        self.assertEqual(run(sz.__file__, self.grid, self.csv).returncode, 2)

    def test_pin_crossing_or_on_boundary_with_valid_origin(self):
        self.prepare()
        original = self.root.read_text(encoding='utf-8')
        for placed, expected in [('53 69 0', 'pin_across_zone'), ('51 69 0', 'pin_boundary'),
                                 ('53 69 0) (mirror y', None), ('53 69 90', None)]:
            with self.subTest(placed=placed):
                self.root.write_text(original.replace('(at 15 69 0)', f'(at {placed})'), encoding='utf-8')
                r = sz.inspect(self.root, self.xml, self.pdf, self.grid, self.csv)
                self.assertEqual(r['reviews_by_code'], {expected: 1} if expected else {})
                self.assertEqual(r['confirmed_positions'], 1 if expected else 2)
                if expected:
                    self.assertEqual(r['review'][0]['pin'], '1')
                    self.assertEqual(r['review'][0]['zone'], '2A')

    def test_missing_geometry_never_proves_entire_zone(self):
        self.prepare()
        source = self.root.read_text(encoding='utf-8')
        self.root.write_text(source.replace('(lib_id "QA:X")', '(lib_id "QA:Other")'), encoding='utf-8')
        r = sz.inspect(self.root, self.xml, self.pdf, self.grid, self.csv)
        self.assertEqual((r['pins'], r['localized_pins'], r['confirmed_positions']), (2,1,1))
        self.assertEqual(r['reviews_by_code'], {'unlocated_pin': 1})

    def test_multiple_units_one_ref_and_extras(self):
        from listdata import read_items
        self.prepare()
        with fitz.open(self.pdf) as doc:
            grids = sz.load(self.grid, doc, 2)
        entries = [('X1','1',1,12,65), ('X1','2',2,12,65), ('R4','1',1,55,10)]
        report = sz.compare(entries, read_items(self.csv), grids)
        self.assertEqual((report['positions'],report['confirmed_positions'],report['sections']), (2,0,3))
        self.assertEqual(report['reviews_by_code'], dict(zone_mismatch=1, missing_position=1, extra_position=1))


if __name__ == '__main__':
    unittest.main()
