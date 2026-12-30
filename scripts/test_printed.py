"""Printed pagination must remain distinct from hashes and page numbers of PDFs."""
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import lookup
import norms
import printed


class PrintedSources(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs, cls.cards = norms.search_database()
        cls.pages = printed.database()
        cls.main = "ГОСТ Р 2.109-2023"

    def test_evidence_for_folders_and_remote_supply(self):
        for part,count in (("8.1",5),("8.2",12),("8.3",5)):
            hits,missing=norms.clause_list(self.cards,f"ГОСТ Р 2.601-2019, пп. {part}.1–{part}.{count}")
            self.assertFalse(missing)
            self.assertEqual(len(hits),count)
        self.assertIn("не более 500 листов",self.cards["ED-500"]["rule"])
        self.assertEqual(self.cards["ED-Folder"]["print_pages"],"13 14")
        self.assertEqual(self.cards["ED-Supply"]["print_pages"],"14 15")
        self.assertTrue(self.cards["ED-500"]["page_sources"]["14"]["source"].endswith("/16.png"))

    def test_operating_documents_register(self):
        found,missing=norms.clause_list(self.cards,"ГОСТ Р 2.610-2019, пп. 15.1–15.5")
        self.assertFalse(missing)
        self.assertEqual(len(found),6)
        self.assertEqual(self.pages["VE-Display"]["kind"],"~")
        self.assertEqual(self.pages["VE-Head"]["kind"],"!")
        hit,=norms.find(self.cards,"ГОСТ Р 2.610-2019, табл. 28")
        self.assertIn("30",hit["page_sources"])
        self.assertTrue(hit["page_sources"]["30"]["source"].endswith("/33.png"))

    def test_exact_lookup_on_every_reviewed_page(self):
        for code, card in self.pages.items():
            name, clause = card["standard"], card["clause"]
            with self.subTest(code=code):
                self.assertIn(card, norms.find(self.cards, name+", "+clause))
                self.assertFalse({"pages", "sha256"} & card.keys())
                locator = ("table", clause[5:]) if clause.startswith("табл.") else ("clause", clause)
                hit, = lookup.search("", name, locator=locator)
                self.assertEqual(hit["pages"], [])
                self.assertEqual(hit["sha256"], "")
                self.assertEqual(hit["print_rule_pages"][code], [int(k) for k in card["page_sources"]])
                for n, stamp in card["page_sources"].items():
                    self.assertEqual(hit["page_sources"][n], stamp)

    def test_all_mounting_clauses_and_continuations(self):
        found, missing = norms.clause_list(self.cards, self.main+", пп. 8.1–8.14")
        self.assertEqual({r["clause"] for r in found}, {f"8.{i}" for i in range(1,15)})
        self.assertFalse(missing)
        self.assertEqual({r["kind"] for r in found if r["clause"]=="8.10"}, {"!", "~", "+"})
        self.assertEqual(self.pages["GC-Lines"]["print_pages"], "23 24")
        self.assertEqual(self.pages["IM-Adjust"]["print_pages"], "10 11")
        self.assertFalse(norms.find(self.cards, "ГОСТ 2.109-73, п. 8.10"))
        self.assertFalse(norms.find(self.cards, "ГОСТ Р 2.610-2026, п. 6.7"))
        self.assertFalse(norms.find(self.cards, "ГОСТ Р 2.109-2023, п. 6.7"))

    def test_scanned_table_and_lettered_variants(self):
        hits=norms.find(self.cards, "ГОСТ 2.739-68, табл. 1, поз. 11")
        self.assertEqual({r["id"] for r in hits},{"U-PhoneDesk","U-PhoneWall"})
        one,=lookup.search("", "2.739-68", locator=("table","1, поз. 11 б)"))
        self.assertEqual(one["print_rule_pages"], {"U-PhoneWall":[2]})
        self.assertTrue(one["page_sources"]["2"]["source"].endswith("/3.png"))
        self.assertEqual(one["pages"], [])
        self.assertFalse(lookup.search("", "2.739-68", locator=("clause","табл.1, п.11б")))
        self.assertFalse(lookup.search("", "2.739-68", locator=("table","1, поз.11в")))
        entry,=lookup.search("", "2.749-84", locator=("table","1, поз.1"))
        self.assertEqual(entry["print_rule_pages"]["U-RailDelay"], [1,2])
        self.assertEqual(self.pages["U-RailDelay"]["scope"], "СЦБ УГО")
        self.assertEqual(self.pages["U-RailAux"]["kind"], ">")

    def test_index_hash_and_urls_cannot_be_substituted(self):
        path=self.root/"printed-sources.json"
        original=path.read_text(encoding="utf-8")
        for field,value in (("sha256","c"*64),("source","https://rags.ru/gosts/Data/123/123/456.png")):
            data=json.loads(original)
            data[self.main]["pages"]["23"][field]=value
            path.write_text(json.dumps(data),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"указатель сканов"):
                printed.sources(self.root)

    def test_do_not_silently_substitute_a_scan_for_a_pdf_or_table(self):
        self.assertFalse(lookup.search("", self.main, copies=True, locator=("clause","8.3")))
        self.assertFalse(lookup.search("", self.main, locator=("figure","8.3")))
        self.assertFalse(lookup.search("", self.main, locator=("clause","8.3"),pdf=Path(__file__)))
        self.assertFalse(lookup.search("", "2.601-2019", locator=("clause","табл.2")))
        row, = lookup.search("", "2.601-2019", locator=("table","2"))
        self.assertEqual(row["print_pages"], [6,7])
        self.assertNotIn("print_review", lookup.search("", "ГОСТ 2.413-72")[0])
        self.assertIsNone(printed.identify(Path(__file__)))

    def test_explicit_report_for_partial_coverage(self):
        run = subprocess.run([sys.executable, "-B", norms.__file__, self.main+", пп. 8.10, 8.15", "--json"],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 1)
        self.assertIn("8.15",run.stderr)
        self.assertEqual({row["id"] for row in json.loads(run.stdout)}, {"MC-List", "MC-Form", "MC-Omit"})
        line = subprocess.check_output([sys.executable, "-B", norms.__file__, self.main+", п. 8.14"], text=True)
        self.assertIn("С. 23 по изданию",line)
        self.assertNotIn("PDF 23",line)

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        for file in ("printed-cards.csv", "printed-sources.json"):
            shutil.copyfile(printed.REF/file, self.root/file)

    def test_unverified_change_of_reference_and_mode_fails(self):
        path = self.root/"printed-cards.csv"
        with path.open(newline="", encoding="utf-8") as file:
            body = list(csv.DictReader(file))
        row = next(r for r in body if r["id"]=="MC-List")
        for key, changed in (("print_pages","22"),("print_pages","888"),("scope","Э3"),
                             ("standard","ГОСТ Р 2.109-2026"),("kind","+"),("clause","8.11")):
            with self.subTest(key=key):
                with path.open("w",newline="",encoding="utf-8") as output:
                    w=csv.DictWriter(output,fieldnames=printed.HEADER)
                    w.writeheader()
                    w.writerows(dict(r, **{key:changed}) if r is row else r for r in body)
                with self.assertRaises(ValueError):
                    printed.database(self.root)

    def test_no_unreviewed_correction_or_reused_placeholder(self):
        path=self.root/"printed-sources.json"
        original=json.loads(path.read_text(encoding="utf-8"))
        record=original[self.main]
        for op in ("correction","hash","link"):
            with self.subTest(op=op):
                altered=json.loads(json.dumps(original))
                current=altered[self.main]
                if op=="correction":
                    current["amendments"]["ИУС 7-2024"]["clauses"].append("8.10")
                elif op=="hash":
                    current["pages"]["23"]["sha256"]=record["pages"]["22"]["sha256"]
                else:
                    current["pages"]["23"]["source"]="file:///not-a-source"
                path.write_text(json.dumps(altered),encoding="utf-8")
                with self.assertRaises(ValueError):
                    printed.database(self.root)

    def test_amended_class_clause_links_and_exact_wording(self):
        name = "ГОСТ Р МЭК 61191-1-2017"
        card, = norms.find(self.cards, name+", п. 4.3")
        hit, = lookup.search("", name, locator=("clause", "4.3"))
        changes = hit["amendment_sources"]
        self.assertEqual(changes,card["amendment_sources"])
        self.assertEqual(changes["ИУС 10-2025"]["source"], "https://rags.ru/gosts/Data/853/85379/0.png")
        self.assertIn("3.2", card["rule"])
        self.assertNotIn("amendment_sources", self.cards["AS-User"])
        path=self.root/"printed-cards.csv"
        initial=path.read_text(encoding="utf-8")
        path.write_text(initial.replace(card["rule"],card["rule"].replace("3.2","3.5")), encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"AS-Class"):
            printed.database(self.root)
