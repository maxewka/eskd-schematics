"""Grouped values are conditional on the actual scope of the note."""

import csv
from decimal import localcontext
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from listdata import HEADER
from pe3review import candidates, review, brief


def sample(values, notes, *, mpns=(), kind="R", series=False):
    parts, rows, nets = {}, {}, {}
    for i, (value, note) in enumerate(zip(values, notes, strict=True)):
        ref = f"{kind}{i+1}"
        parts[ref] = dict(value=value, MPN=mpns[i] if mpns else "", dnp=False,
                          exclude_from_bom=False, exclude_from_board=False)
        rows[ref] = SimpleNamespace(note=note)
        for pin in (1, 2):
            node = f"node{pin+i if series else pin}"
            nets.setdefault(node, []).append((ref, str(pin)))
    return list(candidates(parts, {tuple(v): k for k, v in nets.items()}, rows))


class Groups(unittest.TestCase):
    def test_scoped_statement_and_page_reference(self):
        for note, named in (("C4, C1, C2, C3\nΣ 4 мкФ", True),
                            ("C1–C4 ∑ 4 мкФ", True), ("C1-C4 Σ4 мкФ", True),
                            ("Л. 3. Сумма 4 мкФ", False), ("Σ 4000 нФ", False)):
            with self.subTest(note=note):
                group = sample(["1u"]*4, [note]*4, kind="C")[0]
                check, = group["total_notes"]
                self.assertEqual(check["result"], "same")
                self.assertEqual(check["named_refs"], ("C1", "C2", "C3", "C4") if named else None)

    def test_explicit_scope_on_mixed_capacitors(self):
        note = "C1, C3\nΣ 3 мкФ"
        groups = sample(["1u", "100n", "2u"], [note, "", note],
                        mpns=["DEMO-A", "DEMO-B", "DEMO-C"], kind="C")
        self.assertEqual([x["mode"] for x in groups], ["parallel", "parallel_named"])
        self.assertEqual(groups[1]["refs"], ["C1", "C3"])
        self.assertEqual([x["total_notes"][0]["result"] for x in groups], ["partial", "same"])
        duplicate = sample(["1u", "100n", "1u"], [note, "", note],
                           mpns=["DEMO-A", "DEMO-B", "DEMO-A"], kind="C")
        self.assertEqual([x["mode"] for x in duplicate], ["parallel", "parallel_subset"])
        self.assertEqual(duplicate[1]["total_notes"][0]["result"], "different")

    def test_bad_position_scope_is_never_an_arithmetic_match(self):
        for scope in ("C1, C7", "C1–C3", "C2—C1", "C1, C1", "R1, R2", "C1-C9999999", "C1–R2"):
            note = f"{scope}\nΣ 2 мкФ"
            group, = sample(["1u"]*2, [note]*2, kind="C")
            self.assertEqual(group["total_notes"][0]["result"], "scope", scope)

    def test_equal_text_on_two_banks_does_not_apply_to_all(self):
        note = "Суммарно 20 мкФ"
        groups = sample(["10u"] * 4 + ["100n"], [note] * 4 + [""], kind="C",
                        mpns=["DEMO-A"]*2 + ["DEMO-B"]*2 + ["DEMO-X"])
        self.assertEqual(len(groups), 3)
        parent, first, second = [g["total_notes"][0] for g in groups]
        self.assertEqual(parent["result"], "partial")
        self.assertEqual(parent["refs"], ["C1", "C2", "C3", "C4"])
        self.assertEqual([x["refs"] for x in (first, second)], [["C1", "C2"], ["C3", "C4"]])
        self.assertEqual([x["result"] for x in (first, second)], ["same", "same"])

    def test_wrong_nominal_on_every_row_and_on_one(self):
        good, bad = "Параллельно 5 Ом", "Параллельно 10 Ом"
        full = sample(["10", "10"], [bad, bad])[0]["total_notes"]
        self.assertEqual(full[0]["result"], "different")
        split = sample(["10", "10"], [good, bad])[0]["total_notes"]
        self.assertEqual([(n["refs"], n["result"]) for n in split],
                         [(["R1"], "partial"), (["R2"], "partial")])

    def test_false_connection_even_if_number_matches(self):
        notes = ["ПАРАЛЛЕЛЬНО: 40 Ом"] * 2
        group = sample(["15", "25"], notes, series=True)[0]
        self.assertEqual(group["total_notes"][0]["result"], "direction")

    def test_reciprocal_and_rounding_use_declared_precision(self):
        with localcontext() as ctx:
            ctx.prec = 4
            for number, result in (("3,33", "rounding"), ("3,330", "different"),
                                   ("3,333333333333333333", "rounding")):
                group = sample(["10"] * 3, [f"Параллельно {number} Ом"] * 3)[0]
                self.assertEqual(group["total_notes"][0]["result"], result)
            group = sample(["12u", "6u"], ["Последовательно 4000 нФ"]*2, kind="C", series=True)[0]
            self.assertEqual(group["total_notes"][0]["result"], "same")

    def test_unknowns_and_zero(self):
        for v, note, expected in (("?", "Суммарно 7 Ом", "unknown"),
                                  ("10", "Суммарно 5 или 2 Ом", "unknown"),
                                  ("10", "Суммарно 5 мкФ", "unknown"),
                                  ("0", "Суммарно 0 Ом", "same")):
            group = sample([v, "10"], [note]*2)[0]
            self.assertEqual(group["total_notes"][0]["result"], expected)
        self.assertFalse(sample(["5"]*2, ["Параллельно двигателю"]*2)[0]["total_notes"])

    def test_explicit_sum_written_once_check_only_named_capacitors(self):
        for scope in ("C1, C2", "C1…C2", "C1...C2", "C1 – C2"):
            for value, result in ((94,"same"), (141,"different")):
                note = f"{scope} Σ {value} нФ"
                main, bank = sample(["47n"]*3, [note, "", ""], kind="C")
                self.assertEqual(main["total_notes"][0]["result"],"partial")
                self.assertEqual(bank["total_notes"][0]["result"],result)
                self.assertEqual(bank["total_notes"][0]["refs"],["C1"])
                self.assertEqual(bank["refs"],["C1","C2"])
        mixed = sample(["10"]*5,["R1…R2, R4, R5 Σ 2,5 Ом"]+[""]*4)
        self.assertEqual(mixed[1]["total_notes"][0]["result"],"same")

    def test_series_subset_must_be_contiguous(self):
        values = ["50","15","10","40"]
        for note, count in (("R2, R3 Σ 25 Ом",2),("R2, R4 Σ 55 Ом",1)):
            groups=sample(values,["",note,"",""],series=True)
            self.assertEqual(len(groups),count)
            if count == 2:
                self.assertEqual(groups[1]["mode"],"series_named")
                self.assertEqual(groups[1]["nodes"],["node2","node4"])
                self.assertEqual(groups[1]["total_notes"][0]["result"],"same")

    def test_no_total_from_repeated_or_unqualified_words(self):
        for text in ("10 Ом или 10 Ом", "до 10 Ом", "10 Ом при настройке", "1–10 Ом", "?"):
            trial, = sample([text, "10"], ["R1, R2 Σ 5 Ом",""])
            self.assertEqual(trial["unknown_refs"],["R1"])
            self.assertEqual(trial["total_notes"][0]["result"],"unknown")

    def test_scoped_row_status_and_witnesses_survive_brief(self):
        with tempfile.TemporaryDirectory() as tmp:
            xml, table = [Path(tmp)/s for s in ("in.xml", "table.csv")]
            components = ''.join(f'<comp ref="C{i}"><value>47n</value>'
                                 '<units><unit><pins><pin num="1"/><pin num="2"/></pins></unit></units></comp>'
                                 for i in (1,2,3))
            nets = ''.join(f'<net name="A{p}" code="{p}">' +
                           ''.join(f'<node ref="C{i}" pin="{p}"/>' for i in (1,2,3)) +
                           '</net>' for p in (1,2))
            xml.write_text(f'<export><components>{components}</components><nets>{nets}</nets></export>',
                           encoding="utf-8")
            def verify(note, *, excluded=None, repeat=False):
                with table.open("w",encoding="utf-8",newline="") as out:
                    csv.writer(out).writerows([HEADER]+[
                        [f"C{i}","47 нФ",1,note if i==1 or (i==2 and repeat) else ""] for i in (1,2,3)])
                return brief(review(xml,table=table,expected_dnp=excluded))
            valid=verify("C1, C2 Σ 94 нФ")
            self.assertFalse(valid["review"])
            self.assertEqual(valid["total_checks"][0]["result"],"same")
            invalid=verify("C1…C2 Σ 141 нФ",repeat=True)
            problem,=invalid["review"]
            self.assertEqual((problem["code"],problem["refs"],problem["expected_si"]),
                             ("total_mismatch",["C1","C2"],"9.4E-8"))
            self.assertEqual([x["result"] for x in invalid["total_checks"]], ["different"]*2)
            for scope in ("C2,C3", "C1-C2,C2", "C1-C3,C4…C4", "C2–C1", "C1–C999999", "R1, R2"):
                self.assertEqual(verify(f"{scope} Σ 94 нФ")["review"][0]["code"],"total_scope")
            self.assertEqual(verify("C1,C9 Σ 94 нФ")["review"][0]["absent"],["C9"])
            self.assertEqual(verify("C1,C2 Σ 94 нФ",excluded=["C2"])["review"][0]["excluded"],["C2"])
            self.assertEqual(verify("C1,C2 Последовательно 94 нФ")["review"][0]["reason"],"direction")
            self.assertEqual(verify("Σ 94 нФ")["review"][0]["reason"],"partial")
            self.assertEqual(verify("C1,C2 Σ 94 Ом")["review"][0]["reason"],"unknown")

    def test_issue_and_repeat_check_group_witnesses(self):
        import json
        import issuecad
        from listdata import Item
        parts = {f"C{i}":dict(value="47n",mpn="",dnp="no",in_bom="yes",on_board="yes")
                 for i in (1,2,3)}
        netlist = dict(contacts=[dict(reference=ref,pin=pin,net="line"+pin)
                                 for ref in parts for pin in ("1","2")],discrepancies=[])
        items = [Item("C",i,i,"47 нФ","C1, C2 Σ 141 нФ" if i==1 else "","") for i in (1,2,3)]
        data = dict(parts=parts,bom_rows={})
        trial = issuecad.group_review(data,netlist,items)
        self.assertEqual(trial,json.loads(json.dumps(trial)))
        level, code, location, message = next(issuecad.group_findings(trial))
        self.assertEqual((level,code,location),("review","total_mismatch","C1, C2 · ПЭ3"))
        self.assertIn("94 нФ",message)
        original = items[0]
        items[0] = Item("C",1,1,"47 нФ","C1, C2 Σ 94 нФ","")
        items[-1] = Item("C",3,3,"47 нФ","C2, C3 Σ 94 нФ","")
        overlap = issuecad.group_review(data,netlist,items)
        self.assertEqual([x["result"] for x in overlap["total_checks"]], ["same", "same"])
        warning, = issuecad.group_findings(overlap)
        self.assertEqual(warning[1:3], ("total_overlap","C2 · ПЭ3"))
        self.assertIn("C1, C2 / C2, C3", warning[-1])
        items[0] = original
        items[-1] = Item("C",3,3,"47 нФ","","")
        data["bom_rows"]["C2"] = dict(dnp="yes")
        omitted = issuecad.group_review(data,netlist,items)
        self.assertEqual(omitted["review"][0]["excluded"],["C2"])
        self.assertEqual(omitted,json.loads(json.dumps(omitted)))
        netlist["discrepancies"].append("C1")
        unchecked = issuecad.group_review(data,netlist,items)
        self.assertFalse(unchecked["total_checks"])
        self.assertEqual(next(issuecad.group_findings(unchecked))[1],"total_unverified")

    def test_absent_candidate_is_a_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            xml, table = [Path(tmp)/s for s in ("in.xml", "table.csv")]
            xml.write_text("""<export><components><comp ref="R1"><value>47</value>
            <units><unit><pins><pin num="1"/><pin num="2"/></pins></unit></units></comp>
            </components><nets><net name="A" code="1"><node ref="R1" pin="1"/></net>
            <net name="B" code="2"><node ref="R1" pin="2"/></net></nets></export>""", encoding="utf-8")
            with table.open("w", encoding="utf-8-sig", newline="") as out:
                csv.writer(out).writerows([HEADER, ["R1", "Резистор 47 Ом", 1, "Суммарно 94 Ом"]])
            report = brief(review(xml, table=table))
            self.assertFalse(report["conflicts"] or report["candidates_to_review"])
            self.assertEqual([f["code"] for f in report["review"]], ["total_scope"])


if __name__ == "__main__":
    unittest.main()
