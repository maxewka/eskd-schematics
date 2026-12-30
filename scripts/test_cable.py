"""Матрица цепей, технологические выписки и видимость листов после экспорта."""
import csv
from copy import deepcopy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import pymupdf as fitz

import cable
import cable_checks as cc
from cable_drawing import Assembly, connections, requirements
from cable_model import object_input
from drawing_print import print_settings
from shopdata import digest, load, write_csv
from shopproof import Lettering, MM

INPUT=Path(__file__).resolve().parents[1]/"examples/interconnect"


def read(path):
    with path.open(encoding="utf-8-sig",newline="") as stream:
        return list(csv.reader(stream))


class WorkshopTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.loom=INPUT/"loom"
        self.cable=INPUT/"cable"
        self.docs=self.root/"out"

    def observations(self):
        _,stamp,d,control,_,_=object_input(self.cable)
        cc.forms(self.root,d,control,stamp)
        rows=read(self.root/"continuity.csv")[1:]
        for row in rows:
            row[6:]=[row[5],"Имитатор-1","Условная методика","Тест"]
        return rows

    def result(self,rows):
        p=self.root/"record.csv"
        write_csv(p,cc.RECORD,rows)
        try:
            return cable.build(self.cable,self.docs,records=p,check_only=True)
        finally:
            p.unlink()
            if self.docs.exists():
                shutil.rmtree(self.docs)

    def test_closed_backshell_excludes_only_inaccessible_node(self):
        for source,total,available,closed in ((self.cable,36,28,3),(self.loom,28,28,4)):
            _,_,_,control,_,_=object_input(source)
            full=cc.matrix(control)
            field=cc.field_matrix(control)
            self.assertEqual(len(full),total)
            self.assertEqual(len(field),available)
            self.assertTrue(field.items()<=full.items())
            self.assertTrue(all("Экран" in pair for pair in full.keys()-field.keys()))
            self.assertEqual(sum(v==cc.CLOSED for v in field.values()),closed)

    def test_table_cable(self):
        _,_,d,_,parts,_=object_input(self.cable)
        records=connections(d,parts)
        self.assertEqual(4,len(records))
        self.assertTrue(all(not r[1] and not r[4] for r in records))
        self.assertEqual(("поз. 7","поз. 7"),records[-1][2:4])
        tt=" ".join(requirements(d))
        self.assertIn("560±1",tt)
        self.assertIn("XP4 соединить с корпусом",tt)
        self.assertIn("XS5 изолировать",tt)
        d["cable"]["jackets"]["XS5"]=[22,1]
        self.assertIn("Снять оболочку у XS5 на 22±1 мм.",requirements(d))

    def test_table_loom(self):
        _,_,d,_,parts,_=object_input(self.loom)
        self.assertEqual(("3","7","XP1:3","XS3:2","546±1","С"),connections(d,parts)[2])
        self.assertIn("Лента поз. 9"," ".join(requirements(d)))

    def test_empty_forms(self):
        for source,n,live in ((self.loom,28,4),(self.cable,36,4)):
            _,stamp,d,control,_,_=object_input(source)
            folder=self.root/source.name
            folder.mkdir()
            proof=cc.forms(folder,d,control,stamp)
            self.assertEqual((n,live),(proof["pairs"],proof["closed"]))
            rows=read(folder/"continuity.csv")[1:]
            self.assertTrue(all(r[6:]==[""]*4 for r in rows))
            self.assertTrue(all(r[2:]==["",""] for r in read(folder/"inspection.csv")[1:]))
            check=cc.reconcile(folder/"continuity.csv",d,control,stamp)
            self.assertEqual(n,len(check["missing"]))
            self.assertEqual(["UNCHECKED"],[i["code"] for i in check["issues"]])
            self.assertIsNone(check["specimen"])

    def test_shield_not_ground(self):
        _,_,_,control,_,_=object_input(self.cable)
        matrix={frozenset(k):v for k,v in cc.matrix(control).items()}
        self.assertEqual(cc.CLOSED,matrix[frozenset(("Экран","XP4 корпус"))])
        self.assertEqual(cc.OPEN,matrix[frozenset(("Экран","XS5 корпус"))])
        self.assertEqual(cc.OPEN,matrix[frozenset(("Экран","XP4:3"))])
        self.assertTrue(all(not any(a.endswith(":4") for a in pair) for pair in matrix))

    def test_missing_and_failure(self):
        rows=self.observations()
        i=next(i for i,row in enumerate(rows) if row[6]==cc.CLOSED)
        rows[i][6]=cc.OPEN
        r=self.result(rows[:-1])
        self.assertFalse(r["ok"])
        self.assertEqual(["NO_CONTINUITY","UNCHECKED"],[i["code"] for i in r["issues"]])

    def test_unintended_connection_and_transitivity(self):
        rows=self.observations()
        cross=next(row for row in rows if {row[3],row[4]}=={"XP4:1","XP4:2"})
        cross[6]=cc.CLOSED
        problems=[i["code"] for i in self.result(rows)["issues"]]
        self.assertIn("UNINTENDED",problems)
        self.assertIn("CONTRADICTION",problems)

    def test_matching_unordered_records(self):
        rows=self.observations()
        rows[0][3:5]=rows[0][4:2:-1]
        r=self.result(rows[::-1])
        self.assertTrue(r["ok"])
        self.assertEqual(36,r["records"]["matching"])

    def test_reject_foreign_records(self):
        base=self.observations()
        for field,value in ((0,"00"),(1,"ПРИМЕР.011"),(2,"3"),(3,"XP3:7"),
                            (5,"замена"),(6,"хорошо"),(7,"другой"),(8,""),(9,"=BAD()")):
            with self.subTest(field=field):
                rows=deepcopy(base)
                rows[1][field]=value
                with self.assertRaises(ValueError):
                    self.result(rows)
        with self.assertRaisesRegex(ValueError,"Повтор"):
            self.result(base+[base[0]])

    def test_changed_source(self):
        rows=self.observations()
        src=self.root/"copy"
        shutil.copytree(self.cable,src)
        self.cable=src
        with (src/"catalog.json").open("a") as out:
            out.write("\n")
        with self.assertRaisesRegex(ValueError,"состав"):
            self.result(rows)

    def test_check_only(self):
        r=cable.build(self.loom,self.docs,check_only=True)
        self.assertTrue(r["ok"])
        self.assertEqual(set(r["sha256"]),{"REVIEW.md"})
        self.assertEqual({f.name for f in self.docs.iterdir()},{"checks.json","REVIEW.md"})
        with self.assertRaises(ValueError):
            cable.build(self.loom,self.docs,check_only=True)

    def test_wrong_assembly(self):
        src=self.root/"copy"
        shutil.copytree(self.cable,src)
        p=src/"assembly.json"
        d=load(p)
        d["ports"]["XP4"]["view"]=[["1","2"],["3","4"]]
        p.write_text(json.dumps(d),encoding="utf-8")
        r=cable.build(src,self.docs)
        self.assertFalse(r["ok"])
        self.assertEqual("MIRROR",r["issues"][0]["code"])
        self.assertEqual({"REVIEW.md","checks.json"},{p.name for p in self.docs.iterdir()})
        self.assertIn("MIRROR",(self.docs/"REVIEW.md").read_text(encoding="utf-8"))

    def test_bad_font_does_not_publish(self):
        with patch("cable.issue_sheet",side_effect=ValueError("test")):
            with self.assertRaisesRegex(ValueError,"test"):
                cable.build(self.loom,self.docs)
        self.assertFalse(self.docs.exists())

    @unittest.skipUnless(shutil.which("inkscape"),"Inkscape")
    def test_export_and_tamper(self):
        for source,wires,sizes in ((self.loom,4,[300,180,220]),(self.cable,3,[500])):
            with self.subTest(source=source.name):
                out=self.root/source.name
                r=cable.build(source,out,print_svg=True)
                self.assertEqual([p["mm"] for p in r["drawing"]["paths"]],sizes)
                self.assertEqual(len(read(out/"terminal.csv")),1+wires*2)
                self.assertEqual(len(read(out/"cut.csv")),5 if source==self.loom else 2)
                self.assertTrue((out/"SB-print.svg").exists())
                self.assertTrue(all(digest(out/k)==v for k,v in r["sha256"].items()))
                d,_,parts,_=object_input(source)[2:]
                sheet=Assembly(d,parts,Lettering(print_settings()[0]))
                with fitz.open(out/"SB.pdf") as doc:
                    if source==self.loom:
                        # Delete only the top key. The pin numbers remain.
                        clip=(81,139,91,144)
                    else:
                        # Break a section of the sheath away from all text.
                        clip=(259,55,277,61)
                    doc[0].draw_rect(fitz.Rect(*(v/MM for v in clip)),color=None,fill=(1,1,1))
                    with self.assertRaisesRegex(ValueError,"линия|точка"):
                        sheet.verify_ink(doc[0])
                with fitz.open(out/"SB.pdf") as doc:
                    x,y=52,240
                    doc[0].draw_rect(fitz.Rect((x-8)/MM,(y-4)/MM,(x+6)/MM,(y+4)/MM),
                                     color=None,fill=(1,1,1))
                    with self.assertRaises(ValueError):
                        sheet.verify_ink(doc[0])


if __name__=="__main__":
    unittest.main()
