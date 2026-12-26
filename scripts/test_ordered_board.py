"""Synthetic KiCad 10 and PE3 checks. No real board or production identifiers."""
from pathlib import Path
import tempfile
import unittest
import csv

import inventory
import papertrace

try:
    import sexpdata
except ImportError:
    sexpdata = None


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

class Cases(Files):
    def test_independent_private_and_public(self):
        path = self.root / "example.kicad_sch"
        path.write_text('''(kicad_sch (symbol
        (property "Reference" "Q7" (at 4 5 0) (hide yes))
        (property "private" "field with that name")
        (property private "Позиция" "VT2" (at 10 20 0))
        (property private "Номинал" "Demo" (at 30 40 0) (effects (hide yes)))
        (property private "empty" "")))''',encoding="utf-8")
        sym = inventory.parse(path)[1]
        self.assertEqual(inventory.props(sym), {
            "reference":"Q7", "private":"field with that name", "позиция":"VT2",
            "номинал":"Demo", "empty":""})
        self.assertEqual(papertrace.anchor(sym, "Позиция"), dict(x=10,y=20,angle=0,hidden=False))
        self.assertTrue(papertrace.anchor(sym, "номинал")["hidden"])
        self.assertTrue(papertrace.anchor(sym, "reference")["hidden"])
        sym.append(["property","private","Позиция","VT3",["at","1","2","0"]])
        self.assertIsNone(papertrace.anchor(sym, "позиция"))

    @unittest.skipUnless(sexpdata, "requires sexpdata")
    def test_polyline_body_and_distinct_units(self):
        import check_clearances as gap
        # The two sections share a physical reference. Their contours still
        # have to be compared to one another.
        shape = '''(symbol "X_Part_%d_1"
          (polyline (pts (xy -5 -5)(xy 5 -5)(xy 5 5)(xy -5 5)(xy -5 -5)))
          (pin input line (at -9 0 0) (length 0) (number "%d"))
          (polyline (pts (xy -9 0)(xy -5 0))))'''
        sym = '''(symbol (lib_id "demo:multi") (at 30 %d 0) (unit %d)
                 (property "Reference" "U17") (property private "Позиция" "DD3.%d"))'''
        path = self.root / "logic.kicad_sch"
        path.write_text('(kicad_sch (lib_symbols (symbol "demo:multi" ' +
                        shape % (1,1) + shape % (2,3) + '))' +
                        sym % (10,1,1) + sym % (21,2,2) + ')', encoding="utf-8")
        segments, devices, leads = gap.scan(path)
        self.assertEqual(devices, {"U17.1", "U17.2"})
        self.assertEqual(leads, {"U17.1:1", "U17.2:3"})
        self.assertEqual(min(diff for diff, a, b in gap.intervals(segments)), 1.0)
        self.assertIsNone(gap._rect_outline([(0,0),(2,0),(1,1),(0,1),(0,0)]))
        self.assertIsNone(gap._rect_outline([(0,0),(2,0),(2,1),(0,1)]))


class Review(Files):
    def primary(self, symbol, number):
        return f'''(symbol (lib_id "demo:generic") (unit 1) (uuid "{symbol}")
          (in_bom yes) (on_board yes) (dnp no)
          (property "Reference" "{symbol}" (at 0 0 0) (hide yes))
          (property "Value" "demo")
          (property private "Позиция" "VT{number}" (at {number*12} 12 0)))'''

    def test_swap_aliases_without_any_net_change(self):
        path = self.root / "board.kicad_sch"
        path.write_text('(kicad_sch (uuid "u") (sheet_instances (path "/" (page "1")))' +
                        self.primary("Q8", 1) + self.primary("Q9", 2) + ')', encoding="utf-8")
        names={"Q8":"VT1", "Q9":"VT2"}
        n, issues = papertrace.printed_aliases(path,names,"Позиция")
        self.assertEqual((n,issues),(2,[]))
        _, issues = papertrace.printed_aliases(path,{"Q8":"VT2","Q9":"VT1"},"Позиция")
        self.assertEqual([x["code"] for x in issues], ["field_mismatch"]*2)
        _, issues = papertrace.printed_aliases(path,names)
        self.assertEqual([x["code"] for x in issues], ["field_hidden"]*2)
        with self.assertRaises(ValueError):
            papertrace.printed_aliases(path,{"Q8":"VT1"})

    def test_paper_only_swap(self):
        try:
            import fitz
        except ImportError:
            self.skipTest("requires PyMuPDF")
        path = self.root / "board.kicad_sch"
        path.write_text('(kicad_sch (uuid "u") (sheet_instances (path "/" (page "1")))' +
                        self.primary("Q8", 1) + self.primary("Q9", 2) + ')', encoding="utf-8")
        names={"Q8":"VT1", "Q9":"VT2"}
        for ix, labels in enumerate([("VT1","VT2"),("VT2","VT1")]):
            pdf=self.root/f"{ix}.pdf"
            with fitz.open() as doc:
                page=doc.new_page()
                for n,label in enumerate(labels,1):
                    page.insert_text((12*n/papertrace.MM,12/papertrace.MM),label,fontsize=9)
                doc.save(pdf)
            _, issues=papertrace.printed_aliases(path,names,"Позиция",pdf)
            self.assertEqual([x["code"] for x in issues],["print_anchor"]*(ix*2))

    def test_number_scope(self):
        from pe3review import numbering
        names, starts = numbering(["U8","U9","R1"],{"U8":"DA5","U9":"DD1"})
        self.assertEqual(starts, {"DA":5})
        self.assertEqual(names["R1"],"R1")
        for table in ({"C5":"C1"},{"Q8":"Q9"},{"Q8":"VT0"},{"Q8":"VТ1"}):
            with self.subTest(table=table),self.assertRaises(ValueError):
                numbering(["Q8","Q9"],table)

    def test_series_parallel_and_different_returns(self):
        from pe3review import candidates
        def component(value):
            return dict(value=value,MPN="demo",dnp=False,exclude_from_bom=False,
                        exclude_from_board=False)
        parts={f"C{i}":component("47n") for i in range(1,6)}
        parts.update(R1=component("120 ohm"),R2=component("80 Ом"))
        parts["C5"]["dnp"]=True
        groups={
            (("C1","1"),("C2","2"),("C3","1"),("C4","1"),("C5","1")):"BUS",
            (("C1","2"),("C2","1"),("C5","2"),("R1","1")):"/a/RET",
            (("C3","2"),("C4","2"),("R2","2")):"/b/RET",
            (("R1","2"),("R2","1")):"middle"}
        tested = list(candidates(parts,groups,{}))
        self.assertEqual([(t["refs"],t["equivalent_si"]) for t in tested],
            [(["C1","C2"],"9.4E-8"),(["C3","C4"],"9.4E-8"),(["R1","R2"],"2E+2")])
        groups[(("R1","2"),("R2","1"),("X2","1"))]=groups.pop((("R1","2"),("R2","1")))
        self.assertEqual(len(list(candidates(parts,groups,{}))),2)

    def test_parallel_resistors_and_series_capacitors(self):
        from pe3review import candidates
        def component(value):
            return dict(value=value,MPN="demo",dnp=False,exclude_from_bom=False,
                        exclude_from_board=False)
        parts=dict(R1=component("2k"),R2=component("2000 Ом"),C1=component("22u"),
                   C2=component("22 мкФ"))
        groups={(("R1","1"),("R2","1"),("C1","2")):"a",
                (("R1","2"),("R2","2"),("C2","2")):"b",
                (("C1","1"),("C2","1")):"middle"}
        tested = list(candidates(parts,groups,{}))
        self.assertEqual([(t["mode"],t["equivalent_si"]) for t in tested],
                         [("parallel","1E+3"),("series","0.000011")])
        parts["R1"]["value"]="choose at test"
        self.assertIsNone(next(candidates(parts,groups,{}))["equivalent_si"])


class Quantities(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.csv = Path(tmp.name) / "parts.csv"

    def write(self, rows):
        from pe3pdf import HEADER
        with self.csv.open("w",encoding="utf-8-sig",newline="") as out:
            csv.writer(out).writerows([HEADER,*rows])

    def test_zero_needs_unconditional_note(self):
        from pe3pdf import read_items
        for row in [("R1","10 кОм",0,""),("R1","10 кОм",0,"Не закупать"),
                    ("R1","10 кОм",0,"Не устанавливать в исполнении 01"),
                    ("R1","10 кОм",0,"DNP. Установить"),("R1","10 кОм",0,"Не DNP"),
                    ("R1*","10 кОм",0,"Не устанавливать"),("R1","",0,"DNP")]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.write([row])
                read_items(self.csv, True)
        self.write([("R1","10 кОм",0,"DNP"),("R2","10 кОм",0,"DNP"),
                    ("R3","10 кОм",1,"DNP"),("R4","10 кОм",0,"Исх. R8. Л. 2. Не устанавливать.")])
        items = read_items(self.csv,True)
        self.assertEqual([x.label for x in items],["R1","R2","R3","R4"])
        self.assertEqual([x.quantity for x in items],[0,0,1,0])
        self.assertEqual(sum(x.positions for x in items),4)

    def test_zero_round_trip_and_mutation(self):
        import listcheck, listpdf, pe3xlsx, pe3pdf
        import openpyxl
        font=next((x for x in pe3pdf.FONTS if x.is_file()),None)
        if not font:
            self.skipTest("requires an installed test font")
        rows=[("R1","10 кОм",1,""),("R2","10 кОм",1,""),
              ("R3","10 кОм",0,"Не устанавливать"),("R4","10 кОм",1,"")]
        self.write(rows)
        xlsx, pdf = (self.csv.with_suffix(e) for e in (".xlsx",".pdf"))
        for mod,path in [(pe3xlsx,xlsx),(pe3pdf,pdf)]:
            self.assertEqual(mod.generate(self.csv,path,"Плата",font_path=font,compact=True),(1,4))
        for report in [listcheck.check(self.csv,xlsx),
                       listpdf.check(self.csv,pdf,compact=True,font_path=font)]:
            self.assertEqual(report["positions"],4)
            self.assertEqual(report["entries"],3)
            self.assertEqual(report["positions_by_page"],[4])
        book=openpyxl.load_workbook(xlsx)
        sheet=book.active
        label=next(c for row in sheet for c in row if c.value=="R3")
        qty=next(c.column for c in sheet[1] if c.value=="Кол.")
        self.assertEqual(sheet.cell(label.row,qty).value,0)
        sheet.cell(label.row,qty).value=1
        book.save(xlsx)
        book.close()
        with self.assertRaises(ValueError):
            listcheck.check(self.csv,xlsx)
        self.write([*rows[:2],("R3","10 кОм",1,"Не устанавливать"),rows[-1]])
        with self.assertRaises(ValueError):
            listpdf.check(self.csv,pdf,compact=True,font_path=font)


if __name__ == "__main__":
    unittest.main()
