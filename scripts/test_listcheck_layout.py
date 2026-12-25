"""Small generator-based fixtures for the physical XLSX envelope of ПЭ3."""
import csv
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Color, Font, PatternFill
from openpyxl.worksheet.pagebreak import Break

from listcheck import check
from pe3pdf import FONTS, HEADER
from pe3xlsx import generate


@unittest.skipUnless(any(p.is_file() for p in FONTS), "нужен osifont-italic.ttf")
class LayoutTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.csv = Path(td.name) / "items.csv"
        self.original = self.csv.with_suffix(".xlsx")
        self.edited = self.original.with_name("edited.xlsx")

    def write(self, records, zones=False):
        with self.csv.open("w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerows([(["Зона"] if zones else []) + HEADER, *records])

    def build(self, count=1, **options):
        self.write([[f"R{i}", "Тест", 1, "#N/A"] for i in range(1, count+1)])
        generate(self.csv, self.original, "Макет", **options)
        return check(self.csv, self.original)

    def rejected(self, edit, msg):
        wb = load_workbook(self.original)
        try:
            edit(wb)
            wb.save(self.edited)
        finally:
            wb.close()
        with self.assertRaisesRegex(ValueError, msg):
            check(self.csv, self.edited)

    def test_formula_outside_body_and_error_literal(self):
        self.build()
        for address, field, value in [("A2", "value", "=1+2"), ("B5", "value", "=42"),
                                      ("I39", "value", "=1"), ("M3", "data_type", "e")]:
            with self.subTest(address=address):
                self.rejected(lambda b: setattr(b.active[address], field, value), "Формула или ошибка")

    def test_invisible_cells_and_rows(self):
        self.build(20)
        for target in [2, 19, 39]:
            with self.subTest(row=target):
                self.rejected(lambda b: setattr(b.active.row_dimensions[target], "hidden", True), "Скрытая строка")
        self.rejected(lambda b: setattr(b.active.column_dimensions["M"], "hidden", True), "Скрытая графа")
        self.rejected(lambda b: setattr(b.active["K3"], "number_format", ";;;"), "формат")
        self.rejected(lambda b: setattr(b.active["C3"], "font", Font(color="FFFFFF")), "видимость")
        self.rejected(lambda b: setattr(b.active["F4"], "value", "  "), "пробелы")

    def test_compensated_dimensions_and_broken_merge(self):
        self.build(2)

        def rows(book):
            dims = book.active.row_dimensions
            dims[3].height -= 20
            dims[4].height += 20

        def cols(book):
            dims = book.active.column_dimensions
            dims["K"].width -= 2
            dims["J"].width += 2

        self.rejected(rows, "высоту строки")
        self.rejected(cols, "ширину графы")
        self.rejected(lambda b: b.active.unmerge_cells("C3:E3"), "объединение графы")
        self.rejected(lambda b: setattr(b.active.column_dimensions["C"], "max", 4), "границы строк")

    def test_print_overlays_and_low_contrast(self):
        self.build()
        for option in ("headings", "gridLines", "horizontalCentered", "verticalCentered"):
            with self.subTest(option=option):
                self.rejected(lambda b: setattr(b.active.print_options, option, True), "центрирование")
        for font in (Font(color=Color(indexed=9)), Font(color=Color(theme=1, tint=1)), Font(sz=.5)):
            self.rejected(lambda b: setattr(b.active["C3"], "font", font), "видимость")
        black = PatternFill(patternType="solid", fgColor="000000")
        self.rejected(lambda b: setattr(b.active["C3"], "fill", black), "видимость")

    def test_manual_breaks_print_area_and_fit(self):
        self.build()
        self.rejected(lambda b: b.active.row_breaks.append(Break(id=10)), "разрывов")
        self.rejected(lambda b: b.active.col_breaks.append(Break(id=3)), "разрывов")
        self.rejected(lambda b: setattr(b.active, "print_area", "A1:B5"), "область печати")
        self.rejected(lambda b: setattr(b.active.page_setup, "fitToHeight", 2), "разрывов")
        self.rejected(lambda b: setattr(b.active.page_setup, "orientation", "landscape"), "разрывов")

    def test_print_margins_headers_and_filter(self):
        self.build()
        self.rejected(lambda b: setattr(b.active.oddFooter.center, "text", "Проба"), "колонтитулы")
        self.rejected(lambda b: setattr(b.active.page_margins, "left", .8), "поля печати")
        self.rejected(lambda b: setattr(b.active.row_dimensions[3], "height", .4), "сетки")
        self.rejected(lambda b: setattr(b.active.column_dimensions["F"], "width", 2), "сетки")
        self.rejected(lambda b: setattr(b.active.auto_filter, "ref", "C1:M4"), "автофильтр")
        rule = FormulaRule(formula=["1=1"], font=Font(color="FFFFFF"))
        self.rejected(lambda b: b.active.conditional_formatting.add("C3", rule), "Условное")

    def test_stamp_gaps_and_document_title(self):
        self.build(version="1")
        self.rejected(lambda b: setattr(b.active["C37"], "value", "R2"), "надписи")
        self.rejected(lambda b: setattr(b.active["Q37"], "value", None), "версия")
        self.rejected(lambda b: setattr(b.active["I39"], "value", None), "название")

    def test_tail_and_left_margin(self):
        self.build()
        self.rejected(lambda b: setattr(b.active["A2"], "value", "R2"), "заголовке")
        self.rejected(lambda b: setattr(b.active["B7"], "value", "R2"), "подшивки")
        self.rejected(lambda b: setattr(b.active["F56"], "value", "R2"), "границы формы")

    def test_merged_tail_value_openpyxl_normally_discards(self):
        self.build()
        with ZipFile(self.original) as old, ZipFile(self.edited, "w") as new:
            for name in old.namelist():
                data = old.read(name)
                if name == "xl/worksheets/sheet1.xml":
                    tree = ET.fromstring(data)
                    tag = tree.tag.split("}")[0] + "}"
                    c = tree.find('.//{*}c[@r="D3"]')
                    self.assertIsNotNone(c)
                    ET.SubElement(c, tag+"v").text = "9"
                    data = ET.tostring(tree, encoding="utf-8")
                new.writestr(name, data)
        with self.assertRaisesRegex(ValueError, "внутри объединения"):
            check(self.csv, self.edited)

    def test_number_of_sheets_and_version(self):
        self.assertEqual(self.build(30, version="1")["positions_by_page"], [29,1])
        self.rejected(lambda b: setattr(b.active["P40"], "value", 12), "нумерации")
        def find(sheet, what):
            return next(c for row in sheet for c in row if c.value == what)
        self.rejected(lambda b: setattr(find(b.worksheets[1], "ПРИМЕР ПЭ3"), "value", "Новый ПЭ3"), "версия")
        self.rejected(lambda b: setattr(find(b.worksheets[1], "1"), "value", "2"), "версия")
        self.rejected(lambda b: setattr(b.worksheets[1], "sheet_state", "hidden"), "Скрытый лист")

    def test_group_labels_on_later_sheets(self):
        self.build(30, groups={"R": "Резисторы"})
        self.assertEqual(check(self.csv, self.original, groups={"R":"Резисторы"})["pages"], 2)
        for groups in ({}, {"R":"Не та группа"}, {"R":"Резисторы", "C":"Конденсаторы"}):
            with self.subTest(groups=groups), self.assertRaises(ValueError):
                check(self.csv, self.original, groups=groups)
        self.rejected(lambda b: setattr(b.worksheets[1]["F3"], "value", "Другие"), "заголовок группы")

    def test_mixed_fields_cannot_hide_inside_a_range(self):
        self.build(3, compact=True)
        for second in [["R2", "Другое", 1, "#N/A"], ["R2", "Тест", 1, "другое"],
                       ["R2*", "Тест", 1, "#N/A"], ["R4", "Тест", 1, "#N/A"],
                       ["R2", "Тест", 1, "#N/A"]]:
            last = "T3" if second == ["R2","Тест",1,"#N/A"] else "R3"
            self.write([["R1", "Тест", 1, "#N/A"], second, [last, "Тест", 1, "#N/A"]])
            with self.subTest(second=second), self.assertRaisesRegex(ValueError, "объединение"):
                check(self.csv, self.original)

    def test_mixed_spaces_and_zone(self):
        rows = [["1А", f"C{n}", "Пара слов", 1, ""] for n in range(1, 4)]
        self.write(rows, True)
        generate(self.csv, self.original, "Две\nстроки", compact=True, version="1",
                 organization="Условный пример", stamp={"group":"А"})
        self.assertEqual(check(self.csv, self.original)["entries"], 1)
        for middle in [["1А","C2","Пара  слов",1,""], ["1Б","C2","Пара слов",1,""]]:
            self.write([rows[0],middle,rows[2]], True)
            with self.subTest(middle=middle), self.assertRaisesRegex(ValueError, "объединение"):
                check(self.csv, self.original)

    def test_bad_metadata_does_not_create_output(self):
        self.write([["R1", "Первый", 1, ""]])
        for bad in [{"name": []}, {"name": "  "}, {"code": 42}, {"version": False},
                    {"version": " "}, {"version": ["1"]}]:
            with self.subTest(case=bad), self.assertRaises(ValueError):
                generate(self.csv, self.original, **{"name": "Макет", **bad})
            self.assertFalse(self.original.exists())

    def test_bad_heading_does_not_create_output(self):
        self.write([["R1","Первый",1,""]])
        for bad in [" ", 123, [], None]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                generate(self.csv, self.original, "Макет", groups={"R":bad})
            self.assertFalse(self.original.exists())


if __name__ == "__main__":
    unittest.main()
