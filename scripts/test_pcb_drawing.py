"""Geometry and publication checks for PCB outlines and round holes."""
from collections import Counter
import csv
from dataclasses import replace
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import pymupdf as fitz
import pcb_drawing as pcb


BOARD=Path(__file__).resolve().parents[1]/"examples/pcb/board.kicad_pcb"


class BareBoardTests(unittest.TestCase):
    def setUp(self):
        cache=tempfile.TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        self.root=Path(cache.name)
        self.src=self.root/"board.kicad_pcb"
        self.out=self.root/"Результат 1"
        self.text=BOARD.read_text(encoding="utf-8")
        self.bounds,self.t,self.holes=pcb.geometry(BOARD)

    def modify(self,a,b):
        self.assertIn(a,self.text)
        self.src.write_text(self.text.replace(a,b,1),encoding="utf-8")
        return self.src

    def test_origin_and_counts(self):
        self.assertEqual(self.bounds,(100,80,160,120))
        self.assertEqual(self.t,1.6)
        self.assertEqual(Counter(h.kind for h in self.holes),dict(VIA=2,PTH=4,NPTH=4))
        xy={h.source:(h.x,h.y) for h in self.holes}
        self.assertEqual(xy["H1"],(4,36))
        self.assertEqual(xy["H4"],(56,4))
        self.assertEqual(xy["J1:1"],(7.46,20))
        self.assertEqual(xy["J2:2"],(48.27,20))
        self.assertEqual(xy["VIA1"],(25,15))

    def test_rotation(self):
        for angle,expected in [(90,(10,17.46)),(-90,(10,22.54)),(180,(12.54,20))]:
            src=self.modify("(at 110 100 0)",f"(at 110 100 {angle})")
            h=next(h for h in pcb.geometry(src)[2] if h.source=="J1:1")
            self.assertEqual((h.x,h.y),expected)

    def test_four_edges(self):
        box=next(line for line in self.text.splitlines() if "(gr_rect " in line)
        sides='\n'.join(f'(gr_line (start {x}) (end {y}) (layer "Edge.Cuts"))'
                        for x,y in [("100 80","100 120"),("160 120","160 80"),
                                    ("160 80","100 80"),("160 120","100 120")])
        self.assertEqual(pcb.geometry(self.modify(box,sides))[0],self.bounds)
        for damaged in [sides.replace("100 80","101 80",1),sides+box,sides.replace("gr_line","gr_arc")]:
            with self.assertRaises(ValueError):
                pcb.geometry(self.modify(box,damaged))

    def test_bad_geometry(self):
        for a,b in [('(drill 1.3)','(drill oval 1.3 2)'),
                    ('(drill 1.3)','(drill 1.3 (offset 0.1 0))'),
                    ('(at 125 105)','(at 135 105)'),
                    ('(at 125 105)','(at 100 105)'),
                    ('(thickness 1.6)','(thickness nan)'),
                    ('(via (at 125','(via blind (at 125'),
                    ('(0 "F.Cu" signal)','(4 "In1.Cu" signal) (0 "F.Cu" signal)'),
                    ('(drill 1.3)','(drill 3)'),
                    ('"J2"','"J1"')]:
            with self.subTest(a=a,b=b), self.assertRaises(ValueError):
                pcb.geometry(self.modify(a,b))

    def test_scales_and_symbols(self):
        g,styles=pcb.view_layout(self.bounds,self.holes,"auto")
        self.assertEqual((g["scale"],g["paper_width"],g["paper_height"]),("4:1",240,160))
        self.assertEqual(len(set(styles.values())),4)
        for arg in ("1:2","3:1"):
            with self.assertRaises(ValueError):
                pcb.view_layout(self.bounds,self.holes,arg)
        with self.assertRaisesRegex(ValueError,"перекрываются"):
            h=self.holes[1]
            pcb.view_layout(self.bounds,self.holes+[replace(h,x=h.x+1)],"auto")
        with self.assertRaises(ValueError):
            pcb.view_layout((0,0,600,500),self.holes,"auto")

    def test_duplicate_diameters(self):
        path=self.modify('thru_hole circle (at -2.54','thru_hole rect (at -2.54')
        holes=pcb.geometry(path)[2]
        self.assertEqual(len({h.mark for h in holes}),4)
        self.assertEqual(len({h.group for h in holes}),5)

    def test_excellon(self):
        h=next(h for h in self.holes if h.source=="J1:1")
        drill=self.root/"PTH.drl"
        source=("M48\n; FORMAT={-:-/ absolute / metric / decimal}\n"
                "; #@! TF.FileFunction,Plated,1,2,PTH\nFMAT,2\nMETRIC\nT1C1.300\n"
                "%\nG90\nG05\nT1\nX107.46Y-100.0\nM30\n")
        drill.write_text(source,encoding="utf-8")
        self.assertEqual(pcb.verify_drills([h],self.bounds,drill,None),0)
        self.assertEqual(pcb.verify_drills([replace(h,y=20.0005)],self.bounds,drill,None),.0005)
        for a,b in [("Plated","NonPlated"),("107.46","107.461"),("G90","G91"),
                    ("1.300","1.200"),("METRIC","INCH"),("G05","G85"),("Y-100.0","Y100.0"),
                    ("1,2,PTH","1,3,PTH"),("T1C1.300","T1C1.300\nT1C1.300"),
                    ("G90","G90\nG90"),("T1\nX","T1\nM30\nX"),("M30","M30\nT1"),
                    ("G05","G05\n; #@! TF.FileFunction,NonPlated,1,2,NPTH")]:
            drill.write_text(source.replace(a,b),encoding="utf-8")
            with self.subTest(a=a), self.assertRaises(ValueError):
                pcb.verify_drills([h],self.bounds,drill,None)

    def test_no_partial_output(self):
        with patch("pcb_drawing.subprocess.run",side_effect=FileNotFoundError("Inkscape")):
            with self.assertRaises(FileNotFoundError):
                pcb.build(BOARD,self.out,code="ПРИМЕР.001")
        self.assertFalse(self.out.exists())
        self.out.mkdir()
        with self.assertRaises(FileExistsError):
            pcb.build(BOARD,self.out,code="ПРИМЕР.001")

    @unittest.skipUnless(shutil.which("inkscape"),"Inkscape")
    def test_render(self):
        meta=pcb.build(BOARD,self.out,code="ПРИМЕР.001",version="1",organization="Учебный пример")
        self.assertFalse(meta["draft_osifont"])
        self.assertFalse(list(self.out.glob("*-print.svg")))
        self.assertEqual(meta["pdf_centres_checked"],10)
        self.assertEqual(meta["pages"],1)
        self.assertEqual(meta,json.loads((self.out/"checks.json").read_text(encoding="utf-8")))
        with (self.out/"holes.csv").open(encoding="utf-8-sig",newline="") as stream:
            rows=list(csv.DictReader(stream))
        self.assertEqual(len(rows),10)
        self.assertEqual(len({r["Code"] for r in rows}),4)
        svg=ET.parse(self.out/"PCB.svg")
        self.assertEqual(len(svg.findall('.//*[@data-diameter]')),10)
        paths=[p.get("d") for p in svg.getroot() if p.tag.endswith("}path")]
        for y in (34,35):
            self.assertIn(f"M286 {y} L409 {y}",paths)
        wrong=[replace(self.holes[0],x=9)]+self.holes[1:]
        with self.assertRaisesRegex(ValueError,"центр"):
            pcb.check_pdf(self.out/"PCB.pdf","ПРИМЕР.001","1",meta["layout"],1,wrong,pcb.drill_styles(wrong,4))

    @unittest.skipUnless(shutil.which("inkscape"),"Inkscape")
    def test_overflow(self):
        vias=''.join(f'(via (at {x} {y}) (size 0.8) (drill 0.4) (layers "F.Cu" "B.Cu"))'
                     for x in range(110,150,4) for y in range(84,98,2))
        src=self.modify('(via (at 125',vias+'(via (at 125')
        from printfont import check_face
        with patch("pe3pdf.FONTS", ()):
            meta=pcb.build(src,self.out,code="ПРИМЕР.003",version="2",print_svg=True)
        self.assertEqual({name for name in meta["sha256"] if name.endswith("-print.svg")},
                         {"PCB-print.svg","PCB-02-print.svg","PCB-03-print.svg"})
        self.assertEqual((meta["pages"],meta["holes"]),(3,80))
        with fitz.open(self.out/"PCB.pdf") as doc:
            check_face(doc,meta["print_font"]["postscript"])
            self.assertIn("Координаты центров",doc[1].get_text())
            self.assertIn("Окончание таблицы 2",doc[2].get_text())


if __name__=="__main__":
    unittest.main()
