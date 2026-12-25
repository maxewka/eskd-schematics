"""Проверки общего описания изделия и четырёх видов черновиков."""
import json
from pathlib import Path
import tempfile
import unittest

import fitz
from docx import Document

from pe3pdf import FONTS
from textdocs import generate, load, TITLES

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/textdocs.json"
FONT = next((p for p in (Path.home()/".config/eskd-schematics/GOST.ttf", *FONTS) if p.is_file()), None)


class TextDocuments(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name)/"input.json"
        self.output = Path(tmp.name)/"out"
        self.data = json.loads(EXAMPLE.read_text(encoding="utf-8"))

    def save(self):
        self.source.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        return self.source

    def test_bad_structure(self):
        for obj in ({}, {"product": {"name": 1}}, {"product": {"name": "  "}},
                    {"product": {"name": "А", "typo": 1}}, {"product": {"name": "А"}, "TU": {}},
                    {"product": {"name": "А"}, "requirements": {}},
                    {"product": {"name": "А"}, "ТУ": {"unknown": "Текст"}},
                    {"product": {"name": "А"}, "requirements": [{"id": "T 1"}]}):
            with self.subTest(obj=obj), self.assertRaises(ValueError):
                self.data = obj
                load(self.save())
        self.source.write_text('{"product":{"name":"А","name":"Б"}}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Повтор ключа"):
            load(self.source)

    def test_no_collisions(self):
        self.data["requirements"] *= 2
        with self.assertRaisesRegex(ValueError, "уникальный"):
            load(self.save())
        self.data["ТУ"]["code"] = self.data["ПС"]["code"] = "А"
        with self.assertRaisesRegex(ValueError, "Повтор обозначения"):
            load(self.save())

    def test_partial_marker_is_a_gap(self):
        self.data["ПС"]["serial"] = "Номер [Уточнить]"
        with self.assertRaisesRegex(ValueError, "ПС.serial"):
            generate(self.save(), self.output, strict=True, only="ПС")

    def test_strict_gaps_before_render(self):
        with self.assertRaisesRegex(ValueError, r"requirements\[T1\].accuracy"):
            generate(self.save(), self.output, strict=True, only="ПМ")
        self.assertFalse(self.output.exists())
        self.data = {"product": {"name": "Индикатор"}}
        with self.assertRaisesRegex(ValueError, "requirements"):
            generate(self.save(), self.output, strict=True, only="ПС")
        self.assertFalse(self.output.exists())

    @unittest.skipUnless(FONT, "нужен TTF с кириллицей")
    def test_example_all_formats(self):
        report = generate(self.save(), self.output, font_path=FONT)
        self.assertEqual(report, json.loads((self.output/"checks.json").read_text(encoding="utf-8")))
        for kind, (stem, title) in TITLES.items():
            summary = report["documents"][kind]
            self.assertIn(f"{kind}.code", summary["gaps"])
            self.assertEqual(summary["requirements"], ["T1"])
            self.assertEqual("requirements[T1].accuracy" in summary["gaps"], kind == "ПМ")
            doc = Document(self.output/f"{stem}.docx")
            text = "\n".join(p.text for p in doc.paragraphs)
            self.assertIn(title, text)
            self.assertIn(self.data["requirements"][0]["requirement"], text)
            self.assertIn("[Уточнить]", text)
            self.assertIn("ЧЕРНОВИК", doc.sections[0].header.paragraphs[0].text)
            with fitz.open(self.output/f"{stem}.pdf") as pdf:
                self.assertEqual(len(pdf), summary["pages"])
                self.assertGreater(len(pdf), 1)
                for page in pdf:
                    self.assertIn("ЧЕРНОВИК", page.get_text())
                    self.assertAlmostEqual(page.rect.width*25.4/72, 210, places=2)
                    self.assertAlmostEqual(page.rect.height*25.4/72, 297, places=2)
        with self.assertRaises(FileExistsError):
            generate(self.source, self.output, font_path=FONT)

    @unittest.skipUnless(FONT, "нужен TTF с кириллицей")
    def test_only_complete_draft(self):
        for obj in (self.data["product"], self.data["ТУ"]):
            for key, value in obj.items():
                if value is None:
                    obj[key] = "А"
        self.data["ТУ"]["code"] = "ПРИМЕР ТУ"
        self.data["ТУ"]["acceptance"] = "Проверка. " * 600 + "Последняя строка."
        report = generate(self.save(), self.output, only="ТУ", strict=True, font_path=FONT)
        self.assertEqual(set(report["documents"]), {"ТУ"})
        self.assertFalse(report["documents"]["ТУ"]["gaps"])
        with fitz.open(self.output/"TU.pdf") as pdf:
            self.assertGreater(len(pdf), 3)
            self.assertIn("Последняя строка.", "".join(p.get_text() for p in pdf))

    @unittest.skipUnless(FONT, "нужен TTF с кириллицей")
    def test_late_error_leaves_no_partial_set(self):
        self.data["ПС"]["serial"] = "А"*500
        with self.assertRaisesRegex(ValueError, "шире графы"):
            generate(self.save(), self.output, font_path=FONT)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
