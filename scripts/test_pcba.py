"""Exercise orientation, reference mapping, DNP, views, and selected printed coordinates."""
from copy import deepcopy
import csv
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import pcba

DEMO = Path(__file__).resolve().parents[1]/"examples"
BOARD = DEMO/"pcb/board.kicad_pcb"
PLAN = DEMO/"pcba/assembly.json"


class Assembly(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plan = json.loads(PLAN.read_text(encoding="utf-8"))
        self.board = BOARD.read_text(encoding="utf-8")

    def change(self, ref, **changes):
        config = deepcopy(self.plan)
        next(p for p in config["parts"] if p["ref"]==ref).update(changes)
        return config

    def reject_geometry(self, before, after, expected):
        self.assertIn(before,self.board)
        case = self.root/"edited.kicad_pcb"
        case.write_text(self.board.replace(before,after,1),encoding="utf-8")
        with self.assertRaisesRegex(ValueError,expected):
            pcba.validate(case,self.plan)

    def test_baseline(self):
        data = pcba.validate(BOARD,self.plan)
        self.assertEqual((data["width"],data["height"],data["thickness"]),(60,40,1.6))
        self.assertEqual(data["depth"],{"B":1.4,"F":10.})
        self.assertEqual(data["total_height"],13)
        self.assertEqual(data["installed"],6)
        self.assertEqual(data["dnp"],["R2"])
        self.assertEqual(len(data["holes"]),4)
        self.assertEqual(data["parts"]["D1"]["position"],"HL1")
        self.assertEqual(data["parts"]["U1"]["item"],7)
        self.assertEqual(data["parts"]["J2"]["process"],"THR")

    def test_key_pin_net_number_and_numeric_name(self):
        old = '(layers "*.Cu" "*.Mask") (net 1 "VCC")'
        self.assertIn(old, self.board)
        case = self.root / "pin1.kicad_pcb"
        for record, correct, wrong in [('1', 'VCC', '1'), ('"1"', '1', 'VCC')]:
            with self.subTest(record=record):
                new = '(layers "*.Cu" "*.Mask") (net ' + record + ')'
                case.write_text(self.board.replace(old, new, 1), encoding="utf-8")
                with self.assertRaises(ValueError):
                    pcba.validate(case, self.change("J1", pin1_net=wrong))
                data = pcba.validate(case, self.change("J1", pin1_net=correct))
                self.assertEqual(data["parts"]["J1"]["pads"]["1"]["net"], correct)

    def test_key_pin_rejects_relabelled_code(self):
        self.reject_geometry('(layers "*.Cu" "*.Mask") (net 1 "VCC")',
                             '(layers "*.Cu" "*.Mask") (net 2 "VCC")', 'номер и имя')

    def test_axes(self):
        data = pcba.validate(BOARD,self.plan)
        self.assertEqual(pcba.projected(data,"F",(100,80)),(41,52))
        self.assertEqual(pcba.projected(data,"B",(100,80)),(397,52))
        self.assertEqual(pcba.projected(data,"B",(160,120)),(247,152))
        # C1 is the only SMD component on the rear. Keep texts upright.
        self.assertEqual(pcba.projected(data,"B",(140,110)),(297,127))
        # R1 rotated 90 degrees. Physical pad 1 is below the anchor.
        pad = data["parts"]["R1"]["pads"]["1"]
        self.assertEqual((pad["x"],pad["y"]),(120,91))
        self.assertEqual(pcba.absolute((0,0,270),(1,3)),(-3,1))
        self.assertEqual(pcba.absolute((0,0,180),(1,3)),(-1,-3))

    def test_mismatch(self):
        for ref,changes in [
            ("C1",dict(side="F")), ("R1",dict(rotation=0)), ("J1",dict(x=109)),
            ("U1",dict(value="SOIC-16")), ("D1",dict(pin1_net="LED_A")),
            ("D1",dict(pin1_xy=[121.5,110])), ("J1",dict(pin1="2")), ("J1",dict(mark="")),
            ("J2",dict(process="THT")), ("R2",dict(process="SMT")), ("R2",dict(item=9)),
            ("C1",dict(item=1)), ("R1",dict(item=5)), ("C1",dict(height=-1)),
            ("D1",dict(position="R1")), ("J2",dict(height=float("nan"))),
        ]:
            with self.subTest(ref=ref,change=changes), self.assertRaises(ValueError):
                pcba.validate(BOARD,self.change(ref,**changes))

    def test_no_assumption_about_polarity(self):
        cfg = self.change("D1",pin1="",pin1_net="",mark="")
        next(row for row in cfg["parts"] if row["ref"]=="D1").pop("pin1_xy")
        with self.assertRaisesRegex(ValueError,"ключ"):
            pcba.validate(BOARD,cfg)

    def test_revision_and_completeness(self):
        for item in (dict(board_revision="B"),dict(parts=self.plan["parts"][:-1]),
                     dict(code="ПРИМЕР МЧ"),dict(specification="ДРУГОЙ")):
            with self.subTest(item=list(item)),self.assertRaises(ValueError):
                pcba.validate(BOARD,dict(self.plan,**item))

    def test_unsupported_geometry(self):
        self.reject_geometry("(gr_rect","(gr_poly","Edge.Cuts")
        self.reject_geometry("(layer \"Edge.Cuts\")","(layer \"F.Cu\")","Edge.Cuts")
        self.reject_geometry("(at 120 90 90)","(at 120 90 30)","углы")
        self.reject_geometry("(drill 1.3)","(drill 3)","сверление")
        self.reject_geometry("(thickness 1.6)","(thickness 4.0)","толщину")
        self.reject_geometry("(at 104 84 0)","(at 101 81 0)","вне платы")
        self.reject_geometry('(start -5.08 -4)','(start -14 -4)',"вне платы")
        self.reject_geometry('(attr smd dnp)','(attr smd)',"DNP")
        self.reject_geometry('"*.Mask" "F.Paste"','"*.Mask"',"пасты")

    def test_collisions(self):
        self.reject_geometry("(end 5.08 4)","(end 20 4)","Наложение")
        self.reject_geometry("(at 104 84 0)","(at 110 100 0)","отверстие")

    def test_positions(self):
        path = self.root/"positions.csv"
        data = pcba.validate(BOARD,self.plan)
        pcba.write_positions(path,data,self.plan)
        with path.open(encoding="utf-8-sig",newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows),8)
        self.assertEqual({r["Поз."] for r in rows},{"","1","2","3","4","5","6","7"})
        self.assertEqual(next(r for r in rows if r["Элемент"]=="XT1")["KiCad"],"J1")
        self.assertEqual(next(r for r in rows if r["Элемент"]=="R2")["Поз."],"")

    def test_exported_coordinates(self):
        data = pcba.validate(BOARD,self.plan)
        path = self.root/"KiCad.csv"
        with path.open("w",encoding="utf-8",newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow("Ref,Val,Package,PosX,PosY,Rot,Side".split(","))
            for k,p in data["parts"].items():
                if not p["dnp"]:
                    x,y,angle = p["at"]
                    writer.writerow([k,p["value"],p["package"],x,-y,angle,"bottom" if p["side"]=="B" else "top"])
        self.assertEqual(pcba.verify_kicad_csv(path,data),6)
        raw = path.read_text(encoding="utf-8")
        for a,b in (("bottom","top"),("140.0","-140.0"),("-110.0","110.0"),("C1,","R2,"),("90,top","0,top")):
            self.assertIn(a,raw)
            path.write_text(raw.replace(a,b),encoding="utf-8")
            with self.subTest(a=a), self.assertRaises(ValueError):
                pcba.verify_kicad_csv(path,data)

    def test_no_partial_output(self):
        out = self.root/"СБ"
        with patch("pcba.subprocess.run",side_effect=FileNotFoundError("Inkscape")):
            with self.assertRaises(FileNotFoundError):
                pcba.build(BOARD,PLAN,out)
        self.assertFalse(out.exists())
        out.mkdir()
        with self.assertRaises(FileExistsError):
            pcba.build(BOARD,PLAN,out)

    @unittest.skipUnless(shutil.which("inkscape"),"Inkscape required")
    def test_pdf(self):
        out = self.root/"Печатный узел"
        import pymupdf as fitz
        from printfont import check_face
        with patch("pe3pdf.FONTS", ()):
            data = pcba.build(BOARD,PLAN,out)
        self.assertFalse(data["draft_osifont"])
        with fitz.open(out/"SB.pdf") as doc:
            check_face(doc,data["print_font"]["postscript"])
        self.assertEqual(data["verification"]["placement_rows"],6)
        self.assertEqual({f.name for f in out.iterdir()},{"SB.svg","SB.pdf","checks.json","positions.csv"})
        text = (out/"SB.svg").read_text(encoding="utf-8")
        self.assertIn('id="view-B"',text)
        self.assertIn('id="B-C1"',text)
        self.assertNotIn('id="F-C1"',text)
        self.assertNotIn('id="B-R1"',text)
        self.assertIn('id="B-J1"',text)
        with self.assertRaises(ValueError):
            pcba.check_pdf(out/"SB.pdf",data,dict(self.plan,version="2"))
        damaged = self.root/"shifted.svg"
        damaged.write_text(text.replace('id="view-B"', 'id="view-B" transform="translate(2 0)"'), encoding="utf-8")
        pdf = self.root/"shifted.pdf"
        subprocess.run(["inkscape",str(damaged),"-o",str(pdf)],check=True,timeout=60)
        with self.assertRaisesRegex(ValueError,"вид и масштаб"):
            pcba.check_pdf(pdf,data,self.plan)


if __name__=="__main__":
    unittest.main()
