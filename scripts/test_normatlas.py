"""Adversarial checks on the distinction between discovery and reviewed rules."""
import csv
import hashlib
import io
import json
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import atlasdata as data
import normatlas as atlas


class AtlasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.atlas = data.load()

    def select(self, **filters):
        return atlas.select(self.atlas, **filters)

    def test_exact_editions_and_distinct_boundaries(self):
        title = self.select(scope="eskd")
        prefix = self.select(scope="series")
        self.assertEqual(len(title), 168)
        self.assertEqual(len(prefix), 177)
        self.assertEqual(len(self.select(scope="schemes")), 66)
        self.assertFalse([r.name for r in title if not r.basis])
        accepted = self.select(scope="eskd", status="future")
        self.assertEqual(len(accepted), 31)
        self.assertEqual({r.effective for r in accepted}, {"2027-10-01"})
        self.assertTrue(all(row.official["note"] == "с правом досрочного применения" for row in accepted))
        self.assertIn("ГОСТ 2.116-84", {x.name for x in prefix} - {x.name for x in title})
        self.assertEqual(len(self.select(scope="series", status="history")), 74)
        self.assertEqual(self.atlas.audit()["conflicts"], [])
        self.assertIn("ГОСТ 2.706-71", self.atlas.audit()["unconfirmed"])

    def test_deduplicate_both_across_and_within_sections(self):
        by_group = self.select(oks=["29", "31"])
        self.assertEqual(len(by_group), 3163)
        self.assertEqual(len(self.select(scope="electronics", include_pnst=True)), 3176)
        self.assertEqual(len({r.name for r in by_group}), len(by_group))
        self.assertEqual(len(self.select(oks=["31.180", "31", "31.180"])), 1256)
        self.assertEqual(len(self.select(oks=["33.100"])), 253)
        self.assertEqual(len(self.select(oks=["29.200"])), 60)
        self.assertEqual(set(x.name for x in by_group), set(x.name for x in self.select(scope="electronics")))
        self.assertEqual(atlas.count(by_group)["total"], 3163)
        table = {r["code"]: r for r in atlas.matrix(self.atlas, by_group)}
        self.assertEqual(table["29"]["total"] + table["31"]["total"] - table["Итого"]["total"], 90)
        self.assertTrue(all(x.status in data.CURRENT and not x.preliminary for x in by_group))
        with self.assertRaises(ValueError):
            self.select(oks=["31.18"])
        with self.assertRaises(ValueError):
            self.select(oks=["00"])

    def test_match_keeps_the_year_part_and_prefix(self):
        def hit(s):
            return {r.name for r in self.select(standard=s, status="all")}
        self.assertEqual(hit("  ГОСТ Р 2.301–2026 "), {"ГОСТ Р 2.301-2026"})
        self.assertIn("ГОСТ 2.301-68", hit("2.301"))
        self.assertNotIn("ГОСТ Р 2.301-2026", hit("ГОСТ 2.301"))
        self.assertNotIn("ГОСТ 2.301-68", hit("ГОСТ Р 2.301-68"))
        self.assertFalse(hit("2.301-6"))
        self.assertEqual(hit("IEC 61010-1-2014"), set())
        self.assertEqual(hit("61010-1-2014"), {"ГОСТ IEC 61010-1-2014"})
        self.assertNotIn("ГОСТ IEC 61010-2-030-2023", hit("61010-1"))
        self.assertTrue(self.select(query="ПрЕоБРаЗовАтЕЛ ЭЛЕКТРОЭНЕРГ", oks=["29.200"]))
        self.assertEqual(self.select(standard="ГОСТ Р 2.301-2026"), [])

    def test_links_do_not_imply_review_or_a_government_card(self):
        r = self.atlas.entries
        unknown = r["ГОСТ 2.706-71"]
        self.assertEqual(unknown.status, data.UNKNOWN)
        self.assertFalse(unknown.official)
        self.assertTrue(unknown.basis)
        fallback = r["ГОСТ 2.611-2011"]
        self.assertFalse(fallback.official)
        self.assertEqual(fallback.status, "Действует")
        self.assertIn("Указание по РФ в карточке института", atlas.describe(fallback))
        printed = r["ГОСТ Р 2.109-2023"]
        self.assertTrue(printed.printed)
        self.assertFalse(printed.rules)
        indexed = r["ГОСТ 2.728-74"]
        self.assertIn("c_el", indexed.symbols)
        self.assertTrue(indexed.rules)
        for x in self.select(level="gap"):
            self.assertFalse(x.basis or x.rules or x.symbols or x.printed)
        discord = data.Entry("ГОСТ 2.000-00", "Условный документ", "Действует",
                             official={"status":"Принят"})
        self.assertEqual(discord.status, data.DISPUTED)
        self.assertNotIn(discord.status, atlas.STATES["active"])

    def test_two_current_editions_do_not_imply_supersession(self):
        hits = self.select(standard="ГОСТ Р МЭК 61191-3", level="parallel")
        self.assertEqual(len(hits), 2)
        first, other = hits
        self.assertEqual(first.parallel, (other.name,))
        self.assertEqual(other.parallel, (first.name,))
        self.assertNotIn("ГОСТ Р МЭК 61191-4-2019", first.parallel)
        self.assertIn("Проверь основание", atlas.describe(first))
        self.assertNotIn("Заменяющий документ", atlas.describe(other))
        self.assertFalse(self.select(standard="ГОСТ Р 2.301-2026", status="future", level="parallel"))

    def test_scoped_checklist_preserves_questions_and_edition_boundaries(self):
        every = self.atlas.audit()
        self.assertGreaterEqual(every["profiles"], 21)
        self.assertGreaterEqual(every["questions"], 102)
        self.assertGreaterEqual(every["selected"], 204)
        groups = ["lab", "emc", "lab"]
        rows = self.select(profiles=groups)
        self.assertEqual(len([r for r in rows if r.name == "ГОСТ Р МЭК 61326-1-2014"]), 1)
        answers = atlas.route(self.atlas, groups, rows)
        self.assertEqual([x["key"] for x in answers], ["lab", "emc"])
        self.assertIn("IEC 61010-2-030-2023", atlas.guidance(answers))
        planned = self.select(profiles=["machine"], status="future")
        self.assertIn("ГОСТ IEC 61800-5-1-2019", {r.name for r in planned})
        early = self.atlas.entries["ГОСТ IEC 61800-5-1-2019"]
        self.assertEqual(early.effective, "2027-01-01")
        self.assertNotIn(early, self.select(profiles=["machine"]))
        self.assertIn("Часть оснований вне фильтра", atlas.guidance(answers))
        power = self.select(profiles=["power"], status="all")
        self.assertIn("исключены блоки", atlas.guidance(atlas.route(self.atlas, ["power"], power)))
        self.assertEqual(self.atlas.entries["ГОСТ Р 21.101-2020"].status, "Заменен")
        self.assertEqual(self.atlas.entries["ГОСТ Р 21.101-2026"].status, "Действует")
        with self.assertRaises(ValueError):
            self.select(profiles=["unknown"])

    def test_route_corruption(self):
        import shutil
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ["topics.csv", "subjects.csv", "routes.csv"]:
                shutil.copyfile(data.BASE / name, root / name)
            path = root / "routes.csv"
            original = path.read_text(encoding="utf-8")
            for label in ("ГОСТ 2.702-1999", "ГОСТ 2.701-2008", "ГОСТ 2.702-2011|ГОСТ 2.702-2011"):
                with self.subTest(label=label), self.assertRaisesRegex(ValueError, "редакция или повтор"):
                    path.write_text(original.replace("ГОСТ 2.702-2011", label, 1), encoding="utf-8")
                    copy = data.Atlas(self.atlas.snapshot, self.atlas.groups, self.atlas.entries)
                    data.add_routes(copy, root)

    def test_no_network_and_stable_summary_when_limited(self):
        def cli(*args):
            out, errors = io.StringIO(), io.StringIO()
            with (redirect_stdout(out), redirect_stderr(errors), patch.object(data, "load", return_value=self.atlas),
                  patch("socket.socket.connect", side_effect=AssertionError("network"))):
                code = atlas.main(["--json", *args])
            return code, json.loads(out.getvalue()) if code != 2 else errors.getvalue()
        code, result = cli("--oks", "31.180", "--limit", "3")
        self.assertEqual((code, len(result["results"]), result["summary"]["total"]), (0, 3, 88))
        code, result = cli("--standard", "2.301")
        self.assertIn("Принят", result["states"])
        self.assertEqual(cli("--standard", "ГОСТ Р 2.301-68")[0], 1)
        self.assertEqual(cli("--oks", "31.180x")[0], 2)
        self.assertEqual(cli("--audit")[0], 0)
        self.assertEqual(cli("--groups")[1]["31.180"]["count"], 95)

    def test_copy_integrity_and_recount(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for path in ["groups.csv", "editions.csv", "snapshot.json"]:
                (root / path).write_bytes((data.BASE / path).read_bytes())
            grouped = root / "groups.csv"
            text = grouped.read_text(encoding="utf-8").replace(",95,", ",94,", 1)
            grouped.write_bytes(text.encode("utf-8"))
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                data.read_index(root)
            tag = root / "snapshot.json"
            meta = json.loads(tag.read_bytes())
            meta["hashes"]["groups.csv"] = hashlib.sha256(grouped.read_bytes()).hexdigest()
            tag.write_text(json.dumps(meta))
            with self.assertRaisesRegex(ValueError, "итоги групп"):
                data.read_index(root)

    def test_reject_unsafe_page_and_duplicate_edition(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            g = root / "groups.csv"
            g.write_bytes((data.BASE / g.name).read_bytes())
            path = root / "editions.csv"
            data_lines = (data.BASE / path.name).read_bytes().splitlines(keepends=True)
            meta = json.loads((data.BASE / "snapshot.json").read_bytes())
            for key, value in (("page", "../outside"), ("series", "2"), ("title", "=42"),
                               ("status", "неизвестен"), ("oks", "31.180 31.180"), ("page", "")):
                row = next(csv.reader([data_lines[1].decode("utf-8")]))
                row[data.COLUMNS[path.name].index(key)] = value
                stream = io.StringIO()
                csv.writer(stream, lineterminator="\n").writerow(row)
                path.write_bytes(data_lines[0] + stream.getvalue().encode("utf-8") + data_lines[1])
                meta["hashes"][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
                (root / "snapshot.json").write_text(json.dumps(meta))
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, "строка 2"):
                    data.read_index(root)
            path.write_bytes(data_lines[0] + data_lines[1] * 2)
            meta["hashes"][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
            (root / "snapshot.json").write_text(json.dumps(meta))
            with self.assertRaisesRegex(ValueError, "строка 3"):
                data.read_index(root)
