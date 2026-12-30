"""Cross-check an installation schematic, including hidden contact and shield marks."""
from copy import deepcopy
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import pymupdf as fitz

from drawing_print import print_settings
import e5
from e5print import External
from shopdata import load,write_json
from shopproof import Lettering,MM

EX=Path(__file__).resolve().parents[1]/"examples"
SOURCE=EX/"installation"
CABLE=EX/"interconnect/cable"


class ExternalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=e5.read_inputs(SOURCE,CABLE)

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.out=self.root/"output"

    def test_connections_do_not_follow_grid_or_row_order(self):
        data=deepcopy(self.data)
        data[-1]["lines"].reverse()
        data[6]["wires"].reverse()
        for wire in data[6]["wires"]:
            wire["a"],wire["b"]=wire["b"],wire["a"]
        report=e5.assess(*data)
        self.assertTrue(report["ok"])
        self.assertEqual(len(report["input_sha256"]),12)
        self.assertEqual((report["full_pairs"],report["field_pairs"]),(36,28))
        self.assertEqual([[r[k] for k in e5.COLUMNS] for r in report["lines"]],[
          ["201","А","XP1:2","XS5:2","1","Б","белая","XP4:1","XS1:1"],
          ["203","Б","XP1:1","XS5:1","2","К","красная","XP4:2","XS1:2"],
          ["204","Общий","XP1:3","XS5:3","3","С","синяя","XP4:3","XS1:3"]])

    def test_independent_pins_and_contacts(self):
        for path,value,code in (
            (("terminals",0,"pins","1"),"А","E5_END"),
            (("terminals",0,"contact"),"гнездо","E5_END"),
            (("terminals",0,"pins","4"),"Общий","E5_SPARE"),
            (("terminals",1,"screen"),"изолировать","E5_SCREEN"),
            (("terminals",1,"mate"),"XS5","E5_END"),
            (("terminals",0,"basis"),"ПРИМЕР.020Э3 ред. 2","E5_END"),
            (("stock","colors","2"),"С","E5_STOCK"),
            (("stock","legend","З"),"жёлтая","E5_STOCK"),
            (("stock","section"),.5,"E5_STOCK"),
            (("screen_policy","signal_common"),True,"E5_BOND"),
            (("screen_policy","protective_conductor"),True,"E5_BOND"),
            (("screen_policy","bond"),"XS5","E5_BOND"),
            (("lines",1,"unit"),"XP1:4","E5_FREE"),
            (("lines",0,"name"),"A","E5_SIGNAL"),
            (("service","external_voltage"),True,"E5_MODE"),
            (("service","poll_max_mA"),10,"E5_MODE"),
            (("revision",),"2","E5_VERSION"),
            (("cable",),"ПРИМЕР.012СБ ред. 1","E5_ASSEMBLY"),
            (("manual",),"ПРИМЕР.020ИМ ред. 2","E5_DOC")):
            data=deepcopy(self.data)
            rec=data[-1]
            for k in path[:-1]:
                rec=rec[k]
            rec[path[-1]]=value
            with self.subTest(path=path):
                v=e5.assess(*data)
                self.assertIn(code,[t["code"] for t in v["issues"]])
                self.assertFalse(v["lines"])

    def test_no_guesses_from_a_similar_connector(self):
        for key,value,code in (("face",[["1","2"],["3","4"]],"MATE_FACE"),
                               ("key","слева","MATE_KEY")):
            data=deepcopy(self.data)
            data[5]["ends"][1][key]=value
            self.assertIn(code,[i["code"] for i in e5.assess(*data)["issues"]])

    def test_malformed_input(self):
        for path,value in ((("terminals",0,"mark"),""),(("lines",0,"number"),"203"),
                           (("lines",0,"number"),"А201"),(("service","external_voltage"),0),
                           (("lines",0,"sensor"),"XP4:1"),(("lines",2,"name"),"=lookup()")):
            data=deepcopy(self.data)
            rec=data[-1]
            for k in path[:-1]:
                rec=rec[k]
            rec[path[-1]]=value
            with self.subTest(path=path),self.assertRaises(ValueError):
                e5.assess(*data)

    def test_swapped_service_contacts_stop_publication(self):
        source=self.root/"source"
        shutil.copytree(SOURCE,source)
        path=source/"external.json"
        e=load(path)
        a,b=e["lines"][:2]
        a["sensor"],b["sensor"]=b["sensor"],a["sensor"]
        path.unlink()
        write_json(path,e)
        v=e5.build(source,self.out,cable=CABLE)
        self.assertEqual([x["code"] for x in v["issues"]],["E5_ADDRESS","E5_ADDRESS"])
        self.assertEqual(sorted(p.name for p in self.out.iterdir()),["REVIEW.md","checks.json"])
        self.assertIn("XS1:1",(self.out/"REVIEW.md").read_text())

    def test_stale_e5_inputs(self):
        src=self.root/"source"
        shutil.copytree(SOURCE,src)
        def edit(*args):
            file=src/"external.json"
            file.write_text(file.read_text()+"\n")
        with patch("e5print.draw",side_effect=edit),self.assertRaisesRegex(ValueError,"изменились"):
            e5.build(src,self.out,cable=CABLE)
        self.assertFalse(self.out.exists())

    def test_missing_contact_key_screen_or_title(self):
        v=e5.build(SOURCE,self.out,cable=CABLE,print_svg=True)
        self.assertTrue(v["ok"])
        self.assertEqual(set(v["sha256"]),{"E5.pdf","E5.svg","E5-print.svg",
                         "connections.csv","special.csv","REVIEW.md"})
        self.assertIn("зелёная",(self.out/"special.csv").read_text())
        font=Lettering(print_settings()[0])
        sheet=External(self.data,v,font)
        for rect in ((142,56,151,58),(265,67,268,75),(207,65,214,68),
                     (278,63,285,69),(148,71,156,80),(119,147,162,154),
                     (328,262,353,269),(323,268,351,273)):
            with self.subTest(area=rect),fitz.open(self.out/"E5.pdf") as doc:
                page=doc[0]
                page.draw_rect(fitz.Rect(rect)*(1/MM),color=None,fill=(1,1,1),overlay=True)
                with self.assertRaises(ValueError):
                    sheet.verify_ink(page)


if __name__=="__main__":
    unittest.main()
