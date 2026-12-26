"""Сверка строк ПЭ3 после сохранения в Excel."""
import csv
from pathlib import Path
import tempfile
import unittest

from openpyxl import load_workbook
import listcheck
from pe3pdf import FONTS, HEADER
from pe3xlsx import generate


@unittest.skipUnless(any(p.is_file() for p in FONTS), "нужен osifont-italic.ttf")
class ListTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.csv = Path(tmp.name)/"data.csv"
        self.book = self.csv.with_suffix(".xlsx")

    def build(self, rows, zones=False, **options):
        with self.csv.open("w", encoding="utf-8-sig", newline="") as stream:
            csv.writer(stream).writerows([(["Зона"] if zones else [])+HEADER, *rows])
        generate(self.csv, self.book, "Макет", **options)
        return listcheck.check(self.csv, self.book)

    def alter(self, target, value):
        out = self.book.with_name("altered.xlsx")
        book = load_workbook(self.book)
        next(c for row in book.active for c in row if c.value == target).value = value
        book.save(out)
        book.close()
        with self.assertRaises(ValueError):
            listcheck.check(self.csv, out)

    def test_ranges(self):
        rows = [[f"C{n}", "10 нФ", 1, ""] for n in range(1, 4)]
        rows += [[f"R{n}", "20 Ом", 1, ""] for n in range(1, 3)]
        rows += [["R3*", "20 Ом", 1, "18–22 Ом"]]
        self.assertEqual(self.build(rows, compact=True, groups={"R": "Резисторы"}),
                         dict(positions=6, pages=1, positions_by_page=[6], entries=3, separators=1))
        for target, change in [(3, 2), (2, "2"), ("C1–C3", "C1–C4"), ("R1, R2", "R1, R3"),
                               ("R3*", "R3"), ("20 Ом", "12 Ом"), ("18–22 Ом", "16–24 Ом")]:
            with self.subTest(target=target):
                self.alter(target, change)

    def test_multi_page_with_zone(self):
        rows = [["1А", f"C{n}", "Конденсатор", 1, ""] for n in range(1, 68)]
        summary = self.build(rows, zones=True, groups={"C": "Конденсаторы"}, version="1")
        self.assertEqual(summary["positions_by_page"], [28, 31, 8])
        self.assertEqual(summary["separators"], 0)
        self.alter("1А", "2Б")
        self.alter("C10", "C9")
        self.alter("C10", None)

    def test_continuations(self):
        rows = [["DA1", "Усилитель\nКанал А", 1, "Первая\nВторая\nТретья"],
                ["DD1", "=2+3", 1, "#N/A"], ["X1", "", 1, "Перемычка\nНе закупать"]]
        summary = self.build(rows, groups={"DA": "Аналоговые", "DD": "Цифровые"})
        self.assertEqual(summary["separators"], 2)
        self.alter("Канал А", "Канал Б")
        self.alter("Третья", None)
        self.alter("Не закупать", "Закупить")
        self.alter("Цифровые", None)
        self.alter("=2+3", "=1+1")

    def test_wrong_quantities_do_not_cancel_or_desynchronise(self):
        rows = [["R1", "1 Ом", 1, ""]] + [[f"R{i}", "5 Ом", 1, ""] for i in range(2, 7)]
        self.build(rows, compact=True)
        book = load_workbook(self.book)
        self.addCleanup(book.close)
        first = book.worksheets[0]
        self.assertEqual((first["C3"].value, first["C4"].value), ("R1", "R2–R6"))
        first["K3"], first["K4"] = 2, 4
        book.save(self.book)
        with self.assertRaises(ValueError) as problem:
            listcheck.check(self.csv, self.book)
        a, b = str(problem.exception).splitlines()
        self.assertIn("R1,", a)
        self.assertIn("+1", a)
        self.assertIn("R2–R6,", b)
        self.assertIn("-1", b)

    def test_page_boundary(self):
        rows = [[f"C{n}", "1 мкФ", 1, ""] for n in range(1, 30)]
        rows += [["DA1", "Усилитель", 1, ""], ["DD1", "Логика", 1, ""]]
        summary = self.build(rows)
        self.assertEqual(summary["positions_by_page"], [29, 2])
        self.assertEqual(summary["separators"], 1)
        with self.csv.open("a", encoding="utf-8", newline="") as stream:
            csv.writer(stream).writerow(["DD2", "Логика", 1, ""])
        with self.assertRaisesRegex(ValueError, "DD2"):
            listcheck.check(self.csv, self.book)


if __name__ == "__main__":
    unittest.main()
