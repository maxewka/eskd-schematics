"""Шрифт выпуска, метрики, целостность и самостоятельная печать ТЭ4."""
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import pymupdf as fitz
from fontTools.ttLib import TTFont
from drawing_print import PrintCircuit, centred_span, check_print, print_settings
from ensure_gost import DIGEST, ensure
from printfont import check_face

ROOT = Path(__file__).resolve().parents[1]


class DrawingPrintTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.project = self.folder/"шрифт.ttf"
        self.font = ensure()

    def test_centred_title_block(self):
        from pe3pdf import Lettering
        font = Lettering(self.font)
        sheet = PrintCircuit("A3",font)
        # 19 wide letters fit the organization cell only at the smallest size.
        name = "Ш"*19
        self.assertEqual(sheet.fit(name,46,3.5),2.5)
        self.assertGreater(centred_span(font,name,3.5),46)
        self.assertLess(centred_span(font,name,2.5),46)
        with self.assertRaisesRegex(ValueError,"Не помещается"):
            sheet.fit("Ш"*30,46,3.5)
        # Overhang on one side increases the width needed about a centred anchor.
        left,_,right,_ = font.bounds("Т",3.5)
        self.assertGreater(centred_span(font,"Т",3.5),right-left)

    def test_selected_project_font_and_checksum(self):
        with TTFont(self.font) as ttf:
            ttf["head"].fontRevision += 1
            ttf.save(self.project)
        with patch.dict(os.environ, ESKD_GOST_FONT=str(self.project)):
            with self.assertWarnsRegex(UserWarning, "ГОСТ 2.304"):
                path, settings = print_settings()
            self.assertEqual(path,self.project)
            self.assertEqual(settings["print_font_sha256"],sha256(path.read_bytes()).hexdigest())
            self.assertIn("вручную",settings["print_font_warning"])
            self.assertNotIn("print_font_warning",print_settings(self.font)[1])
        self.project.write_bytes(self.font.read_bytes())
        with fitz.open() as doc, self.assertRaisesRegex(ValueError,"изменился"):
            check_print(doc,path,settings)

    def test_missing_cyrillic_and_embedding_rights(self):
        with TTFont(self.font) as ttf:
            ttf["OS/2"].fsType = 2
            ttf.save(self.project)
            with self.assertRaisesRegex(ValueError,"встраиванием"):
                print_settings(self.project)
            ttf["OS/2"].fsType = 0
            for table in ttf["cmap"].tables:
                if table.isUnicode():
                    table.cmap.pop(ord("з"),None)
            ttf.save(self.project)
        with self.assertRaisesRegex(ValueError,"набора"):
            print_settings(self.project)

    def test_standalone_wiring_cli(self):
        out = self.folder/"ТЭ4.pdf"
        command = [sys.executable,"-B",str(ROOT/"scripts/wiring.py"),str(ROOT/"examples/wiring.csv"),
                   str(out),"--name","Блок","--code","ПРИМЕР ТЭ4","--version","1"]
        # The default selected by the command must agree with the verified file.
        env = dict(os.environ, ESKD_GOST_FONT=str(self.font))
        subprocess.run(command, env=env, check=True, capture_output=True)
        with fitz.open(out) as doc:
            path, settings = print_settings(self.font)
            self.assertEqual(settings["print_font_sha256"],DIGEST)
            check_face(doc,settings["print_font"]["postscript"])
            check_print(doc,path,settings)
            with self.assertRaisesRegex(ValueError,"вне ряда"):
                check_print(doc,path,dict(settings,print_font=dict(settings["print_font"],cap_ratio=.4)))
        out.unlink()
        env["ESKD_GOST_FONT"] = str(self.folder/"нет.ttf")
        self.assertNotEqual(subprocess.run(command, env=env, capture_output=True).returncode,0)
        self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
