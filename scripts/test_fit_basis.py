"""Independent expectations for a flat variant. Names and counts are separate tests."""
import csv
from pathlib import Path
import tempfile
import unittest

from listdata import HEADER
from pe3review import review, brief


class FitBasis(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.xml = self.root / "source.xml"
        self.csv = self.root / "list.csv"
        self.xml.write_text("""<export><components>
        <comp ref="X1"><value>DEMO-A</value><fields><field name="MPN">DEMO-A</field></fields>
        <units><unit><pins><pin num="1"/></pins></unit></units></comp>
        <comp ref="X2"><value>DEMO-B</value><property name="dnp"/>
        <fields><field name="MPN">DEMO-B</field></fields>
        <units><unit><pins><pin num="1"/></pins></unit></units></comp>
        </components><nets><net name="IN" code="1">
        <node ref="X1" pin="1"/><node ref="X2" pin="1"/>
        </net></nets></export>""", encoding="utf-8")

    def read(self, n=1, names=("DEMO-A", "DEMO-B"), **kw):
        with self.csv.open("w", encoding="utf-8", newline="") as f:
            csv.writer(f).writerows([HEADER, ["XP1", names[0], 1, ""], ["XP2", names[1], n, "Не устанавливать"]])
        return brief(review(self.xml, aliases={"X1": "XP1", "X2": "XP2"}, table=self.csv, **kw))

    def test_explicit_convention_and_default(self):
        self.assertEqual(self.read()["conflicts"], [])
        good = self.read(quantity_basis="positions", expected_dnp=["XP2"])
        self.assertFalse(good["conflicts"])
        self.assertEqual((good["quantity_column"], good["fit_check"]["non_dnp"]), (2, 1))
        self.assertEqual(good["fit_check"]["checked_rows"], 2)
        for basis, n in (("mounted", 1), ("positions", 0)):
            with self.subTest(basis=basis):
                bad, = self.read(n, quantity_basis=basis)["conflicts"]
                self.assertEqual((bad["code"], bad["ref"], bad["expected"]), ("quantity_basis", "XP2", 1 - n))
        self.assertFalse(self.read(0, quantity_basis="mounted")["conflicts"])

    def test_same_count_different_excluded_position(self):
        r = self.read(0, quantity_basis="mounted", expected_dnp=["XP1"])
        self.assertEqual(r["assessment"]["result"], "conflict")
        self.assertEqual(r["assessment"]["conflicts"], len(r["conflicts"]))
        self.assertTrue(r["assessment"]["dnp_against_order"])
        self.assertIsNone(r["assessment"]["source_differences"])
        self.assertEqual(r["fit_check"]["expected_column"], r["quantity_column"])
        for code in ("order_dnp", "quantity_basis"):
            self.assertEqual({i["ref"] for i in r["conflicts"] if i["code"] == code}, {"XP1", "XP2"})
        self.assertEqual(self.read(expected_dnp=[])["conflicts"][0]["ref"], "XP2")

    def test_quantity_sum_kept_separate_from_non_dnp_counts(self):
        unknown = self.read()["assessment"]
        self.assertEqual(unknown["quantity_column"], 2)
        self.assertEqual(unknown["non_dnp_by_source"], dict(schematic=None, xml=1, order=None))
        order = self.read(quantity_basis="mounted", expected_dnp=[])["assessment"]
        self.assertEqual(order["non_dnp_by_source"], dict(schematic=None, xml=1, order=2))
        self.assertEqual(order["quantity_column"], 2)
        self.assertIsNone(review(self.xml)["assessment"]["quantity_column"])

    def test_list_and_export_can_be_stale_together(self):
        source = self.root / "source.kicad_sch"
        cad = '''(kicad_sch (uuid sch) (sheet_instances (path "/" (page "1")))
        (title_block (rev "B"))
        (symbol (property "Reference" "X1") (property "Print" "XP1" (at 14 26 0))
          (property "MPN" "DEMO-A") (property "Value" "DEMO-A") (pin "1")
          (in_bom yes) (on_board yes) (dnp no) (uuid a))
        (symbol (property "Reference" "X2") (property "Print" "XP2" (at 60 24 0))
          (property "MPN" "DEMO-B") (property "Value" "DEMO-B") (pin "1")
          (in_bom yes) (on_board yes) (dnp yes) (uuid b)))'''
        source.write_text(cad, encoding="utf-8")
        x = self.xml.read_text(encoding="utf-8").replace("<export>", """<export>
        <design><source>source.kicad_sch</source><sheet number="1" tstamps="/">
        <title_block><rev>B</rev></title_block></sheet></design>""")
        for ref, uid in (("X1", "a"), ("X2", "b")):
            tag = f'<comp ref="{ref}">'
            x = x.replace(tag, tag + f'<sheetpath tstamps="/"/><tstamps>{uid}</tstamps>')
        self.xml.write_text(x, encoding="utf-8")
        def verify():
            return self.read(0, quantity_basis="mounted", root=source, position_field="Print")
        good = verify()
        self.assertEqual(good["source_check"], {"positions": 2, "differences": 0})
        self.assertEqual(good["assessment"]["result"], "no_findings")
        self.assertEqual(good["assessment"]["source_differences"], 0)
        self.assertFalse(good["review"] or good["conflicts"])
        source.write_text(cad.replace("(dnp yes)", "(dnp no)").replace(
            '"MPN" "DEMO-A"', '"MPN" "DEMO-A-1"'), encoding="utf-8")
        stale = review(self.xml, aliases={"X1": "XP1", "X2": "XP2"}, table=self.csv,
                       quantity_basis="mounted", root=source, position_field="Print")
        self.assertEqual(next(iter(stale)), "assessment")
        self.assertFalse(stale["conflicts"])
        self.assertEqual(stale["assessment"]["result"], "source_mismatch")
        self.assertEqual(stale["assessment"]["source_differences"], 2)
        self.assertEqual(brief(stale)["assessment"], stale["assessment"])
        self.assertEqual(stale["assessment"]["non_dnp_by_source"], dict(schematic=2, xml=1, order=None))
        rows = stale["review"]
        self.assertEqual({(item["code"], item["ref"], item["field"]) for item in rows},
                         {("source_xml", "XP2", "dnp"), ("source_xml", "XP1", "MPN")})
        source.write_text(cad.replace("(dnp yes)", ""), encoding="utf-8")
        self.assertIsNone(verify()["assessment"]["non_dnp_by_source"]["schematic"])
        source.write_text(cad.replace('(rev "B")', '(rev "C")'), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Ревизия"):
            verify()

    def test_guardrails(self):
        for bad in (["X2"], ["XP2", "XP2"], ["XP1–XP2"], "XP2"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.read(expected_dnp=bad)
        with self.assertRaises(ValueError):
            review(self.xml, quantity_basis="mounted")
        with self.assertRaises(ValueError):
            review(self.xml, require_mpn=True)
        with self.assertRaises(ValueError):
            review(self.xml, check_list_order=True)

    def test_input_order_before_implicit_sorting(self):
        def verify(first, second, check=True):
            with self.csv.open("w", encoding="utf-8", newline="") as out:
                csv.writer(out).writerows([["Зона", *HEADER], ["1B", first, "DEMO-A", 1, ""], [],
                                            ["2A", second, "DEMO-B", 0, "Не устанавливать"]])
            return brief(review(self.xml, aliases={"X1":first, "X2":second}, table=self.csv,
                                check_list_order=check))
        for pair in (("X2", "X10"), ("C1","L1"), ("R1", "RP1")):
            self.assertFalse(verify(*pair)["input_order"]["inversions"])
        for pair in (("X10", "X2"), ("R1", "L1"), ("XS1", "XP1")):
            with self.subTest(pair=pair):
                result = verify(*pair)
                self.assertEqual(result["input_order"]["inversions"],
                    [dict(previous=pair[0], ref=pair[1], previous_line_end=2, line_end=4)])
                self.assertEqual(result["assessment"]["result"], "review")
                self.assertTrue(result["assessment"]["order_required"])
                self.assertIn("list_order", [r["code"] for r in result["review"]])
                raw = verify(*pair, check=False)
                self.assertNotIn("list_order", [r["code"] for r in raw["review"]])
                self.assertEqual(result["input_order"]["inversions"], raw["input_order"]["inversions"])

    def test_reciprocal_order_code_conflict(self):
        normal = self.read(require_mpn=True)["mpn_check"]
        self.assertEqual((normal["known"], normal["name_matches"]), (2, 2))
        swapped = ("DEMO-B", "DEMO-A")
        r = self.read(names=swapped)
        self.assertEqual(r["mpn_check"]["possible_swaps"], [["XP1", "XP2"]])
        self.assertFalse(r["conflicts"])
        bad = self.read(names=swapped, require_mpn=True)
        self.assertEqual([(i["code"], i["ref"]) for i in bad["conflicts"]], [("mpn", "XP1"), ("mpn", "XP2")])
        self.assertFalse(self.read(names=("DEMO-B-01", "DEMO-A"))["mpn_check"]["possible_swaps"])

    def test_no_invented_part_number(self):
        for value in ("", "TBD"):
            self.xml.write_text(self.xml.read_text().replace(">DEMO-B</field>", f">{value}</field>"))
            r = self.read(require_mpn=True)
            self.assertEqual(r["mpn_check"]["without_code"], 1)
            self.assertTrue(any(f["ref"] == "XP2" and f["code"] in ("missing_mpn", "mpn")
                                for f in r["review"]))
            self.xml.write_text(self.xml.read_text().replace(f">{value}</field>", ">DEMO-B</field>"))


if __name__ == "__main__":
    unittest.main()
