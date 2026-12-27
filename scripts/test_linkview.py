"""Synthetic pages only. Same destination page does not mean same visible signal."""
from pathlib import Path
import tempfile
import unittest

import pymupdf as fitz

import sheetlinks


class LinkViewTests(unittest.TestCase):
    def run_case(self, action, *, direct=False, tail=0, focus=True, extra='', cropped=False):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / 'test.pdf'
            with fitz.open() as doc:
                for _ in range(2 + tail):
                    p = doc.new_page(width=400, height=300)
                    if cropped:
                        p.set_cropbox(fitz.Rect(30, 40, 350, 260))
                for i in range(2):
                    page = doc[i]
                    if not i:
                        caption = 'CLK (2)'
                    else:
                        caption = '(1) CLK'
                    page.insert_text((60, 65), caption, fontsize=12)
                    page.insert_text((230, 195), 'CLK', fontsize=12)  # unrelated repetition
                    x = 60 + fitz.get_text_length(caption.split(str(2-i))[0], fontsize=12)
                    raw = fitz.Rect(x, 52, x+7, 68) * ~page.transformation_matrix
                    if i:
                        box = fitz.Rect(43, 42, 155, 80) * ~doc[0].transformation_matrix
                        spec = '/FitR ' + ' '.join(map(str, box))
                    else:
                        spec = action
                    dest = f'[{doc.page_xref(1-i)} 0 R {spec}]'
                    entry = f'/Dest {dest}' if direct else f'/A << /S /GoTo /D {dest} {extra if not i else ""} >>'
                    coords = ' '.join(map(str, raw))
                    ref = doc.get_new_xref()
                    doc.update_object(ref, f'<< /Type /Annot /Subtype /Link /Rect [{coords}] {entry} >>')
                    doc.xref_set_key(page.xref, 'Annots', f'[{ref} 0 R]')
                doc.save(pdf)
            return sheetlinks.inspect(pdf, 2, {'CLK': {1: ('X1', '1'), 2: ('X2', '1')}},
                                      require_focus=focus, trailing_pages=tail)

    def test_correct_fitr_and_direct_dest_with_extra_pages(self):
        for direct in (True, False):
            with self.subTest(direct=direct):
                r = self.run_case('/FitR 55 206 168 275', tail=1, direct=direct)
                self.assertEqual((r['matched_links'], r['focused_links'], r['review']), (2, 2, []))

    def test_cropbox_offset(self):
        r = self.run_case('/FitR 85 180 167 224', cropped=True)
        self.assertEqual((r['matched_links'], r['focused_links'], r['review']), (2, 2, []))

    def test_wrong_window_and_unrelated_repeated_word(self):
        r = self.run_case('/FitR 190 44 322 145')
        self.assertEqual((r['matched_links'], r['focused_links']), (2, 1))
        self.assertEqual(r['reviews_by_code'], {'view_miss': 1})
        self.assertEqual(r['review'][0]['net'], 'CLK')

    def test_crop_part_of_signal_and_wrong_zoom(self):
        r = self.run_case('/FitR 51 203 86 264')
        self.assertEqual(r['reviews_by_code'], {'view_partial': 1})
        r = self.run_case('/XYZ 280 30 5', focus=False)
        self.assertEqual(r['reviews_by_code'], {'view_origin_past_label': 1})
        self.assertEqual(self.run_case('/XYZ 0 300 2')['reviews_by_code'], {'view_uncertain': 1})

    def test_full_page_and_malformed_window(self):
        for value in ('/XYZ 0 300 0', '/Fit', '/FitR 0 0 400 300'):
            with self.subTest(value=value):
                r = self.run_case(value)
                self.assertEqual(r['reviews_by_code'], {'view_page': 1})
                self.assertEqual(self.run_case(value, focus=False)['review'], [])
        for value in ('/FitR 50 130 40 270', '/FitR -8 25 160 299'):
            with self.subTest(value=value):
                self.assertTrue(self.run_case(value)['review'])

    def test_chained_action_is_not_proof(self):
        self.assertTrue(self.run_case('/FitR 55 206 168 275', extra='/Next << /S /Named /N /LastPage >>')['review'])
        with self.assertRaises(ValueError):
            sheetlinks.inspect('absent', 2, {}, trailing_pages=-1)

    def test_cad_row_with_centred_tag(self):
        # The name ends > 2 mm short of its anchor. Another name sits
        # on a different row. Only the closed frame justifies the match.
        mm = sheetlinks.MM
        with fitz.open() as doc:
            p = doc.new_page()
            pts = [(100, 40), (100, 34), (50, 34), (50, 40),
                   (50, 46), (100, 46), (100, 40)]
            p.draw_polyline(pts, closePath=False)
            tags = list(sheetlinks._tag_frames(p))
            self.assertEqual(len(tags), 1)
            mark = sheetlinks.Mark('(2)', 45 * mm, 40 * mm, 'right', 0, False)
            source = sheetlinks.Mark('CLK', 100 * mm, 40 * mm, 'right', 180, False)
            stated = fitz.Rect(33, 36, 45, 44)
            found = [('CLK', fitz.Rect(62, 36, 85, 44))]
            def check(ls, frames):
                return sheetlinks._cad_adjacent(stated, mark, ls, found, frames)
            self.assertFalse(check([source], ()))
            self.assertEqual(check([source], tags), [('CLK', 'CLK')])
            wrong = sheetlinks.Mark('BAD', 94 * mm, 40 * mm, 'right', 180, False)
            self.assertFalse(check([wrong], tags))
            self.assertFalse(check([source], tags + tags))
            p = doc.new_page()
            p.draw_polyline(pts[:-1] + [(100, 35)], closePath=False)
            self.assertFalse(list(sheetlinks._tag_frames(p)))

    def test_reprint_distinguishes_two_views_on_one_page(self):
        import mergedcheck

        def create(root, name, changed=''):
            result = root / (name + '.pdf')
            with fitz.open() as doc:
                doc.new_page(width=280, height=240)
                doc.new_page(width=280, height=240)
                p = doc[0]
                p.insert_text((30, 40), 'IN')
                p.insert_link({'kind': fitz.LINK_GOTO, 'page': 1, 'to': fitz.Point(0, 0),
                               'from': fitz.Rect(22, 24, 50, 45)})
                p = doc.reload_page(p)
                doc.set_toc([[1, 'IN', 2]])
                for kind, xref in [('link', p.get_links()[0]['xref']),
                                   ('bookmark', doc.get_outline_xrefs()[0])]:
                    view = '55 100 155 150' if changed == kind else '50 80 165 125'
                    doc.xref_set_key(xref, 'A/D', f'[{doc.page_xref(1)} 0 R /FitR {view}]')
                doc.save(result)
            return result
        with tempfile.TemporaryDirectory() as tmp:
            original = create(Path(tmp), 'source')
            sample = create(Path(tmp), 'copy')
            self.assertEqual(mergedcheck.check(sample, [original], reprint=True), 2)
            for problem in ('bookmark', 'link'):
                with self.subTest(problem=problem), self.assertRaises(ValueError):
                    other = create(Path(tmp), problem, problem)
                    mergedcheck.check(other, [original], reprint=True)


if __name__ == '__main__':
    unittest.main()
