"""Synthetic KiCad report tests. No KiCad installation or network needed."""
from contextlib import redirect_stdout, redirect_stderr
from hashlib import sha256
import io
import json
from pathlib import Path
import tempfile
import unittest

from rulecheck import inspect_report, compare_reports, main


UID = "11111111-2222-3333-4444-555555555555"


def example(kind="drc"):
    board = kind == "drc"
    data = {"$schema": f"https://schemas.kicad.org/{kind}.v1.json",
            "source": "unit.kicad_pcb" if board else "unit.kicad_sch",
            "kicad_version": "10.0.0", "date": "2026-04-04T20:20:20", "coordinate_units": "mm",
            "ignored_checks": [], "included_severities": ["error", "warning", "exclusion"]}
    if board:
        data.update(violations=[], unconnected_items=[], schematic_parity=[])
    else:
        data.update(sheets=[dict(path="/", uuid_path="/" + UID, violations=[])])
    return data


def item(x=0):
    return dict(uuid=UID, description="Вывод", pos=dict(x=x, y=-1.375))


def issue(kind="clearance", level="warning", **kw):
    return dict(type=kind, severity=level, description="Замечание", items=[item()], **kw)


class RuleCheckTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "report.json"

    def read(self, doc):
        self.path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8-sig")
        return inspect_report(self.path)

    def cli(self, *args):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return main([str(self.path), *map(str, args)])

    def test_drc_sections_count_violations_only_once(self):
        doc = example()
        doc.update(violations=[issue(), issue("width", "error", excluded=True, comment="Обосновано")],
                   unconnected_items=[issue("unconnected_items", "error")],
                   schematic_parity=[issue("footprint_filter")])
        got = self.read(doc)
        self.assertEqual(got["summary"], dict(total=4, warnings=2, errors=1, exclusions=1,
                                              violations=2, unconnected_items=1, schematic_parity=1,
                                              ignored_checks=0, sheets=0))
        self.assertEqual(got["findings"][1]["category"], "exclusion")
        self.assertEqual(got["findings"][1]["severity"], "error")
        self.assertEqual(got["findings"][1]["comment"], "Обосновано")
        self.assertEqual(got["findings"][2]["section"], "unconnected_items")
        self.assertEqual(got["sha256"], sha256(self.path.read_bytes()).hexdigest())

    def test_erc_all_sheets_kicad9(self):
        doc = example("erc")
        doc.update(kicad_version="9.0.2", date="2025-11-10T10:11:12+0300")
        for field in ("ignored_checks", "included_severities"):
            del doc[field]
        doc["sheets"].append(dict(path="/Питание/", uuid_path=("/" + UID) * 2,
                                  violations=[issue("pin_not_connected")]))
        got = self.read(doc)
        self.assertEqual(got["summary"]["sheets"], 2)
        self.assertEqual(got["findings"][0]["sheet"], "/Питание/")
        self.assertIsNone(got["summary"]["ignored_checks"])
        self.assertIsNone(got["included_severities"])
        self.assertEqual(len(got["limitations"]), 2)
        doc["sheets"].pop()
        self.read(doc)
        self.assertEqual(self.cli("--strict"), 1)

    def test_filtered_report_and_disabled_rules(self):
        doc = example()
        doc["ignored_checks"] = [{"key": "other", "description": "Прочее"}]
        doc["included_severities"] = ["error"]
        got = self.read(doc)
        self.assertEqual(got["summary"]["ignored_checks"], 1)
        self.assertTrue(any("warning" in s for s in got["limitations"]))
        self.assertEqual(self.cli("--strict"), 1)
        doc["violations"].append(issue())
        with self.assertRaises(ValueError):
            self.read(doc)

    def test_exclusion_only(self):
        doc = example()
        doc["included_severities"] = ["exclusion"]
        doc["violations"] = [issue(excluded=True), issue(level="exclusion")]
        got = self.read(doc)
        self.assertEqual(got["summary"]["exclusions"], 2)
        self.assertEqual(got["summary"]["warnings"], 0)

    def test_exclusion_vs_filter(self):
        doc = dict(example(), violations=[issue(level="error", excluded=True)])
        doc.update(included_severities=["exclusion"])
        self.assertEqual(self.read(doc)["summary"]["errors"], 0)
        doc["included_severities"] = ["error"]
        with self.assertRaises(ValueError):
            self.read(doc)
        with self.assertRaises(ValueError):
            self.read(dict(example(), violations=[issue(level="exclusion", excluded=False)]))

    def test_disconnected_or_duplicate_erc_sheets(self):
        doc = example("erc")
        root = "/" + UID.replace("1", "a")
        doc["sheets"][0]["uuid_path"] = root
        for other in (root.upper(), "/" + UID, root * 3):
            with self.subTest(path=other), self.assertRaisesRegex(ValueError, "uuid_path"):
                self.read(dict(doc, sheets=doc["sheets"] + [dict(path="/L/", uuid_path=other, violations=[])]))

    def test_bad_root(self):
        bad = [None, [], {}, {"$schema": []}, dict(example(), sheets=[]),
               dict(example("erc"), sheets=[]), dict(example(), ignored_checks=None),
               dict(example(), kicad_version="11.0.0"), dict(example(), source="test.kicad_sch"),
               dict(example(), included_severities=["warning", "warning"]),
               dict(example(), ignored_checks=[{"key": "x"}]), dict(example(), date="invalid"),
               dict(example(), coordinate_units="inch")]
        for field in ("$schema", "source", "violations", "schematic_parity",
                      "unconnected_items", "coordinate_units", "date", "kicad_version"):
            value = example()
            del value[field]
            bad.append(value)
        for doc in bad:
            with self.subTest(doc=doc), self.assertRaises(ValueError):
                self.read(doc)

    def test_nested_validation(self):
        orig = example("erc")
        orig["sheets"].append(orig["sheets"][0])
        with self.assertRaises(ValueError):
            self.read(orig)
        for v in (None, {}, issue(level="info"), issue(excluded="true"),
                  dict(issue(), items=None), dict(issue(), items=[item(True)]),
                  dict(issue(), items=[item(float("nan"))]), dict(issue(), items=[dict(item(), uuid="invalid")]),
                  dict(issue(), layer=4), issue(pos={"x": 4})):
            with self.subTest(issue=v), self.assertRaises(ValueError):
                self.read(dict(example(), violations=[v]))

    def test_untrusted_or_truncated_json(self):
        for value in (b'{', b'\x00', b'\xff', b'{"a":1,"a":2}', b'[' * 5000):
            self.path.write_bytes(value)
            self.assertEqual(self.cli(), 2)

    def test_comparison_multiset_order_and_change(self):
        doc = example()
        doc["ignored_checks"] = [dict(key="missing_courtyard", description="Тест")]
        doc["violations"] = [dict(issue(), items=[item(1), item(2)])] * 2 + [issue("old")]
        base = self.read(doc)
        doc["ignored_checks"] = [dict(key="width", description="Тест")]
        doc["violations"] = [dict(issue(), items=[item(2), item(1)]), issue("old", "error")]
        other = self.read(doc)
        difference = compare_reports(base, other)
        self.assertEqual(difference["unchanged"], 1)
        self.assertEqual(len(difference["added"]), 1)
        self.assertEqual(len(difference["removed"]), 2)
        self.assertEqual(difference["enabled_checks"], ["missing_courtyard"])
        self.assertEqual(difference["disabled_checks"], ["width"])

    def test_uuid_only_pairs_after_exact_matches(self):
        def row(n):
            return dict(issue(), items=[dict(item(), uuid=UID[:-1] + str(n))])
        base = self.read(dict(example(), violations=[row(1), row(2), row(3), row(3)]))
        other = self.read(dict(example(), violations=[row(4), row(3), row(4)]))
        originals = json.dumps([base, other])
        delta = compare_reports(base, other)
        self.assertEqual(len(delta["uuid_only"]), 2)
        self.assertEqual(delta["unchanged"], 1)
        self.assertEqual(delta["added"], [])
        self.assertEqual(len(delta["removed"]), 1)
        self.assertEqual(delta["uuid_only"][0]["base"], base["findings"][0])
        self.assertEqual(delta["uuid_only"][0]["diagnostic"], other["findings"][0])
        self.assertEqual(json.dumps([base, other]), originals)
        self.assertTrue(any("UUID" in note for note in delta["limitations"]))

    def test_uuid_and_placement_change_remain_distinct(self):
        base = self.read(dict(example(), violations=[issue()]))
        changed = dict(issue(), items=[dict(item(3), uuid=UID[:-1] + "8")])
        other = self.read(dict(example(), violations=[changed]))
        delta = compare_reports(base, other)
        self.assertEqual(delta["uuid_only"], [])
        self.assertEqual(len(delta["added"]), 1)
        self.assertEqual(len(delta["removed"]), 1)

    def test_coordinate_serialization(self):
        def sample(x):
            return self.read(dict(example(), violations=[dict(issue(pos=dict(x=x, y=0)), items=[item(x)])]))

        for x, y in ((-0.0, 0), (1.0, 1), (-2, -2.0)):
            self.assertEqual(compare_reports(sample(x), sample(y))["unchanged"], 1)
        self.assertEqual(compare_reports(sample(0.1), sample(0.100001))["unchanged"], 0)

    def test_unknown_scope_pair(self):
        unknown = example()
        del unknown["ignored_checks"], unknown["included_severities"]
        diff = compare_reports(self.read(unknown), self.read(unknown))
        self.assertIsNone(diff["enabled_checks"])
        self.assertIsNone(diff["disabled_checks"])
        self.assertTrue(any("фильтрах" in m for m in diff["limitations"]))

    def test_other_sources_incompatible(self):
        base = self.read(example("erc"))
        for changes in (dict(source="other.kicad_sch"), dict(kicad_version="9.0.1"),
                        dict(coordinate_units="in"), dict(kind="drc"), dict(sheets={})):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                compare_reports(base, dict(base, **changes))

    def test_cli_writes_new_file_only(self):
        doc = example()
        base = self.read(doc)
        self.assertEqual(self.cli("--strict"), 0)
        dest = self.root / "new.json"
        self.assertEqual(self.cli("--json", dest), 0)
        self.assertEqual(json.loads(dest.read_bytes()), base)
        self.assertEqual(self.cli("--json", dest), 2)
        self.assertEqual(self.cli("--json", self.path), 2)
        self.assertEqual(inspect_report(self.path), base)
        paired = self.root / "pair.json"
        self.assertEqual(self.cli("--diagnostic", self.path, "--json", paired), 0)
        self.assertEqual(json.loads(paired.read_bytes())["comparison"]["added"], [])


if __name__ == "__main__":
    unittest.main()
