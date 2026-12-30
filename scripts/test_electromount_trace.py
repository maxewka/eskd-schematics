"""Simulate independent end readings and cut measurements in disposable folders."""
import csv
from pathlib import Path
import shutil
import tempfile
import unittest

from electromount_records import RECORDS
from electromount_shop import build
import reels
from shopdata import write_csv
from test_reel_records import fill

ROOT = Path(__file__).resolve().parents[1]/"examples"
SOURCE = ROOT/"electromount/shop"
OPTIONS = dict(loom=ROOT/"interconnect/loom",cable=ROOT/"interconnect/cable",panel=SOURCE)


def rows(path):
    with path.open(encoding="utf-8-sig",newline="") as src:
        return list(csv.reader(src))


def save(path,data):
    if path.exists():
        path.unlink()
    write_csv(path,data[0],data[1:])


def measurements(folder):
    for i,name in enumerate(RECORDS):
        path = folder/name
        head,*data = rows(path)
        for row in data:
            row[-3:] = ["П01","УЧЕБНЫЙ ОСМОТР","Л-1"]
            if i==0:
                row[6] = row[5]
            elif i==1:
                low,high = [float(t.replace(",",".")) for t in row[6:8]]
                row[8:10] = ["27,367" if row[4].startswith("H") else format((low+high)/2,".4f"),"0,01"]
            else:
                row[-4] = "подтверждено"
        save(path,[head,*reversed(data)])


def read_tags(folder):
    tags = {"11":["ПГ-34С","Б13","П2","1"], "12":["ПГ-34Б","Б11","П1","1"],
            "13":["ПГ-34Б","Б11","П1","2"], "14":["ПГ-34С","Б13","П2","2"]}
    end = {"XT1:1":"13","XT1:2":"11","XT1:4":"14","XT1:5":"12",
           "XT2:1":"12","XT2:2":"14","XT2:4":"11","XT2:5":"13"}
    path = folder/"labels.csv"
    head,*data = rows(path)
    for row in data:
        mark = end[row[3]]
        row[4:] = [mark,*tags[mark],"П01","Учебный осмотр","Л-2"]
    save(path,[head,*reversed(data)])


class EndChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        base = Path(tmp.name)
        cls.cut = base/"checked"
        cls.blank = base/"blank"
        cls.me = base/"measurements"
        cls.plan = base/"cut-plan"
        cls.demand = reels.build(ROOT/"reels",cls.plan,**OPTIONS)
        fill(cls.plan)
        result = reels.build(ROOT/"reels",cls.cut,records=cls.plan,**OPTIONS)
        if not result["ok"]:
            raise AssertionError(result["issues"])
        build(SOURCE,cls.blank,check_only=True)
        shutil.copytree(cls.blank,cls.me)
        measurements(cls.me)
        read_tags(cls.me)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root/"records"
        self.out = self.root/"result"
        shutil.copytree(self.me,self.source)
        self.sheet = self.source/"labels.csv"

    def check(self,**kwargs):
        return build(SOURCE,self.out,check_only=True,records=self.source,cuts=self.cut,**kwargs)

    def test_blind_labels_and_traceability(self):
        blank = rows(self.blank/"labels.csv")[1:]
        self.assertEqual(len(blank),8)
        self.assertTrue(all(not any(r[4:]) for r in blank))
        self.assertNotIn("XT1:3",[r[3] for r in blank])
        self.assertEqual(len(rows(self.cut/"trace.csv")),20)
        v = self.check()
        self.assertTrue(v["ok"],v["issues"])
        self.assertEqual(v["records"]["labels"]["cut_plan"],self.demand["identity"])
        self.assertEqual(len(rows(self.out/"ends.csv")),9)
        linked = rows(self.out/"cut-check.csv")[1:]
        self.assertEqual(len(linked),4)
        self.assertEqual({tuple(r[1:5]) for r in linked},{("11","Б13","П2","1"),("14","Б13","П2","2"),
                                                         ("12","Б11","П1","1"),("13","Б11","П1","2")})
        self.assertTrue(all(r[11:13]==["да","да"] for r in linked))

    def test_correct_electrical_continuity_does_not_prove_marking(self):
        data = rows(self.sheet)
        for row in data[1:]:
            if row[4] in ("12","13"):
                row[4] = "13" if row[4]=="12" else "12"
        save(self.sheet,data)
        v = self.check()
        self.assertFalse(v["ok"])
        self.assertEqual(v["records"]["continuity"]["matching"],45)
        self.assertEqual([x["code"] for x in v["issues"]],["WIRE_MARK"]*4)
        self.assertFalse((self.out/"ME.pdf").exists())

    def test_partition_between_batches_and_reused_cut(self):
        data = rows(self.sheet)
        for row in data[1:]:
            if row[4]=="12":
                row[8] = "2"
            if row[4]=="14":
                row[7] = "П1"
            if row[4]=="13":
                row[5] = "ПГ-34С"
        save(self.sheet,data)
        v = self.check()
        self.assertEqual({x["code"] for x in v["issues"]},{"WIRE_SOURCE","REUSED_CUT","WIRE_PART"})

    def test_two_acceptable_lengths_can_contradict_each_other(self):
        path = self.source/"survey.csv"
        data = rows(path)
        for row in data[1:]:
            if row[3]=="11":
                if row[4]=="L":
                    row[8]="315,5"
                if row[4] in ("H1","H2"):
                    row[8]="27,617"
        save(path,data)
        v = self.check()
        self.assertTrue(all(x["status"]=="в пределах" for x in v["records"]["measurements"]))
        self.assertTrue(all(x["possible"] for x in v["records"]["closure"]))
        self.assertEqual([x["code"] for x in v["issues"]],["CUT_LENGTH"])

    def test_wide_survey_must_not_hide_narrower_cut_interval(self):
        path = self.source/"survey.csv"
        data = rows(path)
        for row in data[1:]:
            if row[3]=="13":
                if row[4]=="L":
                    row[9]="0,5"
                if row[4] in ("H1","H2"):
                    row[8]="27,567"
        save(path,data)
        v = self.check()
        self.assertEqual([x["code"] for x in v["issues"]],["CUT_PATH"])

    def test_partial_or_malformed_labels_and_mismatched_unit(self):
        data = rows(self.sheet)
        for index,value in [(0,"другая схема"),(3,"XT1:3"),(6,""),(8,"0"),(9,"П02"),(-1,"")]:
            changed = [r[:] for r in data]
            changed[1][index] = value
            save(self.sheet,changed)
            with self.subTest(column=index),self.assertRaises(ValueError):
                self.check()
        save(self.sheet,[*data,data[1]])
        with self.assertRaisesRegex(ValueError,"повтор"):
            self.check()
        save(self.sheet,data[:-1])
        self.assertEqual([r["code"] for r in self.check()["issues"]],["LABELS_MISSING"])

    def test_simple_check_optional_marking_without_stock(self):
        data = rows(self.sheet)
        for row in data[1:]:
            row[6:9] = ["","",""]
        save(self.sheet,data)
        result = build(SOURCE,self.out,check_only=True,records=self.source)
        self.assertTrue(result["ok"])
        self.assertIsNone(result["records"]["labels"]["cut_plan"])
        self.assertFalse((self.out/"cut-check.csv").exists())
        self.sheet.unlink()
        result = build(SOURCE,self.root/"legacy",check_only=True,records=self.source)
        self.assertTrue(result["ok"])
        self.assertIsNone(result["records"]["labels"])

    def test_unverified_or_changed_ledger_and_control(self):
        with self.assertRaisesRegex(ValueError,"records"):
            build(SOURCE,self.out,cuts=self.cut,check_only=True)
        changed = self.root/"changed"
        shutil.copytree(self.cut,changed)
        path = changed/"trace.csv"
        with path.open("ab") as out:
            out.write(b"\n")
        with self.assertRaisesRegex(ValueError,"изменена"):
            build(SOURCE,self.out,records=self.source,cuts=changed,check_only=True)
        other = self.root/"another"
        shutil.copytree(SOURCE,other)
        path = other/"job.json"
        with path.open("ab") as out:
            out.write(b"\n")
        with self.assertRaisesRegex(ValueError,"другому комплекту"):
            build(other,self.out,records=self.source,cuts=self.cut,check_only=True)
        self.assertFalse(self.out.exists())


if __name__=="__main__":
    unittest.main()
