"""Офлайн-проверки шрифтов и печатных образцов Э1 и Э2."""
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import pymupdf as fitz
import functional
import structure
from ensure_gost import ensure
from gostcheck import audit, describe, height_audit
from visualaudit import inspect

DEMO = Path(__file__).resolve().parents[1] / "examples"
EXAMPLES = [(structure, DEMO/(name+".json")) for name in ("structure", "amp", "isolation", "mcu", "pwm")]
EXAMPLES.append((functional, DEMO/"functional/protection.json"))


class DiagramTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def font(self):
        try:
            return ensure(offline=True)
        except (ValueError, OSError) as exc:
            self.skipTest(str(exc))

    def test_bad_font_and_busy_artwork(self):
        for module, data in (EXAMPLES[0], EXAMPLES[-1]):
            with self.subTest(data=data):
                out = self.root/"one.svg"
                with patch.dict(os.environ, ESKD_GOST_FONT="bad.ttf"), self.assertRaises(ValueError):
                    module.build(data, out, print_svg=True)
                self.assertFalse(out.exists())
                busy = self.root/"one-print.svg"
                busy.write_bytes(b"reserved")
                with self.assertRaises(FileExistsError):
                    module.build(data, out, print_svg=True)
                self.assertFalse(out.exists())
                self.assertEqual(busy.read_bytes(), b"reserved")
                busy.unlink()

    def test_font_without_inkscape(self):
        font = self.font()
        for module, data in (EXAMPLES[0], EXAMPLES[-1]):
            with self.subTest(data=data), patch("subprocess.run", side_effect=AssertionError):
                out = self.root/(data.stem+".svg")
                with patch.dict(os.environ, ESKD_GOST_FONT="bad.ttf"):
                    module.build(data, out, font=font, print_svg=True)
                artwork = out.with_name(out.stem+"-print.svg")
                self.assertIn('font-family="osifont"', out.read_text(encoding="utf-8"))
                self.assertEqual({e.get("font-family") for e in ET.parse(artwork).findall(".//{*}text")},
                                 {"GOST 2.304-81"})

    @unittest.skipUnless(shutil.which("inkscape"), "Нет Inkscape")
    def test_printed_examples(self):
        font = self.font()
        info = describe(font)
        for module, data in EXAMPLES:
            with self.subTest(data=data):
                out = self.root/(data.stem+".svg")
                pdf = out.with_suffix(".pdf")
                with patch.dict(os.environ, ESKD_GOST_FONT=""), patch("ensure_gost.ensure", return_value=font):
                    module.build(data, out, pdf, print_svg=True)
                self.assertTrue(out.with_name(out.stem+"-print.svg").is_file())
                self.assertEqual(list(audit(pdf, info)), [])
                self.assertEqual(list(height_audit(pdf, font)), [])
                with fitz.open(pdf) as doc:
                    self.assertEqual(len(doc), 1)
                    self.assertEqual(inspect(doc[0], frame=True, layers=True)[1], [])


if __name__ == "__main__":
    unittest.main()
