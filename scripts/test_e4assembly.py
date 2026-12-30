"""Cross-document identity, two-branch trunks and printed connector order."""
from dataclasses import replace
from itertools import combinations
from pathlib import Path
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET

import pymupdf as fitz

import e4
import e4assembly as a
from shopdata import load, write_json
import visualaudit
from wiring import Wire

ROOT=Path(__file__).resolve().parents[1]/"examples/interconnect"
SOURCE=ROOT/"wiring.csv"
ASSEMBLIES=[ROOT/"loom",ROOT/"cable"]
CODE="ПРИМЕР.010Э4"


def fork(n,m):
    return [Wire("Жгут","1",i+1,(str(i+1),f"XP1:{i+1}",
            f"XS2:{i+1}" if i<n else f"XS3:{i-n+1}","ПРИМЕР.011","КР")) for i in range(n+m)]


def inside(segment1,segment2):
    def orient(a,b,c):
        return (b[0]-a[0])*(c[1]-a[1])-(c[0]-a[0])*(b[1]-a[1])
    a,b=segment1
    c,d=segment2
    return (orient(a,b,c)*orient(a,b,d)<-1e-6 and orient(c,d,a)*orient(c,d,b)<-1e-6)


class AssemblyTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.rows=e4.read_schedule(SOURCE)

    def test_exact_membership(self):
        pins,parts=a.validate(ASSEMBLIES,self.rows,CODE,"2")
        self.assertEqual(len(pins),14)
        self.assertEqual(pins["XP1","4"],pins["XS3","1"])
        self.assertEqual(pins["XP4","1"],pins["XS5","2"])
        self.assertEqual("Б",pins["XS5","1"])
        self.assertNotIn(("XP1","5"),pins)
        lines=list(a.notes(parts))
        self.assertEqual(1,len(lines))
        self.assertIn("Жила 4 резервная",lines[0])
        self.assertIn("у XP4 на корпус, у XS5 изолировать",lines[0])

    def test_different_revisions_and_groups(self):
        for paths,rows,code,ver in ((ASSEMBLIES,self.rows,CODE,"1"),(ASSEMBLIES,self.rows,"ДРУГ.010Э4","2"),
                (ASSEMBLIES[:1],self.rows,CODE,"2"),(ASSEMBLIES*2,self.rows,CODE,"2"),
                (ASSEMBLIES,self.rows[:-1],CODE,"2")):
            with self.subTest(count=len(rows),code=code,version=ver,folders=len(paths)):
                with self.assertRaises(ValueError):
                    a.validate(paths,rows,code,ver)

    def test_conflicting_controls(self):
        for key,value in (("basis","ДРУГ.010Э3"),("basis_revision","5"),
                          ("shield",{"XP4":"изолировать","XS5":"изолировать"})):
            with self.subTest(key=key):
                folder=self.root/key
                shutil.copytree(ASSEMBLIES[1],folder)
                path=folder/"control.json"
                data=load(path)
                path.unlink()
                write_json(path,{**data,key:value})
                with self.assertRaises(ValueError):
                    a.validate([ASSEMBLIES[0],folder],self.rows,CODE,"2")

    def test_reject_same_pins_different_color(self):
        item=self.rows[-1]
        rows=self.rows[:-1]+[replace(item,values=(*item.values[:-1],"Б"))]
        with self.assertRaisesRegex(ValueError,"выписки"):
            a.validate(ASSEMBLIES,rows,CODE,"2")

    def test_constrained_fork(self):
        with self.assertRaisesRegex(ValueError,"единой пары"):
            e4.plan(fork(2,2))
        with self.assertRaisesRegex(ValueError,"единой пары"):
            e4.plan([replace(w,kind="Кабель") for w in fork(2,2)],branched=True)
        for group in (fork(5,4),fork(7,1)):
            with self.assertRaises(ValueError):
                e4.plan(group,branched=True)
        rows=fork(2,2)
        w=rows[-1]
        for field in ("XS4:1","XS2:1"):
            with self.assertRaises(ValueError):
                e4.plan(rows[:-1]+[replace(w,values=(*w.values[:2],field,*w.values[3:]))],branched=True)

    def test_all_fork_sizes_clear_leaders(self):
        font=e4.Lettering()
        for n in range(1,7):
            for m in range(1,min(6,8-n)+1):
                with self.subTest(n=n,m=m):
                    blocks=e4.plan(fork(n,m),branched=True)
                    sheet=e4.draw(font,None,blocks[0],1,1,CODE,"Блок","2","Учебный пример","",{})
                    self.assertFalse([(a,b) for a,b in combinations(sheet.segments,2) if inside(a,b)])

    @unittest.skipUnless(shutil.which("inkscape"),"Inkscape")
    def test_combined_pdf(self):
        target=self.root/"ready"
        r=e4.generate(SOURCE,target,"Блок индикации",CODE,version="2",organization="Учебный пример",
                      te4=True,assemblies=ASSEMBLIES,double_head=True,print_svg=True)
        self.assertEqual(r["connections"],7)
        self.assertEqual(r["table_connections_checked"],7)
        self.assertEqual(len(r["input_sha256"]),11)
        self.assertEqual(len(r["assemblies"]),2)
        self.assertEqual([x["ref"] for x in r["connectors"]],["XP1","XS2","XS3","XP4","XS5"])
        svg=ET.parse(target/"E4-01.svg")
        self.assertEqual(len(svg.findall(".//*[@data-layout='fork']")),1)
        self.assertEqual(len(svg.findall(".//*[@data-from]")),7)
        with fitz.open(target/"E4.pdf") as doc:
            self.assertEqual(visualaudit.inspect(doc[0],layers=True,frame=True)[1],[])
            self.assertIn("Жила 4 резервная",doc[0].get_text())


if __name__=="__main__":
    unittest.main()
