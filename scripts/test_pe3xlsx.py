"""Проверки содержимого, разбивки и параметров печати редактируемого ПЭ3."""
import csv
from pathlib import Path
import tempfile
import unittest

from pe3pdf import FONTS, HEADER

try:
    from openpyxl import load_workbook
except ImportError:
    load_workbook = None
else:
    from pe3xlsx import generate


def values(sheet):
    return [cell.value for row in sheet for cell in row if cell.value is not None]


def find(sheet, value):
    return next(cell for row in sheet for cell in row if cell.value == value)


@unittest.skipUnless(load_workbook, "нужен openpyxl")
@unittest.skipUnless(any(p.is_file() for p in FONTS), "нужен osifont-italic.ttf")
class ExcelTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.csv = Path(directory.name) / "Перечень.csv"
        self.out = self.csv.with_suffix(".xlsx")

    def write(self, rows, header=HEADER):
        with self.csv.open("w", newline="", encoding="utf-8-sig") as file:
            csv.writer(file).writerows([header, *rows])

    def test_rlc(self):
        src = Path(__file__).resolve().parents[1] / "examples/rlc/PE3.csv"
        groups = dict(C="Конденсаторы", L="Дроссели", R="Резисторы", XT="Клеммные колодки")
        result = generate(src, self.out, "Плата RLC", version="1", organization="Учебный пример",
                          compact=True, groups=groups)
        self.assertEqual(result, (1, 33))
        book = load_workbook(self.out)
        self.assertEqual(book.sheetnames, ["Лист 1"])
        sheet = book.active
        for expected in [*groups.values(), "C1–C7", "R1–R5", "L4, L5", "X1", "Не закупать",
                         "Плата RLC", "Перечень элементов", "Учебный пример", "Вер.", "1"]:
            self.assertIn(expected, values(sheet))
        qty = find(sheet, "Кол.").column
        self.assertEqual(sum(sheet.cell(i, qty).value or 0 for i in range(3, find(sheet, "XT2").row+1)), 33)
        self.assertEqual(find(sheet, "Инв. № подл.").alignment.textRotation, 90)
        self.assertTrue(sheet.merged_cells.ranges)
        self.assertFalse(any(c.data_type == "f" for row in sheet for c in row))
        self.assertFalse(book._external_links)

    def test_one_separator_per_prefix_and_untrusted_text(self):
        self.write([["R1", "=2+3", 1, "#N/A"], ["DD1", "Логика", 1, ""], [""]*4, [""]*4,
                    ["DA1", "Усилитель", 1, "Строка 1\nСтрока 2"]])
        generate(self.csv, self.out, "Макет")
        sheet = load_workbook(self.out).active
        self.assertEqual(find(sheet, "DD1").row, find(sheet, "Строка 2").row + 2)
        self.assertEqual(find(sheet, "R1").row, find(sheet, "DD1").row + 2)
        for ref in ("DD1", "R1"):
            self.assertTrue(all(c.value is None for c in sheet[find(sheet, ref).row-1]))
        self.assertNotIn("Вер.", values(sheet))
        for text in ("=2+3", "#N/A"):
            self.assertEqual(find(sheet, text).data_type, "s")

    def test_repeat_heading_and_zone(self):
        self.write([["1A", f"C{n}", "10 нФ", 1, ""] for n in range(1, 65)], ["Зона"] + HEADER)
        result = generate(self.csv, self.out, "Модуль", groups={"C": "Конденсаторы"}, version="3")
        self.assertEqual(result, (3, 64))
        book = load_workbook(self.out)
        self.assertEqual(book.sheetnames, ["Лист 1", "Лист 2", "Лист 3"])
        for i, (sheet, ref) in enumerate(zip(book, ["C1", "C29", "C60"]), 1):
            self.assertEqual(str(sheet.page_setup.paperSize), str(sheet.PAPERSIZE_A4))
            self.assertEqual(sheet.page_setup.orientation, sheet.ORIENTATION_PORTRAIT)
            self.assertEqual((sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight), (1, 1))
            self.assertTrue(sheet.sheet_properties.pageSetUpPr.fitToPage)
            self.assertTrue(sheet.print_area)
            self.assertFalse(sheet.sheet_view.showGridLines)
            self.assertEqual(find(sheet, "Зона").alignment.textRotation, 90)
            self.assertEqual(find(sheet, ref).row, find(sheet, "Конденсаторы").row+1)
            self.assertIn("ПРИМЕР ПЭ3", values(sheet))
            self.assertIn("Вер.", values(sheet))
            self.assertEqual("Листов" in values(sheet), i == 1)
            self.assertIn(3 if i == 1 else i, values(sheet))

    def test_multiline_item_begins_on_next_sheet(self):
        rows = [[f"C{n}", "10 нФ", 1, ""] for n in range(1, 29)]
        self.write(rows + [["C29", "47 нФ", 1, "Проверка 1\nПроверка 2"]])
        self.assertEqual(generate(self.csv, self.out, "Макет"), (2, 29))
        first, second = load_workbook(self.out).worksheets
        self.assertNotIn("C29", values(first))
        start = find(second, "C29").row
        self.assertEqual(start, find(second, "Проверка 1").row)
        self.assertEqual(start+1, find(second, "Проверка 2").row)
        edge = find(second, "C29").border.bottom
        self.assertIsNone(edge and edge.style)

    def test_errors_leave_no_partial_file(self):
        self.write([["C1", "10 нФ", 1, ""]])
        for options in [dict(code="Э3"), dict(groups={"R": "Резисторы"}), dict(version="123456789012")]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                generate(self.csv, self.out, "Макет", **options)
            self.assertFalse(self.out.exists())
        self.out.write_bytes(b"old")
        with self.assertRaises(FileExistsError):
            generate(self.csv, self.out, "Макет")
        self.assertEqual(self.out.read_bytes(), b"old")


if __name__ == "__main__":
    unittest.main()
