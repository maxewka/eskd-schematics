"""Regression tests for the variant В panel and its electrical reference."""
import csv
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import pymupdf as fitz
import electromount as me
from fontpaths import drawing_font, osifont_paths


ROOT = Path(__file__).resolve().parents[1]/"examples/electromount"
SOURCE, REFERENCE = ROOT/"panel.json", ROOT/"links.csv"


class PanelTest(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(SOURCE.read_text(encoding="utf-8"))
        self.routes = self.data["wires"]
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)

    def plan(self):
        return me.plan(self.data, REFERENCE)

    def test_numeric_sort_and_drawing(self):
        self.routes.reverse()
        rows, routes = self.plan()
        self.assertEqual([r[0] for r in rows], list("12345"))
        self.assertEqual(rows[1], ["2", "21", "XT1:2", "XS1:2"])
        self.assertEqual(routes["2"][0], [(44,34), (246,34), (246,42), (286,42)])
        svg = self.tmp/"test.svg"
        me.draw(self.data, rows, routes).write(svg)
        root = ET.parse(svg)
        self.assertEqual(len(root.findall(".//{*}polyline")), 5)
        dots = root.findall(".//{*}circle")
        self.assertEqual(len(dots), 10)
        for d in dots:
            self.assertTrue(1.5*me.MAIN <= 2*float(d.get("r")) <= 3*me.MAIN)

    def test_straight_and_no_cover(self):
        self.data["cover_mm"] = None
        self.data["blocks"][1]["y"] = 24
        for row in self.routes[:3]:
            row["bend_x"] = None
        self.assertEqual(self.plan()[1]["1"][0], [(44,24), (286,24)])

    def test_invalid_or_reused_pins(self):
        for addr in ["XT1:0", "XT1:2", "XS1:1", "XT99:1", "ХТ1:1", "XT1:01", ""]:
            with self.subTest(addr=addr), self.assertRaisesRegex(ValueError, "адрес|Повторное"):
                self.routes[0]["from"] = addr
                self.plan()

    def test_extra_or_duplicate_contact(self):
        self.data["blocks"][0]["pins"].append(1)
        with self.assertRaisesRegex(ValueError, "уникальные"):
            self.plan()
        self.data["blocks"][0]["pins"][-1] = 4
        with self.assertRaisesRegex(ValueError, "Неподключенные"):
            self.plan()

    def test_markings(self):
        for mark in ["2", "0", "01", "2-1", "1 ", "1000", 1, None]:
            with self.subTest(mark=mark), self.assertRaisesRegex(ValueError, "маркировка"):
                self.routes[0]["mark"] = mark
                self.plan()

    def test_reference_independent_of_order(self):
        self.routes[0]["pos"] = 22
        with self.assertRaisesRegex(ValueError, "ведомостью"):
            self.plan()
        self.routes[0]["pos"] = 21
        self.routes[1]["mark"] = "51"
        with self.assertRaisesRegex(ValueError, "ведомостью"):
            self.plan()
        self.routes[1]["mark"] = "2"
        rows = REFERENCE.read_text(encoding="utf8").splitlines()
        doubled = self.tmp/"dup.csv"
        doubled.write_text("\n".join(rows+[rows[1]]), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "ведомостью"):
            me.plan(self.data, doubled)

    def test_wire_crossing(self):
        self.routes[0]["to"], self.routes[1]["to"] = "XS1:2", "XS1:1"
        with self.assertRaisesRegex(ValueError, "Коллизия проводников"):
            self.plan()

    def test_cover_hits_wire_or_mark(self):
        for cover in ([120,20,45,24], [52,9,38,12]):
            with self.subTest(cover=cover), self.assertRaisesRegex(ValueError, "Кожух"):
                self.data["cover_mm"] = cover
                self.plan()

    def test_blocks(self):
        self.data["blocks"][0]["y"] = 7
        with self.assertRaisesRegex(ValueError, "границей"):
            self.plan()
        self.data["blocks"][0]["y"] = 94
        with self.assertRaisesRegex(ValueError, "Коллизия"):
            self.plan()

    def test_forbidden_silent_defaults(self):
        for key, value in [("code","УЧЕБ.468353.021МЧ"), ("scale","1:2"), ("panel_mm",[330, 290])]:
            with self.subTest(field=key), self.assertRaises(ValueError):
                me.plan({**self.data, key:value}, REFERENCE)
        self.routes[0]["bend_x"] = float("nan")
        with self.assertRaises(ValueError):
            self.plan()

    @unittest.skipUnless(shutil.which("inkscape"), "Inkscape")
    def test_selected_font_and_masked_contact(self):
        font = drawing_font()
        root = self.tmp/"gost"
        with patch("drawing_print.osifont_paths", return_value=()):
            report = me.generate(SOURCE, root, font_path=font, print_svg=True)
        self.assertFalse(report["draft_osifont"])
        self.assertEqual(report["print_font_sha256"], me.digest(font))
        self.assertIn("ME-print.svg", report["sha256"])
        original = ET.parse(root/"ME.svg")
        printed = ET.parse(root/"ME-print.svg")
        self.assertEqual([w.attrib for w in original.findall(".//{*}polyline")],
                         [w.attrib for w in printed.findall(".//{*}polyline")])
        face = report["print_font"]["postscript"]
        rows, routes = self.plan()
        with self.assertRaisesRegex(ValueError, "Подмена шрифта"):
            me.check_pdf(root/"ME.pdf", self.data, rows, routes, postscript="WrongFace")
        with fitz.open(root/"ME.pdf") as pdf:
            me.printfont.check_face(pdf, face)
            page = pdf[0]
            page.draw_rect(page.search_for("XT1:2")[0], color=None, fill=(1, 1, 1))
            self.assertIn("XT1:2", page.get_text())
            pdf.save(self.tmp/"masked.pdf")
        with self.assertRaisesRegex(ValueError, "пропущено XT1:2"):
            me.check_pdf(self.tmp/"masked.pdf", self.data, rows, routes, postscript=face)

    @unittest.skipUnless(shutil.which("inkscape") and any(p.is_file() for p in osifont_paths()), "OSIFont")
    def test_explicit_osifont_draft(self):
        root = self.tmp/"draft"
        report = me.generate(SOURCE, root, draft_osifont=True)
        self.assertTrue(report["draft_osifont"])
        self.assertIn("osifont", report["print_font"]["postscript"].lower())
        self.assertFalse((root/"ME-print.svg").exists())

    def test_publication_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "существует"):
            me.generate(SOURCE, self.tmp)
        with patch.object(me.subprocess, "run", side_effect=OSError("export")), self.assertRaises(OSError):
            me.generate(SOURCE, self.tmp/"out")
        self.assertEqual(list(self.tmp.iterdir()), [])

    @unittest.skipUnless(shutil.which("inkscape"), "Inkscape")
    def test_export_and_detect_missing_geometry(self):
        root = self.tmp/"out"
        result = me.generate(SOURCE, root)
        self.assertEqual(result["pdf_solder_points"], 10)
        self.assertEqual(me.digest(root/"ME.pdf"), result["sha256"]["ME.pdf"])
        self.assertEqual(json.loads((root/"checks.json").read_text(encoding="utf8")), result)
        with (root/"wires.csv").open(encoding="utf-8-sig", newline="") as stream:
            self.assertEqual(list(csv.reader(stream))[1], ["1", "21", "XT1:1", "XS1:1", "", ""])
        rows, routes = self.plan()
        routes["1"][0][1] = (251,24)
        with self.assertRaisesRegex(ValueError, "отрезок"):
            me.check_pdf(root/"ME.pdf", self.data, rows, routes)
        rows, routes = self.plan()
        routes["1"][1][1] = (25,70)
        with self.assertRaisesRegex(ValueError, "пропущено"):
            me.check_pdf(root/"ME.pdf", self.data, rows, routes)


if __name__ == "__main__":
    unittest.main()
