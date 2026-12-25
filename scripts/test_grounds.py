import shutil
import tempfile
import unittest
from pathlib import Path

import bundle
import multisheet
from grounds import assess, check, read_profile, read_pins, SIGNS
from symbols import catalog

EXAMPLES = Path(__file__).resolve().parents[1]/"examples"
DEMO = EXAMPLES/"grounds"
HEADER = "Domain,Role,Reference,Pin\n"


class GroundsTests(unittest.TestCase):
    def setUp(self):
        self.pins = read_pins(DEMO/"pins.csv")
        self.rules = read_profile((DEMO/"grounds.csv").read_bytes())
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_signs(self):
        report = assess(DEMO, self.pins)
        self.assertEqual(report["independent_pairs"],6)
        self.assertEqual(report["review"],[])
        self.assertEqual(report["domains"][0]["signs"], {"PRIMARY":None})
        self.assertEqual(report["domains"][2]["signs"], {"PE":"pe"})
        self.assertTrue(set(SIGNS.values()) <= catalog().keys())

    def test_renamed(self):
        pins = {k:"/"+v for k,v in self.pins.items()}
        self.assertEqual(len(check(self.rules,pins)),4)

    def test_merge_after_rename(self):
        pins = {k:("COM" if v.startswith("GND") else v) for k,v in self.pins.items()}
        with self.assertRaisesRegex(ValueError,"Объединены земли GND1.*GND2"):
            check(self.rules,pins)

    def test_break(self):
        self.pins["XS1","2"]="OTHER"
        with self.assertRaisesRegex(ValueError,"Разрыв"):
            check(self.rules,self.pins)

    def test_missing(self):
        del self.pins["XT1","1"]
        with self.assertRaisesRegex(ValueError,"XT1.1"):
            check(self.rules,self.pins)

    def test_intended_bond(self):
        self.pins["XT2","1"]="PE"
        with self.assertRaisesRegex(ValueError,"Объединены"):
            check(self.rules,self.pins)
        self.rules["PE"].extend(self.rules.pop("CASE"))
        self.assertEqual(check(self.rules,self.pins)[-1]["signs"],{"PE":"pe","MM":"chassis"})

    def test_no_profile(self):
        report=assess(self.root,self.pins)
        self.assertFalse(report["profile"])
        self.assertEqual(len(report["candidates"]),4)

    def test_invalid(self):
        for rows in ("", "A,TEST,R1,1", "A,PE,R1,1\nB,MM,R1,1", "A,PE,R1,"):
            with self.assertRaises(ValueError):
                read_profile((HEADER+rows).encode())

    def test_multisheet(self):
        project=self.root/"project"
        shutil.copytree(EXAMPLES/"multisheet",project)
        profile=project/"grounds.csv"
        profile.write_text(HEADER+"A,PRIMARY,XS1,2\nB,SECONDARY,HL1,2\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"Объединены земли"):
            multisheet.check(project)
        profile.write_text(HEADER+"A,RETURN,XS1,2\nA,RETURN,HL1,2\n",encoding="utf-8")
        self.assertEqual(multisheet.check(project)["grounds"]["domains"][0]["contacts"],2)

    def test_bundle_rejects_bad_reference_even_if_svg_agrees(self):
        project=self.root/"project"
        shutil.copytree(EXAMPLES/"rlc",project)
        (project/"grounds.csv").write_text(HEADER+"A,PRIMARY,C1,2\nB,SECONDARY,C14,2\n",encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"Объединены земли"):
            bundle.build(project,self.root/"out")
        self.assertFalse((self.root/"out").exists())
