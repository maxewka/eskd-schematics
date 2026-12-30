"""Release gates for the standalone installation and commissioning manual."""
from copy import deepcopy
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from docx import Document
import pymupdf as fitz

import instruction as im
from instruction_content import HEADINGS
from instruction_print import MM, Page
from shopdata import load, write_json

EX=Path(__file__).resolve().parents[1]/"examples"
SOURCE=EX/"installation"
CABLE=EX/"interconnect/cable"


class ManualTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data,cls.m=im.read_inputs(SOURCE,CABLE)

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.out=self.root/"output"

    def change(self,path,value):
        m=deepcopy(self.m)
        branch=m
        for key in path.split(".")[:-1]:
            branch=branch[key]
        branch[path.split(".")[-1]]=value
        return m

    def issues(self,cases):
        for path,value,code in cases:
            with self.subTest(path=path,value=value):
                res=im.assess(self.data,self.change(path,value))
                self.assertIn(code,[e["code"] for e in res["issues"]])
                self.assertFalse(res["ok"])

    def test_purpose_people_and_applicability(self):
        self.issues([
          ("profile","Разрешено в производство","IM_BINDING"),
          ("edition","ГОСТ 2.610-2006","IM_BINDING"),
          ("separate_crew",False,"IM_PERSONNEL"),
          ("separate_reason","","IM_RATIONALE"),
          ("crew.reviewer","оператор","IM_CREW"),
          ("environment.other_sources",True,"IM_ENERGY"),
          ("environment.location","за пределами помещения","IM_SITE"),
          ("operation.run_in","обкатка в течение 10 ч","IM_PROFILE"),
          ("operation.adjustment","настройка по прибору","IM_PROFILE")])

    def test_basis_and_revisions(self):
        self.issues([
          ("revision","2","IM_VE"),
          ("assembly","ПРИМЕР.012 ред. 1","IM_BINDING"),
          ("site","ЩИТ.001 ред. 1","IM_BINDING"),
          ("sensor","ЩИТ.001 ред. 1","IM_BINDING"),
          ("ve.diagram","ПРИМЕР.020Э5 ред. 2","IM_VE"),
          ("ve.mount","ПРИМЕР.020МЧ ред. 2","IM_E5"),
          ("ve.passport","ПРИМЕР.020ПС ред. 2","IM_SOURCE"),
          ("ve.hardware","КАТ.020 ред. 2","IM_TOOL_SOURCE"),
          ("tester.basis","МП.021 ред. 1","IM_SOURCE")])

    def test_fastening_and_force_limits(self):
        self.issues([
          ("tightening.nuts.sequence",[1,3,2,4],"IM_SEQUENCE"),
          ("tightening.clips.sequence",[2,1],"IM_SEQUENCE"),
          ("tightening.nuts.thread","М4×0,7-6g","IM_FASTENER"),
          ("tightening.nuts.set_Nm",.89,"IM_TORQUE"),
          ("tightening.nuts.range_Nm",[.79,1],"IM_TOOL_RANGE"),
          ("tightening.nuts.tool","КТ-8","IM_KEY"),
          ("tightening.clips.set_Nm",.301,"IM_TORQUE"),
          ("tightening.clips.part","СК-9","IM_FASTENER")])
        self.assertTrue(im.assess(self.data,self.change("tightening.nuts.set_Nm",.88))["ok"])

    def test_independent_testing_limits(self):
        self.issues([
          ("contacts.external_voltage",True,"IM_SIGNAL"),
          ("contacts.normal","замкнуты","IM_SIGNAL"),
          ("tester.voltage_max_V",5,"IM_TEST"),
          ("tester.current_max_mA",2,"IM_TEST"),
          ("tester.open_lower_Mohm",1,"IM_OHM"),
          ("tester.closed_error_ohm",1,"IM_OHM"),
          ("operation.all_on_s",[1.5,1.6],"IM_TIMER"),
          ("operation.step_s",[.9,1.5],"IM_HOLD")])

    def test_malformed_manual_stops(self):
        for path,value in (("separate_crew",1),("separate_reason",[]),("crew",{}),
                           ("ve.passport","ПРИМЕР.020ПС"),("ve.testing",self.m["ve"]["assignment"]),
                           ("operation.start_mark","СТОП"),("operation.stop_mark","«СТОП»"),
                           ("tightening.nuts.sequence",[1,4,3,1]),("tester.current_max_mA",True),
                           ("operation.timer_error_s",0),("environment.humidity_percent",[70,30])):
            with self.subTest(path=path),self.assertRaises(ValueError):
                im.assess(self.data,self.change(path,value))

    def test_cross_document_gate_before_print(self):
        for name,path,value in (("external",("lines",1,"sensor"),"XS1:4"),
                                ("panel",("rear_wall",),[200,0]),
                                ("instruction",("crew","performer"),"оператор")):
            src=self.root/name
            shutil.copytree(SOURCE,src)
            filename=src/(name+".json")
            obj=load(filename)
            branch=obj
            for key in path[:-1]:
                branch=branch[key]
            branch[path[-1]]=value
            filename.unlink()
            write_json(filename,obj)
            with self.subTest(name=name):
                report=im.build(src,self.root/(name+"-out"),cable=CABLE)
                self.assertFalse(report["ok"])
                self.assertEqual(set(report["sha256"]),{"REVIEW.md"})
                self.assertEqual(report["form_rows"],0)

    def test_survey_is_separate_and_never_populates_the_form(self):
        filename=SOURCE/"observations.json"
        report=im.build(SOURCE,self.out,cable=CABLE,check_only=True,measured=filename)
        self.assertTrue(report["ok"])
        self.assertEqual(len(report["input_sha256"]),14)
        self.assertEqual(report["panel_check"]["dimensions"],24)
        self.assertNotIn("Имитатор КИМ",(self.out/"protocol.csv").read_text())
        obj=load(filename)
        obj["wall"]=[209.9,.2]
        changed=self.root/"measured.json"
        write_json(changed,obj)
        v=im.build(SOURCE,self.root/"changed",cable=CABLE,measured=changed)
        self.assertFalse(v["ok"])
        self.assertEqual("FIELD_UNCERTAIN",v["issues"][0]["code"])

    def test_drift_between_check_and_export(self):
        src=self.root/"source"
        shutil.copytree(SOURCE,src)
        path=src/"instruction.json"
        def edit(*args):
            path.write_text(path.read_text(encoding="utf-8")+"\n",encoding="utf-8")
        with patch("instruction.blank",side_effect=edit),self.assertRaisesRegex(ValueError,"изменились"):
            im.build(src,self.out,cable=CABLE,check_only=True)
        self.assertFalse(self.out.exists())

    def test_steps_and_real_addresses(self):
        v=im.assess(self.data,self.m)
        pages,tables,groups=im.prepare(self.data,self.m,v)
        text=" ".join(b.text for _,items in pages for b in items)
        self.assertNotIn("Введение",text)
        self.assertEqual([b.text for _,items in pages for b in items if b.role=="heading"],
                         [f"{i}  "+t for i,t in enumerate(HEADINGS,1)])
        self.assertEqual([r[1] for r in tables[4].rows[1:]],["1","4","2","3"])
        self.assertIn(("А","XP1:2","XS5:2","XP4:1","XS1:1","белая"),tables[3].rows)
        self.assertIn("У XP4 ключ слева, у XS1 «ВЫХОД» — справа",text)
        self.assertIn("У XS5 ключ сверху, у XP1 «ВХОД» — сверху",text)
        self.assertEqual((v["full_pairs"],v["field_pairs"]),(36,28))
        self.assertTrue(all(x.clause in v["clauses"] for x in im.numbered(groups).values()))

    def test_final_pdf_and_editable_text(self):
        sheets=[]
        verify=Page.verify
        def track(sheet,page):
            sheets.append(sheet)
            return verify(sheet,page)
        with patch.object(Page,"verify",track):
            result=im.build(SOURCE,self.out,cable=CABLE)
        self.assertTrue(result["ok"])
        pdf=result["printing"]
        self.assertEqual((len(pdf["pages"]),len(pdf["form"])),(7,8))
        self.assertEqual(sum(f["empty"] for f in pdf["form"]),2*result["form_rows"])
        self.assertEqual(set(result["sha256"]),{"IM.pdf","IM.docx","protocol.csv","protocol.pdf","REVIEW.md"})
        doc=Document(self.out/"IM.docx")
        self.assertIn("Для производства не применять",doc.sections[0].header.paragraphs[0].text)
        self.assertEqual(len(doc.tables),6)
        with fitz.open(self.out/"IM.pdf") as book:
            self.assertEqual(len(book.get_toc()),10)
            book[1].draw_rect(fitz.Rect(25,18,150,33)*(1/MM),color=None,fill=(1,1,1))
            with self.assertRaises(ValueError):
                sheets[1].verify(book[1])
        with fitz.open(self.out/"protocol.pdf") as form:
            x,y,a,b=sheets[7].blank[0]
            box=fitz.Rect(x+1,y+1,a-1,b-1)*(1/MM)
            form[0].draw_rect(box,color=None,fill=(0,0,0))
            with self.assertRaises(ValueError):
                sheets[7].verify(form[0])


if __name__=="__main__":
    unittest.main()
