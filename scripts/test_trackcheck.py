"""Small synthetic fixtures for KiCad segment audit."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from trackcheck import PARTIAL_LIMIT, audit, main


def track(uid, *, start="1 2", end="3 4", layer="F.Cu", width="0.2", net='"A"'):
    return (f'(segment (start {start}) (end {end}) (width {width}) '
            f'(layer "{layer}") (net {net}) (uuid "{uid}"))')


class TrackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "board.kicad_pcb"

    def board(self, *rows):
        self.path.write_text("(kicad_pcb " + " ".join(rows) + ")", encoding="utf-8")
        return self.path

    def cli(self, *args):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return main([str(self.path), *map(str, args)])

    def test_numeric_net_and_reverse(self):
        report = audit(self.board('(net 1 "Сигнал")', track("a", net=1),
                                  track("b", net=1, start="3 4.0", end="1.0 2")))
        self.assertEqual(report["summary"]["same_width_groups"], 1)
        self.assertEqual(report["coincident"][0]["tracks"][0]["net_name"], "Сигнал")
        self.assertEqual(report["duplicate_uuids"], [])
        self.assertEqual(self.cli("--strict"), 1)

    def test_net_code_and_name_share_a_group_but_numeric_label_is_distinct(self):
        report = audit(self.board('(net 1 "A")', '(net 2 "1")', track("a", net=1),
                                  track("b"), track("c", net='"1"'),
                                  track("d", start="2 3", end="5 6")))
        self.assertEqual(report["summary"]["same_width_groups"], 1)
        self.assertEqual(report["summary"]["partial_overlap_pairs"], 2)
        group = report["coincident"][0]["tracks"]
        self.assertEqual([(r["uuid"], r["net"]) for r in group], [("a", 1), ("b", "A")])
        self.assertEqual({r["uuid"] for p in report["partial_overlaps"] for r in p["tracks"]},
                         {"a", "b", "d"})

    def test_ambiguous_net_mapping(self):
        for other in ['(net 1 "B")', '(net 2 "A")', '(net 2 A)']:
            with self.subTest(other=other), self.assertRaises(ValueError):
                audit(self.board('(net 1 "A")', other, track("a", net=1), track("b")))

    def test_segment_needs_a_declared_code_or_quoted_label(self):
        for net in [2, "A"]:
            with self.subTest(net=net), self.assertRaises(ValueError):
                audit(self.board('(net 1 "A")', track("a", net=net)))

    def test_three_widths_one_group(self):
        report = audit(self.board(track("a"), track("b", width="0.3"), track("a")))
        self.assertEqual(report["summary"]["mixed_width_groups"], 1)
        self.assertEqual(report["summary"]["same_width_groups"], 0)
        self.assertEqual(len(report["coincident"][0]["tracks"]), 3)
        self.assertEqual(report["duplicate_uuids"][0]["uuid"], "a")

    def test_independent_uuid_check(self):
        report = audit(self.board(track("abc"), track("ABC", start="0 0", net='"B"')))
        self.assertEqual(report["coincident"], [])
        self.assertEqual(report["summary"]["duplicate_uuid_groups"], 1)
        self.assertEqual(self.cli("--strict"), 1)

    def test_via_and_segment_uuid(self):
        report = audit(self.board(track("abc"), '(via (at -1 2.5) (uuid "ABC"))',
                                  '(via (at 0 0))', '(footprint "A" (via (uuid "abc")))'),
                       include_axes=True)
        self.assertEqual(report["summary"]["vias"], 2)
        self.assertEqual(report["summary"]["vias_without_uuid"], 1)
        self.assertEqual(report["axes"], [[1, 2, 3, 4]])
        group, = report["duplicate_uuids"]
        self.assertEqual(group["tracks"][0]["segment"], 1)
        self.assertEqual(group["vias"], [dict(via=1, at=[-1, 2.5], uuid="ABC")])
        self.assertEqual(self.cli("--strict"), 1)

    def test_only_vias(self):
        report = audit(self.board('(via (at 1 1) (uuid "X"))', '(via (at 2 2) (uuid "x"))'))
        group, = report["duplicate_uuids"]
        self.assertEqual(group["tracks"], [])
        self.assertEqual([v["via"] for v in group["vias"]], [1, 2])
        self.assertEqual(self.cli("--strict"), 1)
        self.board('(via (at 1 1))', '(via (at 1 1) (uuid "x"))')
        self.assertEqual(self.cli("--strict"), 0)

    def test_invalid_via(self):
        for row in ('(via (uuid "X"))', '(via (at 1 x) (uuid "X"))',
                    '(via (at 1 2) (uuid "X") (uuid "Y"))'):
            with self.subTest(row=row):
                self.board(row)
                self.assertEqual(self.cli(), 2)

    def test_scope_and_exactness(self):
        report = audit(self.board(track("a"), track("b", layer="B.Cu"), track("c", net='"1"'),
                                  track("d", start="1.000001 2"), track("e", start="3 4", end="4 5"),
                                  '(footprint "Example" ' + track("a") + ')', '(arc (uuid "a"))'))
        self.assertEqual(report["summary"]["segments"], 5)
        self.assertEqual(self.cli("--strict"), 0)

    def test_partial_horizontal_one_nm_and_cli(self):
        report = audit(self.board(track("a", start="-0.8 -1", end="0.3 -1"),
                                  track("b", start="9 -1", end="0.299999 -1", width="0.1")))
        self.assertEqual(report["summary"]["partial_overlap_pairs"], 1)
        self.assertFalse(report["summary"]["partial_overlaps_truncated"])
        self.assertEqual(report["coincident"], [])
        pair = report["partial_overlaps"][0]
        self.assertEqual(pair["kind"], "mixed_width")
        self.assertEqual(pair["start"], [0.299999, -1])
        self.assertEqual(pair["end"], [0.3, -1])
        self.assertEqual([r["segment"] for r in pair["tracks"]], [1, 2])
        self.assertEqual(self.cli("--strict"), 1)
        dest = self.path.with_suffix(".json")
        self.assertEqual(self.cli("--json", dest), 0)
        self.assertEqual(json.loads(dest.read_text(encoding="utf-8")), report)

    def test_numeric_net_reversed_vertical_contained(self):
        report = audit(self.board('(net 2 "Ток")',
                                  track("a", start="2 -1", end="2 4", net=2),
                                  track("b", start="2 5", end="2 -1", net=2)))
        pair, = report["partial_overlaps"]
        self.assertEqual(pair["kind"], "same_width")
        self.assertEqual(pair["start"], [2, -1])
        self.assertEqual(pair["end"], [2, 4])
        self.assertEqual(pair["tracks"][1]["net_name"], "Ток")

    def test_diagonal_partial_and_exact_multiplicity(self):
        report = audit(self.board(track("a", start="-1 2", end="1 -4"),
                                  track("b", start="1 -4", end="-1 2", width="0.4"),
                                  track("c", start="0.5 -2.5", end="2 -7"),
                                  track("d", start="2 -7", end="0.5 -2.5")))
        self.assertEqual(report["summary"]["coincident_groups"], 2)
        self.assertEqual(report["summary"]["partial_overlap_pairs"], 4)
        self.assertEqual(report["summary"]["partial_mixed_width_pairs"], 2)
        self.assertEqual(report["summary"]["partial_same_width_pairs"], 2)
        self.assertEqual({tuple(r["uuid"] for r in pair["tracks"])
                          for pair in report["partial_overlaps"]},
                         {("a", "c"), ("a", "d"), ("b", "c"), ("b", "d")})
        for pair in report["partial_overlaps"]:
            self.assertEqual(pair["start"], [0.5, -2.5])
            self.assertEqual(pair["end"], [1, -4])

    def test_no_partial_on_crossing_touch_or_close_lines(self):
        report = audit(self.board(track("base", start="0 0", end="3 6"),
                                  track("parallel", start="0 0.000001", end="2 4.000001"),
                                  track("skew", start="0 0", end="2 4.000001"),
                                  track("point", start="1 2", end="1 2"),
                                  track("cross", start="0 2", end="2 2"),
                                  track("touch", start="3 6", end="4 8"),
                                  track("net", start="1 2", end="2 4", net='"B"'),
                                  track("layer", start="1 2", end="2 4", layer="B.Cu")))
        self.assertEqual(report["summary"]["partial_overlap_pairs"], 0)
        self.assertEqual(report["partial_overlaps"], [])
        self.assertEqual(self.cli("--strict"), 0)

    def test_partial_expiry_and_output_limit(self):
        count = 40
        rows = [track(str(i), start=f"{i} 0", end="50 0") for i in range(count)]
        report = audit(self.board(*rows, track("other", start="50 0", end="52 0"),
                                  track("last", start="51 0", end="53 0")))
        self.assertEqual(report["summary"]["partial_overlap_pairs"], count * (count - 1) // 2 + 1)
        self.assertTrue(report["summary"]["partial_overlaps_truncated"])
        self.assertEqual(len(report["partial_overlaps"]), PARTIAL_LIMIT)

    def test_mixed_after_sample_limit(self):
        for changed in ("first", "second"):
            with self.subTest(changed=changed):
                rows = [track(str(i), start=f"{i} 0", end="50 0") for i in range(40)]
                for name, start in (("first", "50 0"), ("second", "51 0")):
                    rows.append(track(name, start=start, end="55 0"))
                    if name == changed:
                        rows.append(track("wide", start=start, end="55 0", width="0.5"))
                report = audit(self.board(*rows))
                self.assertEqual(report["summary"]["partial_same_width_pairs"], 781)
                self.assertEqual(report["summary"]["partial_mixed_width_pairs"], 1)
                self.assertEqual(len(report["partial_overlaps"]), PARTIAL_LIMIT)
                last = report["partial_overlaps"][-1]
                self.assertEqual(last["kind"], "mixed_width")
                self.assertEqual(last["start"], [51, 0])
                self.assertEqual(last["end"], [55, 0])

    def test_sub_nanometre_coordinate_rejected(self):
        self.board(track("sub", start="0 1.0000001"))
        self.assertEqual(self.cli(), 2)

    def test_invalid_input(self):
        for text in ("(kicad_sch)", "(kicad_pcb", "(kicad_pcb) (kicad_pcb)",
                     "(kicad_pcb (segment))", "(kicad_pcb " + track("a", width="-1") + ")"):
            with self.subTest(text=text):
                self.path.write_text(text, encoding="utf-8")
                self.assertEqual(self.cli(), 2)

    def test_json_and_read_only(self):
        self.board(track("a"), track("b"))
        data = self.path.read_bytes()
        dest = self.path.with_suffix(".json")
        self.assertEqual(self.cli("--json", dest), 0)
        self.assertEqual(json.loads(dest.read_text(encoding="utf-8")), audit(self.path))
        self.assertEqual(self.cli("--json", dest), 2)
        self.assertEqual(self.cli("--json", self.path), 2)
        self.assertEqual(self.path.read_bytes(), data)


if __name__ == "__main__":
    unittest.main()
