"""Offline regression fixtures generated entirely in memory or a temporary directory."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import fitz

from visualaudit import MM, audit, inspect


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.doc = fitz.open()
        self.addCleanup(self.doc.close)
        self.page = self.doc.new_page(width=400, height=300)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_collisions(self):
        p = self.page
        for x, y, text in [(30, 30, "R1"), (31, 31, "C2"),
                           (130, 130, "KT7"), (130, 130, "KT7"), (230, 230, "DD1"),
                           (50, 201, "VT6"), (140, 276, "VT6"), (395, 61, "C100")]:
            p.insert_text((x, y), text, fontsize=14)
        p.draw_line((180, 224), (280, 224), width=.8)
        _, findings = inspect(p)
        self.assertCountEqual([row["kind"] for row in findings],
                              ["overlap", "overprint", "crossing", "edge"])
        edge, = [i for i in findings if i["kind"] == "edge"]
        self.assertLess(edge["margin_mm"], 0)
        _, findings = inspect(p, positions=True)
        repeated, = [row for row in findings if row["kind"] == "position"]
        self.assertEqual(repeated["text"], "VT6")
        self.assertLess(repeated["first_box_mm"][0], repeated["box_mm"][0])
        crossing, = [i for i in findings if i["kind"] == "crossing"]
        self.assertAlmostEqual(crossing["contact_mm"][1], 224*MM, places=2)

    def test_hidden_and_obscured(self):
        p = self.page
        p.insert_text((40, 50), "R1", render_mode=3)
        p.insert_text((40, 50), "C2", fill_opacity=0)
        p.insert_text((40, 50), "X8")
        p.draw_line((30, 46), (65, 46))
        p.draw_rect((25, 30, 80, 60), color=None, fill=(1, 1, 1))
        p.insert_text((40, 50), "R2", render_mode=2)
        p.insert_text((120, 90), "C3", color=(1, 1, 1))
        counts, findings = inspect(p, positions=True)
        self.assertEqual(findings, [])
        self.assertEqual(counts["visible_labels"], 1)
        self.assertGreaterEqual(counts["invisible_chars"], 2)
        self.assertGreaterEqual(counts["blank_labels"], 2)

    def test_outlines_need_manual_review(self):
        p = self.page
        p.draw_rect((5, 5, 390, 290))
        p.insert_text((40, 50), "R1", render_mode=3)
        counts, findings = inspect(p)
        self.assertEqual(counts["visible_labels"], 0)
        self.assertEqual([i["kind"] for i in findings], ["no_text"])

    def test_no_whitespace_collisions(self):
        p = self.page
        p.insert_text((30, 85), "R1       R2")
        p.draw_line((50, 50), (50, 115))
        p.insert_text((250, 140), "CD 1234")
        p.insert_text((160, 35), "CD 1234", rotate=180)
        p.insert_text((200, 80), "X1")
        p.draw_rect((5, 200, 350, 280))
        p.draw_line((5, 240), (350, 240))
        p.insert_text((50, 225), "X1")
        self.assertEqual(inspect(p, positions=True)[1], [])

    def test_rotated_text(self):
        p = self.page
        p.insert_text((100, 120), "C57", rotate=90, fontsize=14)
        p.draw_line((94, 70), (94, 145))
        item, = inspect(p)[1]
        self.assertEqual(item["kind"], "crossing")
        self.assertAlmostEqual(item["contact_mm"][0], 94*MM, places=2)

    def test_rotated_sheet_and_crop(self):
        p = self.page
        p.insert_text((180, 115), "C57", fontsize=14)
        p.draw_line((150, 110), (230, 110))
        p.set_cropbox(fitz.Rect(110, 50, 385, 260))
        for angle in (0, 90, 180, 270):
            with self.subTest(angle=angle):
                p.set_rotation(angle)
                item, = inspect(p)[1]
                self.assertEqual(item["kind"], "crossing")
                x, y = item["contact_mm"]
                source = fitz.Point(x/MM, y/MM)*p.derotation_matrix
                self.assertAlmostEqual(source.y, 60., delta=.03)
                self.assertTrue(70. < source.x < 81.)

    def test_cropped_sheet_marks_stay_registered(self):
        for i, angle in enumerate((0, 90, 180, 270)):
            p = self.page if i == 0 else self.doc.new_page(width=400, height=300)
            p.insert_text((180, 115), "C57", fontsize=14)
            p.draw_line((150, 110), (230, 110))
            p.set_cropbox(fitz.Rect(110, 50, 385, 260))
            p.set_rotation(angle)
        self.doc.save(self.root/"cropped.pdf")
        audit(self.root/"cropped.pdf", self.root/"marked")
        with fitz.open(self.root/"marked"/"review.pdf") as doc:
            for index in range(1, 5):
                p = doc[index]
                self.assertEqual(p.rotation, (index-1)*90)
                boxes = [o["rect"] for o in p.get_drawings() if o["rect"].height > .1]
                self.assertTrue(any(r.contains(fitz.Point(75, 60)) for r in boxes))
                self.assertIn(str(index), p.get_text().split())

    def test_atomic_output_hash_and_links(self):
        p = self.page
        for n in range(8):
            p.insert_text((0, 20+24*n), f"R{n+1}")
        p.set_rotation(90)
        source = self.root/"Исходник.pdf"
        out = self.root/"copy"
        self.doc.save(source)
        before = source.read_bytes()
        result = audit(source, out)
        self.assertEqual(result["counts"], {"edge": 8})
        self.assertEqual(result["sha256"], hashlib.sha256(before).hexdigest())
        self.assertEqual(result, json.loads((out/"report.json").read_text(encoding="utf-8")))
        with fitz.open(out/"review.pdf") as review:
            self.assertEqual(len(review), 3)
            self.assertEqual(len(review[0].get_links()), 7)
            self.assertEqual(review[1].get_links()[0]["page"], 2)
            self.assertEqual(review[2].rotation, 90)
            self.assertIn("R8", review[2].get_text())
            self.assertTrue(review[2].get_drawings())
        with self.assertRaises(FileExistsError):
            audit(source, out)
        self.assertEqual(source.read_bytes(), before)

    def test_strict_mode(self):
        self.page.insert_text((0, 90), "R1")
        source = self.root/"in.pdf"
        self.doc.save(source)
        cli = [sys.executable, "-B", str(Path(__file__).with_name("visualaudit.py")), str(source)]
        for code, flags in [(0, []), (1, ["--strict"])]:
            out = self.root/str(code)
            cmd = subprocess.run(cli+[str(out)]+flags, capture_output=True)
            self.assertEqual(cmd.returncode, code, cmd.stderr)
            self.assertTrue((out/"report.json").is_file())


if __name__ == "__main__":
    unittest.main()
