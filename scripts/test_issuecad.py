"""Synthetic negative cases. No files outside the installed skill are required."""
from pathlib import Path
import tempfile
import unittest

import connectivity
import demo_issue
import issue
import issueboard
import issuecad
import issueframe
import issuereport
import kicadprint
import papertrace
import verifyissue


class IssueChecks(unittest.TestCase):
    def setUp(self):
        work=tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root=Path(work.name)
        self.path=self.root/"file"

    def test_order_suffixes_in_kicad_export(self):
        from xml.etree import ElementTree as ET
        comp = ET.fromstring('<comp ref="R1"><fields><field name="MPN">PART-A</field>'
                             '<field name="LCSC Part #">C101</field></fields>'
                             '<property name="Manufacturer Part Number" value="PART-A"/></comp>')
        self.assertEqual(issuecad._order_codes(comp),dict(mpn="PART-A",lcsc="C101"))
        row=dict(value="1k", footprint="Demo:R", dnp=False, exclude_from_bom=False,
                 exclude_from_board=False, **issuecad._order_codes(comp))
        sch=dict(value="1k", footprint="Demo:R", dnp="no", in_bom="yes", on_board="yes",
                 mpn="PART-B", lcsc="C101", pins=[])
        notes = issuecad.mismatch({"R1":sch},{"R1":row},{})
        self.assertEqual(len(notes),1)
        self.assertIn("MPN",notes[0])
        comp.find("property").set("value","PART-B")
        with self.assertRaisesRegex(ValueError,"MPN"):
            issuecad._order_codes(comp)

    def test_repeated_traversal(self):
        def order(*pages):
            return [s["page"] for s in kicadprint.ordered_sheets([dict(page=p) for p in pages])]
        self.assertEqual(order(""),["1"])
        self.assertEqual(order("1","3","2"),["1","2","3"])
        for pages in [(),("2",),("2","1"),("1","02"),("1","2","2"),("1","3")]:
            with self.assertRaises(ValueError):
                order(*pages)

    def test_page_cells(self):
        def page(*labels):
            body="".join(f'<text x="{210-x}" y="{297-y}">{s}</text>' for x,y,s in labels)
            self.path.write_text('<svg viewBox="0 0 210 297">'+body+'</svg>',encoding='utf8')
            return kicadprint.page_number(self.path,3)
        first=[(42,22,"Лист 1"),(17,22,"Листов 3")]
        self.assertEqual(page(*first),1)
        self.assertEqual(page((10,10,"3"),(42,22,"42")),3)
        for positions in [[(10,10,"1")],[(10,10,"4")],first+[(10,10,"3")],[(10,10,"2")]*2]:
            with self.assertRaises(ValueError):
                page(*positions)

    def test_unsupported_markup_never_disappears_silently(self):
        body='<svg><text opacity="0" stroke-opacity="0">{0}</text><g class="stroked-text"><desc>{0}</desc></g></svg>'
        for value in ["~{RESET}","U_{вх}","x^{2}"]:
            self.path.write_text(body.format(value),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"инверсия"):
                kicadprint.prepare(self.path,self.root/"unused.svg")

    def test_partition(self):
        source={("R1","1"):"G",("R1","2"):"S",("X1","1"):"G",("X1","2"):"S"}
        same={k:v+"1" for k,v in source.items()}
        result=issueboard.partition(source,same)
        self.assertFalse(result["split"] or result["merged"])
        self.assertEqual(len(result["renamed"]),2)
        same["R1","2"]="G1"
        result=issueboard.partition(source,same)
        self.assertEqual(result["merged"][0]["net"],"G1")
        self.assertEqual(result["split"][0]["net"],"S")
        self.assertEqual(set(result["merged"][0]["contacts"]),{"G","S"})
        del same["X1","2"]
        same["X2","1"]="T"
        result=issueboard.partition(source,same)
        self.assertEqual(result["extra"],["X2.1"])
        self.assertEqual(result["missing"],["X1.2"])

    def test_no_net_is_never_an_equivalence_class(self):
        board=self.root/"example.kicad_pcb"
        text='(kicad_pcb(net 0 "")(net 1 "OUT")(footprint "A"(property "Reference" "U1")'
        board.write_text(text+'(pad "1")(pad "2"(net 0 ""))(pad "3"(net 1 "OUT"))))',encoding="utf8")
        with self.assertRaises(ValueError):
            connectivity.read_pins(board)
        nc=set()
        self.assertEqual(connectivity.read_pins(board,unassigned=nc),{("U1","3"):"OUT"})
        self.assertEqual(nc,{("U1","1"),("U1","2")})
        for pads in ['(pad "1")(pad "1"(net 1 "OUT"))','(pad "1"(net 1 "OUT"))(pad "1")']:
            board.write_text(text+pads+'))',encoding="utf8")
            with self.assertRaises(ValueError):
                connectivity.read_pins(board,unassigned=set())

    def test_domains_by_pin_not_text(self):
        header="Domain,Role,Reference,Pin\n"
        self.path.write_text(header+"A,PE,XS1,1\nB,RETURN,XS2,1\n",encoding="utf8")
        mixed={("XS1","1"):"local",("XS2","1"):"local"}
        self.assertTrue(issuecad._grounds(mixed,self.path)["errors"])
        mixed["XS2","1"]="other"
        self.assertTrue(issuecad._grounds(mixed,self.path)["errors"])  # one-pin nets
        mixed.update({("R1","1"):"local",("R1","2"):"other"})
        result=issuecad._grounds(mixed,self.path)
        self.assertEqual(result["errors"],[])
        self.assertEqual(result["independent_pairs"],1)
        self.assertTrue(result["domains"][0]["signs"]["PE"])

    def test_contact_profile(self):
        header="Reference,Pin,Circuit\n"
        keys={("XS1","1"):"SIG",("R1","1"):"SIG"}
        for row in ["","XS1,2,Вх.","XS1,1,\n","XS1,1,Вх.\nXS1,1,Вх.","R1,1,Вх."]:
            self.path.write_text(header+row,encoding="utf8")
            with self.assertRaises(ValueError):
                papertrace.pin_profile(self.path,keys)
        self.path.write_text(header.replace("Circuit","Circuit,Net")+"XS1,1,Вх.,SIG",encoding="utf-8-sig")
        self.assertEqual(papertrace.pin_profile(self.path,keys)[0]["net"],"SIG")

    def test_print_metadata(self):
        for doc in ['{}','{"code":"X Э3","sign":"draft"}','{"code":"X ПЭ3"}',
                    '{"code":"X Э3","code":"Y Э3"}','{"code":"%C0 Э3"}',
                    '{"code":"X Э3","stamp":{"sign":"yes"}}','{"code":"X Э3","name":"~{x}"}',
                    '{"code":"X Э3","pe3_code":"X Э3"}','{"code":"X Э3","pe3_code":"X ППЭ3"}',
                    '{"code":"X Э3","pe3_version":"14"}','{"code":"X Э3","pe3_code":""}',
                    '{"code":"X Э3","version":"2","pe3_version":""}']:
            self.path.write_text(doc,encoding="utf8")
            with self.assertRaises(ValueError):
                issueframe.read(self.path)

    def test_bad_suffix(self):
        root=demo_issue.generate(self.root/"demo")
        args=issue.parser().parse_args([str(root),"out","--e3-code","ТЕСТ ПЭ3","--code","ТЕСТ ППЭ3"])
        events=[]
        e,p=issue.identities(root,args,lambda *evt:events.append(evt))
        self.assertIn("suffix",{x[1] for x in events})
        self.assertNotEqual(e["code"],p["code"])

    def test_escape_and_report_delta(self):
        self.assertEqual(issuereport.html('<img src="a">'),"&lt;img src=&quot;a&quot;&gt;")
        self.assertNotIn("<a",issuereport.official("https://protect.gost.ru.invalid/example","x"))
        base=dict(files={},sources={},identity={},list_identity={},font={},findings=[],
                  trace=[dict(reference="R1",mpn="A")])
        new=dict(base,trace=[dict(reference="R1",mpn="B",adjustable=False),dict(reference="R3")])
        for a,b in [(base,new),(new,base)]:
            delta=verifyissue.changes(a,b)
            self.assertEqual(set(delta["updated"]["R1"]),{"mpn","adjustable"})
            self.assertEqual(delta["added"]+delta["removed"],["R3"])
