"""Synthetic physical pins, repeated instances and guarded UTF-8 input."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
from itertools import combinations
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import issuedelta
import verifyissue


SHEET = "/sheet-id"
GROUPS = {"ВХ": ["R1.1", "XS1.1"], "ВЫХ": ["R1.2", "XS2.1"], "RET": ["XS1.2", "XS2.2"]}


def records(groups=None):
    groups = GROUPS if groups is None else groups
    contacts, parts = [], {}
    for net, members in groups.items():
        for tag in members:
            ref, pin = tag.split(".", 1)
            unit = dict(sheet_path=SHEET, path="/" + ref)
            part = parts.setdefault(ref, dict(pins=[], units={"1": unit}, value="Учебный",
                                    library="Учебный:Р", footprint="", mpn="", lcsc="",
                                    dnp="no", in_bom="yes", on_board="yes"))
            part["pins"].append(pin)
            contacts.append(dict(reference=ref, pin=pin, net=net, function="", type="passive"))
    cad = dict(netlist=dict(contacts=contacts, parts=len(parts), nets=len(groups),
                            alternates=dict(complete=True, items=[], review=[]),
                            pins=len(contacts), discrepancies=[]))
    audit = dict(parts=parts, sheets=[dict(path=SHEET, parts=sorted(parts), revision="A")])
    report = dict(identity=dict(code="ПРИМЕР Э3", version="1"), list_identity={}, font={},
                  fixed_frame=True, compact=False, electronic=True, files={},
                  sources={"sch/test.kicad_sch": "a" * 64})
    return report, cad, audit


def delta(first, second):
    return issuedelta.compare(issuedelta.snapshot(*first), issuedelta.snapshot(*second))


def baseline():
    return dict(base_root="Блок.kicad_sch", ok=True, errors=[],
                base_files={"sch/Блок.kicad_sch": "a" * 64, "sch/Узел.kicad_sch": "b" * 64})


class BaselineChanges(unittest.TestCase):
    def test_presence_and_previous_result_have_independent_meanings(self):
        cad = dict(comparison=baseline())
        self.assertEqual(issuedelta.baseline_changes({}, {})["status"], "absent")
        added = issuedelta.baseline_changes({}, cad)
        self.assertEqual(added["status"], "added")
        self.assertIsNone(added["before"])
        self.assertEqual(added["added"], sorted(cad["comparison"]["base_files"]))
        removed = issuedelta.baseline_changes(cad, {})
        self.assertEqual(removed["status"], "removed")
        self.assertEqual(removed["removed"], added["added"])
        changed_result = deepcopy(cad)
        changed_result["comparison"].update(ok=False, errors=["Другое назначение вывода"])
        result = issuedelta.baseline_changes(cad, changed_result)
        self.assertEqual(result["status"], "same")
        self.assertTrue(result["before"]["ok"])
        self.assertFalse(result["after"]["ok"])
        self.assertEqual(result["after"]["errors"], 1)

    def test_root_name_membership_and_content(self):
        old = dict(comparison=baseline())
        new = deepcopy(old)
        new["comparison"]["base_root"] = "Узел.kicad_sch"
        result = issuedelta.baseline_changes(old, new)
        self.assertEqual(result["status"], "changed")
        self.assertFalse(result["added"] or result["removed"] or result["changed"])
        new["comparison"]["base_files"] = {"sch/Узел.kicad_sch": "c" * 64, "lib/УГО.kicad_sym": "d" * 64}
        result = issuedelta.baseline_changes(old, new)
        self.assertEqual(result["added"], ["lib/УГО.kicad_sym"])
        self.assertEqual(result["removed"], ["sch/Блок.kicad_sch"])
        self.assertEqual(result["changed"], ["sch/Узел.kicad_sch"])

    def test_missing_proof_cannot_establish_a_matching_or_removed_baseline(self):
        before, after = records(), records()
        before[1]["comparison"] = baseline()
        for invalid in (None, {}, dict(base_files=baseline()["base_files"]),
                        dict(base_root="Блок.kicad_sch", base_files={"sch/Узел.kicad_sch": "a" * 64}),
                        dict(base_root="Блок.kicad_sch", base_files={"sch/Блок.kicad_sch": "bad"}),
                        dict(base_root="Блок.kicad_sch", base_files={"sch/../Блок.kicad_sch": "b" * 64})):
            after[1]["comparison"] = invalid
            result = delta(before, after)
            self.assertEqual(result["status"], "same")
            self.assertEqual(result["changed_baseline"]["status"], "unchecked")
            self.assertTrue(result["changed_baseline"]["gaps"])
            self.assertIn("не проверено", "\n".join(issuedelta.describe(result)))
        self.assertIsNone(result["changed_baseline"]["removed"])


def partitions(pins):
    """All set partitions, independent of the comparison algorithm."""
    if not pins:
        yield []
        return
    head, *rest = pins
    for groups in partitions(rest):
        yield [[head], *groups]
        for i, group in enumerate(groups):
            yield [*groups[:i], [head, *group], *groups[i+1:]]


class ContactChanges(unittest.TestCase):
    def test_paper_revision_needs_recorded_evidence(self):
        before, after = records(), records()
        after[1]["netlist"]["contacts"].reverse()
        after[0]["files"]["E3.pdf"] = "b" * 64
        self.assertEqual(delta(before, after)["status"], "same")
        after[0]["sources"]["frame/лист.kicad_wks"] = "d" * 64
        self.assertEqual(delta(before, after)["status"], "publication")
        after[0]["identity"]["version"] = "2"
        after[0]["sources"]["title/реквизиты.json"] = "c" * 64
        diff = delta(before, after)
        self.assertEqual(diff["status"], "publication")
        self.assertEqual(diff["print_fields"], ["identity"])
        self.assertEqual(diff["common_pins"], 6)
        after[0]["sources"]["sch/test.kicad_sch"] = "d" * 64
        self.assertNotEqual(delta(before, after)["status"], "publication")

    def test_rename_keeps_full_path_and_warns_even_about_power(self):
        names = {"/А/OUT": GROUPS["ВХ"], "/Б/OUT": GROUPS["ВЫХ"], "PE": GROUPS["RET"]}
        result = delta(records(), records(names))
        self.assertEqual(result["status"], "renamed")
        self.assertTrue(result["topology"]["equal"])
        self.assertEqual({row["after"] for row in result["renamed"]}, set(names))
        self.assertIn("питание", " ".join(result["warnings"]))
        self.assertIn("RET → PE", "\n".join(issuedelta.describe(result)))

    def test_swap_maintains_names_sizes_and_counts(self):
        swapped = {"ВХ": ["R1.1", "XS2.1"], "ВЫХ": ["R1.2", "XS1.1"], "RET": GROUPS["RET"]}
        diff = delta(records(), records(swapped))
        self.assertEqual(diff["status"], "changed")
        self.assertFalse(diff["renamed"])
        for kind in ("splits", "merges"):
            self.assertEqual(diff["topology"][kind]["count"], 2)
            proof = diff["topology"][kind]["examples"][0]["witnesses"]
            self.assertEqual({item["net"] for item in proof}, {"ВХ", "ВЫХ"})
        self.assertIn("XS1.1", "\n".join(issuedelta.describe(diff)))

    def test_all_225_transitions_of_four_pins_against_pairwise_connectivity(self):
        cases = []
        for groups in partitions(["R1.1", "R1.2", "XS1.01", "XS1.1"]):
            data = records({str(i): rows for i, rows in enumerate(groups)})
            links = {pair for rows in groups for pair in combinations(sorted(rows), 2)}
            cases.append((issuedelta.snapshot(*data), links))
        self.assertEqual(len(cases), 15)
        for a, old in cases:
            for b, new in cases:
                diff = issuedelta.compare(a, b)
                self.assertEqual(diff["topology"]["equal"], old == new)
                self.assertEqual(bool(diff["topology"]["splits"]["count"]), bool(old - new))
                self.assertEqual(bool(diff["topology"]["merges"]["count"]), bool(new - old))
                self.assertEqual(diff["status"], "same" if old == new else "changed")

    def test_new_contact_alone_cannot_prove_a_merge_or_pure_rename(self):
        extended = deepcopy(GROUPS)
        extended["PE"] = [*extended.pop("RET"), "XS3.1"]
        diff = delta(records(), records(extended))
        self.assertEqual(diff["status"], "changed")
        self.assertEqual(diff["topology"]["added"]["count"], 1)
        self.assertEqual(diff["parts"]["added"], ["XS3"])
        self.assertEqual(diff["topology"]["merges"]["count"], 0)
        self.assertFalse(diff["renamed"])
        added = records(extended)
        netlist = added[1]["netlist"]
        netlist["contacts"][-1].update(function="TX")
        netlist["alternates"]["items"] = [dict(reference="XS3", pin="1", unit="1",
                                               function="TX", type="output", shape="line")]
        self.assertEqual(delta(records(), added)["alternates"], [])

    def test_function_type_and_no_connect_with_unchanged_partition(self):
        after = records()
        contacts = after[1]["netlist"]["contacts"]
        contacts[0].update(function="ШИМ", type="output")
        contacts[1]["type"] = "passive+no_connect"
        contacts[2]["function"] = "~_2"
        result = delta(records(), after)
        self.assertTrue(result["topology"]["equal"])
        self.assertEqual(result["status"], "changed")
        self.assertEqual(result["pins"]["type"]["count"], 2)
        self.assertEqual(result["pins"]["function"]["examples"][0]["after"], "ШИМ")
        self.assertEqual(result["pins"]["blank_to_marker"]["count"], 1)
        self.assertIn("passive+no_connect", "\n".join(issuedelta.describe(result)))

    def test_selected_function_may_change_without_an_xml_difference(self):
        primary = records({"Шина": ["DD1.A1", "XS1.1"]})
        primary[1]["netlist"]["contacts"][0].update(function="TX", type="input")
        selected = deepcopy(primary)
        change = selected[1]["netlist"]["alternates"]
        row = dict(reference="DD1", pin="A1", unit="1", function="TX", type="output", shape="line")
        change.update(items=[row], review=["DD1.A1. XML сохранил основной тип"])
        self.assertEqual(delta(selected, selected)["status"], "same")
        for a, b in ((primary, selected), (selected, primary)):
            diff = delta(a, b)
            self.assertEqual(diff["status"], "changed")
            self.assertTrue(diff["topology"]["equal"])
            self.assertEqual(diff["pins"], {})
            self.assertEqual(diff["alternates"][0]["pin"], ("DD1", "A1"))
            self.assertIn("основная функция", "\n".join(issuedelta.describe(diff)))
        for key, value in (("type", "bidirectional"), ("shape", "inverted")):
            changed = deepcopy(selected)
            changed[1]["netlist"]["alternates"]["items"][0][key] = value
            diff = delta(selected, changed)
            self.assertEqual(diff["status"], "changed")
            self.assertEqual(diff["alternates"][0]["after"][key], value)

    def test_absent_or_incomplete_alternates_are_not_a_reset_to_primary(self):
        old, current, partial = records(), records(), records()
        del old[1]["netlist"]["alternates"]
        partial[1]["netlist"]["alternates"].update(complete=False, review=["Не распознана секция"])
        for a, b in ((old, old), (old, current), (current, old), (partial, current)):
            diff = delta(a, b)
            self.assertEqual(diff["status"], "unchecked")
            self.assertIsNone(diff["alternates"])
            self.assertTrue(diff["topology"]["equal"])
            self.assertIn("не проверено", "\n".join(issuedelta.describe(diff)))

    def test_alternate_requires_one_matching_source_unit_and_xml_function(self):
        for change in (dict(pin="9"), dict(unit="2"), dict(function="RX"), dict(shape=""), {}):
            after = records()
            after[1]["netlist"]["contacts"][0].update(function="TX")
            row = dict(reference="R1", pin="1", unit="1", function="TX", type="output", shape="line")
            row.update(change)
            after[1]["netlist"]["alternates"]["items"] = [row] if change else [row, row]
            with self.assertRaisesRegex(ValueError, "alternate"):
                issuedelta.snapshot(*after)

    def test_part_changes_do_not_hide_behind_unchanged_netlist(self):
        after = records()
        after[2]["parts"]["R1"].update(value="10 кОм", dnp="yes", mpn="Б", footprint="0603")
        result = delta(records(), after)
        self.assertEqual(result["status"], "changed")
        self.assertTrue(result["topology"]["equal"])
        self.assertEqual(set(result["parts"]["fields"]), {"value", "mpn", "dnp", "footprint"})

    def test_repeated_symbol_uuid_requires_its_sheet_instance(self):
        before = records({"Цепь": ["R1.1", "R2.1"]})
        audit = before[2]
        audit["sheets"][0]["parts"] = []
        for ref, child in (("R1", "left"), ("R2", "right")):
            sheet = SHEET + "/" + child
            audit["sheets"].append(dict(path=sheet, parts=[ref]))
            audit["parts"][ref]["units"]["1"] = dict(sheet_path=sheet, path=f"/{child}/repeat")
        self.assertEqual(delta(before, before)["status"], "same")
        after = deepcopy(before)
        a, b = after[2]["parts"].values()
        a["units"], b["units"] = b["units"], a["units"]
        after[2]["sheets"][1]["parts"] = ["R2"]
        after[2]["sheets"][2]["parts"] = ["R1"]
        diff = delta(before, after)
        self.assertEqual(diff["unpaired_instances"], ["R1", "R2"])
        self.assertEqual(diff["status"], "unchecked")
        self.assertIsNone(diff["topology"]["equal"])

    def test_sheet_lists_a_position_without_a_corresponding_unit(self):
        extra = records()
        extra[2]["sheets"].append(dict(path=SHEET + "/repeat", parts=["R1"]))
        diff = delta(records(), extra)
        self.assertEqual(diff["status"], "unchecked")
        self.assertIn("R1", diff["after"]["gaps"][0])

    def test_incomplete_evidence_never_equals_success(self):
        for operation in (lambda n, p: n["discrepancies"].append("Состав расходится"),
                          lambda n, p: n["contacts"][0].update(type=""),
                          lambda n, p: p.update(pins=[]),
                          lambda n, p: p.update(pins=["1", "3"]),
                          lambda n, p: p.update(dnp="?"),
                          lambda n, p: p["units"]["1"].update(path="")):
            after = records()
            operation(after[1]["netlist"], after[2]["parts"]["R1"])
            diff = delta(records(), after)
            self.assertEqual(diff["status"], "unchecked")
            self.assertTrue(diff["after"]["gaps"])
            self.assertIsNone(diff["topology"]["equal"])
            self.assertIn("Не проверено", diff["summary"])

    def test_malformed_snapshot_or_ambiguous_pin(self):
        for operation in (lambda n, p: n.update(pins=True),
                          lambda n, p: n.update(nets=99),
                          lambda n, p: n.update(parts=0),
                          lambda n, p: n.update(contacts=[]),
                          lambda n, p: n["contacts"][0].update(pin=" 1"),
                          lambda n, p: n["contacts"][0].update(net=""),
                          lambda n, p: n["contacts"][0].update(function=0),
                          lambda n, p: n["contacts"].append(n["contacts"][0]),
                          lambda n, p: p.update(pins=["1", "1"])):
            after = records()
            operation(after[1]["netlist"], after[2]["parts"]["R1"])
            with self.assertRaises(ValueError):
                issuedelta.snapshot(*after)


class ReadBack(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "Выпуск"
        (self.folder / "Audit").mkdir(parents=True)
        self.report, self.cad, self.audit = records()
        # Only the manifest boundary is replaced. No CAD application or print files.
        check = patch("verifyissue.manifest", return_value=self.report)
        self.manifest = check.start()
        self.addCleanup(check.stop)
        self.write("CAD.json", self.cad)
        self.write("Audit/audit.json", self.audit)

    def write(self, name, obj):
        text = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
        block = text.encode("utf-8-sig")
        (self.folder / name).write_bytes(block)
        self.report["files"][name] = sha256(block).hexdigest()

    def run_json(self, status):
        output = StringIO()
        with redirect_stdout(output):
            code = issuedelta.main([str(self.folder), str(self.folder), "--json"])
        self.assertEqual(code, status, output.getvalue())
        return json.loads(output.getvalue())

    def test_utf8_immutable_inputs_and_missing_data(self):
        original = (self.folder / "CAD.json").read_bytes()
        result = self.run_json(0)
        self.assertEqual(self.manifest.call_count, 2)
        self.assertEqual(result["before"]["code"], "ПРИМЕР Э3")
        self.assertEqual((self.folder / "CAD.json").read_bytes(), original)
        self.cad["netlist"]["discrepancies"] = ["Расхождение"]
        self.write("CAD.json", self.cad)
        self.assertEqual(self.run_json(1)["status"], "unchecked")
        self.write("CAD.json", '{"netlist": {}, "netlist": {}}')
        self.assertIn("Дублированный ключ", self.run_json(2)["error"])

    def test_content_changed_between_manifest_and_read(self):
        (self.folder / "CAD.json").write_text("{}", encoding="utf-8")
        self.assertIn("изменён", self.run_json(2)["error"])
        self.manifest.side_effect = ValueError("Нарушена целостность")
        err = StringIO()
        with redirect_stderr(err):
            self.assertEqual(issuedelta.main([str(self.folder), str(self.folder)]), 2)
        self.assertIn("Не проверено", err.getvalue())

    def test_against_and_issuedelta_share_an_independent_baseline_result(self):
        self.report.update(trace=[], findings=[])
        self.cad["comparison"] = baseline()
        self.write("CAD.json", self.cad)
        after = self.folder.parent / "Новый"
        (after / "Audit").mkdir(parents=True)
        second = deepcopy(self.report)
        cad = deepcopy(self.cad)
        cad["comparison"]["base_files"]["sch/Узел.kicad_sch"] = "c" * 64
        cad["comparison"].update(ok=False, errors=["R1", "R2"])
        data = json.dumps(cad, ensure_ascii=False).encode("utf-8")
        (after / "CAD.json").write_bytes(data)
        second["files"]["CAD.json"] = sha256(data).hexdigest()
        (after / "Audit/audit.json").write_bytes((self.folder / "Audit/audit.json").read_bytes())
        self.manifest.side_effect = {self.folder: self.report, after: second}.__getitem__
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(verifyissue.main([str(after), "--against", str(self.folder), "--json"]), 0)
        changes = json.loads(output.getvalue())["changes"]
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(issuedelta.main([str(self.folder), str(after), "--json"]), 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result["status"], "same")
        self.assertEqual(result["changed_inputs"], [])
        self.assertEqual(result["changed_baseline"], changes["changed_baseline"])
        self.assertEqual(result["changed_baseline"]["changed"], ["sch/Узел.kicad_sch"])
        self.assertEqual(result["changed_baseline"]["after"]["errors"], 2)
        self.assertIn("расхождений с эталоном 2", "\n".join(issuedelta.describe(result)))


if __name__ == "__main__":
    unittest.main()
