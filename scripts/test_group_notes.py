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
