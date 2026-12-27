"""Integration and fault injection for release forms. Only synthetic titles."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest

import pymupdf as fitz
from openpyxl import load_workbook

import bundle
import changes
import pe3pdf
import pe3xlsx
import readback
import release
import retitle


EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'
TTF = next((p for p in pe3pdf.FONTS if p.is_file()), None)


class OutputTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src, self.out = self.root/'src', self.root/'result'
        retitle.build(EXAMPLES/'rlc', EXAMPLES/'title.json', self.src)
        self.cfg = release.read(self.src/'project.json')

    @unittest.skipUnless(TTF and shutil.which("inkscape"), "Нужны Inkscape и OSIFont")
    def test_integration(self):
        original = release.files(self.src)
        count, _ = release.build(self.src, self.out, font=TTF, strict=True)
        self.assertEqual(release.verify_release(self.out), count)
        self.assertEqual(release.files(self.src), original)
        self.assertEqual((self.out/'source/E3.svg').read_bytes(), (self.src/'E3.svg').read_bytes())
        self.assertFalse(list(self.out.rglob("*.ttf")))
        checks = release.read(self.out/'checks.json')
        self.assertEqual(checks["print_font_sha256"], release.digest(TTF))
        self.assertEqual(checks["xlsx_checked"]["positions_by_page"], [33])
        self.assertEqual(checks["sha256"]["PE3.xlsx"], release.digest(self.out/'PE3.xlsx'))
        for form in ('E3','PE3'):
            with fitz.open(self.out/(form+'.pdf')) as doc:
                for key in ('name','organization','code','version'):
                    with self.subTest(form=form,key=key), self.assertRaises(ValueError):
                        cfg = dict(self.cfg)
                        cfg[key] = "УЧ.02 Э3" if key=='code' else 'X'
                        readback.check_pdf_stamp(doc[0], form, cfg)
                with self.assertRaises(ValueError):
                    cfg = dict(self.cfg, stamp={"checker":"Автор А.","developer":"Эксперт Б."})
                    readback.check_pdf_stamp(doc[0], form, cfg)
        repeat = self.root/'repeat'
        release.build(self.out/'source', repeat, strict=True)
        self.assertFalse(changes.compare(self.out, repeat)["topology_changed"])
        (self.out/'E3-print.svg').unlink()
        with self.assertRaises(ValueError):
            release.verify_release(self.out)

    @unittest.skipUnless(TTF and shutil.which("inkscape"), "Нужны Inkscape и OSIFont")
    def test_independent_list_in_release(self):
        from pdfcheck import read_version
        cfg = dict(self.cfg, pe3_code="УЧ.01.00.000-02.ПЭ3", pe3_version="3", compact=False)
        (self.src/"project.json").write_text(json.dumps(cfg), encoding="utf-8")
        count, _ = release.build(self.src, self.out, font=TTF, strict=True)
        self.assertEqual(release.verify_release(self.out), count)
        checks = release.read(self.out/"checks.json")
        self.assertEqual((checks["pe3_code"], checks["pe3_version"]), (cfg["pe3_code"], "3"))
        self.assertGreater(checks["pages_PE3"], 1)
        with fitz.open(self.out/"Review.pdf") as doc:
            self.assertEqual(doc.get_toc(), [[1, cfg["code"], 1], [1, cfg["pe3_code"], 2]])
            self.assertEqual(read_version(doc[0], "E3"), cfg["version"])
            for i in range(1, len(doc)):
                self.assertEqual(read_version(doc[i], "PE3", i == 1), cfg["pe3_version"])
                self.assertTrue(doc[i].search_for(cfg["pe3_code"]))
                # Another designation ending in the expected text must not pass.
                with self.assertRaisesRegex(ValueError, "графе 2"):
                    bundle.check_list_code(doc[i], i == 1, "000-02.ПЭ3", electronic=True)
        readback.check_workbook(self.out/"PE3.xlsx", dict(cfg, version="3"), checks["pages_PE3"], TTF)
        self.assertIn(cfg["pe3_code"], (self.out/"report.md").read_text(encoding="utf-8"))

    def test_bad_list_identity_stops_before_export(self):
        for key, value in [("pe3_code", "X ППЭ3"), ("pe3_code", "X ПЭ3.1"),
                           ("pe3_version", ""), ("pe3_version", False)]:
            cfg = {**self.cfg, key:value}
            (self.src/"project.json").write_text(json.dumps(cfg), encoding="utf-8")
            with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, key):
                bundle.build(self.src, self.out, inkscape="must-not-run")
            self.assertFalse(self.out.exists())

    @unittest.skipUnless(TTF and shutil.which("inkscape"), "Нужны Inkscape и OSIFont")
    def test_rotated_code(self):
        src = self.src/'E3.svg'
        src.write_text(src.read_text(encoding="utf-8").replace(self.cfg["code"],"ДРУГОЙ Э3",1), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "верхнее обозначение"):
            bundle.build(self.src, self.out)
        self.assertFalse(self.out.exists())

    def test_swapped_labels_without_native_export(self):
        p = self.src/'native.json'
        data = release.read(p)
        data["parts"]["J1"]["contact_aliases"]={"1":{"net":"/IN","text":"Сигнал А"}}
        p.write_text(json.dumps(data),encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"Конт."):
            bundle.build(self.src,self.out)
        self.assertFalse(self.out.exists())

    @unittest.skipUnless(TTF, "Нужен OSIFont")
    def test_multipage_xlsx(self):
        path = self.root/'test.xlsx'
        cfg = self.cfg
        cfg["name"] = "Измерительный модуль\nПлата RLC"
        n, _ = pe3xlsx.generate(self.src/'PE3.csv', path, cfg['name'],
                                 code=cfg["code"][:-2]+"ПЭ3", version=cfg["version"],
                                 organization=cfg['organization'], stamp=cfg['stamp'])
        self.assertGreater(n,1)
        readback.check_workbook(path,cfg,n,TTF)
        for index, value in [(0,"Плата RLC"),(0,"Эксперт Б."),(-1,cfg["version"])]:
            with self.subTest(index=index,value=value):
                book=load_workbook(path)
                page=book.worksheets[index]
                c=next(c for row in page for c in row if c.value==value)
                c.value="Неверно"
                book.save(self.root/'err.xlsx')
                book.close()
                with self.assertRaises(ValueError):
                    readback.check_workbook(self.root/'err.xlsx',cfg,n,TTF)


if __name__ == "__main__":
    unittest.main()
