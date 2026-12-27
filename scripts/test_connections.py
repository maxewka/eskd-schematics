"""Small positive and destructive examples on disposable copies."""
import csv
import json
import xml.etree.ElementTree as ET
from pathlib import Path
import tempfile
import unittest

import pymupdf as fitz
import bundle
import circuit
import wiring
from connectivity import read_pins, layout, trace, verify
from pdfcheck import inspect, check_frame
from printcheck import relationships, examine
from worksheet import Worksheet

BASE = Path(__file__).resolve().parents[1]
DEMO = BASE / "examples"
RLC = DEMO / "rlc"


class ElectricalTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.p = Path(d.name)

    def test_examples(self):
        generated = self.p/"rc.svg"
        circuit.example().checked_write(generated,DEMO/"rc-pins.csv")
        self.assertEqual(generated.read_bytes(),(DEMO/"rc-checked.svg").read_bytes())
        refs,pins = bundle.audit(RLC/"E3.svg",RLC/"PE3.csv",RLC/"pins.csv")
        self.assertEqual((len(refs),len(pins),len(set(pins.values()))),(33,66,15))
        self.assertEqual(refs["J2"],"XP1")
        self.assertEqual(Worksheet().generate(True),(BASE/"assets/eskd-e3-electronic.kicad_wks").read_text())

    def test_package_mapping(self):
        library=circuit.catalog()
        sheet=circuit.Circuit("A4")
        chip=library["ucc27211d"]
        numbers=chip.single_pins()
        with self.assertRaises(ValueError):
            sheet.place(chip,"DA1",80,80,dict(numbers,VDD="7",VSS="1"))
        with self.assertRaises(ValueError):
            sheet.place(library["sir570dp"],"VT1",160,80,{"S":"1","D":"5","G":"4"})
        self.assertFalse(sheet.refs)
        pins=sheet.place(chip,"DA1",80,80,numbers)
        sheet.wire(pins["1"],(25,pins["1"][1]))
        svg=self.p/"chip.svg"
        sheet.write(svg)
        self.assertEqual(len(layout(svg)[2]),8)
        tree=ET.parse(svg)
        part=tree.find(".//{*}g[@data-eskd='part']")
        pins=json.loads(part.get("data-pins"))
        pins["1"],pins["7"]=pins["7"],pins["1"]
        part.set("data-pins",json.dumps(pins))
        tree.write(svg)
        with self.assertRaisesRegex(ValueError,"Номера контактов"):
            layout(svg)

    def test_library_pin_strokes(self):
        path=self.p/"rc.svg"
        for tag,attr,value in [
                ("g[@data-symbol='r']","transform","translate(91 112) rotate(0)"),
                ("g[@data-symbol='r']","transform","translate(90 112) rotate(180)"),
                ("g[@data-symbol='c']","data-pins-mm",'{"A":[120,127],"A":[120,151]}'),
                ("path[@data-port='A']","d","M-12 0 L-4 0"),
                ("path[@data-port='A']","transform","translate(0 1)"),
                ("path[@data-port='A']","stroke-opacity","0"),
                ("path[@data-port='A']","data-port","B")]:
            tree=ET.parse(DEMO/"rc-checked.svg")
            tree.find(".//{*}"+tag).set(attr,value)
            tree.write(path)
            with self.subTest(tag=tag,k=attr,value=value),self.assertRaises(ValueError):
                layout(path)

    def test_edited_list(self):
        listing = self.p/"bad.csv"
        for wrong in ("VT3", "XT2", "ХТ1"):
            listing.write_text((RLC/"PE3.csv").read_text(encoding="utf-8").replace("XT1,",wrong+","),encoding="utf-8")
            with self.assertRaises(ValueError):
                bundle.audit(RLC/"E3.svg",listing,RLC/"pins.csv")

    def test_removal(self):
        svg = RLC/"E3.svg"
        expected = read_pins(RLC/"pins.csv")
        wires,dots,pins = layout(svg)
        for i in range(len(wires)):
            with self.assertRaises(ValueError):
                verify(expected,trace(wires[:i]+wires[i+1:],dots,pins))
        for dot in dots:
            with self.assertRaises(ValueError):
                verify(expected,trace(wires,dots-{dot},pins))

    def test_crossing(self):
        wires = [((0,5),(10,5)),((5,0),(5,10))]
        pins = dict(zip("ABCD",sum(wires,())))
        expected = dict(zip("ABCD","xxyy"))
        drawn = trace(wires,set(),pins)
        verify(expected,drawn)
        self.assertEqual(relationships(wires,set()),([],{(5,5)}))
        with self.assertRaises(ValueError):
            verify(expected,trace(wires,{(5,5)},pins))
        with self.assertRaises(ValueError):
            verify(dict(zip("ABCD","xyxy")),drawn)
        with self.assertRaises(ValueError):
            verify(dict(zip("ABCD","xxxx")),drawn)
        with self.assertRaises(ValueError):
            trace(wires+wires,set(),pins)
        with self.assertRaises(ValueError):
            trace(wires,{(3,5)},pins)
        with self.assertRaises(ValueError):
            trace(wires+[((2,2),(4,4))],set(),pins)
        self.assertEqual(len(relationships(wires+[((2,6),(4,6))],set())[0]),1)

    def test_files(self):
        path = self.p/"sample.kicad_pcb"
        for net in ('(net 1 "OUT")','(net "OUT")','(net 1)'):
            path.write_text(f'(kicad_pcb (net 1 "OUT")(footprint "R" (property "Reference" "R1")(pad "1" smd {net})(pad "" np_thru_hole)))')
            self.assertEqual(read_pins(path),{("R1","1"):"OUT"})
        path.write_text('(kicad_pcb (footprint "R" (property "Reference" "R1")(pad "1" smd)))')
        with self.assertRaises(ValueError):
            read_pins(path)
        path = self.p/"board.xml"
        path.write_text('<export><components><comp ref="J1"/></components><nets><net name="B"><node ref="J1" pin="2"/></net></nets></export>')
        self.assertEqual(read_pins(path),{("J1","2"):"B"})

    def test_transform(self):
        path = self.p/"hidden.svg"
        path.write_text((RLC/"E3.svg").read_text(encoding="utf-8").replace('data-eskd="wire"','data-eskd="wire" transform="translate(0 1)"',1),encoding="utf-8")
        with self.assertRaises(ValueError):
            layout(path)

    def test_empty_page(self):
        with fitz.open() as doc:
            p = doc.new_page(width=211.4*72/25.4,height=297*72/25.4)
            self.assertTrue(inspect(p)[0].startswith("?"))
            self.assertTrue(inspect(p,tol=None)[0].startswith("A4"))
            self.assertGreater(len(check_frame(p,"E3",True,True)),6)
            with self.assertRaises(ValueError):
                examine(DEMO/"rc-checked.svg",p)
            p = doc.new_page(width=210*72/25.4,height=297*72/25.4)
            self.assertTrue(examine(DEMO/"rc-checked.svg",p))

    def test_wiring(self):
        source = DEMO/"wiring.csv"
        ref = DEMO/"wiring-pins.csv"
        target = self.p/"table.pdf"
        pins = read_pins(ref)
        wires = wiring.read_schedule(source,pins)
        self.assertEqual([x.title for x in wires],["","","Жгут 1","Жгут 1","Кабель 1","Кабель 1"])
        self.assertEqual(wiring.generate(source,target,"Блок связи","ПРИМЕР ТЭ4",reference=ref,version="1"),(6,1))
        with fitz.open(target) as doc:
            self.assertFalse(check_frame(doc[0],"TE4",True,True))
            text = doc[0].get_text()
            self.assertIn("Таблица соединений",text)
            self.assertTrue(text.index("XT1:1")<text.index("Жгут 1")<text.index("Кабель 1"))
        bad = self.p/"wrong.csv"
        for wrong in ["XS1:2","XS1:3","XP2:1","XS1:","XS1:1,"]:
            bad.write_text(source.read_text(encoding="utf-8").replace("XS1:1",wrong),encoding="utf-8")
            with self.assertRaises(ValueError):
                wiring.read_schedule(bad,pins)

    def test_wiring_continuation(self):
        source,target = self.p/"wires.csv",self.p/"table.pdf"
        with source.open("w",encoding="utf-8",newline="") as out:
            writer = csv.writer(out)
            writer.writerow(wiring.HEADER)
            for i in range(1,63):
                writer.writerow(["Жгут","1",i,"",f"XP1:{i}",f"XT1:{i}","МГТФ 0,2",""])
        self.assertEqual(wiring.generate(source,target,"Блок","ПРИМЕР ТЭ4",version="2"),(62,3))
        with fitz.open(target) as doc:
            for i,p in enumerate(doc):
                self.assertIn("Жгут 1",p.get_text())
                self.assertFalse(check_frame(p,"TE4",i==0,True))


if __name__=="__main__":
    unittest.main()
