"""Регрессии проверки монтажа. Нужна только стандартная библиотека."""
from contextlib import redirect_stdout, redirect_stderr
import csv
import io
import json
from pathlib import Path
import tempfile
import unittest

import mountcheck as mc

BASE = Path(__file__).resolve().parents[1]/"examples"
BOARD = BASE/"pcb/board.kicad_pcb"
PLAN = BASE/"pcba/assembly.json"
BOM = BASE/"mounting/bom.csv"


class Mounting(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plan = json.loads(PLAN.read_text(encoding="utf-8"))
        self.parts = {row["ref"]:row for row in self.plan["parts"]}
        self.board = BOARD.read_text(encoding="utf-8")
        self.bom = BOM.read_text(encoding="utf-8-sig")

    def changed(self, fitted=False):
        a,b,c = (self.root/name for name in ("board.kicad_pcb","plan.json","bom.csv"))
        a.write_text(self.board, encoding="utf-8")
        b.write_text(json.dumps(self.plan,ensure_ascii=False), encoding="utf-8")
        c.write_text(self.bom, encoding="utf-8-sig")
        return mc.audit(a,b,bom=c,fitted=fitted)

    def check_codes(self, *expected, level="conflict", fitted=False):
        doc = self.changed(fitted)
        codes = {i["code"] for i in doc["issues"] if i["level"]==level}
        self.assertTrue(set(expected) <= codes, (expected,doc["issues"]))
        return doc

    def test_thermal_holes_and_stencil(self):
        row = mc.read_board(BOARD)[1]["U1"]
        row["process"] = "SMT"
        pad = row["pads"][0]
        row["pads"].append(dict(pad,kind="thru_hole",drill=[0.35],layers=["*.Cu"]))
        row["pads"].append(dict(pad,pin="",net="",layers=["F.Paste"]))
        row["pads"].append(dict(pad,layers=["F.Cu"]))
        findings = []
        mc.check_pads(row,lambda level,code,message: findings.append(code))
        self.assertEqual(set(findings),{"shared_drill","apertures"})
        self.assertEqual(row["shared_holes"],1)
        self.assertEqual(row["separate_apertures"],1)

    def test_example(self):
        doc = mc.audit(BOARD,PLAN,"A",BOM)
        self.assertEqual(doc["summary"]["processes"], {"SMT":4,"THT":1,"THR":1,"DNP":1})
        self.assertEqual(doc["summary"]["geometry"], {"PTH":2,"SMD":5,"NPTH":4})
        self.assertEqual(doc["summary"]["sides_installed"], {"F":5,"B":1})
        self.assertEqual(doc["summary"]["conflicts"], 0)
        self.assertEqual([i["code"] for i in doc["issues"]], ["dnp_paste"])
        self.assertEqual(doc["positions"]["D1"]["pin1_net"],"LED_K")
        self.assertEqual(doc["positions"]["D1"]["position"], self.parts["D1"].get("position", "D1"))
        self.assertEqual(doc["positions"]["J2"]["pads"][0]["net"],"OUT")

    def test_inventory(self):
        doc = mc.audit(BOARD)
        self.assertEqual(doc["summary"]["processes"],{})
        self.assertEqual(doc["positions"]["J2"]["assembly"],"THR")
        self.assertEqual(doc["positions"]["J2"]["process"],"")
        self.assertEqual(doc["positions"]["J1"]["geometry"],doc["positions"]["J2"]["geometry"])
        mc.save(doc,self.root/"out")
        draft = self.root/"out/plan-template.json"
        parts = json.loads(draft.read_text(encoding="utf-8"))["parts"]
        self.assertEqual(len(parts),7)
        self.assertEqual([r["ref"] for r in parts if r["process"]], ["R2"])
        with self.assertRaises(ValueError):
            mc.read_plan(draft)

    def test_angles_and_back(self):
        self.parts["R1"]["rotation"] -= 360
        doc = self.changed()
        self.assertEqual(doc["summary"]["conflicts"],0)
        p = doc["positions"]["R1"]["pads"][0]
        self.assertEqual((p["x"],p["y"]),(120,91))
        self.assertEqual(doc["positions"]["C1"]["pads"][0]["x"],139)
        self.parts["R1"]["rotation"] = 0
        self.parts["C1"]["side"] = "F"
        self.parts["U1"]["x"] += 1
        self.check_codes("location","angle","side")

    def test_polarity(self):
        self.parts["D1"]["pin1"] = "2"
        self.parts["U1"]["pin1"] = "10"
        self.parts["J2"]["pin1"] = ""
        self.check_codes("key_missing","key_xy","key_net","key_unassigned")

    def test_process_evidence(self):
        self.parts["J2"]["process"] = "PIP"
        for key in ("thr_rating_source","paste_source","process_source","source"):
            del self.parts["J2"][key]
        self.check_codes("source","thr_rating_source","paste_source","process_source",level="review")
        self.parts["J1"]["process"] = "SMT"
        self.parts["J2"]["process"] = "THT"
        self.check_codes("geometry","assembly")
        self.check_codes("tht_paste",level="review")

    def test_absent_paste(self):
        self.board = self.board.replace('"*.Mask" "F.Paste"', '"*.Mask"')
        doc = self.check_codes("paste",level="review")
        self.assertEqual(doc["summary"]["conflicts"],0)
        self.assertEqual(doc["positions"]["J2"]["process"],"THR")

    def test_wrong_copper_and_missing_drill(self):
        self.board = self.board.replace('"B.Cu" "B.Paste"','"F.Cu" "B.Paste"').replace("(drill 1.3)","")
        self.check_codes("copper","drill")

    def test_dnp_and_variant(self):
        self.parts["R2"]["process"] = "SMT"
        self.bom = self.bom.replace("R2,0,10k,yes","R2,1,10k,no")
        self.check_codes("dnp","bom_dnp")

    def test_bom_fitted(self):
        self.check_codes("bom_extra",fitted=True)
        self.bom = "\n".join(line for line in self.bom.splitlines() if not line.startswith("R2,"))
        self.assertEqual(self.changed(True)["summary"]["conflicts"],0)
        self.check_codes("bom_missing")

    def test_bom_rating_and_quantity(self):
        self.bom = self.bom.replace("C1,1,100n","C1,2,100p").replace("Example:Terminal_2x5.08","Other")
        self.parts["R1"]["value"] = "1 Ом"
        self.check_codes("rating","bom_rating","bom_quantity","bom_footprint")

    def test_completeness(self):
        self.plan["board_revision"]="B"
        self.parts["R1"]["ref"]="X99"
        self.check_codes("revision","not_planned","plan_extra")

    def test_duplicate_keys(self):
        self.parts["C1"]["position"]="DD1"
        self.parts["R2"]["position"]="DD1"
        with self.assertRaisesRegex(ValueError,"Повтор"):
            self.changed()
        with self.assertRaises(ValueError):
            mc.unique([("parts",[]),("parts",[])])

    def test_input_errors(self):
        for k,v in [("process","AUTO"),("x",True),("y",float("nan")),("pin1_xy",[1]),("rotation",float("inf"))]:
            with self.subTest(field=k),self.assertRaises(ValueError):
                self.parts["C1"][k] = v
                self.changed()
            self.parts["C1"].pop(k)
            self.parts["C1"].update(process="SMT",x=140,y=110,rotation=0)

    def test_footprint_repeat(self):
        self.board = self.board.replace('"Reference" "R2"', '"Reference" "R1"')
        with self.assertRaisesRegex(ValueError, "уникальность"):
            self.changed()

    def test_net_syntax(self):
        self.assertEqual(mc.net_name(["pad","1",["net","/P"]],{}),"/P")
        self.assertEqual(mc.net_name(["pad","1",["net","3"]],{"3":"A"}),"A")
        with self.assertRaises(ValueError):
            mc.net_name(["pad","1",["net","3","A"]],{"3":"B"})

    def test_export(self):
        self.parts["C1"]["source"]="=1+1"
        doc = self.changed()
        dest = self.root/"выдача"
        mc.save(doc,dest)
        with (dest/"placements.csv").open(encoding="utf-8-sig",newline="") as fp:
            rows = list(csv.DictReader(fp))
        self.assertEqual(len(rows),11)
        self.assertEqual(rows[0]["Source_plan"],"'=1+1")
        self.assertEqual(doc["positions"]["C1"]["source"],"=1+1")
        with (dest/"pads.csv").open(encoding="utf-8-sig",newline="") as fp:
            self.assertEqual(len(list(csv.DictReader(fp))),24)
        with self.assertRaises(FileExistsError):
            mc.save(doc,dest)

    def fit_case(self, **kw):
        data = json.loads((BASE/"mounting/fit.json").read_text(encoding="utf-8"))
        data["checks"][0].update(**kw)
        dest = self.root/"fit.json"
        dest.write_text(json.dumps(data),encoding="utf-8")
        return mc.audit(BOARD,PLAN,fit=dest)

    def test_fit(self):
        doc = self.fit_case()
        rows = doc["fit"]["results"]
        self.assertEqual(len(rows),4)
        self.assertTrue(all(r["meets_target"] for r in rows))
        self.assertAlmostEqual(rows[0]["radial"],(1.24-(0.8**2+0.5**2)**.5)/2-.05)
        # Equality is allowed at the project minimum.
        row = self.fit_case(lead_max=[1],finished_min=1.2)["fit"]["results"][0]
        self.assertAlmostEqual(row["radial"],0.05)
        self.assertTrue(row["meets_target"])

    def test_impossible_fit(self):
        doc = self.fit_case(lead_max=[1,1])
        self.assertIn("fit_gap",{i["code"] for i in doc["issues"]})
        self.assertFalse(doc["fit"]["results"][0]["meets_target"])
        for kw,code in [({"pins":["4"]},"fit_pad"),({"ref":"C1"},"fit_process"),
                        ({"finished_min":2},"fit_diameter")]:
            with self.subTest(data=kw):
                self.assertIn(code,{i["code"] for i in self.fit_case(**kw)["issues"]})

    def test_fit_invalid(self):
        for kw in [{"lead_max":[0]},{"lead_max":[1,1,1]},{"source":""},{"pins":["1","1"]},
                   {"radial_min":-1},{"offset_max":float("inf")}]:
            with self.subTest(data=kw),self.assertRaises(ValueError):
                self.fit_case(**kw)
        with self.assertRaises(ValueError):
            mc.audit(BOARD,fit=BASE/"mounting/fit.json")

    def test_wrong_drill_shape(self):
        path = self.root/"slot.kicad_pcb"
        path.write_text(self.board.replace("(drill 1.3)","(drill oval 1.3 1.6)"),encoding="utf-8")
        doc = mc.audit(path,PLAN,fit=BASE/"mounting/fit.json")
        self.assertIn("fit_pad",{i["code"] for i in doc["issues"]})
        self.assertEqual(len(doc["fit"]["results"]),2)

    def test_cli(self):
        normal = [str(BOARD),str(self.root/"normal"),"--plan",str(PLAN)]
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(mc.main(normal),0)
            normal[1] = str(self.root/"strict")
            self.assertEqual(mc.main(normal+["--strict"]),1)
            self.assertTrue((self.root/"strict/mount.json").is_file())
            normal[1] = str(self.root/"bad")
            with self.assertRaises(SystemExit) as err:
                mc.main(normal+["--fitted"])
            self.assertEqual(err.exception.code,2)
            self.assertFalse((self.root/"bad").exists())


if __name__ == "__main__":
    unittest.main()
