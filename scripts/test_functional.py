"""Проверки Э2. Запуск python -B scripts/test_functional.py."""
import json
import operator
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import xml.etree.ElementTree as ET

import functional as e2

EXAMPLE = Path(__file__).resolve().parents[1]/"examples/functional/protection.json"


class FunctionalTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name)
        self.svg, self.pdf = self.root/"out.svg", self.root/"out.pdf"

    def test_scenario(self):
        rows = e2.simulate(self.data)
        self.assertEqual([r[2] for r in rows], [1, 1, 0, 1, 1, 0, 0, 1])
        self.assertEqual([r[4] for r in rows], [0, 1, 0, 1, 0, 0, 0, 1])
        self.data["expected_y"][2] = 1
        with self.assertRaisesRegex(ValueError, "25 мкс"):
            e2.simulate(self.data)

    def test_polarity_and_boundary(self):
        self.data.pop("expected_y")
        self.data["events"] = [[0, 2.49, 1], [20, 2.5, 1], [30, 2.51, 1]]
        for mode, levels in [("above", [0, 0, 1]), ("below", [1, 0, 0])]:
            self.data["polarity"] = mode
            self.assertEqual([r[4] for r in e2.simulate(self.data)], levels)

    def test_gate_logic(self):
        self.data.pop("expected_y")
        self.data["events"] = [[0, 4, 0], [1, 4, 1], [2, 1, 0], [3, 1, 1]]
        for name, operation in [("and2", operator.and_), ("or2", operator.or_),
                                ("xor2", operator.xor)]:
            for inverted in (False, True):
                key = "xnor2" if name == "xor2" and inverted else "n"*inverted+name
                self.data["gate"] = key
                rows = e2.simulate(self.data)
                self.assertEqual([2*c+x for _, _, c, x, _ in rows], [0, 1, 2, 3])
                for _, _, c, x, y in rows:
                    self.assertEqual(y, operation(c, x) ^ inverted, key)

    def test_bad_values(self):
        self.data.pop("expected_y")
        for changed in [dict(events=[]), dict(events=[[5, 1, 1]]),
                        dict(events=[[0, 2, 1], [0, 3, 1]]),
                        dict(events=[[0, 2, 1], [80, 5, 0]]),
                        dict(events=[[0, 2, False]]), dict(events=[[0, 5.01, 1]]),
                        dict(events=[[0, float("nan"), 1]]), dict(range_V=float("inf")),
                        dict(threshold_V=0), dict(threshold_V=5), dict(threshold_V=2.345),
                        dict(duration_us=False), dict(gate="other"), dict(polarity="inverted"),
                        dict(expected_y=[1]), dict(typo="x")]:
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                e2.simulate(self.data | changed)
        with self.assertRaisesRegex(ValueError, "Повтор"):
            e2.unique([("code", 1), ("code", 2)])

    def test_bad_sheet(self):
        for changed in [dict(code="ПРИМЕР ПЭ2"), dict(code="Э2"), dict(code="ПРИМЕР Э3"),
                        dict(comparator="DА1"),  # Cyrillic А in a Latin designation
                        dict(logic="DD01"), dict(title="Д"*80), dict(version="1234"),
                        dict(x_role=" "), dict(duration_us=500)]:
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                e2.draw(self.data | changed)

    def test_svg(self):
        e2.build(EXAMPLE, self.svg, draft_osifont=True)
        doc = ET.parse(self.svg)
        group = doc.find('.//*[@id="DA1"]')
        self.assertEqual(group.get("data-symbol"), "comparator")
        self.assertEqual(json.loads(group.get("data-pins-mm"))["INV"], [63, 52])
        self.assertIn("COMP", "".join(group.itertext()))
        self.assertEqual(doc.find('.//*[@id="DD1"]').get("data-symbol"), "and2")
        traces = [doc.find(f'.//*[@id="trace-{key}"]').get("d") for key in "UCXY"]
        self.assertTrue(all(path.count("H") == 8 and path.endswith("H190.0000") for path in traces))
        # Rising edge at 10 us and falling edge at 25 us, seen at exactly the same times as U or X.
        self.assertTrue(traces[3].startswith("M54 208.0000 H71.0000 V201.0000 H96.5000 V208.0000"))
        with self.assertRaises(FileExistsError):
            e2.build(EXAMPLE, self.svg, self.pdf, draft_osifont=True)
        self.assertFalse(self.pdf.exists())

    def test_e3_sections(self):
        a, b = self.root/"a.svg", self.root/"b.svg"
        a.write_text('<svg><g data-eskd="part" data-ref="DA1"/></svg>', encoding="utf-8")
        b.write_text('<svg><g data-eskd="part" data-ref="DD1" data-position="DD1.2"/></svg>',
                     encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "DD1"):
            e2.build(EXAMPLE, self.svg, e3=[a, b], draft_osifont=True)
        self.assertFalse(self.svg.exists())
        self.data["logic"] = "DD1.2"
        e2.check_positions(self.data, [a, b])
        with self.assertRaisesRegex(ValueError, "DA1"):
            e2.check_positions(self.data, [a, a, b])

    def test_export_failure_leaves_no_files(self):
        with patch.object(subprocess, "run", side_effect=FileNotFoundError("inkscape")):
            with self.assertRaisesRegex(FileNotFoundError, "inkscape"):
                e2.build(EXAMPLE, self.svg, self.pdf, draft_osifont=True)
        self.assertFalse(self.svg.exists() or self.pdf.exists())

    @unittest.skipUnless(shutil.which("inkscape"), "Нет Inkscape")
    def test_pdf(self):
        import pymupdf as fitz
        with patch.dict("os.environ", {"HOME": str(self.root)}):
            e2.build(EXAMPLE, self.svg, self.pdf, draft_osifont=True)
        with fitz.open(self.pdf) as doc:
            self.assertEqual(len(doc), 1)
            text = doc[0].get_text()
            for word in ("COMP", "функциональная", "Временная", "DA1", "DD1", "2,5"):
                self.assertIn(word, text)
            self.assertFalse(doc[0].get_images())


if __name__ == "__main__":
    unittest.main()
