"""Independent component, drill, revision and printed sheet consistency checks."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest

import pymupdf as fitz
import drawing_set as ds
from fontpaths import osifont_paths
from printfont import check_face

EX=Path(__file__).resolve().parents[1]/"examples"
BOARD=EX/"pcb/board.kicad_pcb"
PLAN=EX/"pcba/assembly.json"
OPTS=dict(code="ПРИМЕР.001",version="1",bom=EX/"mounting/bom.csv",fit=EX/"mounting/fit.json")


class SetTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.out=self.root/"new"

    def test_strict(self):
        with self.assertRaisesRegex(ValueError,"R2"):
            ds.build(BOARD,PLAN,self.out,**OPTS,strict=True)
        self.assertFalse(self.out.exists())

    def test_separate(self):
        with self.assertRaisesRegex(ValueError,"обозначения"):
            ds.build(BOARD,PLAN,self.out,code="ПРИМЕР СБ")
        self.out.mkdir()
        with self.assertRaises(FileExistsError):
            ds.build(BOARD,PLAN,self.out,**OPTS)

    def test_revision(self):
        config=json.loads(PLAN.read_text(encoding="utf-8"))
        config["board_revision"]="B"
        path=self.root/"wrong.json"
        path.write_text(json.dumps(config),encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"Ожидается плата «B»"):
            ds.build(BOARD,path,self.out,**OPTS)
        self.assertFalse(self.out.exists())

    @unittest.skipUnless(shutil.which("inkscape"),"Inkscape")
    @unittest.skipUnless(any(p.is_file() for p in osifont_paths()),"OSIFont")
    def test_explicit_draft(self):
        with self.assertWarnsRegex(UserWarning,"черновика"):
            report=ds.build(BOARD,PLAN,self.out,**OPTS,draft_osifont=True,print_svg=True)
        self.assertTrue(report["draft_osifont"])
        self.assertIn("osifont",report["print_font"]["postscript"].lower())
        self.assertIn("PCBA/SB-print.svg",report["sha256"])
        self.assertIn("PCB/PCB-print.svg",report["sha256"])
        with fitz.open(self.out/"Review.pdf") as doc:
            check_face(doc,report["print_font"]["postscript"])

    @unittest.skipUnless(shutil.which("inkscape"),"Inkscape")
    def test_roundtrip(self):
        report=ds.build(BOARD,PLAN,self.out,**OPTS)
        self.assertEqual(report["matched"],dict(positions=7,keys=4,footprint_holes=8,vias=2))
        self.assertEqual(report["issues"][0]["code"],"dnp_paste")
        with fitz.open(self.out/"Review.pdf") as doc:
            self.assertEqual([x[-1] for x in doc.get_toc()],[1,2])
            self.assertFalse(report["draft_osifont"])
            check_face(doc,report["print_font"]["postscript"])
        args=[json.loads((self.out/f).read_text(encoding="utf-8"))
              for f in ["PCB/checks.json","PCBA/checks.json","Mount/mount.json"]]
        for name,old,new in [("PCBA/positions.csv",",110.0,100.0,",",110.1,100.0,"),
                             ("Mount/placements.csv",",THR,1,",",THT,1,"),
                             ("PCB/holes.csv",",NPTH,",",PTH,"),
                             ("Mount/pads.csv",",LED_K,",",LED_A,")]:
            p=self.out/name
            content=p.read_bytes()
            self.assertIn(old.encode(),content)
            p.write_bytes(content.replace(old.encode(),new.encode(),1))
            with self.subTest(name=name),self.assertRaises(ValueError):
                ds.compare(self.out,*args)
            p.write_bytes(content)
        for key in ("print_font_sha256","print_font","draft_osifont"):
            self.assertEqual(args[0][key],report[key])
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,"шрифт"):
                ds.compare(self.out,dict(args[0],**{key:"wrong"}),*args[1:])
        args[0]["input_sha256"]="wrong"
        with self.assertRaisesRegex(ValueError,"исходные"):
            ds.compare(self.out,*args)


if __name__=="__main__":
    unittest.main()
