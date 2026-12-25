"""Regression cases for comparing local PCB review reports."""
from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest

import boardreview
import boarddelta

PCB = Path(__file__).resolve().parents[1] / "examples/pcb/board.kicad_pcb"


class Delta(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.old = self.root / "a.json"
        self.new = self.root / "b.json"
        self.out = self.root / "diff"
        self.doc = boardreview.review(PCB, revision="A")
        self.save(self.doc, self.old)

    def save(self, data, path=None):
        (path or self.new).write_text(json.dumps(data), encoding="utf-8")

    def execute(self, *args):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return boarddelta.main([str(self.old), str(self.new), str(self.out), *args])

    def test_duplicates_and_reordering(self):
        item = deepcopy(self.doc["issues"][0])
        self.doc["issues"].reverse()
        self.doc["issues"].append(item)
        self.doc["summary"][item["level"]] += 1
        for n,i in enumerate(self.doc["issues"],1):
            i["number"] = n
        self.save(self.doc)
        d = boarddelta.compare(self.old, self.new)
        self.assertEqual(len(d["added"]), 1)
        self.assertEqual(d["added"][0], item)
        self.assertFalse(d["absent"])
        self.assertIn([1,len(self.doc["issues"])-1], d["matched"])

    def test_scope_and_no_overwrite(self):
        self.doc["checks"][0]["status"] = "нет данных"
        self.save(self.doc)
        self.assertEqual(self.execute("--strict"), 1)
        f = self.out / "delta.json"
        self.assertIn("checks",json.loads(f.read_bytes())["changed_context"])
        data = f.read_bytes()
        self.assertEqual(self.execute(), 2)
        self.assertEqual(f.read_bytes(), data)

    def test_conflicting_vias_and_map(self):
        path = self.root / "via.kicad_pcb"
        uid = "10000000-0000-4000-8000-000000000001"
        path.write_text(PCB.read_text(encoding="utf-8").replace("(via (at", f'(via (uuid "{uid}") (at'),
                        encoding="utf-8")
        doc = boardreview.run(path, self.root / "review")
        self.save(doc)
        i, = [r for r in doc["issues"] if r["code"] == "uuid"]
        self.assertEqual(i["points_mm"], [[125,105]]*2 + [[135,105]]*2)
        self.assertIn("Переход №2",i["location"])
        html = (self.root / "review/review.html").read_text(encoding="utf-8")
        self.assertIn(f'id="pin-{i["number"]}"', html)
        self.assertEqual(self.execute(), 1)
        self.assertIn(i,boarddelta.compare(self.old,self.new)["added"])

    def test_no_false_match_for_changed_coordinates(self):
        self.doc["issues"][0]["points_mm"] = [[2,8]]
        self.save(self.doc)
        d = boarddelta.compare(self.old,self.new)
        self.assertEqual(len(d["added"]), 1)
        self.assertEqual(len(d["absent"]), 1)

    def test_corrupted_summary_and_duplicate_keys(self):
        self.doc["summary"]["conflict"] += 1
        self.save(self.doc)
        self.assertEqual(self.execute(), 2)
        self.new.write_text('{"format":1,"format":2}',encoding="utf-8")
        self.assertEqual(self.execute(), 2)
        self.assertFalse(self.out.exists())

    def test_changed_input_and_rule_coverage(self):
        self.doc["details"]["mount"]["fit"] = {"sha256":"a"*64}
        self.doc["details"]["rules"]["erc"] = dict(ignored_checks=[], included_severities=None,
            kicad_version="10.0.9", coordinate_units="mm", sheets=[])
        self.save(self.doc)
        d = boarddelta.compare(self.old,self.new)
        self.assertEqual(set(d["changed_context"]), {"assembly","rules"})
        self.assertEqual(d["added"], [])
        self.assertEqual(self.execute("--strict"), 1)

    def test_identical(self):
        self.save(self.doc)
        self.assertEqual(self.execute("--strict"), 0)
        self.assertEqual(len(json.loads((self.out/"delta.json").read_bytes())["matched"]),
                         len(self.doc["issues"]))


if __name__ == "__main__":
    unittest.main()
