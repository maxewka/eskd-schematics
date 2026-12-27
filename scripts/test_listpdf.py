"""Round trips and deliberate damage in synthetic element lists."""
from pathlib import Path
import tempfile
import unittest
import csv

import pymupdf as fitz
import listpdf
import pe3pdf


@unittest.skipUnless(any(p.is_file() for p in pe3pdf.FONTS), "Нужен OSIFont")
class ListPDFTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.csv = Path(tmp.name) / "items.csv"
        self.pdf = self.csv.with_suffix(".pdf")

    def write(self, records, zones=False):
        with self.csv.open("w", newline="", encoding="utf-8-sig") as out:
            writer = csv.writer(out)
            writer.writerow((["Зона"] if zones else []) + pe3pdf.HEADER)
            writer.writerows(records)

    def damage(self, old, new):
        dst = self.pdf.with_name("damaged.pdf")
        with fitz.open(self.pdf) as doc:
            stream = doc[0].get_contents()[0]
            contents = doc.xref_stream(stream)
            self.assertIn(old, contents)
            doc.update_stream(stream, contents.replace(old, new, 1))
            doc.save(dst)
        return dst

    def test_wrapped_notes_zones_and_headers(self):
        self.write([["A1", "C1", "Конденсатор\n22 нФ", 1, "Не ставить"],
                    ["A2", "R1*", "Резистор", 1, "10 Ом\n9–11 Ом"]], zones=True)
        kw = dict(groups={"C": "Конденсаторы", "R": "Резисторы"})
        pe3pdf.generate(self.csv, self.pdf, "Плата", **kw)
        before = self.pdf.read_bytes()
        result = listpdf.check(self.csv, self.pdf, **kw)
        self.assertEqual(self.pdf.read_bytes(), before)
        self.assertEqual(result["headings"], 2)
        self.assertEqual(result["continuations"], 2)
        self.assertEqual(result["separators"], 1)
        self.assertEqual(result["rows"], 7)
        with self.assertRaisesRegex(ValueError, "Зона"):
            listpdf.check(self.csv, self.damage(b"(A2) Tj", b"(A3) Tj"), **kw)

    def test_wrong_range_quantity_and_star(self):
        self.write([(f"R{i}", "Резистор", 1, "") for i in range(1, 4)]
                   + [("R4*", "Подбор", 1, "12–15 Ом")])
        pe3pdf.generate(self.csv, self.pdf, "Плата", compact=True)
        result = listpdf.check(self.csv, self.pdf, compact=True)
        self.assertEqual((result["positions"], result["entries"]), (4, 2))
        for old, new, cell in [(b"R3) Tj", b"R2) Tj", "Поз."),
                               (b"(3) Tj", b"(2) Tj", "Кол."),
                               (b"(R4*) Tj", b"(R4) Tj", "Поз.")]:
            with self.subTest(cell=cell), self.assertRaisesRegex(ValueError, cell):
                listpdf.check(self.csv, self.damage(old, new), compact=True)

    def test_distinguish_digits_and_cyrillic(self):
        self.write([("R1", "Резистор 3", 1, "Допуск\n330 Ом")])
        wrong = self.csv.with_name("other.csv")
        for i, bad in enumerate(("Ре3истор 3", "РеЗистор 3", "Резистор3")):
            wrong.write_text(self.csv.read_text(encoding="utf-8-sig").replace("Резистор 3", bad),
                             encoding="utf-8")
            wrong_pdf = self.pdf.with_name(f"wrong-{i}.pdf")
            pe3pdf.generate(wrong, wrong_pdf, "Плата")
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "Наименование"):
                listpdf.check(self.csv, wrong_pdf)
        pe3pdf.generate(self.csv, self.pdf, "Плата")
        with self.assertRaisesRegex(ValueError, "Примечание"):
            listpdf.check(self.csv, self.damage(b"(330 ", b"(30 "))

    def test_added_text_on_blank_row_and_missing_line(self):
        self.write([("C1", "22 нФ", 1, ""), ("R1", "10 Ом", 1, "")])
        pe3pdf.generate(self.csv, self.pdf, "Плата")
        extra = self.pdf.with_name("extra.pdf")
        with fitz.open(self.pdf) as doc:
            doc[0].insert_text((28 / listpdf.MM, 34 / listpdf.MM), "X")
            doc.save(extra)
        with self.assertRaisesRegex(ValueError, "строка 2"):
            listpdf.check(self.csv, extra)
        with self.assertRaisesRegex(ValueError, "Границы строк"):
            listpdf.check(self.csv, self.damage(b"n 20 269 m 205 269 l S", b""))

    def test_many_sheets_and_missing_sheet(self):
        self.write([(f"R{i}", "Резистор", 1, "") for i in range(1, 63)])
        kw = dict(groups={"R": "Резисторы"})
        pe3pdf.generate(self.csv, self.pdf, "Плата", **kw)
        summary = listpdf.check(self.csv, self.pdf, **kw)
        self.assertEqual(summary["positions_by_page"], [28, 31, 3])
        self.assertEqual(summary["headings"], 3)
        lost = self.pdf.with_name("short.pdf")
        with fitz.open(self.pdf) as doc:
            doc.delete_page(1)
            doc.save(lost)
        with self.assertRaisesRegex(ValueError, "листов"):
            listpdf.check(self.csv, lost, **kw)


if __name__ == "__main__":
    unittest.main()
