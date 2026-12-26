"""Integration tests with the synthetic PCB and generated, local KiCad artefacts."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import tempfile
import unittest

from openpyxl import load_workbook

import boardreview as br
from test_rulecheck import example

EX = Path(__file__).resolve().parents[1]/"examples"
PCB = EX/"pcb/board.kicad_pcb"
BASE = dict(revision="A", bom=EX/"mounting/bom.csv", plan=EX/"pcba/assembly.json",
            fit=EX/"mounting/fit.json")


class BoardReview(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "Приёмка"
        self.orig = PCB.read_bytes()

    def tearDown(self):
        self.assertEqual(self.orig, PCB.read_bytes())

    def report(self, name, src):
        path = self.root / (name+".json")
        path.write_text(json.dumps(src), encoding="utf-8")
        return path

    def paste(self, ref, side="Top", count=2, project="board"):
        p = self.root / (ref+".gbr")
        s = f"%TF.FileFunction,Paste,{side}*%%TF.ProjectId,{project},x,A*%%TO.C,{ref}*%"
        p.write_text(s+"X1Y2D03*"*count+"M02*",encoding="utf-8")
        return p

    def test_numeric_zero_name_is_not_an_unassigned_track(self):
        path = self.root / "nets.kicad_pcb"
        rows = [f'(segment (start 110 99) (end 115 99) (width 0.3) (layer "F.Cu") '
                f'(net {net}) (uuid "{uid}"))'
                for net, uid in [(0, "a"), ('""', "b"), ('"0"', "a"), ('"0"', "c")]]
        path.write_text(self.orig.decode("utf-8").rstrip()[:-1] + " ".join(rows) + ")", encoding="utf-8")
        issues = br.review(path)["issues"]
        labels = {i["location"].split(" · ")[1] for i in issues if i["code"] == "coincident"}
        self.assertEqual(labels, {"без цепи", "0"})
        places = next(i["location"] for i in issues if i["code"] == "uuid")
        self.assertIn(" · без цепи · ", places)
        self.assertIn(" · 0 · ", places)

    def test_book_and_no_overwrite(self):
        doc = br.run(PCB, self.out, paste=[self.paste("R2")], **BASE)
        self.assertEqual(doc["dnp"],["R2"])
        self.assertEqual(doc["details"]["paste"][0]["dnp_flashes"],2)
        self.assertIn("dnp", {x["code"] for x in doc["issues"]})
        self.assertEqual(doc,json.loads((self.out/"review.json").read_bytes()))
        wb = load_workbook(self.out/"review.xlsx")
        self.assertEqual(wb.worksheets[1].max_row,len(doc["issues"])+6)
        wb.close()
        with self.assertRaises(FileExistsError):
            br.run(PCB,self.out)

    def test_wrong_side_count_and_project(self):
        for ref, count, project, issue in [("R1",2,"board","unexpected_side"),
                                           ("C1",1,"board","flash_count"),
                                           ("C1",2,"other","project_id")]:
            doc = br.review(PCB,paste=[self.paste(ref,"Bot",count,project)])
            self.assertIn(issue,[r["code"] for r in doc["issues"]])
            self.assertNotEqual(next(c for c in doc["checks"] if c["name"]=="B.Paste")["status"],"проверено")

    def test_bom_dnp_not_silently_discarded(self):
        p = self.root/"bom.csv"
        p.write_text(BASE["bom"].read_text().replace("R1,1,1k,no","R1,0,1k,yes"))
        doc = br.review(PCB,bom=p,paste=[self.paste("R1")])
        self.assertIn("R1",doc["dnp"])
        self.assertIn("bom_dnp",[i["code"] for i in doc["issues"]])
        self.assertEqual(doc["details"]["paste"][0]["dnp_flashes"],2)

    def test_erc_hierarchy(self):
        sch = EX/"kicad-rc/rc.kicad_sch"
        r = example("erc")
        r["source"] = sch.name
        a = br.review(PCB,schematic=sch,erc=self.report("erc",r))
        self.assertIn("sheet_paths",[i["code"] for i in a["issues"]])
        r["sheets"][0]["uuid_path"] = a["details"]["scheme"]["sheets"][0]["path"]
        b = br.review(PCB,schematic=sch,erc=self.report("erc",r))
        self.assertNotIn("sheet_paths",[i["code"] for i in b["issues"]])

    def test_external_inputs_and_atomic_failure(self):
        r = self.report("bad",example())
        for wrong in [dict(drc=r),dict(diagnostic_drc=r),
                      dict(kicad=True,drc=r),dict(diagnostic=True),
                      dict(paste=[self.paste("R1"),self.paste("R2")])]:
            with self.assertRaises(ValueError):
                br.run(PCB,self.out,**wrong)
            self.assertFalse(self.out.exists())

    def test_comparison_and_escaping(self):
        raw = example()
        raw["source"] = PCB.name
        raw["ignored_checks"] = [dict(key="example",description="Test")]
        first = self.report("base",raw)
        raw["ignored_checks"] = []
        raw["violations"] = [dict(description="<script>raw()</script>",severity="warning",
                                  items=[],type="example",pos=dict(x=1,y=4),layer="F.Cu")]
        doc = br.run(PCB,self.out,drc=first,diagnostic_drc=self.report("alt",raw))
        self.assertEqual(len(doc["details"]["comparisons"]["drc"]["added"]),1)
        html = (self.out/"review.html").read_text(encoding="utf-8")
        self.assertIn("F.Cu",html)
        self.assertNotIn("<script>raw()",html)
        self.assertIn("&lt;script&gt;raw()",html)

    def test_inconsistent_or_invalid_totals(self):
        from boardhtml import render
        doc = br.run(PCB, self.out, **BASE)
        original = doc["summary"]["conflict"]
        for invalid in ("<b>1</b>", original + 1, False):
            doc["summary"]["conflict"] = invalid
            with self.assertRaisesRegex(ValueError, "Сводка"):
                render(doc)

    def test_coverage_for_ready_files_and_revision(self):
        r = example("erc")
        sch = EX/"kicad-rc/rc.kicad_sch"
        r["source"] = sch.name
        r["sheets"][0]["uuid_path"] = br.review(PCB,schematic=sch)["details"]["scheme"]["sheets"][0]["path"]
        erc = self.report("erc",r)
        doc = br.review(PCB, schematic=sch, erc=erc, diagnostic_erc=erc,
                        paste=[self.paste("C1","Bot")])
        observed = {c["name"]: c["status"] for c in doc["checks"]}
        self.assertEqual(observed["ERC"], "частично")
        self.assertEqual(observed["ERC · сравнение"], "частично")
        self.assertEqual(observed["B.Paste"], "частично")
        wrong = br.review(PCB, revision="Z")
        self.assertEqual(wrong["checks"][0]["status"], "есть замечания")
        self.assertIn("revision",[i["code"] for i in wrong["issues"] if i["source"]=="Реквизиты"])

    def test_map_reference_and_numbers(self):
        doc = br.run(PCB, self.out, paste=[self.paste("R2")], **BASE)
        html = (self.out/"review.html").read_text(encoding="utf-8")
        item = next(i for i in doc["issues"] if i["code"]=="dnp")
        num = item["number"]
        part = doc["details"]["mount"]["positions"]["R2"]
        self.assertEqual(item["points_mm"],[[part["x"],part["y"]]])
        self.assertIn(f'id="pin-{num}"',html)
        self.assertIn(f'id="issue-{num}"',html)
        self.assertIn('id="locator"',html)
        book = load_workbook(self.out/"review.xlsx")
        self.assertEqual(book.worksheets[1].cell(num+6,7).value,str(num))
        book.close()

    def test_untrusted_markup_in_map(self):
        import boardmap
        from copy import deepcopy
        doc = br.review(PCB, paste=[self.paste("R2")], **BASE)
        dnp = next(i for i in doc["issues"] if i["code"]=="dnp")
        dnp["location"] = 'a</title><script>unexpected()</script>'
        html = boardmap.render(doc)
        self.assertNotIn("<script>",html)
        self.assertIn("&lt;script&gt;",html)
        changed = deepcopy(doc)
        changed["details"]["tracks"]["axes"] = [[2,3,float("nan"),4]]
        with self.assertRaisesRegex(ValueError,"координаты"):
            boardmap.render(changed)

    def test_after_export_change(self):
        generated = dict(input_sha256={"pcb":{PCB.name:"outdated"},"sch":{}},
                         version="10", limitations=[], parity=False,refill=False)
        with self.assertRaisesRegex(ValueError,"изменились"):
            br.review(PCB, generated=generated)

    def test_strict_exit(self):
        with redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):
            self.assertEqual(br.main([str(PCB),str(self.out)]),0)
            self.assertEqual(br.main([str(PCB),str(self.out)]),2)
            self.assertEqual(br.main([str(PCB),str(self.root/"two"),"--strict"]),1)
            self.assertEqual(br.main([str(PCB),str(self.root/"three"),"--revision","B"]),1)

    def test_loss_of_project_characters(self):
        board = self.root/"Блок 1.kicad_pcb"
        board.write_text(PCB.read_text().replace('(rev "A")','(rev "Б 1.2")'))
        gerber = self.paste("R1",project="____ 1")
        gerber.write_text(gerber.read_text().replace(",x,A*", ",x,_ 1.2*"))
        doc = br.review(board,paste=[gerber])
        self.assertIn("project_encoding", [r["code"] for r in doc["issues"]])
        self.assertNotIn("project_id", [r["code"] for r in doc["issues"]])
        gerber.write_text(gerber.read_text().replace("_ 1.2*", "_ 1.1*"))
        doc = br.review(board,paste=[gerber])
        self.assertIn("project_id", [r["code"] for r in doc["issues"] if r["level"]=="conflict"])

    def test_title_number(self):
        tmp = self.root / PCB.name
        tmp.write_text(PCB.read_text().replace('Учебный модуль','Модуль версия 1.1').replace('(rev "A")','(rev "1.2")'))
        self.assertIn("title_version",[x["code"] for x in br.review(tmp)["issues"]])


if __name__=="__main__":
    unittest.main()
