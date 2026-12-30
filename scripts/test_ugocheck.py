"""Positive and destructive comparisons of rule provenance, pins and SVG bodies."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

import circuit
import conflicts
import connectivity
import norms
import reviewed_rules
import symbols
import ugo_shape
import ugocheck

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT/"examples"


class Origins(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.cards = norms.database()
        cls.library = symbols.catalog()
        cls.rows = ugocheck.read_links()

    def test_inventory(self):
        report = ugocheck.audit()
        self.assertEqual(len(self.library), report["symbols"])
        self.assertGreaterEqual(report["symbols"],124)
        self.assertGreaterEqual(report["links"],375)
        self.assertGreaterEqual(len(report["editions"]),23)
        self.assertEqual(ugocheck.describe("lamp")["cards"][0]["id"],"U-Lamp")
        self.assertEqual(ugocheck.describe("conn")["basis"],"таблица")
        card = ugocheck.describe("ry8310")
        self.assertEqual(card["pin_numbers"]["SW"],["6"])
        self.assertIn("RYCHIP",card["pin_source"])
        self.assertIn("U-ProjectFunction",{c["id"] for c in card["cards"]})
        self.assertEqual(ugocheck.describe("xfmr")["basis"],"построение")

    def test_drift(self):
        for key,field,wrong in [
                ("nc","connections","-"), ("tee","connections","L+R"),
                ("cross","connections","L+R+B+T"), ("opto_npn","connections","A+C"),
                ("r","standard","ГОСТ 2.702-2011"), ("ry8310","basis","обозначение"),
                ("ry8310","numbers","IN=6 EN=4 FB=3 GND=2 BS=1 SW=5"),
                ("sir570dp","numbers","D=5+6+7 G=4 S=1+2+3"), ("c_el","roles","N P"),
                ("lamp","cards","U-LogicMark"), ("lamp","cards","U-Lamp U-Lamp"),
                ("lamp","cards","U-Lamp Nope"), ("spdt","roles","COM NC"),
                ("opamp","roles","IN INV OUT")]:
            with self.subTest(key=key,field=field), self.assertRaises(ValueError):
                ugocheck.validate(key, dict(self.rows[key],**{field:wrong}), self.library, self.cards)

    def test_controlled_rows(self):
        ids = set()
        for key, spec, digest, pages, scope in reviewed_rules.checks():
            with self.subTest(key=key):
                self.assertNotIn(key, ids)
                ids.add(key)
                card = self.cards[key]
                self.assertEqual((card["sha256"],card["pages"],card["scope"]), (digest,pages,scope))
                self.assertEqual((card["standard"],card["clause"],card["kind"]), spec)
                self.assertFalse(list(conflicts.card_checks(card)))
                for field,alt in [("standard","ГОСТ 2.999-98"), ("pages","555"),
                                  ("kind", "+" if spec[-1]=="!" else "!"), ("scope","ТЕСТ"),
                                  ("clause","табл.999, п.1"), ("sha256","1"*64)]:
                    wrong = dict(card, **{field:alt})
                    self.assertIn(field,{name for name,_ in conflicts.card_checks(wrong)})
        self.assertTrue({c for c in self.cards if c.startswith("U-")} <= ids)

    def test_caveats_and_modes(self):
        for mark in ugocheck.MARKS:
            self.assertTrue(ugocheck.meanings(mark)["variants"])
        self.assertEqual({v["id"] for v in ugocheck.meanings("G")["variants"]},
                         {"U-MachineGeneric","U-LinkGenerator","U-LaserGen","U-IndicatorSeven"})
        self.assertEqual({v["id"] for v in ugocheck.meanings("C")["variants"]},
                         {"U-PcmClock","U-LinkModulator","U-IndicatorSeven","U-IndicatorRows"})
        self.assertEqual({v["id"] for v in ugocheck.meanings("NC")["variants"]},
                         {"U-Offset","U-Free","U-Switch"})
        with self.assertRaises(ValueError):
            ugocheck.meanings("NС")  # Cyrillic last character
        for key,text in [("U-Offset","свободный вывод"),("U-Free","коррекция"),
                         ("U-CommonCathode","соединены аноды"),("U-LampSize","диаметр 10 мм"),
                         ("U-BranchSingle","можно без точки для двух ответвлений"),
                         ("U-CElectro","Со стороны плюса показана одиночная черта.")]:
            wrong = dict(self.cards[key],rule=text)
            self.assertIn("rule",{field for field,_ in conflicts.card_checks(wrong)})


class Geometry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = symbols.catalog()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.svg = Path(tmp.name)/"test.svg"

    def check(self, data, expected=None):
        if isinstance(data,str):
            self.svg.write_text(data, encoding="utf-8")
        else:
            ET.ElementTree(data).write(self.svg,encoding="utf-8")
        return ugo_shape.inspect(self.svg,expected,library=self.library)

    def test_each_angle_and_every_atlas_group(self):
        for name, sym in self.library.items():
            for angle in sym.metadata()["angles_deg"]:
                with self.subTest(symbol=name,angle=angle):
                    data = self.check(sym.svg(angle))
                    self.assertEqual(data["checked"][0]["angle"], angle)
        keys = [r["symbol"] for sheet in symbols.atlas(self.library)
                for r in self.check(sheet)["checked"]]
        self.assertEqual(keys, list(self.library))

    def test_edited_bodies_with_correct_anchors(self):
        for key,tag,field,value in [
                ("c_el","rect","x",".5"), ("npn","path","d","M1 2 L3 4"),
                ("lamp","circle","r","5"), ("nand2","circle",None,None),
                ("nc","path","opacity","0"), ("sn74lvc125ad","circle","r","0"),
                ("ry8310","text","text","ADC"), ("opamp","text","font-size","0"),
                ("led","path","transform","scale(-1)"), ("or2","text","text","=1"),
                ("spdt","path","stroke","white"), ("c_el","path","display","none")]:
            tree = ET.fromstring(self.library[key].svg())
            group=tree.find("{*}g")
            node=next(c for c in group if c.tag.endswith("}"+tag) and "data-port" not in c.attrib)
            if field is None:
                group.remove(node)
            elif field=="text":
                node.text=value
            else:
                node.set(field,value)
            with self.subTest(symbol=key,field=field),self.assertRaises(ValueError):
                self.check(tree)

    def test_polarity_on_sheet(self):
        pc = circuit.Circuit("A4")
        pins = pc.place(self.library["c_el"],"C2",100,110,{"P":"1","N":"2"},angle=90)
        pc.wire(pins["1"],(15,pins["1"][1]))
        pc.write(self.svg)
        tree=ET.parse(self.svg).getroot()
        before={"C2":{"symbol":"c_el","pins":{"P":"1","N":"2"},"source":"Учебная распиновка"}}
        self.assertTrue(self.check(tree,before)["checked"][0]["numbers_checked"])
        swapped=copy.deepcopy(tree)
        part=swapped.find(".//*[@data-ref='C2']")
        pins=json.loads(part.get("data-pins"))
        part.set("data-pins",json.dumps({"1":pins["2"],"2":pins["1"]}))
        self.assertEqual(self.check(swapped)["needs_pin_map"],["C2"])
        with self.assertRaisesRegex(ValueError,"P 2"):
            self.check(swapped,before)
        self.assertEqual(len(connectivity.layout(self.svg)[2]),2)
        # A lost plus sign escapes a pin-only comparison, even with a correct map.
        part=tree.find(".//*[@data-symbol='c_el']")
        part.remove(part[-1])
        with self.assertRaises(ValueError):
            self.check(tree,before)
        with self.assertRaisesRegex(ValueError,"отличается от библиотеки"):
            connectivity.layout(self.svg)

    def test_compact_contact_table(self):
        for side in (False,True):
            for double in (False,True):
                draft=symbols.connector([("A1","SDA & SCL"),("Б2","ОБЩИЙ")], side,double=double)
                tree=ET.fromstring(draft.svg())
                self.assertEqual(self.check(tree)["checked"][0]["roles"],["A1","Б2"])
                next(n for n in tree.iter() if n.text=="A1").text="B1"
                with self.assertRaises(ValueError):
                    self.check(tree)

    def test_known_map_unknown_artwork_and_skips(self):
        plan=ugo_shape.plan(DEMO/"rc-ugo.json")
        raw=ET.parse(DEMO/"rc-checked.svg").getroot()
        self.assertFalse(self.check(raw,plan)["needs_pin_map"])
        for attr,value in [("visibility","hidden"),("transform","scale(1.2)"),("opacity","0")]:
            tree=copy.deepcopy(raw)
            tree.find(".//*[@data-ref='R1']").set(attr,value)
            with self.subTest(attr=attr),self.assertRaises(ValueError):
                self.check(tree)
        for tag,k,v in [("svg","width","200mm"),("g","data-symbol","unreviewed"),
                        ("g","data-connector","compact"),("g","data-status","passed")]:
            tree=copy.deepcopy(raw)
            node=tree if tag=="svg" else tree.find(".//*[@data-symbol='r']")
            node.set(k,v)
            with self.subTest(k=k),self.assertRaises(ValueError):
                self.check(tree)
        part=raw.find(".//*[@data-ref='R1']")
        part.remove(part.find("{*}g"))
        self.assertEqual(self.check(raw)["outside_library"],["R1"])
        with self.assertRaises(ValueError):
            self.check(raw,plan)
        for path in (DEMO/"multisheet/01.svg", DEMO/"multisheet/02.svg", DEMO/"attenuator/E3.svg"):
            self.assertEqual(len(ugo_shape.inspect(path)["outside_library"]),2)

    def test_map_rejects_repeated_refs_and_physical_pins(self):
        for data in ['[]', '{}', '{"A":1,"A":2}',
                     '{"R1":{"symbol":"r","pins":{"A":"1","B":"1"},"source":"КД"}}',
                     '{"R1":{"symbol":"r","pins":{"A":"1","A":"2"},"source":"КД"}}',
                     '{"R1":{"symbol":"r","pins":{"A":"1","B":"2"},"source":""}}']:
            self.svg.write_text(data,encoding="utf-8")
            with self.assertRaises(ValueError):
                ugo_shape.plan(self.svg)

    def test_command_line(self):
        for args,ok in [(["--svg",DEMO/"rc-checked.svg","--map",DEMO/"rc-ugo.json"],True),
                        (["--symbol","c_el"], True),(["--symbol","no-such-key"],False),
                        (["--svg",DEMO/"rc-pins.csv"],False)]:
            p=subprocess.run([sys.executable,"-B",ugocheck.__file__,"--json",*args],
                             text=True,capture_output=True)
            self.assertEqual(p.returncode,0 if ok else 1,p.stderr)
            self.assertEqual("error" in json.loads(p.stdout), not ok)


if __name__=="__main__":
    unittest.main()
