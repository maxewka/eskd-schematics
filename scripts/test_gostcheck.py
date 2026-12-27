import os
import unittest
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
from fontpaths import drawing_font
from gostcheck import suspect, verify_metrics, visibility_note


class FontTests(unittest.TestCase):
    def test_search_only_masked_and_partial_text(self):
        import pymupdf as fitz
        for mode,mask,extra,expected in ((0,False,False,None),(2,False,False,None),
                (3,False,False,"0 из 2"),(0,True,False,"0 из 2"),
                (0,True,True,"2 из 4"),(3,False,True,"2 из 4")):
            with self.subTest(mode=mode,mask=mask,extra=extra),fitz.open() as doc:
                page=doc.new_page(width=185,height=120)
                page.insert_text((30,55),"R1",render_mode=mode)
                if mask:
                    page.draw_rect((25,32,63,59),color=None,fill=(1,1,1))
                if extra:
                    page.insert_text((90,55),"R1")
                self.assertIn("R1",page.get_text())
                note=visibility_note(page)
                if expected is None:
                    self.assertIsNone(note)
                else:
                    self.assertIn(expected,note)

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
