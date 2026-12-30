"""Simulated measurements are created only in temporary test directories."""
import csv
from pathlib import Path
import shutil
import tempfile
import unittest

from reel_model import mm,ticks
from reel_records import RECORDS
from reels import build
from shopdata import load,write_csv,write_json

ROOT = Path(__file__).resolve().parents[1]/"examples"
SOURCE = ROOT/"reels"
OPTIONS = dict(loom=ROOT/"interconnect/loom",cable=ROOT/"interconnect/cable",panel=ROOT/"electromount/shop")
NEXT = dict(order=SOURCE/"next.json",cable=OPTIONS["cable"])


def rows(path):
    with path.open(encoding="utf-8-sig",newline="") as src:
        return list(csv.reader(src))


def save(path,data):
    if path.exists():
        path.unlink()
    write_csv(path,data[0],data[1:])


def fill(folder):
    for name in RECORDS:
        path = folder/name
        head,*data = rows(path)
        for i,row in enumerate(data):
            if name==RECORDS[0]:
                row[-6:-2] = [row[12].split("±")[0],"0,1",row[13].split("±")[0],
                              "0,01" if "±" in row[13] else "0"]
            else:
                row[-4:-2] = [mm((ticks(row[6])+ticks(row[7]))//2),"0,02"]
            row[-2:] = ["МЕТОД-УЧ",f"УЧ-{i+1}"]
        save(path,[head,*reversed(data)])


class Measurements(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.template = Path(tmp.name)/"blank"
        cls.original = build(SOURCE,cls.template,**OPTIONS)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.obs,self.out = self.root/"measurements",self.root/"verified"
        self.obs.mkdir()
        for name in RECORDS:
            shutil.copyfile(self.template/name,self.obs/name)

    def check(self):
        return build(SOURCE,self.out,records=self.obs,next_snapshot="ОСТ-2",**OPTIONS)

    def test_blank_forms_and_missing_measurements(self):
        v = self.check()
        self.assertFalse(v["ok"])
        self.assertEqual([x["code"] for x in v["issues"]],["UNRECORDED"]*2)
        self.assertEqual(v["records"]["measurements"],[])
        self.assertEqual(v["records"]["returns"],[])
        self.assertFalse({"CUT.pdf","next-stock.csv","movement.csv","release.csv"}&v["sha256"].keys())
        fill(self.obs)
        path = self.obs/RECORDS[0]
        save(path,rows(path)[:-1])
        v = build(SOURCE,self.root/"partial",records=self.obs,**OPTIONS)
        row = next(r for r in v["records"]["returns"] if r["reel"]=="Б01")
        self.assertFalse(v["ok"])
        self.assertEqual(row["action"],"до выяснения")
        self.assertEqual(row["bound_mm"],"")

    def test_successful_balance_and_handoff(self):
        fill(self.obs)
        v = self.check()
        self.assertTrue(v["ok"],v["issues"])
        self.assertEqual(v["identity"],self.original["identity"])
        self.assertEqual(v["mode"],"records")
        self.assertFalse({"cuts.csv","CUT.pdf","SHORTAGE.pdf"}&v["sha256"].keys())
        self.assertTrue({"balance.csv","movement.csv","next-stock.csv","release.csv"}<=v["sha256"].keys())
        self.assertEqual(len(v["records"]["measurements"]),19)
        self.assertEqual(len(v["records"]["returns"]),10)
        cable = next(x for x in v["records"]["returns"] if x["reel"]=="Б07")
        self.assertEqual(cable["spent_mm"],"1122±0,22")
        self.assertEqual(cable["bound_mm"],"5,24")
        self.assertEqual(cable["residual_mm"],"0")
        self.assertEqual(cable["reading_mm"],"73±0,02")
        inv = {r[1]:r for r in rows(self.out/"next-stock.csv")[1:]}
        self.assertEqual(inv["Б07"][6:],["карантин","мм","73","0,02","0","0"])
        self.assertEqual(inv["Б01"][6:],["карантин","мм","524","0,02","0","0"])
        self.assertEqual(inv["Б09"][6:],["годен","мм","930","2","10","10"])
        self.assertEqual(inv["Б15"][6],"резерв")
        self.assertEqual(set(v["next"]["pending"]),{"Б01","Б02","Б04","Б05","Б12","Б13"})
        self.assertEqual(len(rows(self.out/"movement.csv")),16)
        self.assertTrue(all(not any(r[-4:]) for r in rows(self.out/"release.csv")[1:]))

    def test_tolerance_balance_and_ambiguous_return(self):
        fill(self.obs)
        a,b = [self.obs/n for n in RECORDS]
        cuts = rows(a)
        next(r for r in cuts if r[1]=="Б01")[-6] = "506,91"
        next(r for r in cuts if r[1]=="Б08")[-4] = "1,4"
        save(a,cuts)
        rest = rows(b)
        next(r for r in rest if r[1]=="Б05")[-4] = "100"
        next(r for r in rest if r[1]=="Б07")[-4] = "78,2401"
        save(b,rest)
        v = self.check()
        self.assertEqual({i["code"] for i in v["issues"]},{"BLANK","KERF","BALANCE","RETURN_BORDER"})
        self.assertIsNone(v["next"])
        self.assertFalse((self.out/"next-stock.csv").exists())
        self.assertEqual({r["reel"] for r in v["records"]["returns"] if r["action"]=="до выяснения"},
                         {"Б01","Б07","Б08"})

    def test_ledger_not_reassignable(self):
        fill(self.obs)
        for sheet,col,bad in [(0,0,"чужой"),(0,5,"П3"),(0,12,"315"),(0,-5,"0"),(0,-1,""),
                              (1,6,"0"),(1,-4,"100 мм"),(1,-2,"=формула"),(1,-3,"0")]:
            path = self.obs/RECORDS[sheet]
            data = rows(path)
            before = data[1][col]
            data[1][col] = bad
            save(path,data)
            with self.subTest(sheet=sheet,col=col),self.assertRaises(ValueError):
                self.check()
            self.assertFalse(self.out.exists())
            data[1][col] = before
            save(path,data)
        for name in RECORDS:
            path = self.obs/name
            data = rows(path)
            save(path,[*data,data[1]])
            with self.assertRaisesRegex(ValueError,"Повтор"):
                self.check()
            save(path,data)

    def test_reuse_only_measured_remainder_after_inspection(self):
        fill(self.obs)
        first = self.check()
        head,*data = rows(self.out/"release.csv")
        release = self.root/"checked.csv"
        x = next(r for r in data if r[1]=="Б01")
        x[-4:] = ["1","2","осмотр","УЧ-1"]
        save(release,[head,x])
        second = self.root/"second"
        opts = dict(previous=self.out,release=release,**NEXT)
        v = build(SOURCE,second,**opts)
        self.assertTrue(v["ok"],v["issues"])
        self.assertEqual(len(v["history"]),2)
        self.assertEqual([x["reel"] for x in v["released"]],["Б01"])
        self.assertEqual([r[0] for r in rows(second/"cuts.csv")[1:]],["Б09"])
        supply = {r[0]:r for r in rows(second/"supply.csv")[1:]}
        self.assertEqual(supply["Б01"][5:],["524±0,02","1","2","520,98","521,02",""])
        self.assertEqual(supply["Б02"][-1],"карантин")
        self.assertEqual(supply["Б07"][-1],"карантин")
        fill(second)
        checked = self.root/"balance"
        next_v = build(SOURCE,checked,**opts,records=second,next_snapshot="ОСТ-3")
        self.assertTrue(next_v["ok"],next_v["issues"])
        self.assertEqual(set(next_v["next"]["pending"]),set(first["next"]["pending"])-{"Б01"}|{"Б09"})
        order = load(NEXT["order"])
        order.update(id="МП-04",previous_order="МП-03",snapshot="ОСТ-3")
        order["items"][0]["units"] = ["К05"]
        path = self.root/"third.json"
        write_json(path,order)
        header,*data = rows(checked/"release.csv")
        for r in data:
            r[-4:] = ["0","0","осмотр","УЧ-2"]
        save(release,[header,*data])
        third = build(SOURCE,self.root/"third",previous=checked,release=release,order=path,
                      cable=OPTIONS["cable"],check_only=True)
        self.assertFalse(third["ok"])
        self.assertEqual(third["materials"][0]["status"],"LENGTH")
        # Carry-over is the measured 349 mm remnant of Б09. Nothing from the original reel reappears.
        self.assertEqual(third["materials"][0]["available_mm"],"348,98")

    def test_snapshot_identity_and_stock_integrity(self):
        fill(self.obs)
        with self.assertRaisesRegex(ValueError,"Повтор складского"):
            build(SOURCE,self.out,**OPTIONS,records=self.obs,next_snapshot="ОСТ-1")
        with self.assertRaisesRegex(ValueError,"records"):
            build(SOURCE,self.out,**OPTIONS,next_snapshot="ОСТ-2")
        self.check()
        other = self.root/"next"
        with self.assertRaisesRegex(ValueError,"вместе"):
            build(SOURCE,other,**NEXT,stock=self.out/"next-stock.csv")
        with self.assertRaisesRegex(ValueError,"только из предыдущей"):
            build(SOURCE,other,**NEXT,previous=self.out,stock=self.out/"next-stock.csv")
        for i,(name,change) in enumerate((
            ("Повтор уже обработанного",lambda d:d.update(id="МП-01")),
            ("Повтор уже раскроенного",lambda d:d["items"][0].update(units=["К01"])),
            ("Предыдущий заказ",lambda d:d.update(previous_order="МП-00"))
        )):
            order = load(NEXT["order"])
            change(order)
            path = self.root/f"changed-{i}.json"
            write_json(path,order)
            with self.assertRaisesRegex(ValueError,name):
                build(SOURCE,other,order=path,previous=self.out,cable=OPTIONS["cable"],check_only=True)
        stock = self.out/"next-stock.csv"
        data = rows(stock)
        next(r for r in data if r[1]=="Б07")[8] = "1220"
        save(stock,data)
        with self.assertRaisesRegex(ValueError,"Изменены остатки"):
            build(SOURCE,other,**NEXT,previous=self.out,check_only=True)
        self.assertFalse(other.exists())

    def test_release_cannot_restore_short_reserved_or_quarantined_stock(self):
        fill(self.obs)
        self.check()
        head,original,*_ = rows(self.out/"release.csv")
        release = self.root/"release.csv"
        for col,bad in [(1,"Б07"),(1,"Б10"),(1,"Б15"),(6,"1558±2"),(8,"нет"),(9,"500"),(10,""),(11,"")]:
            row = original[:]
            row[-4:] = ["2","1","осмотр","УЧ-1"]
            row[col] = bad
            save(release,[head,row])
            with self.subTest(col=col,bad=bad),self.assertRaises(ValueError):
                build(SOURCE,self.root/"next",previous=self.out,release=release,check_only=True,**NEXT)


if __name__=="__main__":
    unittest.main()
