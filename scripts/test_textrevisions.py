"""Edition-specific evidence must survive text searches and PDF-only queries."""
import tempfile
import unittest
from pathlib import Path

import conflicts
import lookup
import norms
import textrevisions as tr


class TextRevisions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs, cls.cards = norms.database()

    def test_scans_and_base_pdf_are_separate(self):
        for clause, png in (("6.8.5", [5]), ("6.16.5", [7]), ("8.9", [3, 7, 8]),
                            ("5.2.4", [1, 2]), ("3.1", [1, 2, 1, 1, 2])):
            result = lookup.search("", only=tr.STANDARD, locator=("clause", clause))
            self.assertEqual(len(result), 1)
            item = result[0]
            self.assertEqual([p["page"] for p in item["revisions"]], png)
            for change in item["revisions"]:
                self.assertNotEqual(item["sha256"], change["sha256"])
                self.assertTrue(change["url"].endswith(f'/{change["page"]-1}.png'))
        self.assertEqual(lookup.search("", only=tr.STANDARD, locator=("clause","6.8.5"))[0]["pages"], [14])

    def test_amendment_only_clause(self):
        item, = lookup.search("", only=tr.STANDARD, locator=("clause","8.13"))
        self.assertEqual(item["pages"], [])
        self.assertEqual(item["rule_pages"], {})
        self.assertEqual(item["revisions"][0]["page"], 8)
        self.assertEqual(item["revisions"][0]["effective"], "2024-03-01")
        self.assertFalse(norms.find(self.cards, tr.STANDARD+", п. 8.13"))

    def test_payload_and_qualifications(self):
        base = self.cards["TD-Table"]
        doc = norms.payload(base, self.docs, {})
        self.assertIn("полужирным", doc["rule"])
        self.assertNotIn("8 мм", doc["rule"])
        self.assertIn("ИУС 2-2024", doc["revisions"][0]["label"])
        self.assertIn("при риске", self.cards["TD-Range"]["rule"].lower())
        self.assertNotIn("revisions", norms.payload(self.cards["TD-NoWrap"], self.docs, {}))
        for code in ("TD-Range","TD-Fields","TD-Approved","TD-Distribution"):
            self.assertIn("rule", dict(conflicts.card_checks(dict(self.cards[code], rule="Всегда"))))
        self.assertEqual(tr.for_clause("ГОСТ Р 2.105-2026", "6.8.5", base["sha256"]), [])
        with self.assertRaises(ValueError):
            tr.for_clause(tr.STANDARD, "6.8.5", "f"*64)

    def test_removed_definition_is_flagged_even_for_an_exact_search(self):
        old = self.cards["TD-Glossary"]
        items = tr.for_clause(tr.STANDARD, "3.1.12", old["sha256"])
        self.assertIn("ИУС 8-2025", items[-1]["label"])
        self.assertEqual(items[-1]["page"], 2)
        self.assertFalse(tr.for_clause(tr.STANDARD, "3.1.13", old["sha256"]))

    def test_amendment_record_is_pinned(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "sources.json"
            target.write_bytes(tr.FILE.read_bytes().replace(b"6.16.5",b"6.16.7"))
            with self.assertRaisesRegex(ValueError, "Изменились источники"):
                tr.index(target)

    def test_title_and_text_rule_continuations(self):
        rows, missing = norms.clause_list(self.cards, tr.STANDARD+", пп. 8.1–8.13")
        self.assertEqual(len(rows), 12)
        self.assertEqual(rows[8]["pages"], "26 27 28")
        self.assertEqual(missing, ["гост р 2.105-2019, п. 8.13"])
        self.assertIn("ЛУ не включай", rows[7]["rule"])
