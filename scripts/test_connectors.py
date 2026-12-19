"""Regression tests for the compact electrical table, independent of the renderer."""
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET
import fitz
from circuit import Circuit
from connectors import profile, column_width, ink, metrics
from connectorcheck import inspect, check_print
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
        self.assertEqual(profile([("1","R_SENSE_N"),("2","R_SENSE_P")]).width,29)
        self.assertGreater(profile([("SIGNAL123","A")]).pin,10)
        self.assertEqual(metrics()['cap'],1511)

    def test_glyphs(self):
        narrow,wide="I"*8,"Ш"*8
        self.assertLess(column_width("Цепь",[narrow]),column_width("Цепь",[wide]))
        for s in ("+3,3 В", "TXD_RAW", narrow, wide, "Резерв", "GND"):
            self.assertGreaterEqual(column_width("Цепь",[s])/2-max(map(abs,ink(s))),1.5)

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

    def test_standards(self):
        for doc,clause,page in [("2.702","5.3.25",12),("2.701","5.3.4",7),("2.701","5.4.2",9),
                                ("2.316","7.1",8),("2.105","6.8.5",14),("2.304","2.2",4)]:
            self.assertIn(page,search("",doc,locator=("clause",clause))[0]["pages"])


if __name__=="__main__":
    unittest.main()
