"""Plan-vs-presentation checks for the instructional operating document list."""
from copy import deepcopy
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import pymupdf as fitz

import e5
import instruction
from instruction_print import MM, Page
from shopdata import digest, load, write_json
import ved
import ved_model
import ved_evidence
import ved_folders


EX=Path(__file__).resolve().parents[1]/"examples"
SOURCE=EX/"installation"
CABLE=EX/"interconnect/cable"


class LedgerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data,cls.m=instruction.read_inputs(SOURCE,CABLE)
        cls.v=load(SOURCE/"ved.json")

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.out=self.root/"output"

    def change(self,path,value):
        updated=deepcopy(self.v)
        parts=[int(k) if k.isdecimal() else k for k in path.split(".")]
        branch=updated
        for key in parts[:-1]:
            branch=branch[key]
        branch[parts[-1]]=value
        return updated

    def audit(self,v):
        issues,_,_=ved_model.audit(self.data,self.m,v)
        return [i["code"] for i in issues]

    def test_table_28_and_container_columns(self):
        issues,docs,boxes=ved_model.audit(self.data,self.m,self.v)
        self.assertEqual(issues,[])
        rows=list(ved_model.register(docs,boxes,self.v["outside"]))
        self.assertEqual(len(rows),18)
        self.assertEqual(rows[1],("ПРИМЕР.020ВЭ",ved_model.TITLE,"2","1, 2","Папка № 1\nПапка № 2"))
        self.assertEqual([x[1] for x in rows if not x[0]],list(ved_model.SECTIONS))
        self.assertTrue(all(x[2:]==("","","") for x in rows if not x[0]))
        self.assertEqual(rows[-2],("—","Папка № 2","1","1","Футляр № 1"))
        self.assertEqual(rows[-1],("—","Футляр № 1","1","","Коробка № 1"))
        self.assertEqual(sum(r["count"] for r in docs),14)

    def test_editorial_basis_and_exclusions(self):
        for path,value,code in (
            ("unit_revision","7","VE_SCOPE"),
            ("revision","2","VE_ID"),
            ("selection.separate",["РЭ","ИМ","ПС","ЭТ"],"VE_PRINCIPAL"),
            ("selection.separate",["ИМ","ПС"],"VE_SET"),
            ("selection.record","ФО","VE_PRINCIPAL"),
            ("selection.ongoing_entries",True,"VE_RECORD"),
            ("title.classification","123456","VE_CLASS"),
            ("title.product_name","Шкаф","VE_TITLE"),
            ("general.5.document","ПРИМЕР.020ИМ ред. 2","VE_REFERENCE"),
            ("general.5.name","Лист утверждения","VE_APPROVAL"),
            ("general.1.document","ПРИМЕР.012СБ-ЛУ ред. 2","VE_APPROVAL"),
            ("component.position",1,"VE_PART"),
            ("component.document.document","МОД.022ПС ред. 1","VE_REFERENCE")):
            with self.subTest(path=path):
                self.assertIn(code,self.audit(self.change(path,value)))

    def test_positions_and_references(self):
        altered=deepcopy(self.v)
        general=altered["general"]
        general[0],general[2]=general[2],general[0]
        self.assertIn("VE_FIRST",self.audit(altered))
        self.assertIn("VE_ORDER",self.audit(altered))
        altered=deepcopy(self.v)
        altered["general"].pop(9)
        self.assertIn("VE_COVERAGE",self.audit(altered))

    def test_copy_counts_and_component_distribution(self):
        self.assertIn("VE_QUANTITY",self.audit(self.change("general.4.count",1)))
        self.assertIn("VE_DISTRIBUTION",self.audit(self.change("general.4.copies.1.place","П1")))
        self.assertIn("VE_FOLDER",self.audit(self.change("general.4.copies.1.place","Ф1")))
        self.assertIn("VE_CONTAINER",self.audit(self.change("containers.0.place","коробка")))
        self.assertIn("VE_CONTAINERS",self.audit(self.change("containers",list(reversed(self.v["containers"])))))

    def test_invalid_or_ambiguous_indices(self):
        for path,value in (("general.4.copies.1.number",1),("general.0.copies.0.number",True),
                           ("general.0.copies.0.place","П3"),("containers.0.place","П1"),
                           ("containers.2.place","П2"),("containers.1.index",1),
                           ("containers.2.copy",False),("containers.2.place","Ф8"),
                           ("general.3.document","ПРИМЕР.020Э5"),("general.0.count",True),
                           ("general.1.document",self.v["general"][2]["document"])):
            with self.subTest(path=path),self.assertRaises(ValueError):
                self.audit(self.change(path,value))

    def test_source_error_and_atomicity(self):
        source=self.root/"copy"
        shutil.copytree(SOURCE,source)
        info=source/"ved.json"
        info.unlink()
        write_json(info,self.change("general.5.document","ПРИМЕР.020ИМ ред. 2"))
        result=ved.build(source,self.out,cable=CABLE)
        self.assertFalse(result["ok"])
        self.assertEqual(set(result["sha256"]),{"REVIEW.md"})
        self.assertEqual(result["issues"][0]["code"],"VE_REFERENCE")
        with self.assertRaisesRegex(ValueError,"новый каталог"):
            ved.build(source,self.out,cable=CABLE,check_only=True)
        info.unlink()
        write_json(info,self.v)
        edited=self.root/"edited"
        def change(*args):
            info.write_text(info.read_text(encoding="utf-8")+"\n",encoding="utf-8")
        with patch("ved_records.blank",side_effect=change),self.assertRaisesRegex(ValueError,"изменились"):
            ved.build(source,edited,cable=CABLE,check_only=True)
        self.assertFalse(edited.exists())

    def test_title_and_empty_receipt_after_print(self):
        sheets=[]
        verify=Page.verify
        def track(sheet,page):
            sheets.append(sheet)
            return verify(sheet,page)
        with patch.object(Page,"verify",track):
            result=ved.build(SOURCE,self.out,cable=CABLE)
        self.assertTrue(result["ok"])
        self.assertFalse(result["complete"])
        self.assertEqual(len(result["missing"]),11)
        self.assertIn("ПРИМЕР.020ИМ ред. 1",result["missing"])
        self.assertEqual(len(result["printing"]["pages"]),2)
        self.assertEqual(result["printing"]["packing"][0]["empty"],68)
        self.assertEqual([x["empty"] for x in result["printing"]["folders"]],[26,0,14,0])
        self.assertEqual([x["minimum"] for x in result["folders"]],[14,8])
        self.assertEqual(set(result["sha256"]),{"VE.pdf","REVIEW.md","register.csv","packing.csv","packing.pdf","folders.pdf"})
        self.assertEqual(sheets[1].labels.count((177.5,274.5,"2",False)),1)
        with fitz.open(self.out/"VE.pdf") as book:
            self.assertEqual(len(book),2)
            self.assertIn("ИНДИКАТОР ЩИТОВОЙ",book[0].get_text())
            self.assertIn("Комплектность не подтверждена",book[1].get_text())
            book[0].draw_rect(fitz.Rect(65,33,79,36)*(1/MM),color=None,fill=(0,0,0))
            with self.assertRaises(ValueError):
                sheets[0].verify(book[0])
        with fitz.open(self.out/"packing.pdf") as page:
            x,y,a,b=sheets[2].blank[-1]
            page[0].draw_rect(fitz.Rect(x+1,y+1,a-1,b-1)*(1/MM),color=None,fill=(0,0,0))
            with self.assertRaises(ValueError):
                sheets[2].verify(page[0])

    def test_known_pages_and_unissued_documents_are_separate(self):
        issues,docs,boxes=ved_model.audit(self.data,self.m,self.v)
        self.assertFalse(issues)
        counts={"assembly":1,"mount":2,"manual":7,"diagram":1}
        proofs=[dict(role=d["role"],verified=d["role"] in counts,pages=counts.get(d["role"])) for d in docs]
        errors,plan=ved_folders.prepare(self.v,docs,boxes,proofs)
        self.assertFalse(errors)
        self.assertEqual([x["minimum"] for x in plan],[21,8])
        self.assertEqual([x["planned_pages"] for x in plan],[13,2])
        self.assertIn("ПРИМЕР.020РЭ ред. 1",plan[0]["unknown"])
        self.assertIn("ПРИМЕР.020ПС ред. 1",plan[1]["unknown"])
        self.assertIsNone(plan[0]["actual"])
        temporary=self.change("paper.temporary_changes",True)
        self.assertEqual([x["minimum"] for x in ved_folders.prepare(temporary,docs,boxes,proofs)[1]],[22,9])
        manual=next(x for x in proofs if x["role"]=="manual")
        manual["pages"]=486
        self.assertFalse(ved_folders.prepare(self.v,docs,boxes,proofs)[0])
        manual["pages"]=487
        self.assertEqual(ved_folders.prepare(self.v,docs,boxes,proofs)[0][0]["code"],"VE_CAPACITY")
        with self.assertRaises(ValueError):
            ved_folders.prepare(self.change("paper.printing","двусторонняя печать"),docs,boxes,proofs)

    def test_measured_mount_and_manual_use_the_identical_survey(self):
        _,docs,_=ved_model.audit(self.data,self.m,self.v)
        hashes=dict(self.data[1])
        files=dict(self.data[0])
        files["observations.json"]=SOURCE/"observations.json"
        sha=hashes["observations.json"]=digest(files["observations.json"])
        settings={"print_font_sha256":"a"*64,"draft_osifont":False}
        for role in ("manual","mount"):
            entry=next(x for x in docs if x["role"]==role)
            required=ved_evidence.expected(role,self.data[1])
            required["observations.json"]=sha
            pdf=ved_evidence.ARTIFACTS[role]
            hashes[role+"/"+pdf]="d"*64
            obj=dict(ok=True,issues=[],check_only=False,designation=entry["code"],revision=entry["version"],
                     input_sha256=required,sha256={pdf:"d"*64},printing=settings,drawing=settings)
            ved_evidence.confirm(role,entry,obj,self.data,files,hashes,settings)
            obj["input_sha256"]["observations.json"]="0"*64
            with self.assertRaisesRegex(ValueError,"Другой состав"):
                ved_evidence.confirm(role,entry,obj,self.data,files,hashes,settings)

    def test_evidence_has_per_document_sources(self):
        inputs=self.data[1]
        for k,n in (("assembly",5),("mount",11),("diagram",12),("manual",13)):
            with self.subTest(k=k):
                self.assertEqual(len(ved_evidence.expected(k,inputs)),n)
        self.assertEqual(set(ved_evidence.expected("assembly",inputs)),
                         {"assembly.json","parts.csv","catalog.json","wiring.csv","control.json"})

    @unittest.skipUnless(shutil.which("inkscape"),"Inkscape")
    def test_proof_reopened_even_if_hash_is_changed_along_with_pdf(self):
        assembly=self.root/"diagram"
        proof=e5.build(SOURCE,assembly,cable=CABLE)
        result=ved.build(SOURCE,self.out,cable=CABLE,e5=assembly,check_only=True)
        self.assertEqual(result["verified_drafts"],1)
        self.assertEqual(len(result["missing"]),10)
        self.assertFalse(result["complete"])
        self.assertNotIn("ПРИМЕР.020Э5 ред. 1",result["missing"])
        report=assembly/"checks.json"
        pdf=assembly/"E5.pdf"
        with fitz.open(pdf) as doc:
            doc[0].draw_rect(fitz.Rect(142,56,151,58)*(1/MM),color=None,fill=(1,1,1),overlay=True)
            data=doc.tobytes()
        pdf.write_bytes(data)
        proof["sha256"]["E5.pdf"]=digest(pdf)
        report.unlink()
        write_json(report,proof)
        corrupted=ved.build(SOURCE,self.root/"changed",cable=CABLE,e5=assembly)
        self.assertFalse(corrupted["ok"])
        self.assertEqual(corrupted["issues"][0]["code"],"VE_PROOF")
        self.assertEqual(set(corrupted["sha256"]),{"REVIEW.md"})
        self.assertNotIn("Изменился PDF",corrupted["issues"][0]["actual"])
        proof["input_sha256"]["panel.json"]="f"*64
        report.unlink()
        write_json(report,proof)
        stale=ved.build(SOURCE,self.root/"stale",cable=CABLE,e5=assembly)
        self.assertIn("Другой состав",stale["issues"][0]["actual"])


if __name__=="__main__":
    unittest.main()
