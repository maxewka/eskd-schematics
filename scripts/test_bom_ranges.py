"""Synthetic reference groups and range regression tests for board BOM readers."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from projectaudit import audit, bom_rows
from test_projectaudit import schematic, symbol


class BomRangeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bom = Path(tmp.name) / "parts.csv"

    def read(self, text, **opts):
        self.bom.write_text(text, encoding="utf-8-sig")
        return bom_rows(self.bom, **opts)

    def test_explicit_ranges_and_singles(self):
        table, cols = self.read('Reference,Quantity,MPN\n"R1–R3, R5",4,"Part, A"\n'
                                '"C2...C4; C9",4,B\nR11-R13,3,C\nU1…U4,4,D\n')
        self.assertEqual(list(table), "R1 R2 R3 R5 C2 C3 C4 C9 R11 R12 R13 U1 U2 U3 U4".split())
        self.assertEqual(cols, ["reference", "quantity", "mpn"])
        self.assertEqual(table["R2"], dict(quantity=4, mpn="Part, A", line=2, group_size=4))
        self.assertIs(table["R1"], table["R5"])
        self.assertEqual(table["U3"]["line"], 5)

    def test_quotes_nbsp_newlines_and_semicolon_header(self):
        table, _ = self.read('Designator;Comment;"A, B, C, D"\n'
                             '"DA1\u00a0—\u202fDA2;\nDA4 ... DA6";"A;B ""C""";x\n', comment_mpn=True)
        self.assertEqual(list(table), ["DA1", "DA2", "DA4", "DA5", "DA6"])
        self.assertEqual(table["DA2"]["line"], 3)
        self.assertEqual(table["DA5"]["mpn"], 'A;B "C"')

    def test_plain_rows_and_tab_separation(self):
        table, _ = self.read('Обозначения\tКоличество на плату\n"R0 R01, R1; XX_13"\t4\n'
                             '"q_1\t– q_2"\t2\n')
        self.assertEqual(list(table), ["R0", "R01", "R1", "XX_13", "q_1", "q_2"])
        self.assertEqual(table["R0"]["group_size"], 4)
        self.assertEqual(table["q_1"]["group_size"], 2)

    def test_consistent_leading_zeros_and_decimal_boundary(self):
        table, _ = self.read("References,Qty\nR008-R011,4\nC9-C11,3\nX09-X10,2")
        self.assertEqual(list(table), "R008 R009 R010 R011 C9 C10 C11 X09 X10".split())

    def test_reject_ambiguous_shape_or_overlap(self):
        for text in ("R1-2", "R1...", "R1-R1", "R3-R2", "R2–C4", "R1-r2", "R1-R2-R3", "R1..R3",
                     "R1–R03", "C001-C3", "U08-U100", "R1–R3,R2", "R1–R3 R3–R4", "R2 R1–R3",
                     "R1–R3;R2–R4", "R1--R2", "R1,–R2", "R1–R10001", "R1–R" + "9" * 150):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "строка 2"):
                self.read(f'Reference,Qty\n"{text}",2\n')
        with self.assertRaisesRegex(ValueError, "строка 3"):
            self.read("Reference,Qty\nR1...R4,4\nR3–R5,3\n")

    def test_limit_applies_to_ranges_across_rows_only(self):
        with patch("projectaudit.MAX_EXPANDED_REFS", 3):
            with self.assertRaisesRegex(ValueError, "строка 3"):
                self.read("Reference,Qty\nR1–R2,2\nR3–R4,2\n")
            rows, _ = self.read('Reference,Qty\n"R1,R2,R3,R4",4\nR5–R7,3\n')
            self.assertEqual(len(rows), 7)

    def test_quantity_conflict_after_expansion_and_dnp_zero(self):
        root = self.bom.with_suffix(".kicad_sch")
        root.write_text(schematic(symbol("R1") + symbol("R2") + symbol("R3")), encoding="utf-8")
        self.read("Reference,Qty\nR1–R3,2\n")
        report = audit(root, bom=self.bom)
        self.assertEqual(report["summary"]["bom_refs"], 3)
        quantity, = [v for v in report["issues"] if v["code"] == "quantity"]
        self.assertEqual(quantity["refs"], ["R1", "R2", "R3"])
        self.read("Reference,Qty,DNP\nR1–R3,0,DNP\n")
        codes = {v["code"] for v in audit(root, bom=self.bom)["issues"]}
        self.assertIn("dnp_zero", codes)
        self.assertNotIn("quantity", codes)


if __name__ == "__main__":
    unittest.main()
