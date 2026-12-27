"""Synthetic filled outlines with real local curves. No KiCad / network / project inputs."""
from pathlib import Path
import tempfile
import unittest

import pymupdf as fitz
from fontTools.pens.basePen import BasePen
from fontTools.ttLib import TTFont

import ensure_gost
from outlineprofile import ASSET, FACES
from outlineproof import Reader, _profiles
import sheetlinks as sl


class Polygon(BasePen):
    """Approximate TrueType curves by straight segments independently of the reader."""
    def __init__(self, glyphs):
        super().__init__(glyphs)
        self.rings = []

    def _moveTo(self, p):
        self.rings.append([p])

    def _lineTo(self, p):
        self.rings[-1].append(p)

    def _qCurveToOne(self, p, q):
        a = self.rings[-1][-1]
        for j in range(1, 9):
            t = j / 8
            self._lineTo(tuple((1-t)**2*x + 2*t*(1-t)*y + t*t*z for x,y,z in zip(a,p,q)))

    def _closePath(self):
        self._lineTo(self.rings[-1][0])


class Metrics(unittest.TestCase):
    def test_digits_have_different_images(self):
        self.assertTrue(ASSET.is_file())
        self.assertEqual(set(_profiles()), set(FACES))
        for face, profile in _profiles().items():
            chars = profile['chars']
            self.assertEqual(len({chars[str(i)][5] for i in range(10)}), 10, face)
            self.assertNotEqual(chars['3'][5], chars['З'][5])
            self.assertEqual(len(chars[')'][5]), 80)


class OutlineTests(unittest.TestCase):
    def setUp(self):
        try:
            path = ensure_gost.ensure(offline=True)
        except (OSError, ValueError):
            self.skipTest('No verified local drawing font for synthetic paths')
        self.font = TTFont(path)
        self.addCleanup(self.font.close)
        self.doc = fitz.open()
        self.addCleanup(self.doc.close)
        self.page = self.doc.new_page(width=350, height=230)
        self.glyphs = self.font.getGlyphSet()
        self.names = self.font.getBestCmap()

    def paint(self, text='CLK (2, 10)', hint=None, *, alter=None, hide=False, page=None,
              x=53, y=85, scale=1):
        p = page if page is not None else self.page
        mark = sl.Mark(text, x*sl.MM, y*sl.MM, 'left', 0, False, 'GOST 2.304-81',
                       3.5, 3.5, paper=(350*sl.MM, 230*sl.MM))
        em = 3.5*scale*1.4/sl.MM
        unit = em/self.font['head'].unitsPerEm
        b = y*scale + .152*3.5*scale/sl.MM
        u, regions = x*scale, []
        for i, c in enumerate(text):
            if hint and (i == 0 or text[i-1] == ' '):
                p.insert_text((u, b + .14*em), hint[i:].split()[0], fontsize=em, render_mode=3)
            glyph = self.glyphs[self.names[ord(c)]]
            if c != ' ':
                drawn = alter.get(i,c) if alter else c
                pen = Polygon(self.glyphs)
                self.glyphs[self.names[ord(drawn)]].draw(pen)
                shape = p.new_shape()
                for ring in pen.rings:
                    shape.draw_polyline([(u+unit*a, b-unit*h) for a,h in ring])
                shape.finish(color=None, fill=(0,0,0))
                if not hide:
                    shape.commit()
            regions.append(fitz.Rect(u, b-.76*em, u+glyph.width*unit, b+.2*em))
            u += glyph.width*unit
        return mark, regions

    def test_split_search_and_real_curve_boxes(self):
        mark, _ = self.paint(hint='CLK (2, 10)')
        row, issue = Reader(self.page).read(mark)
        self.assertIsNone(issue)
        self.assertEqual((row.text, len(row.glyphs)), ('CLK (2, 10)', 9))
        # One click on only the first digit of 10 cannot attest the whole number.
        hits = sl._link_status(row, '(2, 10)', self.page, [{'from': row.glyphs[-3]}])
        self.assertEqual(hits[-1], (10, 'ambiguous', None))
        self.assertEqual(hits[0], (2, 'none', None))

    def test_hidden_or_other_ink_does_not_attest_a_digit(self):
        mark, _ = self.paint(hint='CLK (2, 10)', hide=True)
        self.assertIsNone(Reader(self.page).read(mark)[0])
        mark, _ = self.paint()
        before = Reader(self.page).read(mark)[0]
        self.assertIsNotNone(before)
        box = before.glyphs[-2] + (-.03,-.03,.03,.03)
        self.page.draw_rect(box, fill=(1,1,1), color=None)
        for line in (False, True):
            if line:
                self.page.draw_line(box.tl, box.br, color=(0,0,0))
            result, issue = Reader(self.page).read(mark)
            self.assertIsNone(result)
            self.assertEqual((issue['reason'], issue['glyph']), ('missing_ink', '0'))

    def test_substitute_in_name_digit_and_search(self):
        for y, alter in [(40, {0:'G'}), (90, {5:'7'}), (135, {9:'8'})]:
            m, _ = self.paint(y=y, alter=alter, hint='CLK (2, 10)')
            row, issue = Reader(self.page).read(m)
            self.assertIsNone(row)
            self.assertEqual(issue['reason'], 'glyph_unconfirmed')
        m, _ = self.paint(y=180, hint='CLK (7, 10)')
        row, issue = Reader(self.page).read(m)
        self.assertIsNotNone(row)
        self.assertEqual(issue['reason'], 'search_mismatch')

    def test_scaled_and_cropped(self):
        p = self.doc.new_page(width=175, height=115)
        m, _ = self.paint(scale=.5, page=p)
        p.set_cropbox(fitz.Rect(10, 5, 150, 100))
        self.assertIsNotNone(Reader(p).read(sl._on_page(m, p))[0])
        p.set_cropbox(fitz.Rect(30, 5, 150, 100))
        self.assertIsNone(Reader(p).read(sl._on_page(m, p))[0])

    def test_separate_printed_name_and_address(self):
        # Both contour runs lack a search layer and are proved independently.
        mapping = {}
        for i in (0, 1):
            if i:
                self.doc.new_page(width=350, height=230)
            page = self.doc[i]
            name, _ = self.paint('CLK', page=page, x=42)
            numbers, _ = self.paint(f'({2-i})', page=page, x=70)
            mapping[i+1] = ([numbers], [name])
        with tempfile.TemporaryDirectory() as work:
            pdf = Path(work)/'test.pdf'
            self.doc.save(pdf)
            result = sl.inspect(pdf, 2, {'CLK': {1: ('X1','1'), 2: ('X2','1')}}, mapping)
            self.assertEqual(result['review'], [])
            self.assertEqual((result['outline_labels'], result['source_matched']), (2,2))


if __name__ == '__main__':
    unittest.main()
