"""Reproducible preflight failures. The inputs are synthetic temporary PDF sheets."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pymupdf as fitz

import pdfcheck
import printcheck
import visualaudit


MM = pdfcheck.MM
HERE = Path(__file__).resolve().parent


class VisibilityTests(unittest.TestCase):
    def setUp(self):
        self.document = fitz.open()
        self.addCleanup(self.document.close)
        self.page = self.document.new_page(width=210/MM, height=297/MM)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_fill_is_not_a_title_block(self):
        p = self.page
        p.draw_rect(p.rect, color=None, fill=(0, 0, 0))
        messages = pdfcheck.check_frame(p, "PE3", electronic=True)
        self.assertTrue(any("сплошной заливки" in s for s in messages))
        self.assertTrue(any("рамка" in s for s in messages))
        self.assertTrue(any("графа ПЭ3" in s for s in messages))

    def test_wire_under_dark_box(self):
        # The dark patch straddles the middle of a horizontal wire.
        self.page.draw_rect(fitz.Rect(128, 111, 134, 113)/MM, color=None, fill=(0, 0, 0))
        # Draw the wire first so no missing stroke prior to the patch ends the check.
        self.page.draw_line(fitz.Point(102, 112)/MM, fitz.Point(157.5, 112)/MM,
                            width=.35/MM, overlay=False)
        messages = printcheck.examine(HERE.parent/"examples"/"rc-checked.svg", self.page)
        self.assertTrue(any("тёмном фоне" in s and "157.5" in s for s in messages))

    def test_single_digit_covered(self):
        p = self.page
        p.insert_text((100, 100), "R12", fontsize=18)
        p.insert_text((150, 100), "C1", fontsize=18)
        # Cover the last digit, leaving both the reference prefix and another label.
        p.draw_rect((123, 80, 135, 105), fill=(1, 1, 1), color=None)
        counts, findings = visualaudit.inspect(p)
        self.assertEqual(counts["missing_chars"], 1)
        self.assertEqual([(i["kind"], i["text"]) for i in findings], [("lost_glyphs", "R12")])
        self.assertIn("R12", pdfcheck.inspect(p)[1])
        self.assertEqual(pdfcheck.inspect(p, visible_only=True)[1], {"C1"})

    def test_visible_references_without_hidden_duplicates(self):
        p = self.page
        p.insert_text((90, 100), "C1", fontsize=14)
        p.insert_text((90, 100), "C1", fontsize=14, render_mode=3)
        p.insert_text((130, 100), "C2", fontsize=14, fill_opacity=0)
        p.insert_text((180, 100), "C3", fontsize=14, color=(1, 1, 1))
        p.insert_text((230, 100), "C4", fontsize=14, render_mode=2)
        self.assertEqual(pdfcheck.inspect(p, visible_only=True)[1], {"C1", "C4"})
        self.assertFalse(visualaudit.inspect(p, positions=True)[1])
        notes = visualaudit.inspect(p, positions=True, layers=True)[1]
        self.assertCountEqual([n["kind"] for n in notes], ["hidden", "obscured"])

    def test_missing_and_invisible_stamp_values(self):
        p = self.page
        p.insert_text((198/MM, 263/MM), "7", render_mode=3)
        self.assertEqual(pdfcheck.read_version(p, "PE3"), "7")
        self.assertEqual(pdfcheck.read_version(p, "PE3", visible_only=True), "")
        p.insert_text((198/MM, 263/MM), "8")
        self.assertEqual(pdfcheck.read_version(p, "PE3", visible_only=True), "8")

    def test_hidden_text_is_not_expected_text(self):
        p = self.page
        p.insert_text((140, 400), "R9", render_mode=3)
        self.assertIn("R9", pdfcheck.inspect(p)[1])
        _, refs, messages = pdfcheck.inspect(p, visible_only=True)
        self.assertFalse(refs)
        self.assertTrue(any("не подтверждён" in m for m in messages))
        path = self.root/"proof.pdf"
        self.document.save(path)
        result = subprocess.run([sys.executable, "-B", str(HERE/"pdfcheck.py"), str(path),
                                 "--expect", "R9", "--visible-only"],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Не найдено в тексте PDF R9", result.stdout)

    def test_crop_and_rotation(self):
        p = self.page
        p.insert_text((150, 80), "R1")
        p.insert_text((450, 160), "X8")
        p.insert_text((380, 150), "C2", fontsize=16)
        p.set_cropbox(fitz.Rect(40, 35, 389, 290))
        for angle in (0, 90, 180, 270):
            with self.subTest(angle=angle):
                p.set_rotation(angle)
                self.assertEqual(pdfcheck.inspect(p, visible_only=True)[1], {"R1"})
                counts, notes = visualaudit.inspect(p)
                self.assertEqual(counts["outside_labels"], 1)
                self.assertCountEqual([n["kind"] for n in notes], ["edge", "outside"])
                outside = next(n for n in notes if n["kind"] == "outside")
                self.assertIsNone(outside["box_mm"])
                self.assertNotIn("X8", outside["text"])

    def test_binding_margin_and_rotated_edges(self):
        p = self.page
        p.insert_text((11/MM, 233/MM), "A2", rotate=90)
        p.insert_text((10/MM, 92/MM), "R2")
        p.insert_text((100/MM, 101/MM), "C1")
        p.insert_text((36/MM, 294/MM), "Q1", fontsize=8)
        self.assertFalse(visualaudit.inspect(p)[1])
        notes = visualaudit.inspect(p, frame=True)[1]
        self.assertCountEqual([n["text"] for n in notes if n["kind"] == "frame"], ["R2", "Q1"])
        p.set_rotation(180)
        notes = visualaudit.inspect(p, frame=True)[1]
        self.assertFalse(any(n["text"] == "R2" for n in notes))

    def test_layer_summary_and_strict_cli(self):
        self.page.insert_text((155, 140), "C5")
        self.page.insert_text((320, 100), "C3", render_mode=3)
        self.page.insert_text((22, 400), "R1")
        path = self.root/"proof.pdf"
        self.document.save(path)
        out = self.root/"audit"
        result = subprocess.run([sys.executable, "-B", str(HERE/"visualaudit.py"),
                                 str(path), str(out), "--frame", "--layers", "--strict"],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 1, result.stderr)
        with fitz.open(out/"review.pdf") as doc:
            self.assertEqual(len(doc[0].get_links()), 2)
            self.assertEqual(len(doc), 2)

    def test_zero_length_frame_diagnostic(self):
        small = self.document.new_page(width=25/MM, height=10/MM)
        self.assertTrue(pdfcheck.check_frame(small, "E3"))


if __name__ == "__main__":
    unittest.main()
