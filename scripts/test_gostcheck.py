import os
import unittest
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
from fontpaths import drawing_font
from gostcheck import suspect, verify_metrics


class FontTests(unittest.TestCase):
    def test_words(self):
        self.assertEqual(suspect("РеЗистор Тран3истор раZъём реzистор"),
                         ["РеЗистор", "Тран3истор", "раZъём", "реzистор"])
        self.assertFalse(suspect("Резистор Транзистор Затвор Э3 ПЭ3 Z1 IRFZ44N"))

    def test_sentence_and_initial(self):
        self.assertEqual(suspect("Драйвер Затвора, 3атвор и Zаземление."),
                         ["Драйвер Затвора","3атвор","Zаземление"])
        self.assertFalse(suspect("Драйвер затвора. ZIP, ПЭ3, Э3, 3мм, 1N4148, Заземление"))

    def test_metrics(self):
        heights = dict(zip("озЗ3", [2.5, 2.5, 3.5, 3.5]))
        verify_metrics({"height_mm_at_3_5": heights})
        for z in (0, 3.0, 3.5):
            with self.assertRaises(ValueError):
                verify_metrics({"height_mm_at_3_5": dict(heights, з=z)})

    def test_setting(self):
        with TemporaryDirectory() as tmp:
            font = Path(tmp)/"drawing.ttf"
            with patch.dict(os.environ, ESKD_GOST_FONT=str(font)):
                with self.assertRaises(ValueError):
                    drawing_font()
                font.touch()
                self.assertEqual(drawing_font(),font)
                self.assertEqual(drawing_font(Path("other.ttf")),Path("other.ttf"))
