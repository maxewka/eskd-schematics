"""Engineering regression cases. Decimal boundaries and unknown ranges are deliberate."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pcb_limits as p


EXAMPLE = Path(p.__file__).resolve().parents[1]/"examples/pcb/limits.json"


def outer(gap="0.15", material="glass", env="normal", volts=25):
    return p.voltage(layer="outer", material=material, environment=env, gap_mm=gap, working_v=volts)


def inner(gap="0.15", material="glass", env="between"):
    return p.voltage(layer="adjacent", material=material, environment=env, gap_mm=gap, working_v=25)


def channel(**overrides):
    args = p.read(EXAMPLE)["checks"][1]["values"]
    args.update(overrides)
    return p.corridor(**args)


class BoardLimits(unittest.TestCase):
    def test_voltage_environment_and_margin(self):
        for env, limit in zip(("normal","humid","53600Pa","666Pa"),(25,15,20,10)):
            data=outer(env=env)
            self.assertEqual((data["table"],data["limit_v"],data["margin_v"]),(9,limit,limit-25))
        self.assertIn("Запаса",outer()["note"])
        self.assertEqual(outer(material="lavsan", volts="25,000001")["status"],"outside")
        self.assertEqual(outer("0.200001", material="paper")["limit_v"],30)
        self.assertEqual(outer("0.2", material="paper")["status"],"unresolved")
        self.assertEqual(outer("0.7", material="paper", env="666Pa")["limit_v"],58)
        self.assertEqual(outer("15", material="glass", env="humid")["limit_v"],1600)

    def test_distinct_criteria_and_non_interpolation(self):
        self.assertEqual(outer("0.62")["limit_v"],300)
        self.assertEqual(inner("0.62")["limit_v"],350)
        self.assertEqual(inner("0.300001","paper")["limit_v"],75)
        self.assertEqual(inner("0.3","paper")["status"],"unresolved")
        for r in (inner("0.049999"),inner("2.500001"),outer("15.000001"),outer("0.03")):
            self.assertEqual(r["status"],"unresolved")
            self.assertIsNone(r["limit_v"])
            self.assertIsNone(r["interval_mm"])
        self.assertTrue(outer("0.05")["include_lower"])
        self.assertEqual(outer("0.075")["limit_v"],10)
        self.assertEqual(outer("0.075001")["limit_v"],15)
        self.assertFalse(outer("0.075001")["include_lower"])

    def test_every_column_and_boundary(self):
        for table, columns in p.TABLES.items():
            cutoffs=p.BETWEEN if table==7 else p.SURFACE
            for key, values in columns.items():
                self.assertEqual(len(values),len(cutoffs)-1)
                for idx, top in enumerate(cutoffs[1:]):
                    with self.subTest(table=table, column=key, boundary=top):
                        def calc(mm):
                            return inner(mm,key) if table==7 else outer(mm,"glass" if table==9 else "paper",key)
                        data=calc(top/1000)
                        self.assertEqual(data["table"],table)
                        self.assertEqual(data["interval_mm"],[cutoffs[idx]/1000,top/1000])
                        self.assertEqual(data["limit_v"],values[idx])
                        if idx+1<len(values):
                            nxt=calc(f"{(top*1000+1)/1000000:.6f}")
                            self.assertEqual(nxt["limit_v"],values[idx+1])

    def test_bad_values_and_unknown_conditions_fail(self):
        for bad in (0,-1,None,True,"","nan",[],{},float("inf"),"0.2000001","2e-1","1,5.6"):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                outer(gap=bad)
        for f in (lambda:outer(env="between"),lambda:inner(material="lavsan"),
                  lambda:inner(env="normal"),lambda:outer(material="FR4"),lambda:outer(volts=0)):
            with self.assertRaises(ValueError):
                f()

    def test_geometry_position_bands(self):
        for width, height, outer_pad, inner_pad, hole, step, match in (
                (100, 40, .1, .15, .05, 2.5, True), (102.5, 80, .1, .15, .05, 5, False),
                (180, 90, .1, .15, .05, 5, True), (185, 90, .15, .2, .08, 5, True),
                (350, 50, .15, .2, .08, 5, True), (355, 80, .15, .2, .08, 10, False),
                (360, 40, .15, .2, .08, 10, True), (370, 45, .2, .25, .1, 10, True)):
            for layer, pad in (("inner",inner_pad),("outer",outer_pad)):
                data=p.dimensions(accuracy=4,layer=layer,width_mm=height,height_mm=width)
                self.assertEqual(data["steps_mm"],[2.5,step])
                self.assertEqual(data["multiple"],[True, match])
                self.assertEqual(data["pad_position_diametral_mm"],pad)
                self.assertEqual(data["hole_position_diametral_mm"],hole)
                self.assertEqual(data["min_guaranteed_ring_mm"],.05)

    def test_formula_ten_positions_and_minima_are_separate(self):
        self.assertEqual((channel()["min_centres_mm"],channel()["margin_mm"]),(2.43,.11))
        self.assertEqual(channel(layer="inner")["min_centres_mm"],2.48)
        self.assertEqual(channel(centres_mm=2.43)["status"],"within")
        self.assertEqual(channel(centres_mm="2.429999")["status"],"outside")
        self.assertEqual(channel(tracks=2,diameter2_mm=1.6)["min_centres_mm"],2.73)
        data=channel(trace_mm=.1,spacing_mm=.1)
        self.assertGreater(data["margin_mm"],0)
        self.assertEqual(data["status"],"outside")
        self.assertEqual(len(data["reasons"]),2)
        for value in (0,1.3,1.0,True,8,"4",None):
            with self.assertRaises(ValueError):
                channel(accuracy=value)
        for value in (0,1.1,True,"2",10001):
            with self.assertRaises(ValueError):
                channel(tracks=value)

    def test_cli_and_evidence(self):
        sample=p.read(EXAMPLE)
        data=p.audit(sample)
        self.assertEqual(data["counts"],dict(within=5, outside=0, unresolved=0))
        self.assertEqual(data["sources"]["PC-Corridor"]["clause"],"5.3.13")
        self.assertEqual(data["sources"]["PC-GlassVolts"]["print_pages"],"7")
        self.assertIn("2,43 мм","\n".join(p.report(data)))
        sample["checks"][2]["values"].update(material="paper",gap_mm=.125)
        sample["checks"][3]["values"].update(working_v=50)
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"case.json"
            path.write_text(json.dumps(sample,default=str),encoding="utf-8")
            cmd=[sys.executable,"-B",p.__file__,path,"--json"]
            result=subprocess.run(cmd,capture_output=True)
            self.assertEqual(result.returncode,1)
            self.assertEqual(json.loads(result.stdout)["counts"],dict(within=3, outside=1, unresolved=1))
            path.write_text('{"standard":"x","standard":"y"}')
            self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,2)

    def test_incomplete_or_mixed_input_rejected(self):
        for func in (lambda m:m["checks"].append(m["checks"][0]),
                     lambda m:m["checks"].clear(),
                     lambda m:m["checks"][0]["values"].pop("height_mm"),
                     lambda m:m.update(standard="ГОСТ 53429-2009"),
                     lambda m:m["checks"][1]["values"].update(micron=True),
                     lambda m:m["checks"][2].update(kind="unknown")):
            sample=p.read(EXAMPLE)
            func(sample)
            with self.assertRaises(ValueError):
                p.audit(sample)
