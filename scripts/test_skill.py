"""Small offline regression set. Execute with python -B scripts/test_skill.py."""
import tempfile
import unittest
from pathlib import Path
import xml.etree.ElementTree as ET

from inventory import collect, check_bom
from netdiff import snapshot, compare
from pe3 import grouped_rows, transform
from sheet import Drawing
from worksheet import Worksheet


class SkillTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.p = Path(directory.name)

    def test_inventory(self):
        root = self.p / "test.kicad_sch"
        sym = '(symbol (unit 1)(property "Reference" "U1")(property "Value" "AMP")(in_bom yes))'
        root.write_text('(kicad_sch (lib_symbols '+sym+') '+sym+
                        '(sheet (property "Sheetfile" "part.kicad_sch")))', encoding='utf8')
        part = self.p / "part.kicad_sch"
        part.write_text('(kicad_sch '+sym.replace('unit 1','unit 2')+')',encoding='utf8')
        parts, files = collect(root)
        self.assertEqual(len(files), 2)
        self.assertEqual(list(parts), ["U1"])
        bom = self.p / "bom.csv"
        bom.write_text("Reference,Value,Quantity\nU1,AMP,1\n")
        self.assertFalse(check_bom(parts, bom))
        bom.write_text("Reference,Value,Quantity\nU1,AMP2,1\n")
        self.assertTrue(check_bom(parts, bom))
        part.write_text('(kicad_sch '+sym+')')
        with self.assertRaises(ValueError):
            collect(root)

    def test_netlist(self):
        path = self.p / "net.xml"
        xml = ('<export><components><comp ref="R1"><value>1k</value></comp></components>'
               '<nets><net name="IN"><node ref="R1" pin="1"/></net>'
               '<net name="OUT"><node ref="R1" pin="2"/></net></nets></export>')
        path.write_text(xml)
        before = snapshot(path)
        path.write_text(xml.replace('IN','GND'))
        self.assertEqual(len(list(compare(before,snapshot(path)))),1)
        path.write_text(xml.replace('pin="2"', 'pin="1"'))
        with self.assertRaises(ValueError):
            snapshot(path)

    def test_list(self):
        rows = [dict(Reference=r,Value="NPN",MPN="BC547",DNP="yes",in_bom="yes")
                for r in ["Q10","Q2"]]
        mapping = [dict(Reference=r, ESKD=r.replace('Q','VT')) for r in ["Q2","Q10"]]
        result = transform(rows,mapping)
        self.assertEqual([x[0] for x in result], ["VT2","VT10"])
        self.assertIn("Не устанавливать",result[0][3])
        mapping[0]["ESKD"]="VT10"
        with self.assertRaises(ValueError):
            transform(rows,mapping)

    def test_group_spacing(self):
        rows = [(ref, "тип", 1, "") for ref in ("C1", "C10", "DA1", "DD1", "R1")]
        gap = ("", "", "", "")
        self.assertEqual(list(grouped_rows(rows)),
                         [rows[0], rows[1], gap, rows[2], gap, rows[3], gap, rows[4]])
        self.assertEqual(list(grouped_rows(rows[:1])), rows[:1])

    def test_sheet(self):
        for fmt in ["A4","A3","A2"]:
            for page in [1,2]:
                d = Drawing(fmt)
                d.frame("АБВГ.123456.001 Э3","R & C",page,2)
                out = self.p / f"{fmt}-{page}.svg"
                d.write(out)
                self.assertEqual(ET.parse(out).getroot().get("width"), f"{d.w}mm")
                with self.assertRaises(FileExistsError):
                    d.write(out)
        with self.assertRaises(ValueError):
            d.frame("Ш"*30,"",1,1)
        with self.assertRaises(ValueError):
            d.frame("","",2,1)

    def test_worksheet(self):
        path = Path(__file__).resolve().parents[1] / "assets" / "eskd-e3.kicad_wks"
        self.assertEqual(Worksheet().generate(), path.read_text(encoding="utf-8"))

    def test_example(self):
        d = Drawing("A4")
        d.frame("ПРИМЕР Э3","RC-фильтр",1,1)
        d.demo()
        out = self.p / "demo.svg"
        d.write(out)
        example = Path(__file__).resolve().parents[1] / "examples" / "rc.svg"
        self.assertEqual(out.read_text(encoding="utf-8"),example.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
