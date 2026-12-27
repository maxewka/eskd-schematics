"""Связи ТУ и ПМ, анализ явных пределов и реестр в Excel."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pymupdf as fitz
from docx import Document
from openpyxl import load_workbook

from pe3pdf import Lettering
from textdocs import check, generate, TITLES
from textdocs_layout import _layout
from textdocs_register import _chunks


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT/"examples/textdocs-trace.json"
FONT = Path(os.environ.get("ESKD_GOST_FONT") or Path.home()/".config/eskd-schematics/GOST.ttf").expanduser()


class Fixture(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name)/"test.json"
        self.output = self.source.parent/"draft"
        self.data = json.loads(EXAMPLE.read_text(encoding="utf-8"))

    def write(self):
        self.source.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8-sig")
        return self.source

    def inspect(self):
        return check(self.write(), only="ПМ")


class TraceTests(Fixture):
    def test_examples_are_backward_compatible(self):
        report = check(ROOT/"examples/textdocs.json")
        self.assertEqual(report["trace"]["rows"][0]["test_id"], "T1")
        self.assertIn("requirements[T1].accuracy", report["trace"]["rows"][0]["gaps"])
        report = self.inspect()
        self.assertTrue(report["complete"])
        self.assertEqual(report["source_sha256"], hashlib.sha256(self.source.read_bytes()).hexdigest())
        rows = report["trace"]["rows"]
        self.assertEqual((report["trace"]["requirements"], report["trace"]["tests"]), (4, 5))
        self.assertEqual([r["bounds"] for r in rows], ["equal", "equal", "equal", "text", "text"])
        self.assertEqual([r["requirement_id"] for r in rows[:2]], ["И-01", "И-01"])
        self.assertEqual(rows[1]["references"]["ПМ"]["checks"], {"clause": "9.2", "pages": []})
        self.assertFalse(check(self.source)["complete"])  # В паспорте нет фактов о приёмке.

    def test_invalid_links_and_mixed_formats(self):
        self.data["tests"][1]["id"] = "К-01а"
        with self.assertRaisesRegex(ValueError, "уникальный"):
            self.inspect()
        self.data["tests"][1]["id"] = "К-01б"
        self.data["tests"][1]["requirement_id"] = "И-10"
        with self.assertRaisesRegex(ValueError, "И-10"):
            self.inspect()
        self.data["requirements"][0]["method"] = "Другой метод"
        with self.assertRaisesRegex(ValueError, "перенеси"):
            self.inspect()

    def test_absent_test_and_blank_source(self):
        self.data["tests"].pop()
        self.data["requirements"][1]["source"] = None
        report = self.inspect()
        self.assertIn("requirements[И-02].source", report["documents"]["ПМ"]["gaps"])
        last = report["trace"]["rows"][-1]
        self.assertEqual(last["gaps"], ["requirements[И-04].tests"])
        self.assertIsNone(last["test_id"])
        self.assertEqual(report["trace"]["tests"], 4)
        self.assertNotIn("requirements[И-04].tests", check(self.source, only="РЭ")["documents"]["РЭ"]["gaps"])

    def test_paired_units_and_numeric_limits(self):
        base = self.data["tests"][0]["criterion_limits"]
        for key, raw in [("min", "-0,021"), ("unit", "мВ"), ("max", "-0,1"), ("min", "5")]:
            with self.subTest(key=key, raw=raw):
                self.data["tests"][0]["criterion_limits"] = {**base, key: raw}
                report = self.inspect()
                rows = report["trace"]["rows"]
                self.assertFalse(report["complete"])
                self.assertEqual(rows[0]["conflicts"], ["tests[К-01а].criterion_limits"])
                self.assertEqual(rows[0]["bounds"], "review")
                self.assertEqual(rows[1]["bounds"], "equal")
                self.assertTrue(check(self.source, only="ТУ")["complete"])
        self.data["tests"][0]["criterion_limits"] = {"max": "0,02", "unit": "В"}
        self.assertFalse(self.inspect()["complete"])

    def test_unpaired_limits_and_incomplete_sides(self):
        self.data["tests"][0].pop("criterion_limits")
        self.data["tests"][1]["criterion_limits"]["min"] = None
        self.data["requirements"][1]["limits"]["unit"] = ""
        rows = self.inspect()["trace"]["rows"]
        self.assertIn("tests[К-01а].criterion_limits", rows[0]["gaps"])
        self.assertIn("tests[К-01б].criterion_limits.min", rows[1]["gaps"])
        self.assertIn("requirements[И-02].limits.unit", rows[2]["gaps"])
        self.assertEqual([r["bounds"] for r in rows[:3]], ["review"]*3)

    def test_reversed_requirements_and_invalid_input(self):
        self.data["requirements"][0]["limits"] = {"min": "0,5", "max": "-0,5"}
        report = self.inspect()
        self.assertEqual(report["documents"]["ПМ"]["conflicts"][0]["path"], "requirements[И-01].limits")
        for value in (1, "NaN", "1e2", "3,2 В", "±0.1", "3.1,2"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "limits.min"):
                self.data["requirements"][0]["limits"]["min"] = value
                self.inspect()

    def test_wrong_version_references_and_document_type(self):
        self.data["ПМ"].update(tu_code="А ТУ", tu_version="01")
        report = self.inspect()
        self.assertEqual(report["trace"]["rows"][0]["conflicts"], ["ПМ.tu_code", "ПМ.tu_version"])
        with self.assertRaisesRegex(ValueError, "ПМ.tu_version"):
            generate(self.source, self.output, only="ПМ", strict=True)
        self.assertFalse(self.output.exists())
        self.data["ПМ"].pop("tu_version")
        self.data["ПМ"]["code"] = "МАКЕТ.02 ПС"
        doc = self.inspect()["documents"]["ПМ"]
        self.assertIn("ПМ.tu_version", doc["gaps"])
        self.assertIn("ПМ.code", [item["path"] for item in doc["conflicts"]])

    def test_cli_check_is_read_only(self):
        command = [sys.executable, "-B", str(ROOT/"scripts/textdocs.py"), str(self.write()), "--check"]
        for kind, expected in (("ПМ", 0), ("ПС", 1)):
            run = subprocess.run([*command, "--only", kind], capture_output=True, encoding="utf-8")
            self.assertEqual(run.returncode, expected, run.stderr)
            self.assertEqual(json.loads(run.stdout)["complete"], expected == 0)
        self.assertEqual(list(self.source.parent.iterdir()), [self.source])

    def test_no_excel_truncation(self):
        text = "Длинная строка. " * 2200 + "\n\nКонец."
        self.assertGreater(len(text), 32767)
        parts = list(_chunks(text, 75))
        self.assertEqual("".join(v for v, _ in parts), text)
        self.assertTrue(all(n <= 14 for _, n in parts))


@unittest.skipUnless(FONT.is_file(), "нужен установленный GOST TTF")
class RenderTests(Fixture):
    def render(self, only=None):
        return generate(self.write(), self.output, only=only, font_path=FONT)

    def test_register_matches_bookmarks_and_sheets(self):
        report = self.render()
        registry = load_workbook(self.output/"trace.xlsx")
        self.addCleanup(registry.close)
        self.assertEqual(registry.sheetnames, ["Связи", "Содержание", "Замечания"])
        self.assertEqual(registry["Связи"]["A4"].hyperlink.location, "'Содержание'!A16")
        self.assertEqual(registry["Содержание"]["A16"].hyperlink.location, "'Связи'!A4")
        self.assertEqual(registry["Связи"]["B5"].value, "К-01б")
        self.assertEqual(registry["Связи"]["D4"].value, registry["Связи"]["D5"].value)
        self.assertNotEqual(registry["Связи"]["F4"].value, registry["Связи"]["F5"].value)
        for kind, (stem, _) in TITLES.items():
            with fitz.open(self.output/f"{stem}.pdf") as pdf:
                toc = {title.split()[0]: page for level, title, page in pdf.get_toc() if level == 2}
                for row in report["trace"]["rows"]:
                    for item in row["references"][kind].values():
                        self.assertEqual(toc[item["clause"]], item["pages"][0])
                        for num in item["pages"][1:]:
                            self.assertIn(f"Продолжение п. {item['clause']}", pdf[num-1].get_text())
                self.assertIn("Модель индикатора", pdf[0].get_text())
                self.assertIn("Учебная группа", pdf[0].get_text())

    def test_conflict_recorded_in_all_outputs(self):
        self.data["tests"][0]["criterion_limits"]["unit"] = "мВ"
        self.data["tests"][0]["method"] = "=1+2"
        self.data["tests"][0]["record"] = "#N/A"
        report = self.render(only="ПМ")
        self.assertFalse(report["complete"])
        workbook = load_workbook(self.output/"trace.xlsx")
        self.addCleanup(workbook.close)
        self.assertEqual(workbook["Связи"]["C4"].value, "Расхождение")
        for text in ("=1+2", "#N/A"):
            self.assertEqual([c.data_type for c in workbook["Содержание"]["D"] if c.value == text], ["s"])
        expected = "Единицы ТУ и ПМ различаются"
        self.assertTrue(any(expected in (c.value or "") for c in workbook["Замечания"]["D"]))
        doc = Document(self.output/"PM.docx")
        self.assertTrue(any(expected in p.text for p in doc.paragraphs))
        with fitz.open(self.output/"PM.pdf") as pdf:
            self.assertIn(expected, " ".join(page.get_text() for page in pdf))

    def test_continued_long_fields_in_all_four_documents(self):
        source = "Шаг 1. Ввести 2,50 В.\r\n\r\n" + "Проверить показание 10 мс. " * 170 + "Конец."
        self.data["requirements"][0]["requirement"] = source
        report = self.render()
        for kind, (stem, _) in TITLES.items():
            references = report["trace"]["rows"][0]["references"][kind]
            spans = references["checks" if kind == "ПМ" else "requirements"]["pages"]
            self.assertGreater(len(spans), 1)
            doc = Document(self.output/f"{stem}.docx")
            text = next(p.text for p in doc.paragraphs if "Шаг 1." in p.text)
            self.assertIn("2,50\u00a0В.\n\nПроверить", text)
            self.assertTrue(text.endswith("Конец."))
            with fitz.open(self.output/f"{stem}.pdf") as pdf:
                self.assertIn("Конец.", pdf[spans[-1]-1].get_text())
                for num in spans[1:]:
                    self.assertIn("Продолжение п.", pdf[num-1].get_text())
        workbook = load_workbook(self.output/"trace.xlsx")
        self.addCleanup(workbook.close)
        parts = [row[3] for row in workbook["Содержание"].values
                 if row[1] == "К-01а" and row[2] == "Требование"]
        self.assertGreater(len(parts), 1)
        self.assertEqual("".join(parts), source.replace("\r\n", "\n"))

    def test_orphans_and_units(self):
        font = Lettering(FONT)
        for count in range(18, 30):
            blocks = [("text", "Вводная строка.")] * count
            blocks += [("heading", "1  Контроль"), ("entry", "1.1  И-01"), ("text", "Первая\nВторая\nТретья")]
            with self.subTest(count=count):
                pages = _layout(blocks, font)
                self.assertTrue(all(page[-1].text not in {"1  Контроль", "1.1  И-01"} for page in pages))
                self.assertEqual([v.text for v in pages[-1][-3:]], ["Первая", "Вторая", "Третья"])
        for n in range(5, 35):
            pages = _layout([("text", "Слово "*n+"5 мс.")], font)
            self.assertTrue(pages[-1][-1].text.endswith("5 мс."))


if __name__ == "__main__":
    unittest.main()
