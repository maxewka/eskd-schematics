"""Simulations in temporary files only. The distributed worksheets always stay blank."""
import csv
from pathlib import Path
import tempfile
import unittest

from electromount_records import RECORDS
from electromount_shop import build

SOURCE = Path(__file__).resolve().parents[1]/"examples/electromount/shop"


def rows(path):
    with path.open(encoding="utf-8-sig",newline="") as src:
        return list(csv.reader(src))


def save(path, lines):
    with path.open("w",encoding="utf-8-sig",newline="") as out:
        csv.writer(out).writerows(lines)


class Records(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.blank = self.root/"blank"
        self.check = self.root/"check"
        self.result = build(SOURCE,self.blank,check_only=True)
        self.paths = [self.blank/name for name in RECORDS]

    def fill(self):
        for i,path in enumerate(self.paths):
            head,*data = rows(path)
            for row in data:
                row[-3:] = ["УЧ-1","Условная проверка","УЧ-01"]
                if i==0:
                    row[-4] = row[5]
                if i==1:
                    low,high = [float(t.replace(",",".")) for t in row[6:8]]
                    row[-5:-3] = ["27,367" if row[4].startswith("H") else format((low+high)/2,".4f"),"0,01"]
                if i==2:
                    row[-4] = "подтверждено"
            save(path,[head,*reversed(data)])

    def test_blank_not_accepted(self):
        self.assertTrue(self.result["ok"])
        self.assertFalse((self.blank/"ME.pdf").exists())
        self.assertTrue(all(not row[-4] for path in self.paths for row in rows(path)[1:]))
        self.assertEqual([len(rows(p))-1 for p in self.paths],[45,60,18])
        r = build(SOURCE,self.check,records=self.blank)
        self.assertEqual([item["code"] for item in r["issues"]],["UNCHECKED"]*3)
        self.assertFalse((self.check/"ME.pdf").exists())

    def test_qualified_disconnected_panel(self):
        self.fill()
        r = build(SOURCE,self.check,records=self.blank,check_only=True)
        self.assertTrue(r["ok"],r["issues"])
        self.assertEqual(r["identity"],self.result["identity"])
        self.assertEqual(r["records"]["sample"],"УЧ-1")
        self.assertEqual(r["records"]["continuity"]["matching"],45)
        self.assertEqual(len(r["records"]["closure"]),4)
        self.assertTrue(all(r["possible"] for r in r["records"]["closure"]))
        self.assertTrue((self.check/"observed.csv").exists())
        self.assertIn("continuity.html",r["sha256"])
        self.assertEqual(r["records"]["continuity"]["analysis"]["groups"],[])
        self.assertFalse((self.check/"survey.csv").exists())

    def test_contact_and_visual_defects_with_missing_rows(self):
        self.fill()
        a,b,c = self.paths
        head,*pairs = rows(a)
        spare = next(r for r in pairs if r[3:5]==["XT1:3","XT2:3"])
        self.assertEqual(spare[5],"нет связи")
        spare[6] = "связь"
        save(a,[head,*pairs])
        save(b,rows(b)[:-1])
        visual = rows(c)
        visual[1][-4] = "отклонение"
        save(c,visual)
        r = build(SOURCE,self.check,records=self.blank)
        self.assertEqual({i["code"] for i in r["issues"]},{"UNINTENDED","VISUAL","UNCHECKED"})
        self.assertIn("Цепи объединены",(self.check/"continuity.html").read_text(encoding="utf-8"))
        self.assertIn("XT1:3 ↔ XT2:3",(self.check/"REVIEW.md").read_text(encoding="utf-8"))

    def test_identity_plan_and_units_are_fixed(self):
        self.fill()
        for i,column,value in [(0,0,"другая фиксация"),(1,6,"0"),(1,8,"315 мм"),
                               (1,9,"0"),(2,4,"всё хорошо"),(2,-3,"УЧ-2")]:
            with self.subTest(sheet=i,column=column):
                before = rows(self.paths[i])
                changed = [r[:] for r in before]
                changed[1][column] = value
                save(self.paths[i],changed)
                with self.assertRaises(ValueError):
                    build(SOURCE,self.check,records=self.blank,check_only=True)
                self.assertFalse(self.check.exists())
                save(self.paths[i],before)

    def test_nominal_values_can_still_form_impossible_shape(self):
        self.fill()
        a,b,c = self.paths
        values = rows(b)
        for row in values[1:]:
            if row[3]=="11" and row[4].startswith("H"):
                row[8] = "26,5"
        save(b,values)
        r = build(SOURCE,self.check,records=self.blank,check_only=True)
        self.assertEqual([i["code"] for i in r["issues"]],["PATH_MISMATCH"])
        self.assertTrue(all(o["status"]=="в пределах" for o in r["records"]["measurements"]))

    def test_uncertainty_and_datum(self):
        self.fill()
        a,b,c = self.paths
        values = rows(b)
        edits = {("11","Z1"):"6,8",("11","Z2"):"7,0",("12","OD"):"3",
                 ("13","H1"):"27,7",("13","H2"):"27,034"}
        for row in values[1:]:
            row[8] = edits.get((row[3],row[4]),row[8])
        save(b,values)
        r = build(SOURCE,self.check,records=self.blank,check_only=True)
        self.assertEqual({i["code"] for i in r["issues"]},{"OUTSIDE","BORDER","DATUM"})

    def test_duplicates(self):
        self.fill()
        for p in self.paths:
            data = rows(p)
            save(p,[*data,data[1]])
            with self.assertRaisesRegex(ValueError,"Повтор"):
                build(SOURCE,self.check,records=self.blank,check_only=True)
            save(p,data)


if __name__=="__main__":
    unittest.main()
