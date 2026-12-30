"""Reconcile synthetic workshop observations in temporary files only."""
import csv
from pathlib import Path
import tempfile
import unittest

import instruction as im
import instruction_record as r
from shopdata import write_csv

EX=Path(__file__).resolve().parents[1]/"examples"
SOURCE=EX/"installation"
CABLE=EX/"interconnect/cable"


class ManualRecords(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data,cls.m=im.read_inputs(SOURCE,CABLE)
        cls.groups=r.plan(data,cls.m)
        cls.points=r.numbered(cls.groups)
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.prepared=Path(tmp.name)/"source"
        cls.check=im.build(SOURCE,cls.prepared,cable=CABLE,check_only=True)
        cls.key=cls.check["source_id"]
        with (cls.prepared/"protocol.csv").open(newline="",encoding="utf-8-sig") as file:
            rows=csv.reader(file,strict=True)
            cls.header=next(rows)
            cls.blank=list(rows)

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.file=self.root/"observed.csv"
        self.out=self.root/"report"

    def read(self,lines):
        write_csv(self.file,self.header,lines)
        return r.reconcile(self.file,self.groups,self.m,self.key)

    def compare(self,key,raw,error=""):
        return r.compare(self.points[key],raw,error,self.m["tester"],key)

    @staticmethod
    def observation(point):
        if not point.unit:
            return [point.state,""]
        if point.low is None:
            v=point.high/2
        elif point.high is None:
            v=point.low+1
        else:
            v=(point.low+point.high)/2
        return [str(v).replace(".",","),"0,01"]

    def sample(self):
        return {row[3]:row[:9]+self.observation(self.points[row[3]])+
                ["ИМИТАЦИЯ-1","КАБЕЛЬ-1","Имитатор","Учебная запись"] for row in self.blank}

    def test_blank_form_cannot_be_a_successful_test(self):
        self.assertEqual(self.header,list(r.RECORD))
        self.assertEqual(self.check["form_rows"],119)
        self.assertEqual(len(self.points),len(self.blank))
        self.assertNotIn("printing",self.check)
        self.assertEqual(set(self.check["sha256"]),{"REVIEW.md","protocol.csv"})
        self.assertTrue(all(row[:3]==[self.key,"ПРИМЕР.020ИМ","1"] and row[9:]==[""]*6 for row in self.blank))
        check=self.read(self.blank)
        self.assertEqual((check["observed"],check["matching"]),(0,0))
        self.assertEqual(len(check["missing"]),119)
        self.assertEqual(check["issues"][0]["code"],"IM_UNCHECKED")

    def test_disconnected_cable_and_contact_truth_table(self):
        rows=[pt for code,pt in self.points.items() if code[0] in "KL"]
        self.assertEqual(len(rows),28)
        self.assertTrue(all("Экран" not in p.where and ":4" not in p.where for p in rows))
        actual={p.where for p in rows if p.unit=="Ом"}
        self.assertEqual(actual,{"XP4:1 – XS5:2","XP4:2 – XS5:1","XP4:3 – XS5:3"})
        active={k:x.high for k,x in self.points.items() if k[0]=="D" and x.unit=="Ом"}
        self.assertEqual(active,{"D04":1,"D07":1,"D08":1,"D09":2,"D11":1})
        expected=[x.state for k,x in self.points.items() if k[0]=="F" and not x.unit and x.state!=r.YES]
        self.assertEqual(expected,list(r.STATES))

    def test_interval_comparisons_and_rounding(self):
        for key,x,uncertainty,want in (
            ("M03","0,72","0,02",r.PASS),("M03",".72","0,02",None),
            ("M03","0.88","0.02",r.PASS),("M03","0.8800001","0.02",r.BORDER),
            ("M03","0.92","0.02",r.BORDER),("M03","0.9200001","0.02",r.FAIL),
            ("M03","0.8","0.03","недостаточная точность"),
            ("D01","≥10","0.1",r.PASS),("D01","1.05","0.1",r.BORDER),
            ("D09","1.9","0.05",r.PASS),("D09","2","0.05",r.BORDER),
            ("F03","А","",r.FAIL),("F07","А","",r.PASS),("F07","Б","",r.FAIL),
            ("P01","нет","",r.FAIL),("D01","OL","0.1",None),("D01","≥2","0.1",None),
            ("D09","≥10","0.05",None),("F03","да","",None),("F03","нет","0.1",None),
            ("D09","1","0",None),("D09","1","",None),("D09","nan","0.1",None)):
            with self.subTest(key=key,x=x,error=uncertainty):
                if want is None:
                    with self.assertRaises(ValueError):
                        self.compare(key,x,uncertainty)
                else:
                    self.assertEqual(self.compare(key,x,uncertainty),want)

    def test_missing_row_and_changed_contact_are_not_inferred(self):
        rows=self.sample()
        rows.pop("K04")
        rows["F10"][9]="А"
        rows["M03"][9:11]=["0,89","0,02"]
        write_csv(self.file,self.header,rows.values())
        v=im.build(SOURCE,self.out,cable=CABLE,records=self.file)
        self.assertFalse(v["ok"])
        self.assertEqual(v["comparison"]["missing"],["K04"])
        self.assertEqual(v["comparison"]["outcomes"]["M03"],r.BORDER)
        self.assertEqual(v["comparison"]["outcomes"]["F10"],r.FAIL)
        self.assertEqual(v["comparison"]["matching"],116)
        self.assertEqual(set(v["sha256"]),{"comparison.csv","REVIEW.md"})

    def test_matching_exercise_keeps_proof_separate(self):
        rows=self.sample()
        write_csv(self.file,self.header,reversed(list(rows.values())))
        check=im.build(SOURCE,self.out,cable=CABLE,records=self.file)
        self.assertTrue(check["ok"])
        self.assertTrue(check["check_only"])
        self.assertEqual(check["source_id"],self.key)
        self.assertIn("records.csv",check["input_sha256"])
        self.assertEqual(check["comparison"]["matching"],len(self.points))
        self.assertNotIn("printing",check)
        self.assertIn("решение о приёмке",(self.out/"REVIEW.md").read_text(encoding="utf-8"))
        self.assertNotIn("ИМИТАЦИЯ-1",(self.out/"checks.json").read_text(encoding="utf-8"))
        with self.assertRaisesRegex(ValueError,"новый каталог"):
            im.build(SOURCE,self.out,cable=CABLE,check_only=True)

    def test_invalid_identity_evidence_and_expected_cells(self):
        for field,value in ((0,"f"*64),(2,"2"),(3,"X77"),(3,"P01"),(5,"Другое место"),
                            (6,"0,8"),(7,"А"),(8,"0,5"),(9,""),(11,""),(12,"Чужой кабель"),
                            (13,""),(14,"=ЭТОФОРМУЛА()")):
            rows=self.sample()
            rows["M03"][field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):
                self.read(rows.values())
            self.file.unlink()

    def test_survey_changes_source_id(self):
        write_csv(self.file,self.header,self.blank)
        with self.assertRaisesRegex(ValueError,"Чужая редакция"):
            im.build(SOURCE,self.out,cable=CABLE,records=self.file,measured=SOURCE/"observations.json")
        self.assertFalse(self.out.exists())


if __name__=="__main__":
    unittest.main()
