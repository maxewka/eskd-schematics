"""Keep document numbers, parts, qualifiers and clause ranges separate."""
import unittest

import norms


class StandardLocation(unittest.TestCase):
    def test_registry_designations_are_parseable_as_written(self):
        for designation in norms.database()[0]:
            with self.subTest(designation=designation):
                token = norms.STANDARD.fullmatch(norms.norm(designation))
                self.assertIsNotNone(token)
                self.assertTrue(token["year"])
                self.assertTrue(norms.matches_edition(token, designation))

    def test_part_numbers_prefixes_and_year(self):
        entries = (
            "ГОСТ 23586-96", "ГОСТ Р 53429-2009", "ГОСТ IEC 61000-4-3-2016",
            "ГОСТ IEC 61000-4-3-2026", "ГОСТ Р МЭК 61191-2-2017",
            "ГОСТ 12.2.007.0-75", "ГОСТ Р 12.1.038-2024", "ГОСТ 2.109-73",
            "ГОСТ Р 2.109-2023", "ГОСТ 7.32-2017",
        )
        rows = {k:dict(id=k,standard=k,clause="7.32") for k in entries}
        def find(query):
            return {r['standard'] for r in norms.find(rows,query)}
        for key in entries:
            self.assertEqual(find(key+", п. 7.32"),{key})
            self.assertEqual(find("п. 7.32 "+key),{key})
        self.assertEqual(find("п. 7.32"), set(entries))
        self.assertEqual(find("23586–96, п. 7.32"),{entries[0]})
        self.assertEqual(find("IEC 61000-4-3, п. 7.32"),set(entries[2:4]))
        for bad in ("ГОСТ 53429-2009","ГОСТ Р 23586-96","ГОСТ Р IEC 61000-4-3-2016",
                    "ГОСТ 2.109-2023","ГОСТ IEC 61000-4-3-2017", "ГОСТ 7.32-2018"):
            self.assertFalse(find(bad+", п. 7.32"))

    def test_short_end_of_range_cannot_replace_the_actual_designation(self):
        _, cards=norms.search_database()
        query="пп. 5.3.27–29"
        for variant in (query,query+" ГОСТ 2.702-2011","ГОСТ 2.702-2011, "+query):
            hits,missing=norms.clause_list(cards,variant)
            self.assertFalse(missing)
            self.assertEqual({h["clause"] for h in hits},{"5.3.27","5.3.28","5.3.29"})
