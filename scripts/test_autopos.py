"""Regression cases for opt-in Circuit position labels."""
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from circuit import Circuit, catalog, example


@unittest.skipUnless(shutil.which("inkscape"), "Нужен Inkscape")
class PositionTests(unittest.TestCase):
    def setUp(self):
        self.sheet = Circuit("A4")
        self.lib = catalog()

    def add(self, ref="R1", x=75, y=100, **kw):
        self.sheet.place(self.lib["r"], ref, x, y, {"A":"1", "B":"2"}, **kw)

    def test_existing_rc(self):
        sheet = example()
        sheet.data = [e for e in sheet.data if not e.endswith((">R1</text>", ">C1</text>"))]
        before = sheet.data.copy()
        result = sheet.auto_positions(["R1", "C1"])
        self.assertEqual(result["R1"][2], "above")
        self.assertEqual(result["C1"][2], "right")
        self.assertEqual(before, sheet.data[:-2])
        with TemporaryDirectory() as tmp:
            sheet.checked_write(Path(tmp)/"out.svg", Path(__file__).resolve().parents[1]/"examples/rc-pins.csv")

    def test_blocked_above(self):
        self.add(shown="R56")
        self.sheet.wire((75, 96), (75, 72))
        self.assertEqual(self.sheet.auto_positions(["R1"])["R1"][2], "right")
        self.assertIn(">R56</text>", self.sheet.data[-1])
        with self.assertRaises(ValueError):
            self.sheet.auto_positions(["R1"])

    def test_no_partial_edits(self):
        self.add()
        self.add("R2", 188, 10)
        before = self.sheet.data.copy()
        with self.assertRaisesRegex(ValueError, "R2"):
            self.sheet.auto_positions(["R1", "R2"])
        self.assertEqual(before, self.sheet.data)

    def test_stamp(self):
        self.add(x=170, y=233, angle=90)
        self.sheet.frame("ПРИМЕР Э3", "Пример", 1, 1)
        self.sheet.wire((170, 221), (170, 180))
        self.sheet.box(175, 210, 26, 26)
        with self.assertRaises(ValueError):
            self.sheet.auto_positions(["R1"])

    def test_neighbours(self):
        self.add(x=75, y=100)
        self.add("R2", x=75, y=110)
        results = self.sheet.auto_positions(["R1", "R2"])
        self.assertNotEqual(results["R1"][:2], results["R2"][:2])

    def test_reject_ambiguous_request(self):
        self.add()
        for bad in ([], ["R1", "R1"], "R1", ["X1"]):
            with self.assertRaises(ValueError):
                self.sheet.auto_positions(bad)

    def test_connector_already_marked(self):
        self.sheet.terminal("XS1", [("1", "ВХ"), ("2", "Общ.")], 57, 110)
        with self.assertRaises(ValueError):
            self.sheet.auto_positions(["XS1"])


if __name__ == "__main__":
    unittest.main()
