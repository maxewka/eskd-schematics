"""Regression tests for the compact electrical table, independent of the renderer."""
from pathlib import Path
import tempfile
import shutil
import subprocess
import unittest
import xml.etree.ElementTree as ET
import pymupdf as fitz
from circuit import Circuit
from connectors import profile, column_width, ink, metrics
from connectorcheck import inspect, check_print, check_aliases
from symbols import connector
from lookup import search

ROOT=Path(__file__).resolve().parents[1]
DEMO=ROOT/"examples"
SHORT=(("2","GND"),("1","+5V"))


class CompactTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p=Path(tmp.name)/"test.svg"

    def test_sizes(self):
        t=profile(SHORT)
        self.assertEqual((t.pin,t.net,t.width,t.height),(10,15,25,24))
        self.assertEqual(profile([("1","A")]).height,16)
        self.assertEqual(profile([(str(i),"A") for i in range(24)]).height,200)
        self.assertEqual(profile([("1","TAP_NODE4"),("2","TAP_NODE3")]).width,29)
        self.assertGreater(profile([("SIGNAL123","A")]).pin,10)
        self.assertEqual(metrics()['cap'],1511)

    def test_glyphs(self):
        narrow,wide="I"*8,"Ш"*8
        self.assertLess(column_width("Цепь",[narrow]),column_width("Цепь",[wide]))
        for s in ("+3,3 В", "TXD_RAW", narrow, wide, "Резерв", "GND"):
            self.assertGreaterEqual(column_width("Цепь",[s])/2-max(map(abs,ink(s))),1.5)

    def test_optional_print_width(self):
        from ensure_gost import ensure
        from pe3pdf import Lettering
        from drawing_print import centred_span
        font=Lettering(ensure())
        # The editable face has narrow decimal digits. The print face needs more room.
        self.assertEqual(column_width("Провод",["1000000000"]),18)
        self.assertEqual(column_width("Провод",["1000000000"],print_font=font),20)
        for word in ("I"*8, "Ш"*8, "1000000000", "GND", "TXD_RAW", "1"*18):
            printed=column_width("Цепь",[word],print_font=font)
            self.assertGreaterEqual(printed,column_width("Цепь",[word]))
            self.assertGreaterEqual((printed-centred_span(font,word,2.5))/2,1.5)

    @unittest.skipUnless(shutil.which("inkscape"),"Inkscape")
    def test_legacy_print_copy(self):
        from ensure_gost import ensure
        from printfont import render
        font=ensure()
        sheet=Circuit("A4")
        sheet.terminal("J1",SHORT,70,80,shown="XT1")
        sheet.write(self.p)
        out=self.p.with_suffix(".pdf")
        printed=render(self.p,out,font)
        original=inspect(self.p)
        self.assertEqual(original,inspect(printed,font_path=font))
        with fitz.open(out) as pdf:
            source=inspect(self.p,pdf[0],check_text=True)
            self.assertEqual(source,inspect(printed,pdf[0],check_text=True,font_path=font))
        # Neither the source metric nor the print copy can be silently restyled.
        doc=ET.parse(printed)
        cell=next(item for item in doc.findall(".//{*}text") if item.text=="GND")
        cell.set("font-family","Other")
        doc.write(printed,encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"начертание"):
            inspect(printed,font_path=font)

    def test_values(self):
        for pair in [[],[("1","")],[("1","на\nдвух")],[("1"," ")],[("1","💥")],[(1,"A")],
                     [("1","A"),("1","B")],[("1,2","B")],[("1","A","B")],[("1"," A")]]:
            with self.subTest(pair=pair),self.assertRaises(ValueError):
                profile(pair)

    def test_order_and_side(self):
        sheet=Circuit("A4")
        a=sheet.terminal("J1",SHORT,70,80,shown="XT1")
        b=sheet.terminal("J2",[("A1","A&B"),("B2","A<B")],140,80,left=True,shown="XP1")
        self.assertEqual(a,{"2":(70,80),"1":(70,88)})
        self.assertEqual(b,{"A1":(140,80),"B2":(140,88)})
        sheet.write(self.p)
        one,two=inspect(self.p)
        self.assertEqual((one["ref"],two["ref"]),("XT1","XP1"))
        self.assertEqual([*one["columns"]],["Цепь","Конт."])
        self.assertEqual([*two["columns"]],["Конт.","Цепь"])

    def test_fields(self):
        sheet=Circuit("A4")
        for a,b in [(40,80),(60,14),(70,285)]:
            with self.assertRaises(ValueError):
                sheet.terminal("J1",SHORT,a,b)
        sheet.terminal("J1",SHORT,80,90,shown="XT1")
        for code,shown in [("J2","XT1"),("J1","XT2")]:
            with self.assertRaises(ValueError):
                sheet.terminal(code,SHORT,150,90,shown=shown)

    def test_regression(self):
        for path,goal in [("rc.svg",[25,25]),("rc-checked.svg",[25,25]),("rlc/E3.svg",[25,25,29])]:
            self.assertEqual([g["width"] for g in inspect(DEMO/path)],goal)
        for path in ["rc.kicad_sch","ESKD_RC.kicad_sym"]:
            text=(DEMO/"kicad-rc"/path).read_text(encoding="utf-8")
            self.assertGreaterEqual(text.count("(size 2.5 1.8)"),12)

    def test_alternate_header(self):
        c=Circuit("A4")
        c.terminal("XT1",SHORT,70,80,double=True)
        c.write(self.p)
        [table]=inspect(self.p)
        self.assertEqual((table["width"],table["height"],table["header"]),(25,24,"double"))
        self.assertEqual(table["pins"]["1"],[70,88])
        tree=ET.parse(self.p)
        g=tree.find(".//{*}g")
        g.remove(g.findall("{*}path")[1])
        tree.write(self.p)
        with self.assertRaises(ValueError):
            inspect(self.p)

    def test_overlap_after_expansion(self):
        for i in [0,1,2]:
            c=Circuit("A4")
            c.terminal("XT1",SHORT,70,80)
            if i==0:
                c.terminal("XP1",[("1","EXTENDED_SIGNAL_NAME")],100,80)
            elif i==1:
                c.wire((20,80),(70,80))
            else:
                c.wire((70,80),(120,80))
            path=self.p.with_name(f"{i}.svg")
            c.write(path)
            if i<2:
                with self.assertRaises(ValueError):
                    inspect(path)
            else:
                self.assertEqual(len(inspect(path)),1)

    def test_mutations(self):
        s=Circuit("A4")
        s.terminal("XT1",SHORT,70,60)
        s.write(self.p)
        data=self.p.read_bytes()
        self.assertEqual(len(inspect(self.p)),1)
        for tag,k,v in [("rect","width","26"),("rect","height","23"),("path","d","M45 49 L45 70"),
                        ("text","font-size","2.5"),("text","opacity","0"),("text","text-anchor","end"),
                        ("g","data-side","left"),("g","data-pins","{}"),("g","transform","scale(.9)"),
                        ("text","x","50"),("text","font-style","normal"),("text","y","61.225")]:
            t=ET.fromstring(data)
            t.find(".//{*}"+tag).set(k,v)
            ET.ElementTree(t).write(self.p)
            with self.subTest(tag=tag,k=k),self.assertRaises(ValueError):
                inspect(self.p)

    def test_ink(self):
        unit=72/25.4
        xs=[5,15,30]
        ys=[5,13,21]
        for flaw in ["ok","gap","lost","edge"]:
            with self.subTest(flaw=flaw),fitz.open() as pdf:
                p=pdf.new_page(width=40*unit,height=30*unit)
                for x in xs:
                    p.draw_line((x*unit,5*unit),(x*unit,21*unit),width=1)
                for y in ys:
                    if y!=13 or flaw!="gap":
                        p.draw_line((5*unit,y*unit),(30*unit,y*unit),width=1)
                for x,y in [(10,9),(22,9),(10,17),(22,17)]:
                    if (x,y)==(10,17):
                        if flaw=="lost":
                            continue
                        if flaw=="edge":
                            x=5.6
                    p.draw_circle((x*unit,y*unit),.45*unit,fill=(0,0,0))
                if flaw=="ok":
                    check_print(p,xs,ys,SHORT)
                else:
                    with self.assertRaises(ValueError):
                        check_print(p,xs,ys,SHORT)

    def test_hidden_and_moved_content(self):
        svg = connector(SHORT).svg()
        self.p.write_text(svg,encoding="utf-8")
        self.assertEqual(len(inspect(self.p)),1)
        for tag,attribute,value in [
                ("svg","opacity","0"), ("g","visibility","hidden"), ("g","stroke-opacity","0"),
                ("text","fill","white"), ("text","fill-opacity","0"), ("rect","stroke","none"),
                ("rect","fill","black"), ("path","stroke-width","0"), ("text","dx","20"),
                ("text","textLength","60"), ("text","rotate","90")]:
            root = ET.fromstring(svg)
            el = root if tag == "svg" else root.find(".//{*}"+tag)
            el.set(attribute,value)
            ET.ElementTree(root).write(self.p)
            with self.subTest(tag=tag,k=attribute), self.assertRaises(ValueError):
                inspect(self.p)

    def test_missing_extra_and_inward_leads(self):
        for side in (True, False):
            for flaw in ("extra","missing","inward"):
                root = ET.fromstring(connector([("1","U")],left=side).svg())
                g = root.find("{*}g")
                lead = g.find("{*}path")
                if flaw=="extra":
                    extra=ET.SubElement(g, lead.tag,dict(lead.attrib))
                    extra.set("data-port","3")
                elif flaw=="missing":
                    g.remove(lead)
                else:
                    direction=-1 if side else 1
                    lead.set("d",f"M{10*direction} 4 L{12.5*direction} 4")
                    g.set("data-pins-mm",'{"1":['+str(10*direction)+',4]}')
                ET.ElementTree(root).write(self.p)
                with self.subTest(side=side,flaw=flaw), self.assertRaises(ValueError):
                    inspect(self.p)

    @unittest.skipUnless(shutil.which("inkscape"), "Для проверки печати нужен Inkscape")
    def test_printed_lead_on_offset_viewbox(self):
        output = self.p.with_suffix(".pdf")
        for left in (True,False):
            self.p.write_text(connector([("1","U")],left=left).svg(),encoding="utf-8")
            subprocess.run(["inkscape",str(self.p),"--export-area-page","-o",str(output)],
                           check=True,capture_output=True,timeout=30)
            with self.subTest(left=left),fitz.open(output) as doc:
                page=doc[0]
                self.assertEqual(len(inspect(self.p,page)),1)
                x = 6 if left else 39
                page.draw_rect(fitz.Rect(x-1,14,x+1,16)*(72/25.4),color=None,fill=(1,1,1))
                with self.assertRaisesRegex(ValueError,"Разрыв вывода"):
                    inspect(self.p,page)

    def test_double_header_needs_white_gap(self):
        unit = 72/25.4
        xs,ys = [5,15,30],[5,13,21]
        with fitz.open() as doc:
            p=doc.new_page(width=40*unit,height=30*unit)
            for x in xs:
                p.draw_line((x*unit,5*unit),(x*unit,21*unit),width=1)
            for y in (5,12.25,13.75,21):
                p.draw_line((5*unit,y*unit),(30*unit,y*unit),width=1)
            for x,y in [(10,9),(22,9),(10,17),(22,17)]:
                p.draw_circle((x*unit,y*unit),.45*unit,fill=(0,0,0))
            check_print(p,xs,ys,SHORT,double=True)
            p.draw_line((5*unit,13*unit),(15*unit,13*unit),width=1.5*unit)
            with self.assertRaisesRegex(ValueError,"просвет"):
                check_print(p,xs,ys,SHORT,double=True)

    def test_contact_and_reference_readback(self):
        c=Circuit("A4")
        c.terminal("J1",SHORT,70,60,shown="XP1")
        c.write(self.p)
        baseline={("J1","2"):"/GND",("J1","1"):"/+5V"}
        self.assertEqual(inspect(self.p,pin_map=baseline)[0]["contacts_checked"],2)
        with self.assertRaisesRegex(ValueError,"Набор контактов"):
            inspect(self.p,pin_map={**baseline, ("J1","3"):"/GND"})
        normal=self.p.read_text(encoding="utf-8")
        for a,b in [(">XP1<",">XP2<"), (">2<",">1,2<"), (">GND<",">+5V<")]:
            self.assertIn(a,normal)
            self.p.write_text(normal.replace(a,b),encoding="utf-8")
            with self.subTest(label=a), self.assertRaises(ValueError):
                inspect(self.p,pin_map=baseline)
        with self.assertRaisesRegex(ValueError,"Конт."):
            check_aliases(self.p,{"parts":{"J1":{"port":True}}},baseline)

    def test_cross_port_alias_collision(self):
        c=Circuit("A4")
        c.terminal("J1",[("1","U")],70,60,shown="XP1")
        c.terminal("J2",[("1","U")],140,60,shown="XP2")
        c.write(self.p)
        pins={("J1","1"):"/IN",("J2","1"):"/OUT"}
        parts={ref:{"contact_aliases":{number:{"net":net,"text":"U"}}}
               for (ref,number),net in pins.items()}
        with self.assertRaisesRegex(ValueError,"разные цепи"):
            check_aliases(self.p,{"parts":parts},pins)
        parts["J2"]["contact_aliases"]["1"]["net"]=pins["J2","1"]="/IN"
        self.assertEqual(check_aliases(self.p,{"parts":parts},pins),2)

    @unittest.skipUnless(shutil.which("inkscape"), "Для проверки печати нужен Inkscape")
    def test_pdf_cell_substitution(self):
        c=Circuit("A4")
        c.terminal("J1",SHORT,70,60,shown="XP1",double=True)
        c.write(self.p)
        source=self.p.read_text(encoding="utf-8")
        mutant=self.p.with_name("mutant.svg")
        output=self.p.with_suffix(".pdf")
        mutant.write_text(source.replace(">GND<",">VCC<"),encoding="utf-8")
        subprocess.run(["inkscape",str(mutant),"--export-area-page","-o",str(output)],
                       check=True,capture_output=True,timeout=30)
        with fitz.open(output) as doc:
            self.assertEqual(len(inspect(self.p,doc[0])),1)  # Same cells still have ink.
            self.assertEqual(inspect(mutant,doc[0],check_text=True)[0]["cells_checked"],6)
            with self.assertRaisesRegex(ValueError,"VCC.*GND"):
                inspect(self.p,doc[0],check_text=True)
            with self.assertRaises(ValueError):
                inspect(mutant,doc[0],native=True,check_text=True)

    def test_standards(self):
        for doc,clause,page in [("2.702","5.3.25",12),("2.701","5.3.4",7),("2.701","5.4.2",9),
                                ("2.316","7.1",8),("2.105","6.8.5",14),("2.304","2.2",4)]:
            self.assertIn(page,search("",doc,locator=("clause",clause))[0]["pages"])


if __name__=="__main__":
    unittest.main()
