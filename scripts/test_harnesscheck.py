"""Small synthetic KiCad fixtures. No project files, network or CAD program needed."""
import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harnesscheck import audit, main, markdown, save


def port(ref, nets, *, x=0, angle=0, side="F", fp="Lib:Pair", ver=10, attr="", extra=""):
    pads = []
    for pin, net in enumerate(nets, 1):
        field = (f'(net "{net}")' if ver == 10 else f'(net {pin} "{net}")') if net else ""
        pads.append(f'(pad "{pin}" thru_hole circle (at {(pin-1)*2} 0) (layers "*.Cu") {field})')
    return (f'(footprint "{fp}" (at {x} 0 {angle}) (layer "{side}.Cu") (property "Reference" "{ref}") '
            f'(attr {attr}) {" ".join(pads)} {extra})')


def pin(net, role, function=""):
    return dict(net=net, role=role, function=function)


def board(path, *ports, ver=10, nets=""):
    path.write_text(f'(kicad_pcb (generator_version "{ver}.0") (title_block (rev "A")) '
                    f'{nets} {" ".join(ports)})', encoding="utf-8")


def codes(doc):
    return {i["code"] for i in doc["issues"]}


class HarnessTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.a, self.b = [self.root / (name + ".kicad_pcb") for name in "AB"]
        self.plan = self.root / "plan.json"
        self.out = self.root / "results"
        board(self.a, port("J1", ["TX", "COM"], ver=9), ver=9, nets='(net 1 "TX") (net 2 "COM")')
        board(self.b, port("J1", ["RX", "RETURN"]))
        self.cfg = dict(A=dict(revision="A", pose=dict(x_mm=0, y_mm=0, rotation_deg=0, mirror_x=False),
                               ports={"J1": dict(housing="pair", pins={
                                     "1":pin("TX","open_drain","01"), "2":pin("COM","ground","00")})}),
                        B=dict(revision="A", pose=dict(x_mm=0, y_mm=20, rotation_deg=0, mirror_x=False),
                               ports={"J1": dict(housing="pair", pins={
                                     "1":pin("RX","signal","01"), "2":pin("RETURN","ground","00")})}),
                        wires=[dict(mark="W1",a="J1:1",b="J1:1"),dict(mark="W2",a="J1:2",b="J1:2")])

    def run_plan(self):
        self.plan.write_text(json.dumps(self.cfg), encoding="utf-8")
        return audit(self.a, self.b, self.plan)

    def cli(self, *args):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return main(list(map(str, (self.a, self.b, self.plan, self.out, *args))))

    def test_documented_example(self):
        root = Path(__file__).resolve().parents[1]
        example = root / "examples/pcb/board.kicad_pcb"
        guide = (root / "references/harnesscheck.md").read_text(encoding="utf-8")
        cfg = json.loads(guide.split("```json")[1].split("```")[0])
        self.assertEqual(cfg,json.loads((root/"examples/harness.json").read_bytes()))
        self.plan.write_text(json.dumps(cfg), encoding="utf-8")
        doc = audit(example, example, self.plan)
        self.assertEqual(doc["summary"], dict(wires=2, resolved=2, conflict=0, review=1, info=0))
        self.assertEqual(doc["orders"][0]["order"], "reversed")
        self.assertEqual([x["code"] for x in doc["orders"][0]["visual_risks"]], ["power_ground"] * 2)
        cfg["B"]["pose"].update(x_mm=0, y_mm=80, rotation_deg=0)
        self.plan.write_text(json.dumps(cfg), encoding="utf-8")
        self.assertEqual(audit(example, example, self.plan)["issues"], [])

    def test_permutation_and_common_net(self):
        board(self.a, port("J1", ["TX","COM","COM"]))
        board(self.b, port("J1", ["RX","RETURN","RETURN"]))
        for side, net in (("A","COM"),("B","RETURN")):
            self.cfg[side]["ports"]["J1"]["pins"]["3"] = pin(net, "ground", "00")
        self.cfg["wires"][1]["b"] = "J1:3"
        self.cfg["wires"].append(dict(mark="W3", a="J1:3", b="J1:2"))
        doc = self.run_plan()
        self.assertEqual(doc["orders"][0]["order"], "permuted")
        self.assertEqual(doc["orders"][0]["visual_risks"], [])
        self.cfg["A"]["ports"]["J1"]["pins"]["3"]["function"] = "different"
        self.assertTrue({"shared_net", "function"} <= codes(self.run_plan()))

    def test_dnp_and_missing_housing(self):
        board(self.a, port("J1", ["TX","COM"], attr="dnp"))
        self.cfg["A"]["ports"]["J3"] = dict(pins={})
        self.assertEqual(codes(self.run_plan()), {"missing_port", "dnp"})

    def test_same_part_number_needs_recheck_for_distinct_keys(self):
        self.add_second_port(housing="different")
        prop = '(property "MPN" "PAIR")'
        board(self.a, port("J1", ["TX","COM"],extra=prop), port("J2", ["VIN","COM"],x=10,extra=prop))
        doc = self.run_plan()
        self.assertEqual(doc["swaps"]["A"][0]["basis"], "contradiction")
        self.assertEqual(codes(doc), {"swap_risk"})

    def test_same_function_cannot_hide_conflicting_roles_on_same_net(self):
        for side, path in (("A", self.a), ("B", self.b)):
            board(path, port("J1", ["N", "N"]))
            self.cfg[side]["ports"]["J1"]["pins"] = {
                "1": pin("N", "power", "F"), "2": pin("N", "ground", "F")}
        doc = self.run_plan()
        self.assertIn("network_power_ground", codes(doc))
        self.assertEqual(doc["summary"]["conflict"], 1)
        self.assertEqual(self.cli("--strict"), 1)

    def test_multi_wire_short_via_another_board(self):
        board(self.a, port("J1", ["PLUS", "OUT"]))
        board(self.b, port("J1", ["TIE", "TIE"]))
        self.cfg["A"]["ports"]["J1"]["pins"] = {
            "1": pin("PLUS", "power", "F"), "2": pin("OUT", "open_drain", "F")}
        self.cfg["B"]["ports"]["J1"]["pins"] = {
            "1": pin("TIE", "signal", "F"), "2": pin("TIE", "signal", "F")}
        self.assertIn("network_power_drain", codes(self.run_plan()))

    def test_mirrored_pair_on_same_board_has_distinct_visual_risk(self):
        self.add_second_port()
        board(self.a, port("J1", ["TX","COM"]), port("J2", ["VIN","COM"], x=10, angle=180))
        for side in "AB":
            self.cfg[side]["ports"]["J1"]["pins"]["1"].update(role="power", function="12V")
        doc = self.run_plan()
        self.assertEqual(doc["summary"]["conflict"], 0)
        reasons = doc["swaps"]["A"][0]["reasons"]
        self.assertEqual([r["code"] for r in reasons], ["visual_power_ground"] * 4)
        self.assertIn("12V → 12V", markdown(doc))

    def test_same_housing_no_wires_cannot_be_a_match(self):
        self.add_second_port()
        self.cfg["wires"] = []
        doc = self.run_plan()
        self.assertNotIn("swap_match", codes(doc))
        self.assertIn("swap_unknown", codes(doc))

    def test_duplicate_pad_multiplicity_and_uncertain_endpoint(self):
        for net in ("TX", "OTHER"):
            extra = f'(pad "1" smd rect (at 0 0) (net "{net}"))'
            board(self.a, port("J1", ["TX", "COM"], extra=extra))
            doc = self.run_plan()
            self.assertIn("coincident_pads", codes(doc))
            self.assertEqual(doc["boards"]["A"]["ports"]["J1"]["pins"]["1"]["pad_count"], 2)
            self.assertEqual(doc["summary"]["resolved"], 2 if net == "TX" else 1)
            self.assertEqual("ambiguous_endpoint" in codes(doc), net != "TX")

    def test_snapshot_unchanged(self):
        from harnesscheck import read_board
        before = self.a.read_bytes(), self.b.read_bytes()
        doc = self.run_plan()
        save(doc, self.out)
        self.assertEqual((self.a.read_bytes(), self.b.read_bytes()), before)

        def altered(path):
            result = read_board(path)
            if path == self.a:
                path.write_bytes(before[0] + b" ")
            return result
        with patch("harnesscheck.read_board", side_effect=altered), self.assertRaisesRegex(ValueError, "изменилась"):
            self.run_plan()

    def test_numeric_and_named_nets(self):
        doc = self.run_plan()
        self.assertEqual(doc["issues"], [])
        self.assertEqual(doc["orders"][0]["order"], "same")
        self.assertEqual(doc["wires"][1]["distance_mm"], 20)
        self.assertIn("открытый сток", markdown(doc))
        self.assertEqual(doc["boards"]["A"]["ports"]["J1"]["pins"]["1"]["net"], "TX")
        self.assertEqual(self.cli("--strict"), 0)

    def test_back_side_and_pose(self):
        board(self.b, port("J1", ["RX","RETURN"], angle=90, side="B", x=1))
        self.cfg["B"]["pose"]["rotation_deg"] = -90
        doc = self.run_plan()
        self.assertEqual(doc["wires"][1]["b_mm"], [2,21])
        self.assertEqual(doc["orders"][0]["order"], "same")
        self.cfg["B"]["pose"]["rotation_deg"] = 90
        doc = self.run_plan()
        self.assertEqual(doc["orders"][0]["order"], "reversed")
        self.assertEqual(codes(doc), {"wire_order"})

    def test_mirror_and_angle(self):
        self.cfg["B"]["pose"]["mirror_x"] = True
        doc = self.run_plan()
        self.assertEqual(doc["wires"][1]["b_mm"], [-2,20])
        self.assertEqual(doc["orders"][0]["order"], "reversed")
        self.cfg["B"]["pose"]["rotation_deg"] = 90
        doc = self.run_plan()
        self.assertEqual(doc["orders"][0]["order"], "angle")
        self.assertIn("order_unknown", codes(doc))
        self.assertEqual(self.cli("--strict"), 1)

    def test_missing_pose_and_physical_pad(self):
        del self.cfg["B"]["pose"]
        self.cfg["B"]["ports"]["J1"]["pins"]["9"] = pin("","nc")
        doc = self.run_plan()
        self.assertTrue({"missing_pin", "pose_missing"} <= codes(doc))
        self.assertIsNone(doc["wires"][0]["distance_mm"])
        self.assertEqual(doc["orders"][0]["order"], "unknown")

    def test_declared_roles_not_inferred_from_net_names(self):
        board(self.a, port("J1", ["GND","COM"]))
        p = self.cfg["A"]["ports"]["J1"]["pins"]["1"]
        p.update(net="GND",role="signal")
        self.assertEqual(self.run_plan()["issues"], [])
        p["role"] = "power"
        other = self.cfg["B"]["ports"]["J1"]["pins"]["1"]
        for role, code in (("open_drain","power_drain"),("ground","power_ground")):
            other["role"] = role
            doc = self.run_plan()
            self.assertIn(code, codes(doc))
            self.assertEqual(doc["summary"]["conflict"], 1)

    def add_second_port(self, housing="pair", fp="Lib:Pair"):
        board(self.a, port("J1", ["TX","COM"]), port("J2", ["VIN","COM"], x=10, fp=fp))
        board(self.b, port("J1", ["RX","RETURN"]), port("J2", ["PLUS","RETURN"], x=10))
        for side, net, ret in (("A","VIN","COM"),("B","PLUS","RETURN")):
            self.cfg[side]["ports"]["J2"] = dict(housing=housing if side=="A" else "other", pins={
                "1":pin(net,"power","12V"), "2":pin(ret,"ground","00")})
        self.cfg["wires"].extend([dict(mark="W3",a="J2:1",b="J2:1"),dict(mark="W4",a="J2:2",b="J2:2")])

    def test_swap_evaluates_opposite_end(self):
        self.add_second_port()
        self.cfg["A"]["ports"]["J1"]["pins"]["1"]["role"] = "signal"
        self.cfg["B"]["ports"]["J1"]["pins"]["1"]["role"] = "open_drain"
        doc = self.run_plan()
        self.assertEqual(codes(doc), {"swap_risk"})
        self.assertEqual(doc["summary"]["conflict"], 0)
        item, = doc["swaps"]["A"]
        self.assertEqual(item["basis"], "plan")
        self.assertEqual(item["reasons"][0]["code"], "power_drain")
        self.assertEqual(doc["swaps"]["B"], [])

    def test_distinct_housings_and_shape_only(self):
        self.add_second_port(housing="different")
        self.assertEqual(self.run_plan()["issues"], [])
        del self.cfg["A"]["ports"]["J2"]["housing"]
        doc = self.run_plan()
        self.assertEqual(doc["swaps"]["A"][0]["basis"], "footprint")
        self.assertIn("swap_risk", codes(doc))

    def test_equivalent_roles(self):
        self.add_second_port()
        for side in "AB":
            target = self.cfg[side]["ports"]["J2"]["pins"]["1"]
            target.update(function="01", role="signal")
        doc = self.run_plan()
        self.assertEqual(codes(doc), {"swap_match"})
        self.assertEqual(self.cli("--strict"), 0)

    def test_contacts_nc_and_unused(self):
        board(self.a, port("J1", ["TX","COM","","TEST"]))
        p = self.cfg["A"]["ports"]["J1"]["pins"]
        p["3"] = pin("","nc")
        p["4"] = pin("TEST","unused")
        self.assertEqual(self.run_plan()["issues"], [])
        self.cfg["wires"][0]["a"] = "J1:3"
        self.assertIn("excluded", codes(self.run_plan()))
        p["4"]["role"] = "nc"
        self.assertIn("nc_net", codes(self.run_plan()))

    def test_pad_conflict_and_ambiguity(self):
        board(self.a, port("J1", ["TX","COM"], extra='(pad "1" smd rect (at 0 1) (net "OTHER"))'))
        doc = self.run_plan()
        self.assertTrue({"pad_nets","multiple_pads"} <= codes(doc))
        self.assertEqual(doc["orders"][0]["order"], "unknown")

    def test_missing_role_unlisted_pin_and_network(self):
        self.cfg["A"]["revision"] = "B"
        self.cfg["A"]["ports"]["J1"]["pins"] = {"1":dict(net="bad")}
        self.assertTrue({"revision","unlisted_pin","net","incomplete_pin"} <= codes(self.run_plan()))

    def test_invalid_wire_end_and_duplicate(self):
        self.cfg["wires"] += [dict(mark="W3",a="J1:1",b="J1:8")]
        doc = self.run_plan()
        self.assertEqual(doc["summary"]["resolved"], 2)
        self.assertTrue({"reuse","endpoint"} <= codes(doc))
        self.assertEqual(self.cli("--strict"), 1)

    def test_no_overwrite_and_invalid_json(self):
        self.plan.write_text('{"A":{},"A":{}}', encoding="utf-8")
        self.assertEqual(self.cli(), 2)
        self.assertFalse(self.out.exists())
        self.cfg["wires"][0]["mark"] = "<tag>|test"
        doc = self.run_plan()
        save(doc, self.out)
        self.assertEqual(json.loads((self.out/"harness.json").read_text(encoding="utf-8")), doc)
        self.assertIn("&lt;tag&gt;\\|test", (self.out/"harness.md").read_text(encoding="utf-8"))
        self.assertEqual(self.cli(), 2)

    def test_malformed_pose_role_and_mark(self):
        for bad in (dict(mirror_x=1), dict(x_mm=float("nan")), dict(y_mm="10"), dict(typo=42)):
            cfg = copy.deepcopy(self.cfg)
            self.cfg["A"]["pose"].update(bad)
            with self.assertRaises(ValueError):
                self.run_plan()
            self.cfg = cfg
        self.cfg["wires"][0]["mark"] = "W2"
        with self.assertRaises(ValueError):
            self.run_plan()
        self.cfg["wires"][0]["mark"] = "W1"
        self.cfg["A"]["ports"]["J1"]["pins"]["1"]["role"] = "POWER"
        with self.assertRaises(ValueError):
            self.run_plan()


if __name__ == "__main__":
    unittest.main()
