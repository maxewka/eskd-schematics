"""Offline regression tests for separate ПЭ3 lists. PDF round trips also use PyMuPDF."""
import csv
from pathlib import Path
import tempfile
import unittest

from pe3 import grouped_rows
from pe3pdf import Block, FONTS, HEADER, Heading, Lettering, generate, paginate, read_items

try:
    import pymupdf as fitz
except ImportError:
    fitz = None


class Fixture(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.csv = Path(directory.name) / "Перечень.csv"
        self.pdf = self.csv.with_suffix(".pdf")

    def write(self, rows, header=HEADER):
        with self.csv.open("w", newline="", encoding="utf-8-sig") as file:
            csv.writer(file).writerows([header, *rows])


class SourceTests(Fixture):
    def test_exact_consecutive_only(self):
        self.write([(f"R{n}", "10 кОм", 1, "DNP" if n == 4 else "")
                    for n in (10, 4, 1, 3, 5, 2, 6, 8)])
        self.assertEqual(len(read_items(self.csv)), 8)
        items = read_items(self.csv, compact=True)
        self.assertEqual([x.label for x in items], ["R1–R3", "R4", "R5, R6", "R8", "R10"])
        self.assertEqual(sum(x.quantity for x in items), 8)
        self.assertEqual(items[1].note, "DNP")

    def test_no_compaction_across_zones_or_adjusted_parts(self):
        self.write([("1A", "R1", "10 кОм", 1, ""), ("2B", "R2", "10 кОм", 1, ""),
                    ("2B", "R3*", "10 кОм", 1, "9–11 кОм"), ("2B", "R4*", "10 кОм", 1, "9–11 кОм")],
                   ["Зона"] + HEADER)
        self.assertEqual([x.label for x in read_items(self.csv, True)], ["R1", "R2", "R3*", "R4*"])

    def test_invalid_input_never_silently_removed(self):
        row = ("C1", "10 пФ", 1, "")
        for rows in [[], [row, row], [("C1", "10 пФ", 2, "")], [("С1", "кириллица", 1, "")],
                     [("C1", "", 1, "")], [row + ("лишнее",)], [("C1*", "10 пФ", 1, "")],
                     [("C1–C3", "10 пФ", 3, "")], [row, ("C1*", "10 пФ", 1, "5–15 пФ")]]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.write(rows)
                read_items(self.csv, True)


@unittest.skipUnless(any(p.is_file() for p in FONTS), "Для проверки габаритов установи OSIFont Italic")
class LayoutTests(Fixture):
    @classmethod
    def setUpClass(cls):
        cls.font = Lettering()

    def test_single_gap_with_two_letter_codes(self):
        rows = [(ref, "ИМС", 1, "") for ref in ("DA1", "DA2", "DD1")]
        self.write(grouped_rows(rows))
        page, = paginate(read_items(self.csv), {"DA": "Аналоговые", "DD": "Цифровые"}, self.font)
        self.assertEqual([type(x) for x in page], [Heading, Block, Block, type(None), Heading, Block])

    def test_integral_board_feature(self):
        self.write([("JP1", "", 1, "Перемычка на плате.\nНе закупать")])
        p, = paginate(read_items(self.csv), {}, self.font)
        self.assertEqual(p[0].rows, 2)
        self.assertEqual(p[0].names, [])
        self.assertEqual(p[0].notes, ["Перемычка на плате.", "Не закупать"])

    def test_heading_and_multiline_item_stay_together(self):
        rows = [(f"C{i+1}", "10 пФ", 1, "") for i in range(26)]
        self.write(rows + [("R1", "10 кОм", 1, "Первая строка\nВторая строка")])
        p1, p2 = paginate(read_items(self.csv), {"R": "Резисторы"}, self.font)
        self.assertEqual(len(p1), 26)
        self.assertEqual([type(x) for x in p2], [Heading, Block])
        self.assertEqual(p2[1].rows, 2)

    def test_height_and_units(self):
        _, bottom, _, top = self.font.bounds("Н", 3.5)
        self.assertAlmostEqual(top-bottom, 3.5)
        self.assertEqual(self.font.wrap("Предел 10 мкФ", 20), ["Предел", "10 мкФ"])
        self.assertEqual(self.font.wrap("Предел 10\u00a0мкФ", 20), ["Предел", "10 мкФ"])

    def test_reject_overflow_and_missing_glyph(self):
        for text in ("W"*150, "☃\U0001f649", "строка\n"*40):
            self.write([("C1", text, 1, "")])
            with self.assertRaises(ValueError):
                generate(self.csv, self.pdf, "Фильтр")
            self.assertFalse(self.pdf.exists())
        self.write([("C1", "10 пФ", 1, "")])
        with self.assertRaises(ValueError):
            generate(self.csv, self.pdf, "Фильтр", "X"*100 + " ПЭ3")
        self.assertFalse(self.pdf.exists())

    def test_no_overwrite_and_reproducibility(self):
        self.write([("C1", "10 пФ", 1, "")])
        generate(self.csv, self.pdf, "Фильтр")
        before = self.pdf.read_bytes()
        with self.assertRaises(FileExistsError):
            generate(self.csv, self.pdf, "Другое изделие")
        self.assertEqual(before, self.pdf.read_bytes())
        other = self.pdf.with_name("copy.pdf")
        generate(self.csv, other, "Фильтр")
        self.assertEqual(before, other.read_bytes())

    @unittest.skipUnless(fitz, "Нет PyMuPDF")
    def test_pdf_round_trip(self):
        self.write([(f"R{i}", "Резистор 10 Ом", 1, "") for i in range(1, 191)])
        self.assertEqual(generate(self.csv, self.pdf, "Плата", version="1"), (7, 190))
        refs = []
        with fitz.open(self.pdf) as pdf:
            for index, page in enumerate(pdf, 1):
                self.assertAlmostEqual(page.rect.width * 25.4 / 72, 210, places=2)
                self.assertAlmostEqual(page.rect.height * 25.4 / 72, 297, places=2)
                text = page.get_text()
                self.assertIn("ПРИМЕР ПЭ3", text)
                self.assertIn("Вер.", text)
                self.assertIn("Наименование", text)
                self.assertEqual("Листов" in text, index == 1)
                self.assertTrue(all(f[1] == "ttf" for f in page.get_fonts()))
                for x, y, x1, y1, word, *_ in page.get_text("words"):
                    if word.startswith("R"):
                        self.assertGreater(x*25.4/72, 20)
                        self.assertLess(x1*25.4/72, 40)
                        self.assertLess(y1*25.4/72, 252 if index == 1 else 277)
                        refs.append(word)
        self.assertEqual(refs, [f"R{i}" for i in range(1, 191)])

    @unittest.skipUnless(fitz, "Нет PyMuPDF")
    def test_zone_and_first_line_alignment(self):
        self.write([("2B", "C1", "Конденсатор\n10 пФ", 1, "NP0")], ["Зона"] + HEADER)
        generate(self.csv, self.pdf, "Фильтр")
        with fitz.open(self.pdf) as pdf:
            words = {w[4]: w for w in pdf[0].get_text("words")}
        self.assertIn("Зона", words)
        self.assertLess(words["2B"][2]*25.4/72, 28)
        self.assertGreater(words["C1"][0]*25.4/72, 28)
        self.assertAlmostEqual(words["C1"][1], words["NP0"][1], delta=2)
        self.assertGreater(words["пФ"][1], words["NP0"][1]+10)


if __name__ == "__main__":
    unittest.main()
