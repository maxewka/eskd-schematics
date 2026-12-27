"""Small print profile regressions. Use python -B scripts/test_printfont.py."""
from collections import Counter
import os
from pathlib import Path
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET

import pymupdf as fitz
from fontTools.ttLib import TTFont
from pe3pdf import FONTS
from printfont import _check, _prepare, render

DEMO = Path(__file__).resolve().parents[1] / "examples/rlc/E3.svg"
FONT = next((p for p in (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"), *FONTS)
             if p.is_file()), None)


class PrintFontTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.svg = self.root / "лист.svg"
        self.copy = self.root / "лист-print.svg"
        self.pdf = self.root / "лист.pdf"

    @unittest.skipUnless(FONT, "Установи DejaVu Sans или OSIFont")
    def test_scale_and_geometry(self):
        ps, counts = _prepare(DEMO, self.copy, FONT)
        before, after = ET.parse(DEMO), ET.parse(self.copy)
        with TTFont(FONT) as f:
            self.assertEqual(ps, f["name"].getDebugName(6))
            self.assertGreater(counts['Э'], 0)
            cap = f["glyf"][f.getBestCmap()[ord("Н")]]
            scale = (cap.yMax - cap.yMin) / f["head"].unitsPerEm
        self.assertEqual(len(list(before.iter())), len(list(after.iter())))
        for orig, clone in zip(before.iter(), after.iter()):
            self.assertEqual((orig.tag, orig.text), (clone.tag, clone.text))
            if orig.tag.endswith("}text"):
                self.assertAlmostEqual(float(orig.get("font-size")) * 1511 / 2048,
                                       float(clone.get("font-size")) * scale, places=5)
                for key in ("font-size", "font-family", "font-style", "font-weight"):
                    orig.attrib.pop(key, None)
                    clone.attrib.pop(key, None)
            self.assertEqual(orig.attrib, clone.attrib)

    @unittest.skipUnless(FONT, "Установи DejaVu Sans или OSIFont")
    def test_missing_glyph_and_unsupported_style(self):
        for bad, msg in [("ПРИМЕР \u0378", "U\\+0378"), ("<tspan>Э3</tspan>", "Circuit")]:
            self.svg.write_text(DEMO.read_text(encoding="utf-8").replace("ПРИМЕР Э3", bad, 1),
                                encoding="utf-8")
            with self.assertRaisesRegex(ValueError, msg):
                render(self.svg, self.pdf, FONT)
            self.assertFalse(self.pdf.exists())
            self.assertFalse(self.copy.exists())

    def test_no_overwrite(self):
        self.copy.write_text("test", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            render(DEMO, self.pdf, self.svg)
        self.assertEqual(self.copy.read_text(encoding="utf-8"), "test")
        self.assertFalse(self.pdf.exists())

    def test_base_font_denied(self):
        with fitz.open() as doc:
            doc.new_page().insert_text((20, 20), "R1")
            doc.save(self.pdf)
        with self.assertRaisesRegex(ValueError, "не встроен"):
            _check(self.pdf, "Helvetica", Counter("R1"))

    @unittest.skipUnless(FONT and shutil.which("inkscape"), "Нужны Inkscape и TTF")
    def test_pdf_round_trip(self):
        self.svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="100mm" '
                            'height="40mm" viewBox="0 0 100 40"><text x="10" y="12" '
                            'font-family="osifont" font-size="4.74388">з З 3 R1</text></svg>',
                            encoding="utf-8")
        before = self.svg.read_bytes()
        config = os.environ.get("FONTCONFIG_FILE")
        self.assertEqual(render(self.svg, self.pdf, FONT), self.copy)
        self.assertEqual(config, os.environ.get("FONTCONFIG_FILE"))
        self.assertEqual(self.svg.read_bytes(), before)
        with TTFont(FONT) as f:
            postscript = f["name"].getDebugName(6)
        _check(self.pdf, postscript, Counter("зЗ3R1"))
        with self.assertRaisesRegex(ValueError, "Подмена"):
            _check(self.pdf, "wrong", Counter("зЗ3R1"))
        with self.assertRaisesRegex(ValueError, "символы"):
            _check(self.pdf, postscript, Counter("з33R1"))


if __name__ == "__main__":
    unittest.main()
