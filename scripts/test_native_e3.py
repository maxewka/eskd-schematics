"""Native graphics, BOM and traceability checks. No KiCad executable is required."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from inventory import collect
import native_e3 as native
import release

DEMO = Path(__file__).resolve().parents[1] / "examples/rlc"


class NativeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src, self.dest = self.root / "source", self.root / "KiCad"
        shutil.copytree(DEMO, self.src)
        self.cfg = self.src / "native.json"
        self.data = json.loads(self.cfg.read_text(encoding="utf-8"))

    def test_roundtrip_fields(self):
        refs,pins,values,labels,mpns,excluded = native.generate(self.src, self.dest)
        table = (self.dest/"sym-lib-table").read_text(encoding="utf-8")
        self.assertEqual(table.splitlines()[0], "(sym_lib_table")
        self.assertIn('${KIPRJMOD}/ESKD_Local.kicad_sym',table)
        parts, files = collect(self.dest / "scheme.kicad_sch")
        self.assertEqual((len(files),len(pins),len(set(pins.values())),len(labels)),(1,66,15,5))
        self.assertEqual(len(parts), 33)
        self.assertEqual(set(parts), set(refs.values()))
        self.assertEqual({k:v[0][0] for k,v in parts.items()}, values)
        self.assertEqual({k:v[0][1] for k,v in parts.items() if v[0][1]}, mpns)
        self.assertEqual(len(mpns), 32)
        self.assertEqual({k for k,v in parts.items() if v[0][3]=="no"}, excluded)
        self.assertEqual(excluded, {"X1"})
        self.assertEqual(parts["C11"][0][1], "DEMO-C10")
        self.assertTrue(all(not v[0][2] for v in parts.values()))

    def reject(self, reason):
        self.cfg.write_text(json.dumps(self.data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, reason):
            native.generate(self.src, self.dest)
        self.assertFalse(self.dest.exists())

    def test_mpn_and_position(self):
        self.data["parts"]["C11"]["mpn"] = "DEMO-C10-OTHER"
        self.reject("артикул")
        self.data["parts"]["C100"] = {}
        self.reject("позиции")

    def test_wrong_anchor(self):
        self.data["labels"]["/IN"] = [55,250]
        self.reject("горизонтальной")

    def test_wire_split(self):
        wires = [((3,1),(0,1)), ((1,0),(1,3))]
        self.assertEqual(len(list(native.segments(wires, {(2,1)}))), 3)
        self.assertEqual(len(list(native.segments(wires, {(2,1),(1,1)}))), 5)

    def test_unsupported(self):
        for invalid in ("A\nB", "\0", "$"+"{PROJECTNAME}"):
            with self.assertRaises(ValueError):
                native.quoted(invalid)
        with self.assertRaises(ValueError):
            native.render_primitive(ET.fromstring('<path d="M 0 0 Z"/>'))

    def test_xml_mismatch(self):
        args = {"J1":"XT1"}, {("J1","1"):"/IN"}, {"XT1":"Вход"}, {"/IN":[1,1]}, {"XT1":"XYZ"}, set()
        xml = self.root / "export.xml"
        sample = ('<export><components><comp ref="XT1"><value>Вход</value><fields>'
                  '<field name="SourceRef">J1</field><field name="MPN">XYZ</field></fields>'
                  '</comp></components><nets><net name="/IN"><node ref="XT1" pin="1"/>'
                  '</net></nets></export>')
        xml.write_text(sample, encoding="utf-8")
        self.assertEqual(native.check_netlist(xml, *args), {("XT1","1"):"/IN"})
        for a,b in [("J1","J2"), ("XYZ","Other"), ("Вход","Выход"), ("IN","COM"),
                    ('pin="1"','pin="2"'), ('</comp>','<property name="dnp"/></comp>'),
                    ('</comp>','<property name="exclude_from_bom"/></comp>')]:
            xml.write_text(sample.replace(a,b), encoding="utf-8")
            with self.subTest(a=a), self.assertRaises(ValueError):
                native.check_netlist(xml, *args)

    def test_no_partial_output(self):
        with patch("native_e3.subprocess.run", side_effect=FileNotFoundError("KiCad")):
            with self.assertRaises(FileNotFoundError):
                native.build(self.src, self.dest)
        self.assertFalse(self.dest.exists())
        self.dest.mkdir()
        with self.assertRaises(FileExistsError):
            native.build(self.src, self.dest)

    def test_reference(self):
        altered = self.root / "changed.csv"
        raw = (self.src / "pins.csv").read_text(encoding="utf-8-sig")
        altered.write_text(raw.replace("/IN","/ANOTHER"), encoding="utf-8")
        self.assertEqual(release.snapshot(self.src, self.dest, altered, False)["renamed"],
                         [("/IN","/ANOTHER")])
        altered.write_text(raw.replace("/IN","/COM"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Объединены"):
            release.snapshot(self.src, self.root / "copy", altered, False)

    def test_artwork(self):
        svg = self.src / "E3.svg"
        text = svg.read_text(encoding="utf-8")
        for a,b,reason in [
            ("M112 128.25 L120 128.25","M112 131.25 L120 131.25","касается"),
            ('data-eskd="wire"','data-eskd="wire" opacity="0"',"скрытых"),
            (">TAP_NODE4<",">TAP_NODE3<","под текстом"),
            (">IN<",">COM<","Конт.")]:
            with self.subTest(a=a):
                # The last occurrence of TAP_NODE4 is the external wire label.
                self.assertIn(a, text)
                broken = text.replace(a,b,1) if a == ">IN<" else b.join(text.rsplit(a,1))
                svg.write_text(broken, encoding="utf-8")
                self.reject(reason)

    def test_offsets(self):
        self.data["parts"]["C11"]["value_offset"] = [80,0]
        self.reject("локальная")

    def test_tabular_port(self):
        del self.data["parts"]["J1"]["port"]
        svg = self.src / "E3.svg"
        text = svg.read_text(encoding="utf-8")
        svg.write_text(text.replace(">IN<",">COM<",1), encoding="utf-8")
        self.reject("Конт.")

    def test_local_contact_names(self):
        svg = self.src / "E3.svg"
        svg.write_text(svg.read_text(encoding="utf-8").replace(">IN<",">Сигнал А<",1),
                       encoding="utf-8")
        self.reject("Конт.")
        self.data["parts"]["J1"]["contact_aliases"]={"1":{"net":"/IN","text":"Сигнал А"}}
        self.cfg.write_text(json.dumps(self.data),encoding="utf-8")
        _,pins,_,labels,_,_=native.generate(self.src,self.dest)
        self.assertEqual(pins["J1","1"],"/IN")
        self.assertIn("/IN",labels)
        sch=(self.dest/"scheme.kicad_sch").read_text(encoding="utf-8")
        self.assertIn('(text "Сигнал А"',sch)
        self.assertIn('(label "IN"',sch)
        self.assertNotIn('(label "Сигнал А"',sch)

    def test_bad_contact_names(self):
        for aliases,reason in [
                ([], "номера контактов"),
                ({"3":{"net":"/IN","text":"Сигнал А"}}, "номера контактов"),
                ({"1":{"net":"/COM","text":"Сигнал А"}}, "ожидается цепь"),
                ({"1":{"text":"Сигнал А"}}, "ожидается цепь"),
                ({"1":{"net":"/IN","text":""}}, "Проверь текст"),
                ({"1":{"net":"/IN","text":"Новая"}}, "Конт."),
                ({"1":{"net":"/IN","text":"COM"}}, "разные цепи"),
                ({"1":{"net":"/IN","text":"Сигнал"},
                  "2":{"net":"/COM","text":"Сигнал"}}, "разные цепи")]:
            with self.subTest(aliases=aliases):
                self.data["parts"]["J1"]["contact_aliases"]=aliases
                self.reject(reason)
        del self.data["parts"]["J1"]["contact_aliases"]
        self.data["parts"]["C1"]["contact_aliases"]={}
        self.reject("таблице контактов")

    def test_editable_stamp(self):
        path=self.src/"project.json"
        cfg=json.loads(path.read_text(encoding="utf-8"))
        cfg["stamp"]={"developer":'Автор "А"', "checker":"Проверка", "tech_control":"Тест",
                      "norm_control":"Норма", "approver":"Пример", "group":"Группа 10"}
        path.write_text(json.dumps(cfg),encoding="utf-8")
        form="eskd-e3-electronic.kicad_wks"
        template=native.ROOT/"assets"/form
        initial=template.read_bytes()
        native.generate(self.src,self.dest)
        sch=(self.dest/"scheme.kicad_sch").read_text(encoding="utf-8")
        worksheet=(self.dest/form).read_text(encoding="utf-8")
        self.assertEqual(template.read_bytes(),initial)
        self.assertEqual(sch.count("Учебный пример"),1)
        self.assertIn('(company "Учебный пример")',sch)
        self.assertIn('(comment 7 "1")',sch)
        self.assertIn('(tbtext "%Y"',worksheet)
        for i,value in zip((2,3,4,5,6,8),cfg["stamp"].values()):
            self.assertIn(f'(comment {i} {native.quoted(value)})',sch)
            self.assertIn(f'(tbtext "%C{i-1}"',worksheet)
            self.assertNotIn(value,worksheet)

    def test_stamp_invalid(self):
        path=self.src/"project.json"
        cfg=json.loads(path.read_text(encoding="utf-8"))
        for key,value,reason in [("stamp",{"checker":"${TITLE}"},"Недопустимый текст"),
                                 ("organization","Другая запись","графе 9")]:
            with self.subTest(key=key):
                path.write_text(json.dumps({**cfg,key:value}),encoding="utf-8")
                self.reject(reason)

    def test_cad_reconciliation(self):
        parts = {}
        for el in ET.parse(self.src / "E3.svg").getroot():
            if el.get("data-eskd")!="part":
                continue
            ref = el.attrib["data-ref"]
            meta = self.data["parts"][ref]
            parts[ref] = dict(pins=["1","2"],mpn=meta.get("mpn",""),units={"1":{"page":"1"}},
                              value=el.get("data-value",""),dnp="no",
                              in_bom="no" if ref=="JP1" else "yes")
        parts["C1"]["value"] = "0.047 µF"
        doc = dict(issues=[], parts=parts, bom_rows={})
        self.dest.mkdir()
        args = self.src,self.dest,self.root/"scheme.kicad_sch",None,None,None,None
        with patch("projectaudit.audit",return_value=doc):
            with patch("projectaudit.save",side_effect=lambda d,f:f.mkdir()):
                self.assertEqual(release.reconcile(*args), (dict(parts=33,ratings=29,mpn=32),[]))
            for k,v,reason in [("value","0.047 nF","KiCad"),("mpn","wrong","артикул"),
                               ("pins",["1"],"выводов"),("in_bom","no","BOM"),("dnp","yes","DNP")]:
                with self.subTest(k=k), patch.dict(parts["C1"], {k:v}), self.assertRaisesRegex(ValueError,reason):
                    release.reconcile(*args)

    def test_file_integrity(self):
        for name in release.REQUIRED:
            path = self.dest / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(b"test")
        data = {"format":release.FORMAT, "files":release.files(self.dest)}
        manifest = self.dest / release.MANIFEST
        manifest.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(release.verify_release(self.dest), len(release.REQUIRED))
        extra = self.dest / "extra"
        extra.write_bytes(b"test")
        with self.assertRaisesRegex(ValueError, "extra"):
            release.verify_release(self.dest)
        extra.unlink()
        doc = self.dest / "PE3.xlsx"
        doc.write_bytes(b"mismatch")
        with self.assertRaisesRegex(ValueError, "PE3.xlsx"):
            release.verify_release(self.dest)
        doc.unlink()
        with self.assertRaisesRegex(ValueError, "PE3.xlsx"):
            release.verify_release(self.dest)
        data["files"]["../../outside"] = None
        manifest.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "outside"):
            release.verify_release(self.dest)


if __name__ == "__main__":
    unittest.main()
