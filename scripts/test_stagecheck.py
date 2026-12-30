"""Проверка по независимым табличным, печатным и монтажным данным учебного изделия."""
from contextlib import redirect_stdout, redirect_stderr
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

from openpyxl import Workbook
from reportlab.pdfgen.canvas import Canvas

import stagecheck as sc


class AssemblyStages(unittest.TestCase):
    bounds = (25, 85, 180, 300, 550, 80, 350)
    regions = (("А", 3, 3), ("Б", 4, 4))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.w, self.p, self.pcb = [Path(tmp.name)/f for f in ("card.xlsx","steps.pdf","a.kicad_pcb")]
        book = self.book = Workbook()
        a = book.active
        a.title = "А"
        b = book.create_sheet("Б")
        for ws in a,b:
            ws.append([*sc.BOM,"LCSC"])
        a.append(["Установить","R1-R2",2,"10 k","SMD","TEST-K","R_06","P1"])
        a.append(["DNP","R3",0,"22 k","SMD","TEST-G","R_06","P2"])
        a.append(["Пайка","JP2",0,"Bridge","Pad","","JP",""])
        b.append(["Установить","R1",1,"22 k","SMD","TEST-G","R_06","P2"])
        jobs = book.create_sheet("Пайка")
        jobs.append([*sc.JOBS,"LCSC","Статус"])
        for ref in "R1","R2":
            jobs.append(["А",ref,"S1","10 k","SMD","TEST-K","P1","Ожидает"])
        jobs.append(["А","R3","DNP","22 k","SMD","TEST-G","P2","Пропуск"])
        jobs.append(["А","JP2","S1","Bridge","Pad","","","Ожидает"])
        jobs.append(["Б","R1","T1","22 k","SMD","TEST-G","P2","Ожидает"])
        steps = book.create_sheet("Этапы")
        steps.append(["Этап","Стр. PDF","Позиции"])
        steps.append(["S1",1,"R1, R2, JP2"])
        steps.append(["T1",2,"R1"])
        self.a = [("S1","R1, R2","10 k","TEST-K"),("S1","JP2","Bridge","")]
        self.b = [("T1","R1","22 k","TEST-G")]
        self.page1 = "S1    R1 R2 JP2"

    def read(self, boards=("А","Б")):
        self.book.save(self.w)
        audit = sc.Review()
        audit.read(self.w,boards)
        return audit

    def print_pdf(self):
        pdf = Canvas(str(self.p), pagesize=(600,800))
        for label in self.page1,"T1    R1":
            pdf.drawString(35,720,label)
            pdf.showPage()
        for data in self.a,self.b:
            # Write right to left to exercise sorting by geometry, not content order.
            for k,row in enumerate(data):
                for x,s in reversed(list(zip((35,100,190,320),row))):
                    pdf.drawString(x,690-32*k,s)
            pdf.showPage()
        pdf.save()

    def compare(self, regions=regions, bounds=bounds):
        audit = self.read()
        self.print_pdf()
        audit.compare_pdf(self.p,regions,bounds)
        return audit

    def codes(self, check):
        return {r["code"] for r in check.issues}

    def write_board(self, amend=lambda text:text):
        rows = ['(kicad_pcb (version 20240101) (title_block (rev "D"))']
        for ref,mpn,fp,flag in (("R1","TEST-K","R_06","smd"),("R2","TEST-K","R_06","smd"),
                                ("R3","TEST-G","R_06","smd dnp"),("JP2","","JP","smd"),
                                ("H1","","Hole","exclude_from_bom")):
            rows.append(f'(footprint "demo:{fp}" (layer "F.Cu") (at 4 2) (attr {flag}) '
                        f'(property "Reference" "{ref}") (property "MPN" "{mpn}"))')
        self.pcb.write_text(amend("\n".join(rows)+")"),encoding="utf-8")

    def test_roundtrip(self):
        check = self.compare()
        self.assertEqual(check.issues,[])
        c = check.counts
        self.assertEqual((c["bom"],c["fit"],c["bridge"],c["skip"]),(5,3,1,1))
        self.assertEqual((c["print_expected"],c["print_found"],c["print_rows"],c["print_positions"]),(4,4,3,4))
        self.assertEqual((c["stages_found"], c["pdf_pages"], c["table_pages"]),(2,4,2))
        selection = check.select_stage("А","S1")
        self.assertEqual(selection["page"],1)
        self.assertEqual([p["ref"] for p in selection["parts"]],["R1","R2","JP2"])
        self.assertEqual(selection["parts"][0]["mpn"],"TEST-K")
        self.assertEqual(selection["parts"][-1]["action"],"Пайка")
        with self.assertRaisesRegex(ValueError,"этапа"):
            check.select_stage("Б","S1")
        for k,src in (("workbook",self.w),("pdf",self.p)):
            self.assertEqual(check.result()["evidence"][k]["sha256"],sha256(src.read_bytes()).hexdigest())

    def test_same_mpn_new_application(self):
        self.b[0]=("T1","R1","OPTION","TEST-G")
        q = self.compare().result()
        self.assertEqual((q["errors"],q["review"]),(0,1))
        r, = q["issues"]
        self.assertEqual((r["code"],r["location"],r["board"],r["ref"]),
                         ("print-value","PDF 4 · строка 1","Б","R1"))
        self.assertIn("OPTION",r["text"])

    def test_silent_vendor_or_reference_change(self):
        self.book["Пайка"]["F3"]="test-k"
        self.book["Пайка"]["G3"]="P9"
        self.book["Пайка"]["E3"]="THR"
        self.book["Пайка"]["D3"]="10 K"
        self.assertEqual(self.codes(self.compare()),{"mpn","stock","type","value","print-mpn","print-value"})

    def test_board_identity_not_a_global_list(self):
        self.a,self.b=self.b,self.a
        self.assertTrue({"print-step","print-mpn","print-extra","print-missing"}<=self.codes(self.compare()))

    def test_stage_shift(self):
        self.book["Этапы"]["B2"]=2
        self.book["Этапы"]["C2"]="R1, R3"
        self.a[0]=("T1","R1, R2","10 k","TEST-K")
        self.assertTrue({"page-step","step-member","page-ref","print-step"}<=self.codes(self.compare()))

    def test_exact_tokens(self):
        self.page1="S10   R11 R2 JP2"
        check=self.compare()
        self.assertEqual(self.codes(check),{"page-step","page-ref"})
        self.assertEqual([x["ref"] for x in check.issues if x["code"]=="page-ref"],["R1"])
        self.book["Этапы"]["B2"]=7
        self.assertEqual(self.codes(self.compare()),{"no-page"})

    def test_dnp_and_bridge(self):
        self.book["А"]["C3"]=1
        self.book["А"]["F4"]="TEST-J"
        self.book["Пайка"]["H4"]="Запаяно"
        self.book["Пайка"]["H5"]="Пропуск"
        self.a.append(("S1","R3","22 k","TEST-G"))
        self.a[1]=("S1","JP2","Bridge","TEST-J")
        check = self.compare()
        self.assertEqual(self.codes(check),{"quantity","bridge-part","print-extra","mpn","print-bridge","status"})
        self.assertEqual(sum(r["code"]=="status" for r in check.issues),2)
        self.book["Пайка"]["C4"]="S1"
        self.assertTrue({"population","step-member"}<=self.codes(self.read()))

    def test_different_footprints_and_missing_item(self):
        self.book["Б"]["F2"]="TEST-K"
        self.book["Б"]["G2"]="R_08"
        self.book["Пайка"].delete_rows(3)
        check = self.read()
        self.assertTrue({"membership","step-member","several-footprints"}<=self.codes(check))
        r, = [r for r in check.issues if r["code"]=="several-footprints"]
        self.assertTrue(all(t in r["text"] for t in ("R_06","R_08","А / R1","Б / R1")))

    def test_ambiguous_stage(self):
        self.book["Пайка"]["C6"]="S1"
        steps = self.book["Этапы"]
        steps["A3"]="S1"
        with self.assertRaisesRegex(ValueError,"однозначно"):
            self.read()
        steps["D1"],steps["D2"],steps["D3"]="Плата","А","Б"
        self.assertEqual(self.read().issues,[])
        check = self.compare()
        self.assertIn("page-board", self.codes(check))

    def test_deny_ambiguous_inputs(self):
        for sheet,cell,value in (("А","B2","R1, R1"),("А","B3","R2"),("А","A2","unknown"),
                                 ("Пайка","B3","R1"),("Пайка","A3","В"),("А","C2","=1+1"),
                                 ("А","C2",True),("Этапы","B2","0"),("А","B2","R1–R9999999"),
                                 ("Пайка","H1","Этап"), ("Пайка","D2",None), ("А","B3","???")):
            with self.subTest(sheet=sheet,cell=cell,value=value):
                ws=self.book[sheet]
                was=ws[cell].value
                ws[cell]=value
                with self.assertRaises(ValueError):
                    self.read()
                ws[cell]=was
        with self.assertRaises(ValueError):
            self.read(("Б",))
        with self.assertRaises(ValueError):
            self.read(("А","А"))

    def test_no_blind_pdf_success(self):
        for table,bounds in ((self.regions,None),(None,self.bounds),(self.regions,(25,85,80,300,550,80,350)),
                           ((("А",3,4),("Б",4,4)),self.bounds),(self.regions,(25,85,180,300,550,380,460)),
                           (self.regions,(25,85,180,300,650,80,350)),(self.regions,(25,85,180,300,550,0,float("nan")))):
            with self.subTest(table=table,bounds=bounds),self.assertRaises(ValueError):
                self.compare(table,bounds)
        self.a.append(self.a[0])
        with self.assertRaisesRegex(ValueError,"Повтор"):
            self.compare()
        del self.a[-1]
        self.assertEqual(self.codes(self.compare(self.regions[:1])),{"print-missing"})

    def test_pcb_review(self):
        self.write_board()
        q=self.read()
        q.compare_board("А","D",self.pcb)
        self.assertEqual(q.issues,[])
        self.assertEqual(q.evidence["boards"]["А"]["excluded"],["H1"])
        self.assertEqual(q.evidence["boards"]["А"]["compared"],4)
        with self.assertRaises(ValueError):
            q.compare_board("А","D",self.pcb)
        self.write_board(lambda s:s.replace("TEST-K","OTHER").replace("smd dnp","smd").replace("demo:JP","demo:BR"))
        q=self.read()
        q.compare_board("А","C",self.pcb)
        self.assertEqual(self.codes(q),{"revision"})
        q=self.read()
        q.compare_board("А","D",self.pcb)
        self.assertEqual(self.codes(q),{"pcb-dnp","pcb-mpn","pcb-footprint"})

    def test_cli_scope_and_status(self):
        self.read()
        self.print_pdf()
        cli = [str(self.w),"--board","А","--board","Б","--step","Б","T1"]
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(sc.main(cli+["--json"]),0)
        data = json.loads(out.getvalue())
        self.assertNotIn("pdf",data["evidence"])
        self.assertEqual(data["selected"]["parts"][0]["label"],"22 k")
        self.book["А"]["C2"]=1
        self.read()
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(sc.main(cli+["--pdf",str(self.p)]),1)
        self.assertIn("TEST-G",out.getvalue())
        self.assertIn("Ожидалось",out.getvalue())
        with redirect_stderr(StringIO()),self.assertRaises(SystemExit) as exc:
            sc.main(cli+["--table","А","3","4"])
        self.assertEqual(exc.exception.code,2)


if __name__=="__main__":
    unittest.main()
