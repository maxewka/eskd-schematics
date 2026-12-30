"""Drawing and scheme checks use their own document, scope and exact edition."""
import unittest

import conflicts
import conflicts_installation
import lookup
import norms
import normscope


class InstallationRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.cards = norms.database()

    def test_integer_ranges_with_multiple_qualifications_and_missing_sections(self):
        found, missing = norms.clause_list(self.cards, "ГОСТ 2.414-75, пп. 14–17, 15, 19")
        self.assertEqual([r["id"] for r in found], [
            "H-Options", "H-Reverse", "H-Table", "H-Loose", "H-Length", "H-Columns",
            "H-Same", "H-Tags"])
        self.assertEqual(missing, [])
        found, missing = norms.clause_list(self.cards, "пп. 6, 8, 10 ГОСТ 2.414–75")
        self.assertEqual({r["clause"] for r in found}, {"6", "10"})
        self.assertEqual(missing, ["гост 2.414-75, п. 8"])
        self.assertFalse(norms.find(self.cards, "ГОСТ 2.414-68, пп. 14–17"))

    def test_bad_integer_ranges(self):
        for expr in ("16–14", "1–4.2", "0", "03", "14–115", "1–", "1-2, 1–99"):
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                norms.find(self.cards, "ГОСТ 2.414-75, пп. "+expr)

    def test_distinct_origins_for_each_table(self):
        for search, ids in (
                ("ГОСТ 2.414-75, п. 16", {"H-Table", "H-Loose", "H-Length", "H-Columns"}),
                ("ГОСТ 2.413-72, п. 5.9", {"I-Length"}),
                ("ГОСТ 2.702-2011, п. 5.4.23", {"W-NeedTable", "W-OnSheet", "W-A4"})):
            with self.subTest(search=search):
                self.assertEqual({r["id"] for r in norms.find(self.cards, search)}, ids)
        self.assertIn("не указывай", self.cards["I-Length"]["rule"])
        self.assertIn("если она не задана", self.cards["H-Length"]["rule"])

    def test_cable_harness_and_installation_profiles(self):
        for item in ("кабель", "жгут", "провод", "МЭ"):
            names = normscope.selection([item])
            self.assertTrue({"ГОСТ 2.413-72", "ГОСТ 2.414-75", "ГОСТ 2.702-2011"} <= names.keys())
        self.assertIn("ГОСТ Р 2.106-2019", normscope.selection(["МЧ"]))
        self.assertIn("ГОСТ Р 2.610-2019", normscope.selection(["ИМ"]))
        self.assertNotIn("ГОСТ 2.414-75", normscope.selection(["МЧ"]))
        for query, source in {"жгут":"2.414-75", "кабель":"2.414-75", "МЭ":"2.413-72",
                              "монтажный чертёж":"2.109-2023", "ИМ":"2.610-2019"}.items():
            with self.subTest(query=query):
                self.assertTrue(lookup.search(query)[0]["document"].endswith(source))

    def test_decimal_table_and_recommended_annex(self):
        for phrase in ("табл. 4.1", "таблица 4.1"):
            hits=norms.find(self.cards,"ГОСТ Р 2.106-2019, "+phrase)
            self.assertEqual([(h["id"],h["pages"]) for h in hits],[("D-SPMatrix","10 37")])
        self.assertFalse(norms.find(self.cards,"ГОСТ Р 2.106-2019, табл. 4.10"))
        self.assertEqual(norms.find(self.cards,"ГОСТ Р 2.201-2023, п. А.2")[0]["kind"],"~")
        hits,miss=norms.clause_list(self.cards,"ГОСТ Р 2.201–2023, пп. А.1–А.3")
        self.assertEqual([r["id"] for r in hits],["D-ProductName","D-DocName"])
        self.assertEqual(len(miss),1)
        with self.assertRaises(ValueError):
            norms.clause_list(self.cards,"ГОСТ Р 2.201–2023, пп. А.1–Б.3")

    def test_table_items_and_explicit_gaps(self):
        table="ГОСТ 2.721-74, табл. 6в"
        self.assertEqual({r["clause"] for r in norms.find(self.cards,table)
                          if r["id"].startswith("G-")},
                         {f"табл.6в, п.{n}" for n in range(15,35)})
        self.assertEqual({r["id"] for r in norms.find(self.cards,table+", поз. 6")},
                         {"U-Branch", "U-BranchSingle"})
        for word in ("п.", "позиция", "поз."):
            hit=norms.find(self.cards,table+", "+word+" 29")
            self.assertEqual([h["id"] for h in hit],["G-ShieldAll"])
        self.assertFalse(norms.find(self.cards,table+", п. 2"))
        self.assertFalse(norms.find(self.cards,table+", п. 290"))
        self.assertFalse(norms.find(self.cards,"ГОСТ 2.721-74, табл. 6, п. 29"))
        self.assertFalse(norms.find(self.cards,"ГОСТ 2.721-74, п. 29"))
        result,missing=norms.clause_list(self.cards,table+", пп. 29–35")
        self.assertEqual(len(result),6)
        self.assertEqual(missing,["гост 2.721-74, табл.6в, п. 35"])
        self.assertEqual(norms.find(self.cards,"табл. 6, п. 4 ГОСТ 2.755-87")[0]["id"],"X-Socket")
        self.assertIn("ГОСТ 2.755-87",normscope.selection(["Э5"]))

    def test_general_and_location(self):
        for kind,name,last,pages in (("Э6","5.6",16,{"21","22","23"}),("Э7","5.7",6,{"23","24"})):
            result,missing=norms.clause_list(self.cards,f"ГОСТ 2.702-2011, пп. {name}.1–{name}.{last}")
            self.assertFalse(missing)
            self.assertEqual({row["scope"] for row in result},{kind})
            self.assertEqual({page for row in result for page in row["pages"].split()},pages)
            self.assertIn("ГОСТ 2.702-2011",normscope.selection([kind]))
        self.assertIn("в окружность не вписывай",self.cards["W6-Cable"]["rule"])
        self.assertEqual(self.cards["W6-Omit"]["kind"],"+")

    def test_page_and_force_drift(self):
        seen = set()
        for code, spec, digest, pages, scope in conflicts_installation.checks():
            with self.subTest(card=code):
                self.assertNotIn(code, seen)
                seen.add(code)
                base = self.cards[code]
                self.assertEqual(digest, base["sha256"])
                self.assertEqual([], list(conflicts.card_checks(base)))
                for field, value in (("kind", ">" if spec[-1] != ">" else "!"),
                                     ("scope", "Э0"), ("pages", "97"), ("clause", "мимо")):
                    changed = dict(base, **{field:value})
                    self.assertIn(field, dict(conflicts.card_checks(changed)))
                if code in conflicts_installation.QUALIFIERS:
                    changed = dict(base, rule="Укажи без оговорок.")
                    self.assertIn("rule", dict(conflicts.card_checks(changed)))
        self.assertTrue(set(conflicts_installation.QUALIFIERS) <= seen)

    def test_allowance_cannot_become_duty(self):
        for code in ("H-LifeSize", "H-Reverse", "W-EndAddress", "I-Jump", "I-Axon"):
            changed = dict(self.cards[code], rule=self.cards[code]["rule"]+" Это обязательно.")
            self.assertIn("rule", dict(conflicts.card_checks(changed)))
