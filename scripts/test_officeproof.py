"""Временные учебные ПЭ3. Без запуска офисных приложений, загрузки шрифтов и печати."""
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
import csv
from io import BytesIO, StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import pymupdf as fitz
from fontTools.ttLib import TTFont
from openpyxl import load_workbook
from openpyxl.styles import Font

import ensure_gost
import officeproof
import pe3pdf
import pe3xlsx


class Proof(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.font = ensure_gost.ensure(offline=True)
        except (OSError, ValueError) as exc:
            raise unittest.SkipTest("Для учебной пробы нужен проверенный локальный GOST") from exc

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.csv = self.work/"ПЭ3.csv"
        self.xlsx = self.csv.with_suffix(".xlsx")
        self.pdf = self.csv.with_suffix(".pdf")
        self.other = self.work/"правка.pdf"

    def build(self, count=2, *, zones=False, **options):
        with self.csv.open("w", newline="", encoding="utf-8-sig") as file:
            data = csv.writer(file)
            data.writerow((["Зона"] if zones else [])+pe3pdf.HEADER)
            for i in range(1, count+1):
                data.writerow((["1А"] if zones else [])+[f"R{i}", f"Резистор {i} кОм", 1, "Допуск 1 %"])
        for mod, out in ((pe3xlsx, self.xlsx), (pe3pdf, self.pdf)):
            mod.generate(self.csv, out, "Сборка", font_path=self.font, **options)

    def verify(self, pdf=None, **options):
        return officeproof.verify(self.csv, self.xlsx, pdf or self.pdf, self.font, **options)

    def damage(self, before, after):
        with fitz.open(self.pdf) as doc:
            stream, = doc[0].get_contents()
            raw = doc.xref_stream(stream)
            self.assertIn(before, raw)
            doc.update_stream(stream, raw.replace(before, after, 1))
            doc.save(self.other)
        return self.verify(self.other)

    def test_cells_zones_multipage_and_wrong_page(self):
        self.build(62, zones=True, version="1")
        result = self.verify()
        self.assertEqual(result["positions_by_page"], [29, 32, 1])
        self.assertEqual(result["printed_cells"], 388)
        self.assertEqual(result["cells_by_page"], result["matched_by_page"])
        self.assertFalse(result["height_notes"] or result["review"], result)
        with fitz.open(self.pdf) as doc:
            doc.select([0, 2, 1])
            doc.save(self.other)
        result = self.verify(self.other)
        self.assertEqual({i["page"] for i in result["review"] if i["code"] == "text"}, {2, 3})
        with fitz.open(self.pdf) as doc:
            doc.delete_page(2)
            doc.save(self.other)
        result = self.verify(self.other)
        self.assertIn("pages", {i["code"] for i in result["review"]})
        self.assertEqual(result["matched_by_page"][-1], 0)

    def test_swapping_values_preserves_characters(self):
        self.build()
        wrong = self.work/"другой.csv"
        data = self.csv.read_text(encoding="utf-8").replace("1 кОм", "A кОм")
        wrong.write_text(data.replace("2 кОм", "1 кОм").replace("A кОм", "2 кОм"), encoding="utf-8")
        pe3pdf.generate(wrong, self.other, "Сборка", font_path=self.font)
        with fitz.open(self.pdf) as a, fitz.open(self.other) as b:
            self.assertEqual(Counter(a[0].get_text()), Counter(b[0].get_text()))
        result = self.verify(self.other)
        diffs = [(i["cell"], i["expected"], i["actual"]) for i in result["review"] if i["code"] == "text"]
        self.assertEqual(diffs, [("F3", "Резистор 1 кОм", "Резистор 2 кОм"),
                                 ("F4", "Резистор 2 кОм", "Резистор 1 кОм")])
        self.assertEqual(result["printed_cells"], sum(result["cells_by_page"])-2)

    def test_masked_digit_and_annotation(self):
        self.build()
        for annotation in (False, True):
            with self.subTest(annotation=annotation), fitz.open(self.pdf) as doc:
                page = doc[0]
                rect = page.search_for("R1")[0]
                rect.x0 = (rect.x0+rect.x1)/2
                if annotation:
                    mask = page.add_rect_annot(rect)
                    mask.set_colors(fill=(1, 1, 1), stroke=(1, 1, 1))
                    mask.update()
                else:
                    page.draw_rect(rect, color=None, fill=(1, 1, 1))
                self.assertIn("R1", page.get_text())
                doc.save(self.other)
                self.assertTrue(any(i.get("expected") == "R1" for i in self.verify(self.other)["review"]))

    def test_invisible_and_duplicate_layer(self):
        self.build()
        for change in (b"3 Tr (R1) Tj", b"1 g (R1) Tj", b"(R1) Tj 3 Tr (R1) Tj"):
            with self.subTest(change=change):
                result = self.damage(b"(R1) Tj", change)
                self.assertIn("layers", {i["code"] for i in result["review"]})

    def test_graphic_in_blank_cell_does_not_confirm_a_clean_page(self):
        self.build()
        with fitz.open(self.pdf) as doc:
            page = doc[0]
            rect = fitz.Rect(62, 150, 100, 167)
            page.add_freetext_annot(rect, "R9")
            doc.save(self.other)
        result = self.verify(self.other)
        self.assertEqual(result["cells_by_page"], result["matched_by_page"])
        self.assertIn("graphics", {i["code"] for i in result["review"]})

    def test_font_size_and_face(self):
        self.build()
        result = self.damage(b"(R1) Tj", b"0.5 0 0 0.5 0 0 Tm (R1) Tj")
        self.assertTrue(result["height_notes"])
        book = load_workbook(self.xlsx)
        self.addCleanup(book.close)
        book.active["C3"].font = Font(name="Arial", size=12)
        book.save(self.xlsx)
        self.assertIn("xlsx_font", {i["code"] for i in self.verify()["review"]})
        with fitz.open(self.pdf) as doc:
            doc[0].insert_text((100, 500), "R1", fontname="helv")
            doc.save(self.other)
        self.assertIn("pdf_font", {i["code"] for i in self.verify(self.other)["review"]})

    def test_changed_embedded_shape_preserves_font_name_and_search_text(self):
        self.build()
        with fitz.open(self.pdf) as doc:
            page = doc[0]
            text = page.get_text()
            ids = {chr(code): gid for span in page.get_texttrace() for code, gid, *_ in span["chars"]}
            xref = page.get_fonts()[0][0]
            # Неиспользуемый исправный поднабор не должен подтверждать
            # рисунок цифры, подменённый в фактически выбранном шрифте.
            fonts = int(doc.xref_get_key(page.xref, "Resources/Font")[1].split()[0])
            parent, name = fonts, "UnusedFont"
            for key in ("FontDescriptor", "FontFile2", None):
                copy = doc.get_new_xref()
                doc.update_object(copy, "<<>>")
                doc.xref_copy(xref, copy)
                doc.xref_set_key(parent, name, f"{copy} 0 R")
                if key:
                    parent, name = copy, key
                    xref = int(doc.xref_get_key(xref, key)[1].split()[0])
            with TTFont(BytesIO(doc.xref_stream(xref))) as face:
                face["glyf"][face.getGlyphName(ids["1"])] = face["glyf"][face.getGlyphName(ids["2"])]
                buffer = BytesIO()
                face.save(buffer)
            doc.update_stream(xref, buffer.getvalue())
            doc.save(self.other)
        with fitz.open(self.other) as doc:
            self.assertEqual(len(doc[0].get_fonts()), 2)
            self.assertEqual(doc[0].get_text(), text)
        self.assertIn("glyph", {i["code"] for i in self.verify(self.other)["review"]})

    def test_check_source_before_accepting_pdf(self):
        self.build(groups={"R": "Резисторы"})
        with self.assertRaisesRegex(ValueError, "заголовок"):
            self.verify(groups={})
        source = self.csv.read_text(encoding="utf-8")
        self.csv.write_text(source.replace("1 кОм", "9 кОм"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Наименование"):
            self.verify()
        self.csv.write_text(source, encoding="utf-8")
        book = load_workbook(self.xlsx)
        self.addCleanup(book.close)
        book.active["C3"] = "=1+2"
        book.save(self.xlsx)
        with self.assertRaisesRegex(ValueError, "Формула"):
            self.verify()

    def test_no_external_content(self):
        self.build()
        other = self.work/"other.xlsx"
        with ZipFile(self.xlsx) as src, ZipFile(other, "w") as dst:
            for name in src.namelist():
                data = src.read(name)
                if name.endswith(".rels"):
                    data = data.replace(b'Target="', b'TargetMode="External" Target="')
                dst.writestr(name, data)
        with self.assertRaisesRegex(ValueError, "Внешняя ссылка"):
            officeproof.verify(self.csv, other, self.pdf, self.font)

    def test_cli_read_only_offline_and_exit_codes(self):
        self.build()
        self.damage(b"(R1) Tj", b"(R2) Tj")
        args = [str(self.csv), str(self.xlsx), str(self.pdf)]
        def snapshot():
            return {p.name: p.read_bytes() for p in self.work.iterdir()}
        before = snapshot()
        with patch("ensure_gost.ensure", return_value=self.font) as ensure, patch("subprocess.Popen") as run:
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(officeproof.main(args), 0)
                self.assertFalse(json.loads(out.getvalue())["review"])
            ensure.assert_called_once_with(offline=True)
            with redirect_stdout(StringIO()):
                self.assertEqual(officeproof.main(args[:2]+[str(self.other), "--font", str(self.font)]), 1)
            with redirect_stderr(StringIO()):
                self.assertEqual(officeproof.main(args[:2]+[str(self.work/"absent.pdf")]), 2)
            run.assert_not_called()
        self.assertEqual(before, snapshot())


if __name__ == "__main__":
    unittest.main()
