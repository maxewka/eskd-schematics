"""Issue gates for the two-sheet mounting case and its separately supplied parts."""
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import pymupdf as fitz

from drawing_print import print_settings
from installation import inputs, assess, build
from installprint import Mount, Route
from shopdata import load, write_json
from shopproof import Lettering, MM

EX=Path(__file__).resolve().parents[1]/"examples"
SOURCE=EX/"installation"
CABLE=EX/"interconnect/cable"


class InstallationTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.out=self.root/"output"
        self.src=self.root/"source"
        shutil.copytree(SOURCE,self.src)
        self.parts=self.src/"provision.csv"

    def change(self,filename,key,value):
        file=self.src/(filename+".json")
        d=load(file)
        d[key]=value
        file.unlink()
        write_json(file,d)

    def test_supply_not_an_order(self):
        result=build(self.src,self.out,cable=CABLE,check_only=True,measured=self.src/"observations.json")
        self.assertTrue(result["ok"])
        self.assertTrue(result["observations"]["source"].startswith("Учебный"))
        self.assertEqual(len(result["input_sha256"]),12)
        self.assertEqual(set(result["sha256"]),{"REVIEW.md","field.csv","margins.csv","needed.csv"})
        self.assertNotIn("Индикатор щитовой",(self.out/"needed.csv").read_text())
        self.assertIn("Кабель датчика",(self.out/"needed.csv").read_text())

    def test_supply_drift(self):
        original=self.parts.read_text()
        for i,edited in enumerate((original.replace(",4,Нет,",",3,Нет,",1),
                                   original.replace(",Ш-4,",",Ш-5,"),
                                   original.replace(",Нет,",",Да,",1),
                                   original.replace("КАТ.020 ред. 1","КАТ.020 ред. 2"),
                                   "\n".join(original.splitlines()[:-1]))):
            self.parts.write_text(edited)
            out=self.root/str(i)
            with self.subTest(case=i):
                report=build(self.src,out,cable=CABLE)
                self.assertFalse(report["ok"])
                self.assertEqual(set(report["sha256"]),{"margins.csv","REVIEW.md"})
        self.parts.write_text(original)
        self.change("unit","fixings_included",True)
        self.assertEqual(len(assess(*inputs(self.src,CABLE))["issues"]),2)

    def test_impossible_service_blocks_issue(self):
        self.change("panel","rear_wall",[200,0])
        report=build(self.src,self.out,cable=CABLE)
        self.assertEqual([x["at"] for x in report["issues"]],["Снятие сверху","Снятие снизу"])
        self.assertFalse((self.out/"MC.pdf").exists())
        self.assertIn("Печать остановлена",(self.out/"REVIEW.md").read_text())

    def test_wrong_input_revision(self):
        self.change("routing","revision","1")
        with self.assertRaisesRegex(ValueError,"Несогласованная"):
            build(self.src,self.out,cable=CABLE,check_only=True)
        self.assertFalse(self.out.exists())

    def test_outside_template_and_stale_input(self):
        self.change("routing","radius",[54,.5])
        with self.assertRaisesRegex(ValueError,"шаблона"):
            data=inputs(self.src,CABLE)
            Mount(data,assess(*data),Lettering(print_settings()[0]))
        self.change("routing","radius",[40,1])
        def edit(*args):
            self.parts.write_text(self.parts.read_text()+"\n")
        with patch("installprint.draw",side_effect=edit),self.assertRaisesRegex(ValueError,"изменились"):
            build(self.src,self.out,cable=CABLE)
        self.assertFalse(self.out.exists())

    def test_sheet_integrity(self):
        report=build(self.src,self.out,cable=CABLE,print_svg=True)
        self.assertTrue(report["ok"])
        self.assertEqual(len(report["drawing"]["pages"]),2)
        for k in ("1","2"):
            for tail in (".svg","-print.svg"):
                self.assertTrue((self.out/("MC-"+k+tail)).exists())
        data=inputs(self.src,CABLE)
        font=Lettering(print_settings()[0])
        path=self.out/"MC.pdf"
        for index,box in ((0,(226,146,238,158)),(1,(65,60,103,87)),(1,(394,280,405,292)),
                          (1,(297,277,392,292)),(1,(405,283,415,291))):
            with self.subTest(page=index,area=box),fitz.open(path) as doc:
                page=doc[index]
                page.draw_rect(fitz.Rect(box)*(1/MM),color=None,fill=(1,1,1),overlay=True)
                sheet=(Mount,Route)[index](data,report,font)
                with self.assertRaises(ValueError):
                    sheet.verify_ink(page)
        with fitz.open(path) as doc:
            doc.select([1,0])
            with self.assertRaises(ValueError):
                Mount(data,report,font).verify_ink(doc[0])


if __name__=="__main__":
    unittest.main()
