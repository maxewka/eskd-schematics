"""Сверка составов, разбивка формы и обнаружение подмены печатных данных."""
import csv
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

import pymupdf as fitz
from reportlab.lib.units import mm

from cable_model import object_input
from drawing_print import print_settings
from measuretext import keep_units
from pe3pdf import Lettering
from shopdata import load, write_json
from specmodel import validate, check_assembly
from specification import build, rows
from specprint import paginate, split_record

INPUT=Path(__file__).resolve().parents[1]/"examples/interconnect"


class SpecTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.font=Lettering(print_settings()[0])

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.cable=INPUT/"cable"
        self.path=self.cable/"spec.json"
        self.data=load(self.path)
        self.out=self.root/"out"

    def test_examples(self):
        for name,count,refs in (("cable",8,2),("loom",9,3)):
            source=INPUT/name
            result=build(source/"spec.json",self.root/name,assembly=source,check_only=True)
            self.assertEqual((result["assembly"]["positions"],result["assembly"]["refs"]),(count,refs))
            self.assertEqual(result["positions"],list(range(1,count+1)))
            self.assertEqual(result["sha256"],{})
            self.assertEqual(len(result["input_sha256"]),6)

    def test_electromount_note_readable_only_in_remarks(self):
        phrase="Устанавливают при электромонтаже"
        row=["","","1","",phrase,"4 м",phrase]
        lines=split_record(row,self.font)
        self.assertEqual([x[-1] for x in lines],["Устанавли-","вают при","электро-","монтаже"])
        self.assertEqual(" ".join(x[4] for x in lines if x[4]),phrase)
        self.assertEqual(row[-1],phrase)

    def test_strict_data(self):
        for i,k,value in ((0,"format","А3"),(0,"media","?"),(0,"designation",self.data["designation"]),
                           (1,"count",True),(1,"code",""),(1,"document",""),(1,"name","=1+2"),
                           (1,"pos",0),(1,"refs",["XP5","XP4"]),(1,"refs",["X"]),
                           (2,"unit","ед."),(2,"count",0),(2,"count",0.00015),(2,"count","3,2")):
            data=deepcopy(self.data)
            data["sections"][i]["items"][0][k]=value
            with self.subTest(field=k,value=value),self.assertRaises(ValueError):
                validate(data)

    def test_assembly_catches_valid_but_different_spec(self):
        params=object_input(self.cable)[2:]
        for i,k,value in ((0,"designation","ПРИМЕР.012МЧ"),(1,"refs",["XP6"]),(1,"document","КАТ.077"),
                          (1,"code","В-6"),(2,"unit","м"),(2,"count",565),(2,"pos",9)):
            data=deepcopy(self.data)
            data["sections"][i]["items"][0][k]=value
            entries=validate(data)
            with self.subTest(field=k),self.assertRaises(ValueError):
                check_assembly(data,entries,*params)
        self.data["revision"]="1"
        with self.assertRaisesRegex(ValueError,"revision"):
            check_assembly(self.data,validate(self.data),*params)
        self.data["revision"]="2"
        self.data["sections"].pop()
        with self.assertRaisesRegex(ValueError,"Нет позиций"):
            check_assembly(self.data,validate(self.data),*params)

    def test_sections_order_positions_and_duplicates(self):
        for k in ("name","refs","pos","code","title","order"):
            data=deepcopy(self.data)
            a,b=data["sections"][1]["items"][:2]
            if k=="order":
                data["sections"].reverse()
            elif k=="title":
                data["sections"][2]["title"]="Прочие изделия"
            elif k=="name":
                b["naме"]=b.pop("name")
            else:
                b[k]=a[k]
            with self.subTest(change=k),self.assertRaises(ValueError):
                validate(data)

    def test_own_parts_paper_and_kits(self):
        self.data["sections"].insert(1,dict(title="Детали",items=[
            dict(pos=1,media="ДБ",format="А3",designation="ПРИМЕР.013",name="Пластина",note="",count=2,refs=[])]))
        self.data["sections"].pop(2)
        self.data["sections"].append(dict(title="Комплекты",items=[
            dict(media="ДЭ",format="",designation="ПРИМЕР.014",name="Комплект монтажный",note="",count=1)]))
        entries=validate(self.data)
        self.assertEqual(entries[1]["cells"],("А3","","1","ПРИМЕР.013","Пластина","2",""))
        self.assertEqual(entries[-1]["cells"][2],"")
        with self.assertRaisesRegex(ValueError,"покупные"):
            check_assembly(self.data,entries,*object_input(self.cable)[2:])

    def test_quantity_and_units(self):
        for pair in ("1 Н·м","4×0,25 мм²","±3 %","540 мм","55 °С","23 кОм","10 мкФ","1,5 м²","3,8 В,"):
            self.assertEqual(keep_units(pair),pair.replace(" ","\u00a0"))
        self.assertEqual(keep_units("XP1 МК.012 ВК-1 35 мм/м"),"XP1 МК.012 ВК-1 35\u00a0мм/м")
        material=validate(self.data)[-1]
        lines=split_record(material["cells"],self.font)
        self.assertEqual(lines[0][5],"560 мм")
        self.assertTrue(any("4×0,25 мм²" in r[4] for r in lines))
        self.data["sections"][2]["items"][0]["count"]=9999999.1234
        with self.assertRaisesRegex(ValueError,"Количеству"):
            paginate(validate(self.data),self.font)

    def test_export_and_reverify(self):
        result=build(self.path,self.out,assembly=self.cable)
        with (self.out/"SP.csv").open(encoding="utf-8-sig",newline="") as stream:
            table=list(csv.reader(stream))
        self.assertEqual([tuple(r) for r in table[1:]],list(rows(validate(self.data))))
        pdf=self.out/"SP.pdf"
        verified=build(self.path,self.root/"review",verify=pdf,assembly=self.cable)
        self.assertEqual(result["pages"],verified["pages"])
        self.assertEqual(verified["pdf_sha256"],result["sha256"]["SP.pdf"])
        self.assertEqual(verified["sha256"],{})
        with self.assertRaisesRegex(ValueError,"новый каталог"):
            build(self.path,self.out)

    def test_wrong_version_and_overlay(self):
        build(self.path,self.out)
        pdf=self.out/"SP.pdf"
        for kind,rect in (("qty",(173,146,183,170)),("stamp",(89,251,195,267)),
                          ("underline",(120,25,160,27.7)),("version",(195,257,205,267))):
            candidate=self.root/(kind+".pdf")
            with fitz.open(pdf) as doc:
                doc[0].draw_rect(fitz.Rect(rect)*mm,color=None,fill=(1,1,1),overlay=True)
                doc.save(candidate)
            with self.subTest(kind=kind),self.assertRaises(ValueError):
                build(self.path,self.root/kind,verify=candidate)
            self.assertFalse((self.root/kind).exists())
        self.data["revision"]="3"
        new=self.root/"other.json"
        write_json(new,self.data)
        with self.assertRaises(ValueError):
            build(new,self.root/"different",verify=pdf)

    def test_form_continuation_no_split_records_and_missing_last_sheet(self):
        items=self.data["sections"][1]["items"]
        for pos in range(8,42):
            items.append(dict(pos=pos,name="Кронштейн крепления соединителя",code=f"КР-{pos}",
                              document="КАТ.012",count=2,note="",refs=[]))
        self.data["sections"][2]["items"][0]["pos"]=42
        source=self.root/"many.json"
        write_json(source,self.data)
        pages=paginate(validate(self.data),self.font)
        self.assertGreaterEqual(len(pages),3)
        for i,page in enumerate(pages):
            self.assertLessEqual(len(page),32 if i else 29)
            self.assertFalse(page[-1][1])
            if i:
                self.assertTrue(page[0][1] or page[0][0][2])
        result=build(source,self.out)
        self.assertEqual([p for page in result["pages"] for p in page["positions"]],list(range(1,43)))
        with fitz.open(self.out/"SP.pdf") as doc:
            doc.delete_page(-1)
            doc.save(self.root/"short.pdf")
        with self.assertRaisesRegex(ValueError,"Число листов"):
            build(source,self.root/"short",verify=self.root/"short.pdf")


if __name__=="__main__":
    unittest.main()
