"""Ground checks on synthetic contact tables, boards and repeated KiCad sheets."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

import demo_issue
import grounds
import issuecad


HEADER = "Domain,Role,Reference,Pin\n"
PROFILE = HEADER + "A,PRIMARY,XS1,2\nB,SECONDARY,XS3,2\n"
CSV = "Reference,Pin,Net\nXS1,2,/A/0V\nXS3,2,/B/0V\nC1,02,/A/0V\nC2,A3,/B/0V\n"


class GroundReview(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.profile = self.write("grounds.csv", PROFILE)
        self.before = self.write("pins.csv", CSV)

    def write(self, name, text):
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return path

    def run_cli(self, *files, expected=0):
        args = [str(files[0]), "--profile", str(self.profile), "--json"]
        for path in files[1:]:
            args.extend(["--against", str(path)])
        with redirect_stdout(StringIO()) as output:
            code = grounds.main(args)
        data = json.loads(output.getvalue())
        self.assertEqual(code, expected, data)
        self.assertEqual(bool(data["errors"]), bool(code))
        return data["sources"]

    def test_names_are_hints_not_identities_or_roles(self):
        labels = ["/Питание/0V_A", "/канал/0В1", "/Канал/0 В", "VSSA", "AVSS", "RTN2",
                  "ISO_COM", "CHASSIS_A", "PEN", "ЭКРАН", "КОРПУС", "Общ.", "PE", "PE_USB",
                  "/Канал/AGND", "/Канал/agnd", "GND/B", "/Питание/0V/X"]
        other = ["/GND/DATA", "10V", "SCOPE", "COMMAND", "RESET", "VCC", "0", "N"]
        pins = {("X1", str(i)): name for i, name in enumerate(labels + other)}
        found = grounds.review(pins, sheet_names={"/", "/GND/", "/Питание/"})
        self.assertEqual(set(found["candidates"]), set(labels))
        self.assertFalse(found["profile"])
        self.assertNotIn("independent_pairs", found)
        self.assertIsNone(found["isolation_verified"])

    def test_no_connect_on_unlisted_pin_is_not_hidden_by_healthy_anchors(self):
        pins = grounds.read_pins(self.before)
        metadata = {("C1", "02"): ("VSS", "power_in+no_connect")}
        pins["C1", "02"] = pins["XS1", "2"] = "CUSTOM"
        data = issuecad._grounds(pins, self.profile, metadata)
        self.assertIn("CUSTOM", data["candidates"])
        self.assertRegex(data["errors"][0], "C1.02.*no_connect")
        self.assertFalse(data["domains"])
        self.assertNotIn("independent_pairs", data)

    def test_lost_ground_cannot_inflate_pair_count(self):
        pins = grounds.read_pins(self.before)
        pins.pop(("C1", "02"))
        row = issuecad._grounds(pins, self.profile)
        self.assertTrue(row["errors"])
        self.assertNotIn("independent_pairs", row)
        self.assertFalse(row["domains"])

    def test_issue_findings_identify_a_partial_profile(self):
        cad = dict(grounds=issuecad._grounds(grounds.read_pins(self.before), self.profile),
                   netlist=dict(discrepancies=[]), erc=dict(configured_ignore=[],
                       summary=dict(errors=0, warnings=0, exclusions=0, ignored_checks=0)))
        messages = list(issuecad.report_issues(cad))
        self.assertEqual({code for _, code, _, _ in messages}, {"domain_anchor", "domain_scope"})
        self.assertTrue(all(level == "review" for level, *_ in messages))

    def test_board_unassigned_is_not_a_net_and_other_faults_still_surface(self):
        board = """(kicad_pcb (version 20241229)
            (net 0 "") (net 1 "0") (net 2 "1")
            (footprint "Example:Header" (property "Reference" "XS1")
               (pad "2" smd rect (net 1 "0")) (pad "3" smd rect (net 0)))
            (footprint "Example:Header" (property "Reference" "XS3")
               (pad "2" smd rect (net "1")) (pad "3" smd rect))
            (footprint "Example:C" (property "Reference" "C1") (pad "02" smd rect (net 1)))
            (footprint "Example:C" (property "Reference" "C2") (pad "A3" smd rect (net 2))))"""
        target = self.write("good.kicad_pcb", board)
        _, checks = self.run_cli(self.before, target)
        self.assertEqual(checks["unassigned"], [["XS1", "3"], ["XS3", "3"]])
        self.assertEqual([d["net"] for d in checks["domains"]], ["0", "1"])
        self.assertTrue(checks["comparison"]["complete"])
        lost = self.write("bad.kicad_pcb", board.replace("(net 1)", "(net 0)"))
        merged = self.write("join.kicad_pcb", board.replace('(net "1")', '(net 1)'))
        _, cut, joined = self.run_cli(self.before, lost, merged, expected=2)
        self.assertRegex(cut["comparison"]["errors"][0], "C1.02.*не назначена")
        self.assertIn("Объединены земли", joined["errors"][0])
        self.assertFalse(joined["comparison"]["complete"])
        self.profile.write_text(PROFILE.replace("XS1,2", "XS1,3"), encoding="utf-8")
        row, = self.run_cli(target, expected=2)
        self.assertIn("Нет цепи у XS1.3", row["errors"][0])
        self.assertNotIn("independent_pairs", row)

    def test_unassigned_nets_are_not_independent_returns(self):
        groups = grounds.read_profile(PROFILE.encode())
        for net in ("", " ", None, "unconnected-(XS1-Pad2)",
                    "/Канал/Лист/unconnected-(XS1-VSS/A-Pad2)"):
            with self.subTest(net=net), self.assertRaisesRegex(ValueError, "XS1.2"):
                grounds.check(groups, {("XS1", "2"): net, ("XS3", "2"): "0"})

    def test_rename_keeps_contacts_and_shows_scope(self):
        after = self.write("new.csv", CSV.replace("/A/0V", "0").replace("/B/0V", "00"))
        old, new = self.run_cli(self.before, after)
        self.assertEqual(old["single_anchor"], ["A", "B"])
        self.assertEqual(old["outside_profile"], 2)
        self.assertEqual(new["independent_pairs"], 1)
        self.assertEqual(new["comparison"]["contacts_compared"], 4)
        self.assertIsNone(new["comparison"]["instances_compared"])
        self.assertIsNone(new["isolation_verified"])

    def test_comparison_requires_two_files(self):
        _, same = self.run_cli(self.before, self.before, expected=2)
        self.assertIn("один файл", same["errors"][0])

    def test_duplicate_against_is_rejected_without_skipping_later_inputs(self):
        target = self.write("after.csv", CSV)
        changed = self.write("changed.csv", CSV.replace("/B/", "/A/"))
        _, first, repeated, last = self.run_cli(self.before, target, target, changed, expected=2)
        self.assertTrue(first["comparison"]["complete"])
        self.assertIn("один файл", repeated["errors"][0])
        self.assertNotIn("comparison", repeated)
        self.assertIn("Объединены земли", last["errors"][0])

    def test_distinct_paths_to_one_target_do_not_extend_coverage(self):
        target = self.write("after.csv", CSV)
        alias = self.root / "alias.csv"
        try:
            os.link(target, alias)
        except OSError as exc:
            self.skipTest(f"Hard links unavailable: {exc}")
        _, first, repeated = self.run_cli(self.before, target, alias, expected=2)
        self.assertTrue(first["comparison"]["complete"])
        self.assertIn("один файл", repeated["errors"][0])
        self.assertNotIn("comparison", repeated)

    def test_svg_connectivity_and_unlisted_terminal(self):
        examples = Path(__file__).resolve().parents[1] / "examples"
        self.profile.write_text(HEADER + "A,RETURN,XS1,2\nA,RETURN,XS2,2\n", encoding="utf-8")
        before, svg = self.run_cli(examples / "rc-pins.csv", examples / "rc-checked.svg")
        self.assertEqual(before["independent_pairs"], 0)
        self.assertTrue(svg["comparison"]["complete"])
        self.assertEqual(svg["comparison"]["contacts_compared"], 3)
        pins = grounds.read_pins(examples / "rc-pins.csv")
        drawn = grounds.trace(*grounds.layout(examples / "rc-checked.svg"))
        self.assertTrue(grounds.assess(self.root, pins, drawn)["comparison"]["complete"])
        drawn["C1", "2"] = drawn["C1", "1"]
        with self.assertRaisesRegex(ValueError, "C1.2"):
            grounds.assess(self.root, pins, drawn)

    def test_changed_membership_outside_profile_in_both_directions(self):
        before = self.write("base.csv", CSV + "D1,K,DATA\nU1,7,OUT\n")
        changed = CSV.replace("C1,02,/A/", "C1,02,/B/") + "D1,K,/A/0V\nU1,7,CLK\n"
        after = self.write("new.csv", changed)
        _, actual = self.run_cli(before, after, expected=2)
        errors = actual["comparison"]["errors"]
        self.assertEqual(len(errors), 2)
        self.assertIn("C1.02", errors[0])
        self.assertIn("D1.K", errors[1])

    def test_unknown_xml_instances_and_unmatched_contacts_keep_separate_scopes(self):
        xml = self.write("reduced.xml", """<export><components><comp ref="XS1"/>
            <comp ref="XS3"/><comp ref="C1"/><comp ref="C3"/></components><nets>
            <net name="A"><node ref="XS1" pin="2"/><node ref="C1" pin="02"/></net>
            <net name="B"><node ref="XS3" pin="2"/><node ref="C3" pin="1"/></net>
            </nets></export>""")
        copy = self.write("other.xml", xml.read_text(encoding="utf-8"))
        _, xml_row = self.run_cli(xml, copy)
        self.assertEqual(xml_row["comparison"]["unknown_instances"], ["C1", "C3", "XS1", "XS3"])
        self.assertEqual(xml_row["comparison"]["instances_compared"], 0)
        self.assertFalse(xml_row["comparison"]["complete"])
        _, csv_row = self.run_cli(xml, self.before)
        diff = csv_row["comparison"]
        self.assertEqual(diff["contacts_compared"], 3)
        self.assertFalse(diff["complete"])
        self.assertEqual(diff["unmatched"], [dict(contact=["C2", "A3"], only="after"),
                                            dict(contact=["C3", "1"], only="before")])

    def test_only_explicit_board_exclusion_leaves_scope(self):
        xml = self.write("old.xml", """<export><components><comp ref="XS1"/><comp ref="XS3"/>
            <comp ref="X1"><property name="exclude_from_board"/></comp>
            <comp ref="C3"><property name="dnp"/></comp></components><nets>
            <net name="A"><node ref="XS1" pin="2"/><node ref="X1" pin="1"/></net>
            <net name="B"><node ref="XS3" pin="2"/><node ref="C3" pin="1"/></net>
            </nets></export>""")
        board = self.write("new.kicad_pcb", """(kicad_pcb
            (footprint "Example:X" (property "Reference" "XS1") (pad "2" smd rect (net "P")))
            (footprint "Example:X" (property "Reference" "XS3") (pad "2" smd rect (net "S"))))""")
        _, actual = self.run_cli(xml, board)
        diff = actual["comparison"]
        self.assertEqual(diff["off_board"], [["X1", "1"]])
        self.assertEqual(diff["unmatched"], [dict(contact=["C3", "1"], only="before")])
        self.assertFalse(diff["complete"])

    def test_one_bad_input_does_not_hide_later_failures(self):
        damaged = self.write("broken.xml", "<export>")
        missing = self.write("missing.csv", CSV.replace("C2,A3", "C3,A3"))
        merged = self.write("merged.csv", CSV.replace("/B/", "/A/"))
        _, bad, absent, short = self.run_cli(self.before, damaged, missing, merged, expected=2)
        self.assertTrue(bad["errors"])
        self.assertIn("Исчез контакт C2.A3", absent["comparison"]["errors"][0])
        self.assertIn("Добавлен контакт C3.A3", absent["comparison"]["errors"][1])
        self.assertIn("Объединены земли", short["errors"][0])

    @unittest.skipUnless(shutil.which("kicad-cli"), "KiCad CLI")
    def test_actual_repeated_instances_global_short_and_broken_return(self):
        root = demo_issue.generate(self.root / "twin")
        child = root.with_name("filter.kicad_sch")
        template = child.read_text(encoding="utf-8")
        label = ('(label "0V_A" (at 73.66 119.38 0)(effects (font (size 1.27 1.27)) '
                 f'(justify left bottom)) (uuid "{demo_issue.uid("ground-label")}"))')
        local = template.replace("(wire", label + "\n(wire", 1)

        def export(name, text):
            child.write_text(text, encoding="utf-8")
            target = self.root / name
            cmd = ["kicad-cli", "sch", "export", "netlist", "--format", "kicadxml",
                   "--output", str(target), str(root)]
            subprocess.run(cmd, check=True, capture_output=True, timeout=60)
            return target

        before = export("local.xml", local)
        renamed = self.write("renamed.xml", before.read_text(encoding="utf-8").replace("0V_A", "RTN/X"))
        _, changed = self.run_cli(before, renamed)
        self.assertTrue(changed["comparison"]["complete"])
        self.assertEqual(changed["comparison"]["instances_compared"], 6)
        self.assertEqual(set(changed["candidates"]), {"/Канал 1/RTN/X", "/Канал 2/RTN/X"})
        global_net = export("global.xml", local.replace('(label "0V_A"',
                                                         '(global_label "0V_A" (shape input)'))
        broken = export("broken.xml", re.sub(r"^\(wire\(pts\(xy 119\.38 152\.4\).*$", "",
                                             local, flags=re.MULTILINE))
        a, b = demo_issue.uid("2"), demo_issue.uid("3")
        swapped = export("swapped.xml", local.replace(a, "@temp@").replace(b, a).replace("@temp@", b))
        base, joined, cut, moved = self.run_cli(before, global_net, broken, swapped, expected=2)
        self.assertEqual(set(base["candidates"]), {"/Канал 1/0V_A", "/Канал 2/0V_A"})
        self.assertEqual(base["independent_pairs"], 1)
        self.assertIn("Объединены земли", joined["errors"][0])
        self.assertEqual(cut["comparison"]["instances_compared"], 6)
        self.assertEqual(len(cut["comparison"]["errors"]), 2)
        self.assertIn("C1.2", cut["comparison"]["errors"][0])
        self.assertIn("путь экземпляра", moved["comparison"]["errors"][0])
        self.profile.write_text(HEADER + "A,PRIMARY,C1,2\nB,SECONDARY,C2,2\n", encoding="utf-8")
        isolated, = self.run_cli(broken, expected=2)
        self.assertFalse(isolated["domains"])
        self.assertNotIn("independent_pairs", isolated)
