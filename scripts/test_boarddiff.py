"""Small synthetic KiCad v9/v10-style boards. No source project or installed CAD required."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import tempfile
import unittest

import boarddiff


def board(*rows, rev="A"):
    return f'(kicad_pcb (title_block (rev "{rev}")) {" ".join(rows)})'


def part(*pads, ref="R1", value="10k", mpn="EX-1", fp="Lib:0603", attr="smd", side="F",
         at="2 5", uid="aa"):
    return (f'(footprint "{fp}" (property "Reference" "{ref}") (property "Value" "{value}") '
            f'(property "MPN" "{mpn}") (layer "{side}.Cu") (at {at}) (uuid "{uid}") '
            f'(attr {attr}) {" ".join(pads)})')


def pad(pin, net='"GND"', at="0 0", uid="p1", kind="smd", drill="", shape="rect"):
    entry = "" if net is None else f'(net {net})'
    marker = f'(uuid "{uid}")' if uid else ""
    return (f'(pad "{pin}" {kind} {shape} (at {at}) (size 1 1) '
            f'(layers "F.Cu" "F.Mask") {drill} {marker} {entry})')


def line(net='"GND"', uid="seg", start="1 1", end="2 2", width=".25", layer="F.Cu"):
    return (f'(segment (start {start}) (end {end}) (width {width}) (layer "{layer}") '
            f'(net {net}) (uuid "{uid}"))')


def via(x="1", drill="0.3", uid="via"):
    return (f'(via (at {x} 3) (size 0.6) (drill {drill}) (layers "F.Cu" "B.Cu") '
            f'(net "GND") (uuid "{uid}"))')


class BoardDiffTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.a, self.b = [self.root / (s + ".kicad_pcb") for s in ("a", "b")]
        self.out = self.root / "output"

    def run_pair(self, old, new):
        self.a.write_text(old, encoding="utf-8-sig")
        self.b.write_text(new, encoding="utf-8")
        return boarddiff.compare(self.a, self.b)

    def cli(self, *args):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return boarddiff.main(list(map(str, (self.a, self.b, self.out, *args))))

    def test_rotation_and_translation_change_physical_pads(self):
        pin = pad(1, at="2 0")
        before = board(part(pin, at="10 10 0"))
        after = board(part(pin, at="10 10 90"))
        delta = self.run_pair(before, after)
        self.assertFalse(delta["pads"]["geometry_equal"])
        self.assertEqual(delta["pads"]["removed"][0]["xy"], [12, 10])
        self.assertEqual(delta["pads"]["added"][0]["xy"], [10, 8])
        self.assertFalse(delta["topology_changed"])
        self.assertFalse(self.run_pair(before, board(part(pin, at="20 10")))["pads"]["geometry_equal"])

    def test_same_mechanics_ref_and_pin_renumbered(self):
        before = board(part(pad(1, at="2 0"), at="10 10"))
        after = board(part(pad(2, at="0 0"), ref="J2", at="12 10"))
        delta = self.run_pair(before, after)
        self.assertTrue(delta["pads"]["geometry_equal"])
        self.assertFalse(delta["pads"]["assignment_equal"])
        self.assertTrue(delta["topology_changed"])

    def test_swapping_existing_supply_names_is_not_a_pure_rename(self):
        def version(a, b):
            return board(part(pad(1, a), pad(2, b, at="2 0", uid="p2")), line(net=a))
        delta = self.run_pair(version('"VCC"', '"GND"'), version('"GND"', '"VCC"'))
        self.assertTrue(delta["pads"]["geometry_equal"])
        self.assertFalse(delta["pads"]["assignment_equal"])
        self.assertFalse(delta["segments"]["assignment_equal"])
        self.assertFalse(delta["topology_changed"])
        self.assertFalse(delta["renamed_nets"])
        self.assertEqual([x["name"] for x in delta["reassigned_net_names"]], ["GND", "VCC"])
        self.assertIn("VCC R1.1 → R1.2", boarddiff.markdown(delta))

    def test_numeric_codes_independent_of_label(self):
        x = board('(net 1 "A")', part(pad(1, '1 "A"')), line("1"))
        y = board('(net 12 "A")', part(pad(1, '12 "A"')), line("12"))
        r = self.run_pair(x, y)
        self.assertEqual(len(r["renumbered_nets"]), 1)
        self.assertFalse(r["renamed_nets"])
        self.assertFalse(r["topology_changed"])
        self.assertTrue(r["segments"]["assignment_equal"])

    def test_pure_rename_across_formats(self):
        old = board('(net 1 "Old")', part(pad(1, '1 "Old"'), pad(2, '1 "Old"', uid="p2")), line("1"))
        new = board(part(pad(2, '"1"', uid="p2"), pad(1, '"1"')), line('"1"'))
        r = self.run_pair(old, new)
        self.assertEqual(r["renamed_nets"], [dict(before="Old", after="1", pins=[["R1", "1"], ["R1", "2"]])])
        self.assertFalse(r["topology_changed"])
        self.assertTrue(r["topology_equal_by_pad_uuid"])
        self.assertTrue(r["segments"]["assignment_equal"])
        self.assertFalse(r["pads"]["added"])

    def test_split_merge_no_rename(self):
        x = board(part(pad(1), pad(2, uid="p2")))
        y = board(part(pad(1), pad(2, '"B"', uid="p2")))
        for old, new in ((x, y), (y, x)):
            r = self.run_pair(old, new)
            self.assertTrue(r["topology_changed"])
            self.assertFalse(r["topology_equal_by_pad_uuid"])
            self.assertFalse(r["renamed_nets"])
            self.assertTrue(r["removed_groups"] and r["added_groups"])
            self.assertTrue(r["pads"]["geometry_equal"])
            self.assertFalse(r["pads"]["assignment_equal"])

    def test_no_net_must_not_make_a_shared_group(self):
        x = board('(net 0 "")', part(pad(1, None), pad(2, '0 ""', uid="p2")))
        y = board(part(pad(1), pad(2, None, uid="p2")))
        r = self.run_pair(x, y)
        self.assertTrue(r["topology_changed"])
        self.assertEqual(r["before"]["nets"], 0)
        self.assertEqual(len(r["before"]["unassigned_pins"]), 2)
        self.assertEqual(r["unassigned_changes"], [dict(pin=["R1", "1"], before="", after="GND")])
        self.assertFalse(r["removed_groups"])

    def test_duplicate_lands_one_pin_and_ambiguous_pin(self):
        x = board(part(pad(1)))
        y = board(part(pad(1), pad(1, at="0 2", uid="p2")))
        r = self.run_pair(x, y)
        self.assertFalse(r["topology_changed"])
        self.assertEqual(r["summary"]["pads_added"], 1)
        self.assertIsNone(r["topology_equal_by_pad_uuid"])
        with self.assertRaises(ValueError):
            self.run_pair(x, board(part(pad(1), pad(1, '"B"', uid="p2"))))

    def test_ref_and_pin_renumbering_by_uuid(self):
        x = board(part(pad(1)))
        y = board(part(pad(3), ref="R11"))
        r = self.run_pair(x, y)
        self.assertTrue(r["topology_changed"])
        self.assertTrue(r["topology_equal_by_pad_uuid"])
        self.assertEqual(r["renumbered_refs"][0]["after"], "R11")
        self.assertEqual(r["renumbered_pins"][0]["after"], ["R11", "3"])
        self.assertEqual(r["removed_pins"], [["R1", "1"]])
        self.assertEqual(r["added_pins"], [["R11", "3"]])

    def test_repeated_uuid_not_assumed_stable(self):
        x = board(part(pad(1), pad(2, at="1 2")))
        r = self.run_pair(x, x)
        self.assertEqual(r["after"]["duplicate_uuids"], {"p1": 2})
        self.assertIsNone(r["topology_equal_by_pad_uuid"])
        self.assertFalse(r["renumbered_pins"])

    def test_positions_flags_and_additions(self):
        x = board(part(pad(1)))
        y = board(part(pad(1), fp="Lib:0805", mpn="EX-2", side="B", at="3 5 -90", value="1k",
                       attr="smd dnp exclude_from_pos_files exclude_from_bom board_only"),
                  part(ref="R2", uid="bb", mpn=""), rev="B")
        r = self.run_pair(x, y)
        self.assertEqual(set(r["parts"][0]["fields"]), {
            "side", "xy", "rotation", "dnp", "footprint", "exclude_from_bom",
            "exclude_from_pos_files", "board_only", "value", "mpn"})
        self.assertEqual(r["parts"][0]["after"]["rotation"], 270)
        self.assertEqual(r["after"]["missing_mpn"], ["R2"])
        self.assertEqual(r["after"]["revision"], "B")
        self.assertIsNone(r["parts"][1]["before"])

    def test_turned_hole_and_via(self):
        hole = pad("", None, kind="np_thru_hole", at="2 1 90", drill="(drill oval 1 1.5)")
        old = board(part(hole, at="5 7 90", side="B"), via())
        new = board(part(hole, at="5 7 0", side="B"), via(x="4", drill="0.4"))
        r = self.run_pair(old, new)
        self.assertEqual(r["holes"]["removed"][0]["xy"], [6, 5])
        self.assertEqual(r["holes"]["added"][0]["xy"], [7, 8])
        self.assertEqual(r["summary"]["holes_removed"], 2)
        self.assertFalse(r["vias"]["geometry_equal"])
        self.assertEqual(r["before"]["pins"], 0)
        self.assertFalse(r["holes"]["removed"][0]["plated"])

    def test_uuids_and_geometry_independent(self):
        x = board(part(pad(1)), line(), via())
        y = board(part(pad(1, uid="px"), uid="bb"), line(uid="new", start="2 2", end="1 1"), via(uid="vx"))
        r = self.run_pair(x, y)
        self.assertEqual(r["summary"]["footprint_uuid_changes"], 1)
        for k in ("pads", "segments", "vias"):
            self.assertTrue(r[k]["geometry_equal"])
            self.assertTrue(r[k]["assignment_equal"])
            self.assertFalse(r[k]["uuid_inventory_equal"])
            self.assertEqual(len(r[k]["uuid_changes"]), 1)

    def test_coincident_track_removal_and_track_revision(self):
        x = board(part(pad(1)), line(), line(uid="s2"))
        y = board(part(pad(1)), line())
        r = self.run_pair(x, y)
        self.assertEqual(r["segments"]["removed"][0]["uuid"], "s2")
        self.assertFalse(r["segments"]["geometry_equal"])
        z = board(part(pad(1)), line(width="1.0"))
        self.assertFalse(self.run_pair(y, z)["segments"]["geometry_equal"])
        z = board(part(pad(1)), line(net='"B"'))
        r = self.run_pair(y, z)
        self.assertFalse(r["segments"]["assignment_equal"])
        self.assertTrue(r["segments"]["geometry_equal"])

    def test_invalid_inputs(self):
        good = board(part(pad(1)))
        for text in ("()", "(kicad_sch)", good + good, good[:-1], board(), board(part(), part()),
                     board(part(ref="")), board(part(pad(1, "7"))),
                     board('(net 1 "A")', part(pad(1, '1 "B"'))),
                     board(part(pad("", None, kind="np_thru_hole"))),
                     board(part(pad(1, at="NaN 1"))), board(part(), line(width="0"))):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.run_pair(good, text)
        self.assertEqual(self.cli(), 2)
        self.assertFalse(self.out.exists())

    def test_cli_writes_new_files_only(self):
        old, new = board(part(pad(1))), board(part(pad(1), value="note"))
        r = self.run_pair(old, new)
        original = self.a.read_bytes(), self.b.read_bytes()
        self.assertEqual(self.cli("--strict"), 1)
        dest = self.out / "boarddiff.json"
        self.assertEqual(json.loads(dest.read_bytes()), r)
        self.assertTrue((self.out / "boarddiff.md").exists())
        self.assertEqual(self.cli(), 2)
        self.assertEqual(original, (self.a.read_bytes(), self.b.read_bytes()))
        self.assertEqual(json.loads(dest.read_bytes()), r)
        self.b.write_bytes(self.a.read_bytes())
        self.out = self.root / "repeat"
        self.assertEqual(self.cli("--strict"), 0)


if __name__ == "__main__":
    unittest.main()
