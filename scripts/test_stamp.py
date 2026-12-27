"""Проверки реквизитов Э3 и ПЭ3 на временных учебных копиях."""
from pathlib import Path
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET

import pymupdf as fitz
from openpyxl import load_workbook

from circuit import Circuit
from connectivity import layout, trace
import pe3pdf
import pe3xlsx
import stamp

DEMO = Path(__file__).resolve().parents[1] / "examples/rlc"
FIELDS = dict(developer="Автор А.", checker="Проверка Б.", tech_control="Техконтроль",
              norm_control="Нормоконтроль", approver="Утверждение", group="А-01")


class FieldTests(unittest.TestCase):
    def test_bad_field(self):
        for bad in ([], 0, "роль", {"date": "завтра"}, {"checker": False},
                    {"approval": ""}, {"developer": "А\nБ"}, {"group": "\t"}):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                stamp.validate(bad)

    def test_optional_fields(self):
        self.assertEqual(stamp.validate(None), {})
        self.assertEqual(stamp.validate({"developer": "   ", "group": "  A   B "}), {"group": "A B"})
        self.assertEqual(stamp.roles({})[2], ("", ""))


@unittest.skipUnless(any(p.is_file() for p in pe3pdf.FONTS), "Для проверки габаритов нужен OSIFont")
class StampTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.svg = Path(d.name) / "E3.svg"
        self.pdf = self.svg.with_suffix(".pdf")
        self.xlsx = self.svg.with_suffix(".xlsx")

    def test_e3_standalone_organization_and_geometry(self):
        shutil.copyfile(DEMO/"E3.svg", self.svg)
        before = trace(*layout(self.svg))
        stamp.apply_svg(self.svg, FIELDS, "Учебный пример")
        self.assertEqual(trace(*layout(self.svg)), before)
        root = ET.parse(self.svg).getroot()
        frame = root.find("{*}g[@id='frame']")
        self.assertEqual([e.text for e in root.iter(stamp.SVG+"text")].count("Учебный пример"), 1)
        for text in [*FIELDS.values(), "Учебный пример"]:
            self.assertIn(text, [e.text for e in frame])
        with self.assertRaises(ValueError):
            stamp.apply_svg(self.svg, FIELDS, "Учебный пример")

    def test_e3_paper_sizes_and_escaping(self):
        for paper in ("A2", "A3", "A4"):
            with self.subTest(paper=paper):
                svg = self.svg.with_name(paper+".svg")
                drawing = Circuit(paper)
                drawing.frame("ТЕСТ Э3", "Модуль", 1, 1, organization="А & Б")
                drawing.write(svg)
                stamp.apply_svg(svg, {"checker": "А & В"}, "А & Б")
                labels = [el.text for el in ET.parse(svg).iter(stamp.SVG+"text")]
                self.assertEqual(labels.count("А & Б"), 1)
                self.assertIn("А & В", labels)

    def test_e3_protect_existing_fields(self):
        for case in ("name", "organization", "continuation"):
            with self.subTest(case=case):
                drawing = Circuit("A4")
                drawing.frame("ТЕСТ Э3", "Модуль", 2 if case == "continuation" else 1, 2,
                              organization="А" if case == "organization" else None)
                if case == "name":
                    drawing.label(48.5, 269.5, "Ранее", 2.5)
                svg = self.svg.with_name(case+".svg")
                drawing.write(svg)
                before = svg.read_bytes()
                with self.assertRaises(ValueError):
                    stamp.apply_svg(svg, FIELDS, "Б")
                self.assertEqual(svg.read_bytes(), before)

    def test_reject_overflow(self):
        fields = {"checker": "Ш"*20}
        shutil.copyfile(DEMO/"E3.svg", self.svg)
        before = self.svg.read_bytes()
        with self.assertRaises(ValueError):
            stamp.apply_svg(self.svg, fields, "Учебный пример")
        self.assertEqual(self.svg.read_bytes(), before)
        for module, dest in [(pe3pdf, self.pdf), (pe3xlsx, self.xlsx)]:
            with self.subTest(dest=dest), self.assertRaises(ValueError):
                module.generate(DEMO/"PE3.csv", dest, "Модуль", stamp=fields)
            self.assertFalse(dest.exists())

    def test_pe3_round_trip_first_sheet_only(self):
        for module, dest in [(pe3pdf, self.pdf), (pe3xlsx, self.xlsx)]:
            pages, qty = module.generate(DEMO/"PE3.csv", dest, "Модуль", organization="Учебный пример",
                                         stamp=FIELDS)
            self.assertEqual(qty, 33)
            self.assertGreater(pages, 1)
        book = load_workbook(self.xlsx)
        with fitz.open(self.pdf) as pdf:
            for i, page in enumerate(pdf):
                values = [cell.value for row in book.worksheets[i] for cell in row]
                for text in [*FIELDS.values(), "Учебный пример", "Т. контр."]:
                    self.assertEqual(page.get_text().count(text), int(i == 0))
                    self.assertEqual(values.count(text), int(i == 0))

    def test_literal_xlsx(self):
        pe3xlsx.generate(DEMO/"PE3.csv", self.xlsx, "Модуль", stamp={"group": "=2+3"})
        sheet = load_workbook(self.xlsx).active
        self.assertEqual(next(c for row in sheet for c in row if c.value == "=2+3").data_type, "s")


if __name__ == "__main__":
    unittest.main()
