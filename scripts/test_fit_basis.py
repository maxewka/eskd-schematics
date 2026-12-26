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
        self.assertEqual(r["fit_check"]["expected_column"], r["quantity_column"])
        for code in ("order_dnp", "quantity_basis"):
            self.assertEqual({i["ref"] for i in r["conflicts"] if i["code"] == code}, {"XP1", "XP2"})
        self.assertEqual(self.read(expected_dnp=[])["conflicts"][0]["ref"], "XP2")

    def test_guardrails(self):
        for bad in (["X2"], ["XP2", "XP2"], ["XP1–XP2"], "XP2"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.read(expected_dnp=bad)
        with self.assertRaises(ValueError):
            review(self.xml, quantity_basis="mounted")
        with self.assertRaises(ValueError):
            review(self.xml, require_mpn=True)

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
