"""Проверка монтажного и сборочного чертежей панельного индикатора."""
import csv
import json
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import device

INPUT = Path(__file__).resolve().parents[1]/"examples/device/controller.json"
PANEL = """Номер,X_mm,Y_mm,D_mm
1,23,22,5
2,127,22,5
3,23,86,5
4,127,86,5
"""


class DeviceTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(INPUT.read_text(encoding="utf-8"))
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.dest = Path(self.work.name)/"result"

    def test_stack(self):
        result = device.build(INPUT,None,True)
        self.assertEqual(result["hole_centres_mm"],[(23,22),(127,22),(23,86),(127,86)])
        self.assertEqual(result["window_lower_left_mm"],[32,30])
        self.assertEqual(result["behind_panel_mm"],50)
        self.assertEqual(result["overall_depth_mm"],57)
        self.assertEqual(result["engagement_mm"],5)
        self.assertEqual(result["stud_end_mm"],6)
        self.assertAlmostEqual(result["grip_mm"],6)
        self.assertAlmostEqual(result["washer_to_opening_margin_mm"],3.3)
        self.assertGreater(result["stud_radial_margin_mm"],0)

    def test_pitch_and_panel(self):
        self.data.update(stud_pitch_mm=[102,62],panel_mm=[152,104,4])
        result = device.validate(self.data)
        self.assertEqual(result["hole_centres_mm"],[(25,21),(127,21),(25,83),(127,83)])
        self.assertEqual(result["stud_end_mm"],4)
        self.assertEqual(result["behind_panel_mm"],48)
        self.assertEqual(result["overall_depth_mm"],57)

    def test_fit(self):
        for changed in [dict(hole_mm=4.2),dict(panel_tolerance_mm=.27),dict(window_mm=[82,48]),
                        dict(window_mm=[86,54],stud_pitch_mm=[104,62]),dict(stud_length_mm=7),dict(blind_thread_mm=5),
                        dict(min_engagement_mm=6),dict(stud_pitch_mm=[108,68],flange_mm=[112,74,5]),
                        dict(screw_pitch_mm=[72,36],case_mm=[78,42,38]),dict(washer_mm=[8,4.4,.8])]:
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                device.validate(self.data | changed)

    def test_attributes(self):
        for changed in [dict(unknown=0),dict(version=""),dict(fixings_included=1),
                        dict(designation="УЗЕЛ.СБ"),dict(product="=BAD"),dict(stud_pitch_mm=[5]),
                        dict(window_mm=[84,float("nan")]),dict(hole_mm=5.0001),
                        dict(stud_length_mm="10"),dict(nut_mm=[True,4])]:
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                device.validate(self.data | changed)
        with self.assertRaises(ValueError):
            device.unique([("version","1"),("version","2")])

    def test_positions(self):
        for changed in [dict(type="Винт М3×100"), dict(quantity=3), dict(position=2),
                        dict(role="case"), dict(position=True), dict(role="other")]:
            with self.subTest(changed=changed), patch.dict(self.data["parts"][-1],changed):
                with self.assertRaises(ValueError):
                    device.validate(self.data)
        self.data["parts"][-1]["position"] = 13
        result = device.validate(self.data)
        views = device.assembly(self.data,result)
        self.assertIn("поз. 13", "".join(views.data))

    def test_measured(self):
        report = device.validate(self.data)
        measured = PANEL.replace("23,22,5","23.1,22,5").replace("127,22,5","127.2,22,4.9")
        # Offset and pitch may each be +0.1. Compare individual dimension chains.
        self.assertEqual(device.check_panel(measured.encode(),self.data,report)["checked"],4)
        shifted = measured.replace("127.2","127.21")
        with self.assertRaisesRegex(ValueError,"Отверстие 2"):
            device.check_panel(shifted.encode(),self.data,report)

    def test_bad_measurements(self):
        report = device.validate(self.data)
        for text in [PANEL.replace("X_mm","Y_mm"),PANEL.replace("1,23","4,23"),
                     PANEL.replace("127","nan"),PANEL.replace("86,5","86,4.89"),
                     PANEL.replace("23,22","23.09,22.09").replace("127,22","127,21.88").replace("127,86","127,85.99"),
                     PANEL.replace("3,23,86,5","3,23,86"),PANEL.split("4,")[0]]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                device.check_panel(text.encode(),self.data,report)

    def test_drawings(self):
        report = device.validate(self.data)
        for build,code,frag in [(device.assembly,"СБ","А (2:1)"), (device.mounting,"МЧ","А (5:1)")]:
            sheet = build(self.data,report)
            src = self.dest.with_suffix("."+code+".svg")
            sheet.write(src)
            doc = ET.parse(src).getroot()
            self.assertEqual(doc.attrib["viewBox"],"0 0 420 297")
            labels = [el.text or "" for el in doc.iter() if el.tag.endswith("}text")]
            self.assertIn("ПРИМЕР.004"+code,labels)
            self.assertIn(frag,labels)
            self.assertIn("1:1",labels)
            self.assertNotIn("Схема электрическая",labels)
            self.assertNotIn("Технические требования",labels)
            if code=="МЧ":
                marks = doc.find("./{*}g[@id='panel-marking']")
                holes = [(float(c.get("cx")),float(c.get("cy")),float(c.get("r")))
                         for c in marks.findall("{*}circle")]
                self.assertEqual(holes,[(69,179,2.5),(173,179,2.5),(69,243,2.5),(173,243,2.5)])
                self.assertTrue(any("не входит" in text for text in labels))
                self.assertIn("4 отв. ⌀5",labels)

    def test_check_only_without_renderer(self):
        with patch("device.print_settings", side_effect=AssertionError):
            data = device.build(INPUT,None,check_only=True)
        self.assertNotIn("print_font",data)

    def test_write_guard(self):
        with patch("device.subprocess.run", side_effect=subprocess.TimeoutExpired("inkscape",1)):
            with self.assertRaises(subprocess.TimeoutExpired):
                device.build(INPUT,self.dest)
        self.assertFalse(self.dest.exists())
        self.dest.mkdir()
        with self.assertRaises(FileExistsError):
            device.build(INPUT,self.dest)
        self.assertFalse(list(self.dest.iterdir()))

    @unittest.skipUnless(shutil.which("inkscape"), "нужен Inkscape")
    def test_pdf(self):
        import pymupdf as fitz
        panel = self.dest.with_suffix(".csv")
        panel.write_text(PANEL,encoding="utf-8")
        from printfont import check_face
        with patch("pe3pdf.FONTS", ()), patch("drawing_print.osifont_paths",return_value=()):
            report = device.build(INPUT,self.dest,panel=panel,print_svg=True)
        self.assertFalse(report["draft_osifont"])
        self.assertEqual(report["print_font_sha256"],sha256(device.drawing_font().read_bytes()).hexdigest())
        for stem in ("MC","SB"):
            self.assertIn(stem+"-print.svg", report["sha256"])
            with fitz.open(self.dest/(stem+".pdf")) as doc:
                check_face(doc,report["print_font"]["postscript"])
        self.assertEqual(report["panel_check"]["checked"],4)
        for name,value in report["sha256"].items():
            self.assertEqual(value,sha256((self.dest/name).read_bytes()).hexdigest())
        with (self.dest/"parts.csv").open(encoding="utf-8-sig",newline="") as stream:
            self.assertEqual([row["Кол."] for row in csv.DictReader(stream)],["1","1","4"])
        with fitz.open(self.dest/"MC.pdf") as pdf:
            # A different diameter in the data must be caught in the rendered geometry.
            self.assertEqual(len(pdf),1)
        with self.assertRaisesRegex(ValueError,"отверстие"):
            device.verify_pdf(self.dest/"MC.pdf","ПРИМЕР.004МЧ",self.data|dict(hole_mm=5.1),"MC")


if __name__=="__main__":
    unittest.main()
