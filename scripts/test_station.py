"""One cable per installation. Distinguish local addresses and site identities."""
from copy import deepcopy
from pathlib import Path
import shutil
import tempfile
import unittest

import pymupdf as fitz

from drawing_print import print_settings
from shopproof import Lettering,MM
from station import read_inputs,assess,build
from stationprint import General,Location

ROOT=Path(__file__).resolve().parents[1]/"examples"
SOURCE=ROOT/"station"
UNIT=ROOT/"installation"
CABLE=ROOT/"interconnect/cable"


class StationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=read_inputs(SOURCE,UNIT,CABLE)

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.out=self.root/"output"
        self.src=self.root/"source"
        shutil.copytree(SOURCE,self.src)
        self.links=self.src/"links.csv"

    def test_order_and_kit_do_not_depend_on_file_order(self):
        data=deepcopy(self.data)
        data[-1]["columns"].reverse()
        v=assess(*data)
        self.assertTrue(v["ok"])
        self.assertEqual(v["order_back"],["Пост 2","Пост 1"])
        self.assertEqual(len(v["links"]),6)
        self.assertEqual(len(v["input_sha256"]),14)
        self.assertEqual(v["spans"][0]["x_rear"],118)
        self.assertAlmostEqual(v["spans"][0]["x_rear_dev"],.8)
        self.assertEqual(v["spans"][0]["sensor_y"],88)
        self.assertEqual({r["code"]:r["count"] for r in v["needed"]},
                         {"ПРИМЕР.012":1,"Ш-4":8,"ГМ-4":8,"СК-6":4})
        self.assertEqual({r[13] for r in v["links"]},{"201","203","204"})
        self.assertEqual(len({r[14] for r in v["links"]}),6)

    def test_cable_need_at_all_delivery_boundaries(self):
        original=self.links.read_text()
        for delivery,count in (("С комплексом",0),("При монтаже",2)):
            self.links.write_text(original.replace("С комплексом",delivery).replace("При монтаже",delivery))
            data=read_inputs(self.src,UNIT,CABLE)
            for rec in data[-1]["columns"]:
                rec["supply"]=delivery
            v=assess(*data)
            self.assertTrue(v["ok"])
            self.assertEqual(sum(it["count"] for it in v["needed"] if it["code"]=="ПРИМЕР.012"),count)

    def test_one_missing_or_foreign_record_stops_both_sheets(self):
        original=self.links.read_text()
        for i,value in enumerate((original.replace(",A2,",",A4,",1),original.replace(",201,201,",",201,211,",1),
                                  original.replace(",XS5:2,",",XS5:1,",1),original.replace("При монтаже","С комплексом",1),
                                  original.replace(",ПРИМЕР.012,2,",",ПРИМЕР.012,1,",1),
                                  "\n".join(original.splitlines()[:-1]))):
            with self.subTest(case=i):
                self.links.write_text(value)
                folder=self.root/str(i)
                v=build(self.src,folder,unit=UNIT,cable=CABLE)
                self.assertFalse(v["ok"])
                self.assertFalse(v["links"])
                self.assertEqual({f.name for f in folder.iterdir()},{"checks.json","REVIEW.md"})

    def test_no_aliases_or_duplicate_termination(self):
        for path,val in ((("columns",0,"sensor"),"A4"),(("columns",0,"sensor"),"А2"),
                         (("columns",1,"cable_no"),"1"),(("columns",0,"circuits","А"),"211"),
                         (("drawing_view",),"спереди"),(("site_parts",0,"count"),True)):
            data=deepcopy(self.data)
            rec=data[-1]
            for k in path[:-1]:
                rec=rec[k]
            rec[path[-1]]=val
            with self.subTest(path=path),self.assertRaises(ValueError):
                assess(*data)
        self.links.write_text(self.links.read_text()+self.links.read_text().splitlines()[1]+"\n")
        with self.assertRaisesRegex(ValueError,"Повтор жилы"):
            build(self.src,self.out,unit=UNIT,cable=CABLE)
        self.assertFalse(self.out.exists())

    def test_overlap_or_incomplete_kit(self):
        for field,value,code in ((("columns",1,"x"),[280,.4],"SITE_COLUMNS"),(("columns",0,"y"),[385,.3],"SITE_B"),
                                 (("columns",0,"x"),[87,.3],"SITE_L"),(("site_parts",2,"count"),3,"SITE_HARDWARE"),
                                 (("size",2),[212,1],"SITE_REAR"),(("unit",),"ПРИМЕР.020 ред. 2","SITE_EDITION")):
            data=deepcopy(self.data)
            rec=data[-1]
            for k in field[:-1]:
                rec=rec[k]
            rec[field[-1]]=value
            with self.subTest(field=field):
                self.assertIn(code,[m["code"] for m in assess(*data)["issues"]])

    def test_no_print_if_tag_or_station_outside(self):
        data=deepcopy(self.data)
        data[-1]["columns"][0]["y"]=[462,.3]
        font=Lettering(print_settings()[0])
        with self.assertRaisesRegex(ValueError,"Название поста"):
            Location(data,assess(*data),font)
        with self.assertRaisesRegex(ValueError,"Нет зазора"):
            Location(self.data,assess(*self.data),font).inlet(75,90,220,32,28,60,35,38,28,self.data[5])

    def test_printed_cable_and_facing_proof(self):
        report=build(SOURCE,self.out,unit=UNIT,cable=CABLE,print_svg=True)
        self.assertTrue(report["ok"])
        font=Lettering(print_settings()[0])
        for stem,builder,areas in (
            ("E6",General,[(71,100,84,108),(374,211,412,222),(135,51,149,58)]),
            ("E7",Location,[(72,123,84,129),(340,153,375,163),(79,215,97,228)])):
            self.assertIn(stem+"-print.svg",report["sha256"])
            sheet=builder(self.data,report,font)
            for box in areas:
                with self.subTest(stem=stem,box=box),fitz.open(self.out/(stem+".pdf")) as doc:
                    page=doc[0]
                    page.draw_rect(fitz.Rect(box)*(1/MM),color=None,fill=(1,1,1),overlay=True)
                    with self.assertRaises(ValueError):
                        sheet.verify_ink(page)


if __name__=="__main__":
    unittest.main()
