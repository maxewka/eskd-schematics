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
    def test_sheet_table_requires_the_grid_and_all_terminal_anchors(self):
        def wire(*points):
            return ['polyline',['pts',*(['xy',str(x),str(y)] for x,y in points)]]
        def pin(n,y):
            return ['pin',['at','22',str(y),'180'],['number',str(n)]]
        doc=['kicad_sch',
             ['text','Конт.',['at','48','14','0']],
             ['text','Цепь',['at','37','14','0']],
             wire((30,10),(52,10),(52,34),(30,34),(30,10)),
             wire((44,10),(44,34)),wire((30,18),(52,18)),wire((30,26),(52,26))]
        sym=['symbol',['at','30','10','0'],['body_style','2']]
        lib=['symbol','J',['symbol','J_1_1',pin(1,-19)],
                          ['symbol','J_1_2',pin(1,-12),pin(2,-20)]]
        found=papertrace.table(sym,lib,'1',doc)
        self.assertTrue(found['detached'])
        self.assertEqual([found['x'],found['y'],found['name_x']],[48.,14.,37.])
        self.assertEqual([p['number'] for p in found['pins']],['1','2'])
        self.assertIsNone(papertrace.table(sym,lib,'1'))
        for malformed in (doc[:-1], doc[0:2]+doc[3:], doc+[doc[1]], doc+[doc[-1]]):
            self.assertIsNone(papertrace.table(sym,lib,'1',malformed))
        for changed in (['symbol',['at','30','12','0'],sym[-1]],
                        ['symbol',['at','29','10','0'],sym[-1]], sym+[['mirror','x']]):
            self.assertIsNone(papertrace.table(changed,lib,'1',doc))
        # Equal-height tables on a sheet must not be joined into one grid.
        extra=[wire((x,10),(x,34)) for x in (70,84,92)]
        self.assertIsNotNone(papertrace.table(sym,lib,'1',doc+extra))

    def test_signal_names_only_for_equal_groups(self):
        import compare_xml as cx
        inputs = [
            ("/bank/CTRL", "Net-(S1-CLK/IN)", "name_lost"),
            ("Net-(S2-CLK/IN)", "OSC", "name_added"),
            ("PWR", "RET", "name_changed"),
            ("Net-(A-1)", "/io/Net-(A-3)", "auto"),
            ("unconnected-(U7-Pad2)", "Net-(U2-Pad2)", "auto_kind_changed"),
            ("/io/CLEAR", "CLEAR", "path_only"),
        ]
        before = {(('A', str(i)),): a for i, (a, _, _) in enumerate(inputs)}
        after = {(('A', str(i)),): b for i, (_, b, _) in enumerate(inputs)}
        before[(("X1", "3"), ("X2", "7"))] = "TEST"
        after[(("X1", "3"),)] = "TEST"
        after[(("X2", "7"),)] = "Net-(X2-7)"
        s = cx.signal_review(before, after)
        self.assertEqual((s['matched_groups'],s['unmatched_before'],s['unmatched_after']), (6,1,2))
        self.assertEqual(s["counts"], {item[2]:1 for item in inputs})
        self.assertEqual(len(s["inspect"]), 4)
        self.assertEqual(s['inspect'][0], dict(change="name_lost", before="/bank/CTRL",
                         after="Net-(S1-CLK/IN)", sample_pin=("A","0"), contacts=1))

    def test_summary_is_strict(self):
        import json
        import subprocess
        import sys
        import compare_xml as cx
        xml = ('<export><components><comp ref="J1"><units><unit><pins><pin num="1"/>'
               '</pins></unit></units></comp></components><nets><net name="CLOCK" code="1">'
               '<node ref="J1" pin="1" pintype="output"/></net></nets></export>')
        a, b = self.root / "a.xml", self.root / "b.xml"
        a.write_text(xml, encoding="utf-8")
        b.write_text(xml.replace("CLOCK", "Net-(J1-1)").replace("output", "input"), encoding="utf-8")
        for flags in ([], ["--brief"], ["--brief","--ignore-sheet-path"]):
            p = subprocess.run([sys.executable, cx.__file__, str(a), str(b), *flags],
                               capture_output=True, check=False)
            self.assertEqual(p.returncode, 1)
            data = json.loads(p.stdout)
            self.assertFalse(data["ok"])
            self.assertEqual(data["signal_review"]["counts"], {"name_lost":1})
            self.assertEqual(data["pin_changes"], dict(missing=0,added=0,function=0,type=1))
            self.assertEqual(data['error_count'] if flags else len(data['errors']), 2)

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
            import pymupdf as fitz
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

    def test_identical_overprint_and_page_permutation(self):
        try:
            import pymupdf as fitz
        except ImportError:
            self.skipTest("requires PyMuPDF")
        from pe3review import brief
        main = self.root / "main.kicad_sch"
        leaf = self.root / "leaf.kicad_sch"
        main.write_text('''(kicad_sch (uuid root-id) (sheet_instances (path "/" (page "1")))
          (sheet (property "Sheetfile" "leaf.kicad_sch") (uuid leaf-id)
          (instances (project "main" (path "/root-id" (page "2")))))''' +
          self.primary("Q8", 1) + ')', encoding="utf-8")
        leaf.write_text('(kicad_sch (uuid leaf-id)' + self.primary("Q9", 2) + ')',
                        encoding="utf-8")
        labels = {"Q8":"VT1", "Q9":"VT2"}
        def check(name, order, delta):
            pdf = self.root / name
            with fitz.open() as doc:
                for n in order:
                    page = doc.new_page()
                    for dx in (0, delta):
                        page.insert_text((n*12/papertrace.MM+dx, 12/papertrace.MM),
                                         f"VT{n}", fontsize=9)
                doc.save(pdf)
            return papertrace.printed_aliases(main, labels, "Позиция", pdf)
        self.assertEqual(check("clean.pdf",(1,2),0),(2,[]))
        _, shifted = check("shifted.pdf",(1,2),1)
        self.assertEqual([x["nearby"] for x in shifted],[["VT1","VT1"],["VT2","VT2"]])
        _, moves = check("swapped.pdf",(2,1),0)
        self.assertEqual(brief({"review":moves})["page_order_to_review"], [
            dict(sheet="1",pdf_page="2",sections=["Q8.1"]),
            dict(sheet="2",pdf_page="1",sections=["Q9.1"])])

    def test_anchored_stroke_to_print(self):
        try:
            import pymupdf as fitz
        except ImportError:
            self.skipTest("requires PyMuPDF")
        path = self.root / "example.kicad_sch"
        path.write_text('(kicad_sch (uuid root) (sheet_instances (path "/" (page "1")))' +
                        self.primary("Q8", 1) + ')', encoding="utf-8")
        svg = self.root / "fresh.svg"
        svg.write_text('''<svg xmlns="http://www.w3.org/2000/svg" width="210mm" height="297mm"
          viewBox="0 0 210 297"><g>
          <text x="20" y="13.5" textLength="16" font-size="4" text-anchor="middle">VT1</text>
          <g class="stroked-text"><desc>VT1</desc><path d="M12 12 L14 13"/></g>
          </g></svg>''',encoding="utf-8")
        pdf = self.root / "proof.pdf"
        def run(x, *, label="VT1", with_svg=True):
            with fitz.open() as doc:
                page = doc.new_page()
                page.insert_text((x/papertrace.MM - fitz.get_text_length(label,fontsize=9)/2,
                                  12/papertrace.MM+3),label,fontsize=9)
                doc.save(pdf)
            hits = []
            _, out = papertrace.printed_aliases(path, {"Q8":"VT1"}, "Позиция", pdf,
                svgs=[svg] if with_svg else [], via_svg=hits)
            return len(hits),[x["code"] for x in out]
        self.assertEqual(run(20),(1,[]))
        for report in (run(20,with_svg=False), run(21), run(20,label="VT2")):
            self.assertEqual(report,(0,["print_anchor"]))
        svg.write_text(svg.read_text(encoding="utf-8").replace("<g>",'<g transform="scale(2)">'),
                       encoding="utf-8")
        self.assertEqual(run(20),(0,["print_anchor"]))
        with self.assertRaisesRegex(ValueError,"SVG"):
            papertrace.printed_aliases(path, {"Q8":"VT1"}, "Позиция", pdf, svgs=[svg,svg])

    def test_cross_across_cells_and_pin_only_dnp_mark(self):
        try:
            import pymupdf as fitz
        except ImportError:
            self.skipTest("requires PyMuPDF")
        tbl=dict(x=37.,name_x=24.,pins=[dict(x=42.,y=y) for y in (28,36,44)])
        pdf=self.root/"crosses.pdf"
        with fitz.open() as doc:
            for a,b,c,d,second in [(15,16,42,48,True),(41.8,27.8,42.2,44.2,True),
                                   (41,43,43,45,True),(15,16,42,48,False),(81,16,99,48,True)]:
                p=doc.new_page()
                pt=lambda x,y: (x/papertrace.MM,y/papertrace.MM)
                p.draw_line(pt(a,b),pt(c,d))
                if second:
                    p.draw_line(pt(a,d),pt(c,b))
            doc.save(pdf)
        for i,want in enumerate([["dnp_table"],["dnp_edge"],[],[],[]],1):
            marks=papertrace.cross_marks(pdf,str(i))
            self.assertEqual([k for k,_ in papertrace.table_obstructions(tbl,marks)],want)

    def test_connector_under_board_reference(self):
        try:
            import pymupdf as fitz
        except ImportError:
            self.skipTest("requires PyMuPDF")
        from pe3review import check_connectors
        root = self.root / "example.kicad_sch"
        root.write_text("""(kicad_sch (uuid root) (sheet_instances (path "/" (page "1")))
        (lib_symbols (symbol "Example:CON" (symbol "CON_1_1" (text "Конт." (at 0 0 0))
            (text "Цепь" (at 17 0 0))
            (pin passive line (at -6 -8 0) (number "1"))
            (pin passive line (at -6 -16 0) (number "2")))))
        (symbol (lib_id "Example:CON") (at 30 30 0) (unit 1) (uuid example)
            (in_bom yes) (on_board yes) (dnp no) (property "Reference" "J8" (hide yes))
            (property "Value" "Demo") (property private "Sign" "XT1" (at 30 20 0))))""",
            encoding="utf-8")
        groups = {(("XT1","1"),):"/in",(("XT1","2"),):"return"}
        profile = self.root / "contacts.csv"
        profile.write_text("Reference,Pin,Circuit,Net\nXT1,1,IN,/in\nXT1,2,RET,return\n",
                           encoding="utf-8")
        from fontpaths import osifont_paths
        family = next((str(path) for path in osifont_paths(italic=False) if path.is_file()), None)
        if not family:
            self.skipTest("fixture needs a Cyrillic font")
        def run(name, pins=("1","2"), nets=("IN","RET"), hide=False):
            pdf = self.root / name
            with fitz.open() as doc:
                page = doc.new_page()
                page.insert_font(fontname="demo", fontfile=family)
                font = fitz.Font(fontfile=family)
                for x,y,label in [(30,20,"XT1"),(30,30,"Конт."),(47,30,"Цепь"),
                                  (30,38,pins[0]),(30,46,pins[1]),
                                  (47,38,nets[0]),(47,46,nets[1])]:
                    page.insert_text((x/papertrace.MM-font.text_length(label,fontsize=9)/2,
                                      y/papertrace.MM+3),label,fontsize=9,fontname="demo")
                if hide:
                    page.draw_rect(fitz.Rect(65,40,105,66),color=None,fill=(1,1,1))
                doc.save(pdf)
            ink, names = {}, {"J8":"XT1"}
            _, notes = papertrace.printed_aliases(root,names,"Sign",pdf,table_ink=ink)
            report = {"review":notes, "conflicts":[]}
            check_connectors(root,names,groups,ink,profile,report)
            return report
        good = run("right.pdf")
        self.assertEqual(good["connector_check"], dict(expected_pins=2, located_pins=2,
                         number_matches=2, supplied_names=2, approved_name_matches=2))
        self.assertFalse(good["review"] or good["conflicts"])
        for arg, code in [({"pins":("2","1")},"pin_ink"),({"nets":("RET","IN")},"circuit_ink")]:
            result=run("wrong.pdf",**arg)
            self.assertEqual([x["code"] for x in result["conflicts"]],[code]*2)
        self.assertEqual(run("masked.pdf",hide=True)["review"][0]["code"], "print_anchor")
        groups[(("XT1","1"),)] = "other"
        self.assertEqual(run("badnet.pdf")["conflicts"][0]["code"],"pin_net")

    def test_combined_xml_table_and_fields(self):
        import compare_xml
        from listdata import HEADER
        from pe3review import review, brief
        # Both ends of the second capacitor share the rails but it is DNP.
        xml = self.root / "example.xml"
        table = self.root / "list.csv"
        xml.write_text("""<export><components>
        <comp ref="C7"><value>47n</value><fields>
        <field name="Voltage">16 V</field><field name="Tolerance">5%</field>
        <field name="MPN">DEMO-X7R-16V</field><field name="Dielectric">X7R</field>
        </fields><property name="Voltage" value="16 V"/>
        <units><unit><pins><pin num="1"/><pin num="2"/></pins></unit></units></comp>
        <comp ref="C8"><value>47n</value><property name="dnp"/>
        <units><unit><pins><pin num="1"/><pin num="2"/></pins></unit></units></comp>
        </components><nets>
        <net name="IN" code="1"><node ref="C7" pin="1"/><node ref="C8" pin="2"/></net>
        <net name="RET" code="2"><node ref="C7" pin="2"/><node ref="C8" pin="1"/></net>
        </nets></export>""", encoding="utf-8")
        self.assertNotIn("Voltage", compare_xml.load(xml)[0]["C7"])
        def run(note, rating="47", dnp=True):
            with table.open("w",encoding="utf-8-sig",newline="") as out:
                csv.writer(out).writerows([HEADER,
                    ["C1",f"Конденсатор DEMO-X7R-16V, {rating} нФ, ±5,0%",1,note],
                    ["C2","47 нФ",0 if dnp else 1,"Не устанавливать" if dnp else "Установить"]])
            return review(xml,aliases={"C7":"C1","C8":"C2"},table=table)
        ok = run("16,00 В, X7R")
        self.assertEqual((ok["positions"],ok["pins"],ok["nets"],ok["quantity_column"]),(2,4,2,1))
        self.assertEqual(ok["zero_quantity"], ["C2"])
        self.assertEqual(ok["dnp"], ["C2"])
        self.assertFalse(ok["candidates_to_review"] or ok["conflicts"] or ok["review"])
        suspect = brief(run("6,3 В",rating="470",dnp=False))
        self.assertEqual({f["code"] for f in suspect["conflicts"]}, {"rating","dnp"})
        self.assertEqual(suspect["fields_to_review"], [
            dict(field="Voltage",source="16 V",detected=["6,3 В"],result="different",refs=["C1"]),
            dict(field="Dielectric",source="X7R",detected=[],result="missing",refs=["C1"])])
        self.assertEqual(brief(run("16 V, 25 В, X7R"))["fields_to_review"][0]["detected"],
                         ["16 V","25 В"])
        xml.write_text(xml.read_text(encoding="utf-8").replace('value="16 V"', 'value="6 V"'),
                       encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"Voltage"):
            run("")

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
