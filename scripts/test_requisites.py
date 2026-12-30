"""Traceability, conditionality and privacy of normalized metadata checks."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

import lookup
import norms
import requisites as rq

DEMO = Path(__file__).resolve().parents[1] / "examples"
EXAMPLE = DEMO / "requisites.json"
TITLE = DEMO / "title.json"


def record(letter="О"):
    return {"litera_value":letter,"litera_date":"01.02.2026","litera_doc":"Учебная запись"}


class Requisites(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = norms.database()[1]

    def setUp(self):
        self.data = rq.load(EXAMPLE)
        self.doc = self.data["document"]
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name)

    def errors(self, **kw):
        return [v["field"] for v in rq.check(self.data, **kw)["issues"]]

    def test_correct_example_and_citations(self):
        before=deepcopy(self.data)
        self.assertEqual(self.errors(title=TITLE), [])
        self.assertEqual(self.data, before)
        for qty, spec, code in rq.FIELDS.values():
            self.assertIn(qty,("1","?","*","+"))
            self.assertEqual(self.cards[code]["standard"],"ГОСТ Р 2.058-2023")
        for letter, code in rq.STAGES.values():
            self.assertEqual(self.cards[code]["clause"],"табл.1")
        self.assertEqual(rq.check(self.data)["citations"]["Meta-Register"]["pdf_pages"],[10,12,18])
        self.assertEqual(self.cards["F-Registration"]["pages"],"13 25")
        self.assertIn("ИУС 10-2016",self.cards["St-Repeat"]["rule"])

    def test_table_in_annex_and_national_prefix(self):
        self.assertEqual([r["id"] for r in norms.find(self.cards,"Р 2.104-2023, таблица А.2")],["F-Registration"])
        self.assertFalse(norms.find(self.cards,"ГОСТ 2.104-2023, таблица А.2"))
        self.assertFalse(norms.find(self.cards,"ГОСТ Р 2.103-2013, табл. 1"))
        self.assertEqual([r["id"] for r in norms.find(self.cards,"ГОСТ Р 2.104-2023, табл. 1, графа 35")],["F-EVersion"])
        hit,=lookup.search("", "2.058-2023", locator=("table","2, строка 25"))
        self.assertEqual(hit["rule_pages"], {"Meta-Register":[10,12,18]})
        self.assertEqual(lookup.search("литера")[0]["document"],"ГОСТ 2.103-2013")
        found,missing=norms.clause_list(self.cards,"ГОСТ 2.103-2013, пп. 4.1–4.15")
        self.assertFalse(missing)
        self.assertEqual(len({r["clause"] for r in found}),15)

    def test_minimum_and_optional_parent(self):
        del self.data["title_block"]
        del self.doc["version"],self.doc["revision"]
        self.assertEqual(self.errors(),[])
        self.doc.update(version={},revision={},litera={},restriction={})
        self.assertEqual(set(self.errors()),{"document.version.version_id","document.revision.revision_id",
            "document.litera.litera_doc","document.litera.litera_value","document.litera.litera_date",
            "document.restriction.restriction_doc","document.restriction.restriction_value",
            "document.restriction.restriction_date"})

    def test_required_parents_and_children(self):
        for key in ("designator","title","language","legal_owner","registration","doc_handling","status"):
            old=self.doc.pop(key)
            self.assertIn("document."+key,self.errors())
            if isinstance(old,list):
                self.doc[key]=[]
                self.assertIn("document."+key,self.errors())
            self.doc[key]=old
        self.doc["doc_handling"][0]["handling_person"]={}
        self.doc["status"]=[{"status_type":"В работе"}]
        self.doc["source_doc"]=[{"doc_version":"1"}]
        self.assertEqual(set(self.errors()),{"document.doc_handling[1].handling_person.person_name",
            "document.status[1].status_date","document.source_doc[1].doc_designator"})

    def test_legacy_registration_and_confidentiality_typos(self):
        self.doc.pop("registration")
        self.doc["role"]="Копия"
        self.doc["restriction"]=record()
        errors=self.errors()
        for key in ("document.registration","document.role","document.restriction.litera_doc",
                    "document.restriction.restriction_doc"):
            self.assertIn(key,errors)
        fields=rq.load(EXAMPLE)["document"]
        fields["registration"]*=2
        fields["restriction"]={"restriction_value":"Открыто","restriction_date":"2026-03-04",
                               "restriction_doc":"Условная запись"}
        self.assertEqual(rq.check(dict(self.data,document=fields))["issues"],[])

    def test_first_prototype_is_not_preliminary_test_correction(self):
        self.doc["litera"]=record()
        self.assertIn("document.litera.litera_value",self.errors())
        self.data["stage"]="preliminary"
        self.assertEqual(self.errors(),[])
        self.data["title_block"]["field4"]="О"
        self.assertEqual(self.errors(),[])
        self.data["stage"]="acceptance"
        self.assertIn("title_block.field4",self.errors())

    def test_letters_and_subscripts(self):
        for stage,letter in (("sketch","Э"),("technical","Т"),("proposal","П"),("single","И"),
                             ("acceptance","О₁"),("repeat","О2"),("repeat","О₁₀"),("series","А")):
            self.data["stage"]=stage
            self.doc["litera"]=record(letter)
            self.data["title_block"]["field4"]=rq._letter(letter)
            self.assertEqual(self.errors(),[],stage)
        for bad in ("O1","0","О1","О0","О02","P","R","Оn","О2а","О2 ","О"):
            self.data["stage"]="repeat"
            self.doc["litera"]=record(bad)
            self.assertIn("document.litera.litera_value",self.errors())

    def test_customer_exception_and_review(self):
        self.data.update(customer="defence",stage="proposal")
        self.doc["litera"]=record("П")
        self.assertIn("stage",self.errors())
        self.assertIn("customer",self.errors())
        self.data.update(customer="general",stage="control")
        self.doc["litera"]=record("Б")
        self.assertIn("stage",self.errors())
        self.data["customer"]="defence"
        self.assertEqual(self.errors(),["customer"])

    def test_no_decision_inferred_if_missing(self):
        self.data.pop("stage")
        self.assertEqual(self.errors(),["stage"])
        self.data["stage"]="series"
        self.assertEqual(self.errors(),["document.litera"])
        self.doc["litera"]=record("А")
        self.assertEqual(self.errors(),[])
        self.data["title_block"]["field4"]="А"
        self.doc.pop("litera")
        self.assertEqual(self.errors(),["document.litera"])

    def test_plan_and_title_are_independent(self):
        plan=self.path/"plan.csv"
        header="Изделие,Исполнение,Вид,Обозначение,Версия\n"
        row="Блок,00,Э3,УЧ.01.00.000.Э3,2\n"
        plan.write_text(header+row,encoding="utf-8")
        self.assertFalse(self.errors(plan=plan,title=TITLE))
        self.doc["revision"]["revision_id"]="45"
        self.assertFalse(self.errors(plan=plan,title=TITLE))
        self.doc["version"]["version_id"]="45"
        self.assertEqual(set(self.errors(plan=plan,title=TITLE)),{"title_block.field35","plan","title.version"})
        plan.write_text(header+row+row.replace(",00,",",01,").replace(",2\n",",3\n"),encoding="utf-8")
        self.assertIn("plan",self.errors(plan=plan))

    def test_file_boundaries_and_size(self):
        root=self.path/"set"
        root.mkdir()
        (root/"drawing.pdf").write_bytes(b"abc")
        self.doc["doc_content"]=[{"file_name":"drawing.pdf","file_size":3}]
        self.assertFalse(self.errors(root=root))
        (root/"drawing.pdf").write_bytes(b"a")
        self.assertIn("document.doc_content[1].file_size",self.errors(root=root))
        foreign=self.path/"file"
        foreign.write_bytes(b"abc")
        for name in ("../file","./drawing.pdf","C:\\file","a//b",str(foreign),"D:/file","no"):
            self.doc["doc_content"]=[{"file_name":name}]
            self.assertIn("document.doc_content[1].file_name",self.errors(root=root))
        try:
            (root/"link").symlink_to(foreign)
        except OSError:
            self.skipTest("Нет доступа к символьным ссылкам")
        self.doc["doc_content"]=[{"file_name":"link"}]
        self.assertIn("document.doc_content[1].file_name",self.errors(root=root))

    def test_bare_reference_repeat_and_invalid_dates(self):
        self.doc["legal_owner"]="uuid"
        self.doc["language"]="ru"
        self.doc["registration"]=[{"reg_number":"123","reg_date":"2026-02-29"}]
        self.doc["doc_content"]=[{"sheet_number":True,"file_size":-2}]
        self.assertEqual(set(self.errors()),{"document.language","document.legal_owner",
            "document.registration[1].reg_date","document.doc_content[1].file_size","document.doc_content[1].sheet_number"})
        for value in ("2024-02-29","22.07.2022","2020-05-01T10:52:01Z","28.12.2011 10:00+02:00"):
            self.assertTrue(rq._date(value))
        for value in ("2024-01-0","22.7.2022","2020-05-01T10:52:01+12:61","28.12.2022 24:00","20240501",True,4):
            self.assertFalse(rq._date(value))

    def test_duplicates_and_nonfinite_data(self):
        p=self.path/"bad.json"
        for text in ('{"A":1,"A":2}','{"X":NaN}','{"Y":Infinity}'):
            p.write_text(text,encoding="utf-8")
            with self.assertRaises(ValueError):
                rq.load(p)
        for raw in ([],None,True,{},{"document":[]},{"document":{},"oops":True}):
            with self.assertRaises(ValueError):
                rq.check(raw)
        self.data.update(stage=[],title_block=[],customer=[])
        self.doc.update(litera=[],version={"version_id":[]},doc_handling=[[]])
        self.assertTrue(self.errors())

    def test_output_does_not_repeat_personal_data(self):
        token="ЛИЧНАЯ_ЗАПИСЬ"
        self.doc["author"]={"person_name":token,"person_role":token+" "}
        self.doc["doc_handling"][0]["person_signature"]=token
        self.doc["extra_"+token]="Пример"
        result=rq.check(self.data)
        self.assertGreater(len(result["issues"]),0)
        self.assertNotIn(token,json.dumps(result,ensure_ascii=False))
