"""Synthetic wire arrangements and placement experiments, no board data."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pymupdf as fitz
import leafplan
import readingpath as rp


def drawing(edges, dots=()):
    doc = ['kicad_sch']
    for a, b in edges:
        doc.append(['wire', ['pts', ['xy', *a], ['xy', *b]]])
    for xy in dots:
        doc.append(['junction', ['at', *xy]])
    return rp.Linework(doc)


class Lines(unittest.TestCase):
    def test_isolated_crossing_and_marked_branch(self):
        edges = [((0, 0), (12, 0)), ((6, 8), (6, -8))]
        g = drawing(edges)
        self.assertNotEqual(g.region((0, 0)), g.region((6, -8)))
        self.assertEqual(g.trace((0, 0), (6, -8)), dict(status='break'))
        self.assertEqual(g.trace((12, 0), (0, 0))['crossings'], 1)
        g = drawing(edges, [(6, 0)])
        self.assertEqual(g.trace((6, -8), (0, 0)),
                         dict(status='line', length_mm=14, bends=1, crossings=0, branches=1))

    def test_missing_junction_diagonal_and_overlap(self):
        g = drawing([((0, 0), (5, 0)), ((5, 0), (5, 2)), ((5, 0), (7, 0))])
        self.assertEqual(g.trace((0, 0), (7, 0))['status'], 'uncertain_junction')
        g = drawing([((0, 0), (7, 0)), ((5, 0), (5, 2)), ((1, 0), (3, 0)), ((7, 0), (8, 1))])
        self.assertIn('unsplit_terminal_or_overlap', g.caution)
        self.assertIn('diagonal', g.caution)
        self.assertEqual(g.trace((0, 0), (5, 2))['status'], 'break')

    def test_asymmetric_pin_rotated_then_mirrored_on_sheet(self):
        pin = ['pin', ['at', -5.08, 2.54, 0]]
        for angle, plain, mx, my in [
                (0, (14.92, 27.46), (14.92, 32.54), (25.08, 27.46)),
                (90, (17.46, 35.08), (17.46, 24.92), (22.54, 35.08)),
                (180, (25.08, 32.54), (25.08, 27.46), (14.92, 32.54)),
                (270, (22.54, 24.92), (22.54, 35.08), (17.46, 24.92))]:
            for axis, expected in [(None, plain), ('x', mx), ('y', my)]:
                with self.subTest(angle=angle, axis=axis):
                    sym = ['symbol', ['at', 20, 30, angle]]
                    if axis:
                        sym.append(['mirror', axis])
                    self.assertEqual(rp.placement(sym, pin), expected)
                    self.assertEqual(rp.placement(sym, pin + [['hide', 'no']]), expected)
                    for hide in ['hide', ['hide', 'yes'], ['hide']]:
                        self.assertIsNone(rp.placement(sym, pin + [hide]))

    def test_unsupported_or_conflicting_geometry(self):
        pin = ['pin', ['at', -5.08, 2.54, 0]]
        for angle in [45, 135, 'nan', 'inf']:
            self.assertIsNone(rp.placement(['symbol', ['at', 20, 30, angle]], pin))
        sym = ['symbol', ['at', 20, 30, 90]]
        for extra in [[['mirror', 'z']], [['mirror']], [['mirror', 'x', 'y']],
                      [['mirror', 'x'], ['mirror', 'y']], [['mirror', 'x']] * 2,
                      [['at', 0, 0, 0]]]:
            self.assertIsNone(rp.placement(sym + extra, pin))
        self.assertIsNone(rp.placement(sym, pin + [['at', 2, 3]]))
        for extra in [[['number', '2']], []]:
            body = pin + [['number', '1']] + extra
            section = ['symbol', 'D_1_1', body]
            if not extra:
                section.append(body)
            doc = ['kicad_sch', ['lib_symbols', ['symbol', 'L:D', section]],
                   sym + [['mirror', 'x'], ['uuid', 'id'], ['lib_id', 'L:D']]]
            self.assertEqual(rp.pin_points(doc, {'id': ('X1', '1')}), {})

    def test_trial_leaf_matching_series_pair(self):
        # Page 2 has a pair of components on a private middle node.
        # Page 1 reaches both endpoints. Page 3 has only the same supply.
        pages = {i: dict(sheet=i, paper='A3', positions=2) for i in [1, 2, 3]}
        groups = {(('R1', '1'), ('R2', '1')): 'A', (('R1', '2'), ('C2', '1')): 'B',
                  (('C2', '2'), ('R2', '2')): 'N', (('U1', '1'), ('U3', '1')): 'V'}
        locations = {k: int(k[0][-1]) for g in groups for k in g}
        trial, bad = leafplan.page_plan(pages, locations, groups, ['V'])
        self.assertFalse(bad)
        other = next(r for r in trial if r['sheet'] == 2)['try_on']
        self.assertEqual([x['sheet'] for x in other], [1])
        self.assertEqual(other[0]['related_branches'],
                         [dict(nets=('A', 'B'), source=[['C2', 'R2']], target=[['R1']])])
        # Do not silently traverse a branch to another pin.
        groups[(('C2', '2'), ('R2', '2'), ('D2', '1'))] = groups.pop((('C2', '2'), ('R2', '2')))
        locations['D2', '1'] = 2
        trial, _ = leafplan.page_plan(pages, locations, groups, ['V'])
        self.assertFalse(any(o['related_branches'] for r in trial for o in r['try_on']))

    def test_print_scale_and_wrong_box(self):
        pages = {1: dict(paper='A0', positions=5)}
        _, bad = leafplan.page_plan(pages, {}, {}, fit_mm=(420, 297))
        self.assertFalse(bad)
        self.assertAlmostEqual(pages[1]['fit']['sample_0_35_mm'], .124, places=3)
        for size in [(0, 1), (12, float('nan'))]:
            with self.assertRaises(ValueError):
                leafplan.page_plan(pages, {}, {}, fit_mm=size)
        with tempfile.TemporaryDirectory() as d:
            pdf = Path(d) / 'page.pdf'
            with fitz.open() as doc:
                doc.new_page(width=420*72/25.4, height=297*72/25.4)
                doc.save(pdf)
            _, bad = leafplan.page_plan(pages, {}, {}, pdf=pdf)
            self.assertEqual(bad, [1])


class Reader(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.root = self.folder / 'example.kicad_sch'
        self.xml = self.folder / 'example.xml'
        cells = ''.join(f'(symbol (lib_id "D:S") (at {x} 30) (property "Reference" "X{i}") '
                        f'(uuid s{i}) (pin "1"))' for i, x in enumerate([20, 40, 50], 1))
        self.root.write_text(
            '(kicad_sch (uuid root) (paper "A3") (sheet_instances (path "/" (page "1")))'
            '(lib_symbols (symbol "D:S" (symbol "S_1_1" (pin passive line (at 0 0) (number "1")))'
            '(symbol "S_2_1" (pin passive line (at 2 0) (number "1")))))' + cells +
            '(wire (pts (xy 20 30) (xy 40 30))))', encoding='utf-8')
        parts = ''.join(
            f'<comp ref="X{i}"><sheetpath tstamps="/"/><tstamps>s{i}</tstamps>'
            '<units><unit name="A"><pins><pin num="1"/></pins></unit></units></comp>'
            for i in (1, 2, 3))
        self.xml.write_text(
            '<export><design><sheet number="1" tstamps="/"/></design>'
            f'<components>{parts}</components><nets><net name="A" code="1">'
            '<node ref="X1" pin="1"/><node ref="X2" pin="1"/></net>'
            '<net name="B" code="2"><node ref="X3" pin="1"/></net></nets></export>', encoding='utf-8')

    def run_reader(self, *args):
        return subprocess.run([sys.executable, '-B', rp.__file__, self.root, self.xml, *args],
                              capture_output=True, text=True)

    def test_cli_and_wrong_terminals(self):
        before = {p: p.read_bytes() for p in self.folder.iterdir()}
        ok = self.run_reader('--pair', 'X1.1', 'X2.1')
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertEqual(json.loads(ok.stdout)['pairs'][0]['length_mm'], 20)
        bad = self.run_reader('--common', 'A', '--pair', 'X1.1', 'X3.1')
        self.assertEqual(bad.returncode, 1)
        self.assertEqual(json.loads(bad.stdout)['counts'], dict(different_nets=1))
        self.assertEqual(self.run_reader('--pair', 'X5.1', 'X1.1').returncode, 2)
        self.assertEqual(self.run_reader('--common', 'typo').returncode, 2)
        self.assertEqual(before, {p: p.read_bytes() for p in self.folder.iterdir()})

    def test_return_is_not_excluded_from_comparison(self):
        old = self.folder / 'old.kicad_sch'
        old.write_bytes(self.root.read_bytes())
        src = old.read_text(encoding='utf-8')
        self.root.write_text(src.replace('(xy 40 30)', '(xy 35 30)'), encoding='utf-8')
        bad = self.run_reader('--common', 'A', '--before', old, self.xml)
        self.assertEqual(bad.returncode, 1, bad.stderr)
        report = json.loads(bad.stdout)
        self.assertFalse(report['separated'])
        delta = report['comparison']
        self.assertTrue(delta['comparable'])
        self.assertEqual((delta['line_before'], delta['lost_pairs'], delta['line_after']), (1, 1, 0))
        self.assertEqual(delta['lost'][0]['net'], 'A')
        rev = rp.evaluate(old, self.xml, before=(self.root, self.xml))
        self.assertEqual(rev['comparison']['gained_pairs'], 1)
        self.assertFalse(rev['review'])
        self.root.write_text(src[:-1] + '(wire (pts (xy 40 30) (xy 50 30))))', encoding='utf-8')
        failed = rp.evaluate(old, self.xml, before=(self.root, self.xml))
        self.assertTrue(failed['review'])
        self.assertEqual(failed['comparison'], {'comparable': False, 'reason': 'incomplete_geometry'})

    def test_all_pairs_move_stack_and_simultaneous_loss(self):
        a,b,c,d,e = pins = [('X', str(i)) for i in range(5)]
        labels = {p: 'GND' for p in pins}
        left, right, third = (1,(0,0)), (1,(2,0)), (2,(0,0))
        together = {a:left, b:left, c:left, d:right, e:right}
        apart = {a:left, b:left, c:third, d:third, e:third}
        stack = {frozenset([a,b])}
        base = (labels, together, stack)
        delta = rp.compare_routes(base, (labels, apart, stack))
        self.assertEqual(delta['lost_pairs'], 2)
        self.assertEqual(delta['gained_pairs'], 2)
        self.assertEqual((delta['line_before'], delta['line_after']), (3,3))
        self.assertEqual(delta['stacked_pairs'], 1)
        self.assertEqual(delta['lost'][0]['together_on'], 1)
        self.assertEqual(delta['gained'][0]['together_on'], 2)
        self.assertEqual(rp.compare_routes(base, (labels, apart, set()))['reason'], 'stack_change')
        self.assertEqual(rp.compare_routes(base, ({**labels, a:'PE'}, apart, stack))['reason'],
                         'pin_or_net_change')

    def test_large_group_without_pair_expansion(self):
        labels = {('X',str(i)): '0V' for i in range(4096)}
        old = {k:(1,(0,0)) for k in labels}
        new = {k:(1+int(k[1])%2,(0,0)) for k in labels}
        delta = rp.compare_routes((labels,old,set()),(labels,new,set()))
        self.assertEqual(len(delta['lost']), 1)
        self.assertEqual(delta['lost_pairs'], 2048**2)
        self.assertEqual(delta['line_before'] - delta['line_after'], delta['lost_pairs'])

    def test_unrelated_label_and_stale_short(self):
        src = self.root.read_text(encoding='utf-8')
        self.root.write_text(src.replace('(xy 40 30)', '(xy 35 30)'), encoding='utf-8')
        r = rp.evaluate(self.root, self.xml, [('X1.1', 'X2.1')])
        self.assertTrue(r['review'])
        self.assertEqual(r['separated'][0]['net'], 'A')
        self.assertEqual(r['counts'], {'break': 1})
        self.root.write_text(src[:-1] + '(wire (pts (xy 40 30) (xy 50 30))))', encoding='utf-8')
        r = rp.evaluate(self.root, self.xml, [('X1.1', 'X2.1')])
        self.assertEqual(r['counts'], dict(conflicting_nets=1))
        self.assertEqual(r['collisions'][0]['nets'], ['A', 'B'])
        self.xml.write_text(self.xml.read_text(encoding='utf-8').replace('>s1<', '>wrong<'), encoding='utf-8')
        self.assertEqual(self.run_reader().returncode, 2)


if __name__ == '__main__':
    unittest.main()
