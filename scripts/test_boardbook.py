"""Synthetic workbook round-trip, safety and print configuration tests."""
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from openpyxl import load_workbook

from boardbook import write


class BoardBookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "report.xlsx"
        self.doc = {
            "board": dict(file="study.kicad_pcb", revision="R1", sha256="0" * 64),
            "checks": [dict(name="Состав", status="частично", detail="Уточнить\nартикул")],
            "issues": [dict(level="review", source="Состав", code="001", location="R1",
                            message="Проверить номинал", action="Сверить список элементов")]}

    def test_round_trip_print_and_manual_columns(self):
        write(self.doc, self.path)
        wb = load_workbook(self.path)
        self.assertEqual(wb.sheetnames, ["Проверки", "Замечания"])
        for sheet, key in zip(wb, ["checks", "issues"]):
            self.assertEqual(sheet["B2"].value, self.doc["board"]["file"])
            self.assertEqual(sheet["E2"].value, "R1")
            self.assertEqual(sheet["B3"].value, "0" * 64)
            values = list(self.doc[key][0].values()) + (["1"] if key == "issues" else [])
            self.assertEqual([c.value for c in sheet[7][:-3]], values)
            self.assertEqual([c.value for c in sheet[6][-3:]], ["Решение", "Ответственный", "Подтверждение"])
            self.assertTrue(all(c.value is None and c.number_format == "@" for c in sheet[7][-3:]))
            self.assertEqual(sheet.freeze_panes, "C7")
            self.assertTrue(sheet.auto_filter.ref.startswith("A6:"))
            self.assertTrue(sheet.print_area and sheet.print_title_rows)
            self.assertEqual(sheet.page_setup.fitToWidth, 1)
            self.assertTrue(sheet["C7"].alignment.wrap_text)

    def test_formula_and_error_strings_remain_literal(self):
        self.doc["board"]["file"] = '=HYPERLINK("https://example.invalid","link")'
        self.doc["checks"][0].update(name="+1", detail="@abc")
        self.doc["issues"][0].update(code="#N/A", message="=1+1", action="-10")
        write(self.doc, self.path)
        first, second = load_workbook(self.path)
        for cell, expected in [(first["B2"], self.doc["board"]["file"]), (first["A7"], "+1"),
                               (first["C7"], "@abc"), (second["C7"], "#N/A"),
                               (second["E7"], "=1+1"), (second["F7"], "-10")]:
            self.assertEqual(cell.value, expected)
            self.assertEqual(cell.data_type, "s")
            self.assertIsNone(cell.hyperlink)
        with ZipFile(self.path) as z:
            for n in (1, 2):
                self.assertNotIn(b"<f>", z.read(f"xl/worksheets/sheet{n}.xml"))

    def test_no_overwrite(self):
        self.path.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            write(self.doc, self.path)
        self.assertEqual(self.path.read_bytes(), b"keep")

    def test_invalid_data_does_not_create_file(self):
        for value in ["x" * 32768, 42, "a\vb", "A\uffff", "\udfff"]:
            self.doc["issues"][0]["message"] = value
            with self.assertRaises(ValueError):
                write(self.doc, self.path)
            self.assertFalse(self.path.exists())

    def test_empty_issues_does_not_grant_approval(self):
        self.doc["issues"].clear()
        write(self.doc, self.path)
        sheet = load_workbook(self.path)["Замечания"]
        self.assertEqual(sheet.max_row, 6)
        self.assertIn("не даёт разрешения", sheet["A5"].value)

    def test_long_text_kept_and_wrapped(self):
        value = "Длинное замечание " * 120
        self.doc["issues"][0]["message"] = value
        write(self.doc, self.path)
        sheet = load_workbook(self.path)["Замечания"]
        self.assertEqual(sheet["E7"].value, value)
        self.assertTrue(40 < sheet.row_dimensions[7].height <= 409)


if __name__ == "__main__":
    unittest.main()
