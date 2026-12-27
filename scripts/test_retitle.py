"""Reissue an unchanged Circuit sheet, including rejection of stale fields."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET

from connectivity import layout
from pe3pdf import FONTS
import retitle


RLC = Path(__file__).resolve().parents[1]/"examples/rlc"


class RetitleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.src, self.out, self.fields = root/"src", root/"out", root/"fields.json"
        shutil.copytree(RLC, self.src)
        self.svg = self.src/"E3.svg"
        self.cfg = self.src/"project.json"

    def run_copy(self, **options):
        self.fields.write_text(json.dumps({"code":"УЧ.01.00.000.Э3", **options}), encoding="utf-8")
        retitle.build(self.src, self.fields, self.out)

    def test_roundtrip(self):
        (self.src/"не передавать.txt").write_text("private", encoding="utf-8")
        original = self.svg.read_bytes()
        self.run_copy(version="2", organization="КБ & НИИ")
        self.assertEqual(self.svg.read_bytes(), original)
        self.assertEqual(layout(self.svg), layout(self.out/"E3.svg"))
        self.assertEqual({f.name for f in self.out.iterdir()},
                         {"E3.svg", "project.json", "pins.csv", "PE3.csv", "native.json"})
        for name in ("pins.csv", "PE3.csv", "native.json"):
            self.assertEqual((self.src/name).read_bytes(), (self.out/name).read_bytes())
        labels = [el.text for el in ET.parse(self.out/"E3.svg").findall(".//{*}text")]
        self.assertEqual(labels.count("УЧ.01.00.000.Э3"), 2)
        self.assertEqual(labels.count("КБ & НИИ"), 1)
        self.assertNotIn("Учебный пример", labels)
        with self.assertRaises(ValueError):
            self.run_copy()

    def test_independent_list_fields(self):
        self.run_copy(code="АБВГ.468100.001-01Э3", version="2",
                      pe3_code="АБВГ.468100.001-02ПЭ3", pe3_version="3")
        cfg = json.loads((self.out/"project.json").read_bytes())
        self.assertEqual((cfg["pe3_code"], cfg["pe3_version"]), ("АБВГ.468100.001-02ПЭ3", "3"))
        labels = [el.text for el in ET.parse(self.out/"E3.svg").findall(".//{*}text")]
        self.assertEqual(labels.count(cfg["code"]), 2)
        self.assertNotIn(cfg["pe3_code"], labels)
        # A change in the drawing version alone leaves explicitly selected list fields intact.
        same = retitle._settings(cfg, {"code":cfg["code"], "version":"4"})
        self.assertEqual((same["pe3_code"], same["pe3_version"]), (cfg["pe3_code"], "3"))
        with self.assertRaisesRegex(ValueError, "pe3_code"):
            retitle._settings(cfg, {"code":"НОВЫЙ Э3"})
        with self.assertRaisesRegex(ValueError, "pe3_version"):
            retitle._settings(cfg, {"code":"НОВЫЙ Э3", "pe3_code":"НОВЫЙ ПЭ3"})
        again = retitle._settings(cfg, {"code":"НОВЫЙ Э3", "pe3_code":cfg["pe3_code"]})
        self.assertEqual(again["pe3_version"], "3")

    def test_bad_list_fields(self):
        for opts in (dict(pe3_code="X Э3"), dict(pe3_code="ПЭ3"), dict(pe3_code=None),
                     dict(pe3_version=""), dict(pe3_version="1234"), dict(pe3_version=2)):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.run_copy(**opts)
            self.assertFalse(self.out.exists())
        self.fields.write_text('{"code":"X Э3","pe3_version":"1","pe3_version":"2"}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Повтор поля pe3_version"):
            retitle.build(self.src, self.fields, self.out)
        self.assertFalse(self.out.exists())

    @unittest.skipUnless(any(p.is_file() for p in FONTS), "Требуется OSIFont")
    def test_stamp_only_in_config(self):
        stamp = {"developer":"Автор А.", "group":"А-01"}
        self.run_copy(stamp=stamp)
        result = json.loads((self.out/"project.json").read_text(encoding="utf-8"))
        self.assertEqual(result["stamp"], stamp)
        self.assertNotIn("Автор А.", (self.out/"E3.svg").read_text(encoding="utf-8"))
        with self.assertRaises(ValueError):
            retitle.build(self.out, self.fields, self.src.parent/"next")

    def test_conflicts(self):
        original = self.svg.read_text(encoding="utf-8")
        for changed in [original.replace("ПРИМЕР Э3", "ЧУЖАЯ Э3", 1),
                        original.replace("Учебный пример", "ЧУЖАЯ"),
                        original.replace("</svg>", '<text x="260" y="266">Автор</text></svg>'),
                        original.replace("</svg>", '<text x="280" y="266">Подпись</text></svg>')]:
            self.svg.write_text(changed, encoding="utf-8")
            with self.assertRaises(ValueError):
                self.run_copy()
            self.assertFalse(self.out.exists())

    def test_reject_bad_inputs(self):
        for opts in (dict(version=""), dict(version="1234"), dict(name="Чужой проект"),
                     dict(code="ПРИМЕР ПЭ3"), dict(code="Ш"*120+" Э3"), dict(stamp={"date":"01"})):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.run_copy(**opts)
            self.assertFalse(self.out.exists())
        with self.assertRaises(ValueError):
            retitle.build(self.src, self.fields, self.src/"nested")

    def test_reject_quantity(self):
        path = self.src/"PE3.csv"
        data = path.read_text(encoding="utf-8-sig").replace(",1,",",2,",1)
        path.write_text(data, encoding="utf-8")
        with self.assertRaises(ValueError):
            self.run_copy()
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
