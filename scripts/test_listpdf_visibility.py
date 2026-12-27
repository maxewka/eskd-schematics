"""Проверка видимого изображения перечня на временных синтетических примерах."""
import csv
from pathlib import Path
import tempfile
import unittest

import pymupdf as fitz

import listpdf
import pe3pdf


@unittest.skipUnless(any(p.is_file() for p in pe3pdf.FONTS), "Для печати нужен OSIFont")
class VisibilityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.csv = Path(tmp.name) / "items.csv"
        self.pdf = self.csv.with_suffix(".pdf")
        self.edited = self.pdf.with_name("test.pdf")

    def write(self, records=None, *, source=None, zones=False):
        with (source or self.csv).open("w", newline="", encoding="utf-8-sig") as file:
            csv.writer(file).writerows([(["Зона"] if zones else []) + pe3pdf.HEADER,
                                       *(records or [["R1", "Резистор 3", 1, "10 Ом"]])])

    def build(self, records=None, *, zones=False, **settings):
        self.write(records, zones=zones)
        pe3pdf.generate(self.csv, self.pdf, "Учебный макет", **settings)
        return listpdf.check(self.csv, self.pdf, **settings)

    def damage(self, before, after):
        with fitz.open(self.pdf) as document:
            stream = document[0].get_contents()[0]
            contents = document.xref_stream(stream)
            self.assertIn(before, contents)
            document.update_stream(stream, contents.replace(before, after, 1))
            document.save(self.edited)

    def test_white_invisible_small_and_shifted_text(self):
        self.build()
        for change, message in [(b"1 g", "Нечитаемый"), (b"3 Tr", "Нечитаемый"),
                                (b"0.02 Tz", "вид таблицы"), (b"5 Ts", "вид таблицы")]:
            with self.subTest(change=change):
                self.damage(b"(R1) Tj", change+b" (R1) Tj")
                with self.assertRaisesRegex(ValueError, message):
                    listpdf.check(self.csv, self.edited)

    def test_ink_touches_next_column_while_origins_remain_inside(self):
        self.build()
        self.damage(b"1 0 0 1 30 273 cm", b"1 0 0 1 39 273 cm")
        with self.assertRaisesRegex(ValueError, "вид таблицы"):
            listpdf.check(self.csv, self.edited)

    def test_hiding_block_or_partial_rule_leaves_extractable_text(self):
        self.build()
        rule = b"n 20 269 m 205 269 l S"
        for overprint in (b"q 1 g n 22 270 16 6 re f Q", b"n 20 272 m 130 272 l S"):
            with self.subTest(extra=overprint):
                self.damage(rule, rule+b" "+overprint)
                with fitz.open(self.edited) as edited:
                    self.assertIn("R1", edited[0].get_text())
                with self.assertRaisesRegex(ValueError, "вид таблицы"):
                    listpdf.check(self.csv, self.edited)

    def test_incomplete_or_white_linework(self):
        self.build()
        rule = b"n 20 269 m 205 269 l S"
        for before, after, msg in [
                (rule, b"q 1 G "+rule+b" Q", "Границы строк"),
                (rule, b"q .1 w "+rule+b" Q", "Границы строк"),
                (b"n 20 5 185 287 re S", b"", "рамку"),
                (b"n 40 292 m 40 45 l S", b"", "вертикальные")]:
            with self.subTest(change=before):
                self.damage(before, after)
                with self.assertRaisesRegex(ValueError, msg):
                    listpdf.check(self.csv, self.edited)

    def test_missing_caption(self):
        self.build()
        self.damage(b"1 0 0 1 95 284.5 cm", b"1 0 0 1 95 400 cm")
        with self.assertRaisesRegex(ValueError, "заголовок.*Наименование"):
            listpdf.check(self.csv, self.edited)

    def test_same_content_different_fields(self):
        self.write([["R1", "Резистор", 1, "10 Ом"]])
        other = self.csv.with_name("changed.csv")
        self.write([["R1", "Резистор 10 Ом", 1, ""]], source=other)
        pe3pdf.generate(other, self.pdf, "Учебный макет")
        with self.assertRaisesRegex(ValueError, "строка 1.*Наименование"):
            listpdf.check(self.csv, self.pdf)

    def test_page_boundary_with_repeat_and_overprint(self):
        records = [[f"C{n}", "Конденсатор", 1, ""] for n in range(1, 27)]
        records += [["R1", "Подбор", 1, "Первая\nВторая"]]
        records += [[f"R{n}", "Резистор", 1, ""] for n in range(2, 35)]
        groups = {"R": "Резисторы"}
        result = self.build(records, groups=groups)
        self.assertEqual(result["positions_by_page"], [26, 30, 4])
        self.assertEqual((result["headings"], result["continuations"], result["separators"]), (2, 1, 0))
        with fitz.open(self.pdf) as doc:
            page = doc[2]
            label, = page.search_for("Резисторы")
            page.draw_rect(label, color=None, fill=(1, 1, 1), overlay=True)
            doc.save(self.edited)
        with self.assertRaisesRegex(ValueError, "Лист 3.*вид таблицы"):
            listpdf.check(self.csv, self.edited, groups=groups)
        with self.assertRaisesRegex(ValueError, "Лист 2.*Наименование"):
            listpdf.check(self.csv, self.pdf, groups={"R": "Ре3исторы"})

    def test_cyrillic_distinct_with_zones_and_nonbreaking_units(self):
        rows = [["1А", f"C{i}", "Зазор 3", 1, "33\u00a0нФ\n63\u202fВ"] for i in range(1, 4)]
        self.assertEqual(self.build(rows, zones=True, compact=True)["entries"], 1)
        for previous, other in [("1А", "1A"), ("Зазор", "3азор"), ("Зазор", "За3ор")]:
            with self.subTest(substitution=other):
                self.write([[v.replace(previous, other) if isinstance(v, str) else v for v in row]
                            for row in rows], zones=True)
                with self.assertRaisesRegex(ValueError, "Зона|Наименование"):
                    listpdf.check(self.csv, self.pdf, compact=True)

    def test_no_silent_heading_omission(self):
        self.write()
        for bad in [{"groups": {"R": "   "}}, {"groups": {"R": False}},
                    {"groups": {"R": 23}}, {"groups": []}, {"version": " "}, {"code": None}]:
            with self.subTest(settings=bad):
                with self.assertRaises(ValueError):
                    pe3pdf.generate(self.csv, self.pdf, "Учебный макет", **bad)
                self.assertFalse(self.pdf.exists())

    def test_larger_than_one_subset_if_font_supports_it(self):
        font = pe3pdf.Lettering()
        glyphs = [k for k, (_, box) in font.glyph.items()
                  if k.isalnum() and box and ord(k) < 0x10000]
        if len(glyphs) < 300:
            self.skipTest("Мало различных знаков в выбранной гарнитуре")
        records = [[f"D{i+1}", "".join(glyphs[i*6:i*6+6]), 1, ""] for i in range(50)]
        self.assertEqual(self.build(records)["positions_by_page"], [29, 21])


if __name__ == "__main__":
    unittest.main()
