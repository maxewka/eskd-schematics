"""Cross-document checks on the two synthetic orders and their shop printouts."""
from collections import Counter
import csv
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import pymupdf as fitz

from pdfcheck import MM
import reel_print
from reels import build
from shopdata import digest, load, write_csv, write_json

ROOT = Path(__file__).resolve().parents[1]/"examples"
SOURCE = ROOT/"reels"
OPTIONS = dict(loom=ROOT/"interconnect/loom",cable=ROOT/"interconnect/cable",panel=ROOT/"electromount/shop")


def rows(path):
    with path.open(encoding="utf-8-sig",newline="") as src:
        return list(csv.reader(src))


class Reels(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root/"out"

    def test_end_to_end_and_lowest_remainder(self):
        r = build(SOURCE,self.out,**OPTIONS)
        self.assertTrue(r["ok"],r["issues"])
        self.assertEqual((r["pieces"],r["units"],r["reels"],r["opened"],r["excluded"]),(19,7,15,10,3))
        self.assertEqual(r["printing"]["pages"],3)
        self.assertEqual(r["printing"]["name"],"CUT.pdf")
        self.assertTrue({"measured-returns.csv","measured-cuts.csv","CUT.pdf","returns.csv"}<=r["sha256"].keys())
        self.assertEqual(r["sha256"],{f.name:digest(f) for f in self.out.iterdir() if f.name!="checks.json"})
        items = rows(self.out/"cuts.csv")[1:]
        demand = rows(self.out/"demand.csv")[1:]
        self.assertEqual(sorted(x[6:11] for x in items),sorted(x[:5] for x in demand))
        self.assertEqual(Counter(x[6] for x in items),{"ПРИМЕР.011":8,"ПРИМЕР.012":3,"ПРИМЕР.030-01":8})
        cable = [x for x in items if x[6]=="ПРИМЕР.012"]
        self.assertEqual({tuple(x[9:14]) for x in cable},{("8","Кабель","560","1","1±0,2")})
        self.assertEqual([x[-1] for x in cable],["627,8","65,6","150,8"])
        self.assertEqual([x[4] for x in cable],["Д1"]*3)
        returns = {x[0]:x[6:] for x in rows(self.out/"returns.csv")[1:]}
        self.assertEqual(returns["Б07"],["65,6","80,4","240","короткий остаток"])
        self.assertEqual(returns["Б05"],["97,8","104,2","100","перемерить"])
        self.assertEqual(rows(self.out/"other.csv")[1][-1],"720")
        self.assertEqual([x[0] for x in rows(self.out/"supply.csv")[1:] if x[-1]],["Б10","Б14","Б15"])
        self.assertTrue((self.out/"CUT.pdf").is_file())
        self.assertFalse((self.out/"shortage.csv").exists())
        check = build(SOURCE,self.root/"check",check_only=True,**OPTIONS)
        self.assertEqual(r["identity"],check["identity"])
        self.assertFalse({"CUT.pdf","cuts.csv","measured-cuts.csv"}&check["sha256"].keys())

    def test_no_partial_assignment_issued(self):
        r = build(SOURCE,self.out,order=SOURCE/"short.json",**OPTIONS)
        self.assertFalse(r["ok"])
        self.assertEqual({i["at"]:i["code"] for i in r["issues"]},
                         {"П-035-Ч":"TOLERANCE","П-035-С":"FRAGMENT","КЭ-4":"LOT",
                          "П-035-Б":"LENGTH","ПГ-34Б":"LENGTH","ПГ-34С":"LENGTH"})
        self.assertEqual(r["printing"]["name"],"SHORTAGE.pdf")
        self.assertFalse({"CUT.pdf","cuts.csv","measured-cuts.csv","returns.csv"}&r["sha256"].keys())
        missing = rows(self.out/"shortage.csv")[1:]
        self.assertEqual(len(missing),8)
        self.assertEqual([v[-3:-1] for v in missing if v[2]=="КЭ-4"],[["562,2","Д1"]])
        with self.assertRaisesRegex(ValueError,"исходный полный"):
            build(SOURCE,self.root/"x",order=SOURCE/"short.json",records=self.out,**OPTIONS)

    def test_only_cable_with_explicit_inventory(self):
        plan = load(SOURCE/"order.json")
        plan["items"] = plan["items"][1:2]
        write_json(self.root/"cable.json",plan)
        src = rows(SOURCE/"stock.csv")
        write_csv(self.root/"lot.csv",src[0],[r for r in src[1:] if r[5]=="Д1"])
        r = build(SOURCE,self.out,check_only=True,order=self.root/"cable.json",stock=self.root/"lot.csv",
                  cable=OPTIONS["cable"])
        self.assertTrue(r["ok"])
        self.assertEqual((r["pieces"],r["opened"],r["excluded"]),(3,2,1))
        self.assertEqual(r["ancillary"],[])
        with self.assertRaisesRegex(ValueError,"вне состава"):
            build(SOURCE,self.root/"x",check_only=True,order=self.root/"cable.json",**OPTIONS)

    def test_input_binding_and_revision(self):
        for i,edit in enumerate((
            lambda v:v.update(process_revision="2"),
            lambda v:v.update(snapshot="другой"),
            lambda v:v["items"][1].update(source="loom"),
            lambda v:v["items"][1].update(units=["К01","Ж02"]),
            lambda v:v["items"][0].update(spec_revision="2"),
            lambda v:v["items"][2].update(designation="ПРИМЕР.030-02"),
            lambda v:v["items"][0].update(revision="9"),
            lambda v:v["items"][1].update(units=[]),
            lambda v:v["items"][0].update(units=["=ошибка"]),
        )):
            with self.subTest(case=i):
                order = load(SOURCE/"order.json")
                edit(order)
                path = self.root/str(i)
                write_json(path,order)
                with self.assertRaises(ValueError):
                    build(SOURCE,self.out,order=path,check_only=True,**OPTIONS)
                self.assertFalse(self.out.exists())

    def test_rules_and_inventory_rejected(self):
        src = self.root/"input"
        shutil.copytree(SOURCE,src)
        for i,edit in enumerate((
            lambda v:v[1].update(code="ДС"),
            lambda v:v[1].update(one_lot="всегда"),
            lambda v:v[1].update(kerf_mm=[0,0.2]),
            lambda v:v[1].update(lots=["1","1"]),
            lambda v:v.append(v[0]),
        )):
            with self.subTest(rule=i):
                v = load(SOURCE/"process.json")
                edit(v["rules"])
                (src/"process.json").unlink()
                write_json(src/"process.json",v)
                with self.assertRaises(ValueError):
                    build(src,self.out,check_only=True,**OPTIONS)
        for j,(column,wrong) in enumerate([(0,"Срез"),(1,"Б02"),(6,"распродажа"),(7,"cm"),(8,"-1"),
                                          (8,"0.003"),(9,""),(10,"1.600")]):
            with self.subTest(stock=column,value=wrong):
                head,*v = rows(SOURCE/"stock.csv")
                v[0][column] = wrong
                stock = self.root/f"stock-{j}"
                write_csv(stock,head,v)
                with self.assertRaises(ValueError):
                    build(SOURCE,self.out,stock=stock,check_only=True,**OPTIONS)
        with self.assertRaisesRegex(ValueError,"не установлена"):
            build(SOURCE,self.out,check_only=True,states=1,**OPTIONS)
        self.assertFalse(self.out.exists())

    def test_stale_source_drawings_and_specification(self):
        for i,(category,name,edit) in enumerate([
            ("panel","mechanical.json",lambda v:v.update(revision="10")),
            ("cable","assembly.json",lambda v:v["cable"].update(blank=[561,1])),
            ("loom","spec.json",lambda v:v["sections"][-1]["items"].pop())
        ]):
            with self.subTest(source=category):
                src = self.root/str(i)
                shutil.copytree(OPTIONS[category],src)
                path = src/name
                v = load(path)
                edit(v)
                path.unlink()
                write_json(path,v)
                opts = dict(OPTIONS)
                opts[category] = src
                with self.assertRaises(ValueError):
                    build(SOURCE,self.out,check_only=True,**opts)
                self.assertFalse(self.out.exists())

    def test_atomic_publication_covers_all_sources(self):
        path = self.root/"stock.csv"
        shutil.copyfile(SOURCE/"stock.csv",path)
        with patch("reels.write_data",side_effect=lambda *a:path.write_bytes(b"")):
            with self.assertRaisesRegex(ValueError,"изменились"):
                build(SOURCE,self.out,stock=path,check_only=True,**OPTIONS)
        self.assertFalse(self.out.exists())
        self.out.mkdir()
        with self.assertRaisesRegex(ValueError,"новый каталог"):
            build(SOURCE,self.out,check_only=True,**OPTIONS)

    def test_lost_cut_label_blocks_output(self):
        verify = reel_print.verify
        def damaged(path,*args):
            with fitz.open(path) as doc:
                doc[0].draw_rect(fitz.Rect(140,126,171,135)*(1/MM),color=None,fill=(1,1,1))
                doc.saveIncr()
            verify(path,*args)
        with patch("reel_print.verify",side_effect=damaged),self.assertRaisesRegex(ValueError,"идим"):
            build(SOURCE,self.out,**OPTIONS)
        self.assertFalse(self.out.exists())


if __name__=="__main__":
    unittest.main()
