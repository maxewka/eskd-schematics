"""Small synthetic Gerber X2 snippets for paste-object attribution."""
from contextlib import redirect_stdout, redirect_stderr
from hashlib import sha256
import io
import json
from pathlib import Path
import tempfile
import unittest

from pastecheck import inspect_paste, main


TOP = "%TF.FileFunction,Paste,Top*%"
BOT = "%TF.FileFunction,Paste,Bot*%"
PART = "%TO.C,R1*%X10Y20D03*"


class PasteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "bottom.gbr"

    def report(self, body, layer=TOP, end="M02*", dnp=frozenset({"R1"})):
        self.path.write_bytes((layer + body + end).encode("utf-8"))
        before = self.path.read_bytes()
        doc = inspect_paste(self.path, dnp)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(doc["sha256"], sha256(before).hexdigest())
        self.assertEqual(doc, json.loads(json.dumps(doc)))
        return doc

    def test_selective_reset_macro_and_modal_ref(self):
        doc = self.report("%AMShape*\n0 X0Y0D03*\n1,1,1,0,0*%G04 X0Y0D03*D12*" +
                          PART + "%TD.N*%X1D03*%TO.C,C1*%D03*%TD*%M02*", BOT, "")
        self.assertTrue(doc["complete"])
        self.assertEqual(doc["layer"], "B.Paste")
        self.assertEqual(doc["flashes"], 3)
        self.assertEqual(doc["dnp_flashes"], 2)
        self.assertEqual(doc["dnp_hits"], {"R1": dict(flashes=2, draws=0, regions=0)})
        self.assertEqual(doc["by_ref"]["C1"]["flashes"], 1)

    def test_draws_and_regions_not_flashes(self):
        doc = self.report("%TO.C,R1*%G01*X1Y2D02*X5Y2D01*"
                          "G36*X2Y2D02*X4Y4D01*X5Y6D01*X2Y2D01*G37*%TD.C*%")
        self.assertTrue(doc["complete"])
        self.assertEqual((doc["dnp_flashes"], doc["dnp_draws"], doc["dnp_regions"]), (0, 1, 1))
        self.assertIn("R1", doc["dnp_hits"])

    def test_unattributed(self):
        for clear in ("%TD*%", "%TD.C*%", "%TO.C,*%"):
            doc = self.report(PART + clear + "X1Y1D03*X0Y2D01*G36*X2Y5D01*G37*")
            self.assertFalse(doc["complete"])
            self.assertEqual(doc["dnp_flashes"], 1)
            for k in ("draws", "regions", "flashes"):
                self.assertEqual(doc["unattributed_" + k], 1)
        self.assertFalse(self.report("X1Y2D03*")["complete"])

    def test_bad_layer_missing_end_and_unsupported_commands(self):
        for layer in ("", TOP + BOT, "%TF.FileFunction,Soldermask,Top*%"):
            doc = self.report(PART, layer)
            self.assertIsNone(doc["layer"])
            self.assertFalse(doc["complete"])
        for bad in ("%LPC*%", "%SRX2Y1I1J0*%", "G36*", "G37*", "X100Y200*",
                    "M02*D03*", "%TO.C,R8", "%TF.FilePolarity,Negative*%"):
            doc = self.report(PART + bad)
            self.assertFalse(doc["complete"], bad)
        self.assertFalse(self.report(PART, end="")["complete"])
        self.assertFalse(self.report("")["complete"])

    def test_arguments_and_case(self):
        doc = self.report(PART, dnp={"r1", "R11"})
        self.assertEqual(doc["dnp_hits"], {})
        self.assertEqual(doc["flashes"], 1)
        self.assertTrue(self.report(PART, dnp=set())["complete"])
        for invalid in ("R1", None, {""}, {"R1\n"}):
            with self.assertRaises(ValueError):
                inspect_paste(self.path, invalid)

    def test_project_id_unique_file_attribute_only(self):
        tag = "%TF.ProjectId,example,uuid,A*%"
        doc = self.report(tag + PART)
        self.assertEqual(doc["project_id"], ["example", "uuid", "A"])
        self.assertTrue(doc["complete"])
        self.assertIsNone(self.report(PART)["project_id"])
        self.assertIsNone(self.report("G04 #@! TF.ProjectId,example,uuid,A*" + PART)["project_id"])
        for bad in (tag + tag, tag.replace(",A*", ",*"), tag.replace(",A*", ",A,B*")):
            doc = self.report(bad + PART)
            self.assertFalse(doc["complete"])
            self.assertIsNone(doc["project_id"])
        self.assertFalse(self.report(PART + tag)["complete"])

    def test_legacy_comment_cannot_silently_change_ref(self):
        doc = self.report(PART + "G04 #@! TO.C,R2*X2D03*")
        self.assertFalse(doc["complete"])
        self.assertEqual(doc["unattributed_flashes"], 1)
        self.assertEqual(doc["dnp_flashes"], 1)

    def test_conflicting_pin_owner(self):
        self.assertFalse(self.report("%TO.P,R2,1*%" + PART)["complete"])
        for reset in ("%TD.P*%", "%TD*%"):
            self.assertTrue(self.report("%TO.P,R2,1*%" + reset + PART)["complete"])
        self.assertTrue(self.report("%TO.P,R1,1*%" + PART)["complete"])

    def test_aperture_selection_and_malformed_commands(self):
        a = "%ADD10C,1.000*%"
        self.assertTrue(self.report(a + "D10*" + PART)["complete"])
        for body in (a + "D11*" + PART, a + a + "D10*" + PART, PART + "X1X1D03*",
                     PART + "%TO.C,R2 *%X5D03*", PART + "%TD.C,R1*%", PART + "%TF.FilePolarity*%"):
            self.assertFalse(self.report(body)["complete"], body)

    def test_kicad_escaped_attributes(self):
        tag = r"%TF.ProjectId,Unit\u002A\u0025,uuid,A*%"
        doc = self.report(tag + r"%TO.C,\u0421\u0401\u002C1*%X3Y1D03*", dnp={"СЁ,1"})
        self.assertTrue(doc["complete"])
        self.assertEqual(doc["project_id"], ["Unit*%", "uuid", "A"])
        self.assertEqual(doc["dnp_flashes"], 1)
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(main([str(self.path), "--dnp", r"СЁ\u002C1", "--strict"]), 1)
        for bad in (r"\uD800", r"\n", r"\u00ZZ", r"\UFFFFFFFF", r"\u0000", r"\u0020"):
            self.assertFalse(self.report(f"%TO.C,{bad}*%X3Y4D03*")["complete"])

    def test_unclosed_region_cannot_pass(self):
        for body in ("X1Y2D02*X4Y4D01*", "X1Y2D01*", "X1Y1D02*Y2D01*X3Y4D02*X3Y4D01*"):
            doc = self.report("%TO.C,U1*%G36*" + body + "G37*")
            self.assertFalse(doc["complete"])
        closed = "%TO.C,U1*%G36*X1Y1D02*X3D01*Y4D01*X1Y1D01*G37*"
        self.assertTrue(self.report(closed)["complete"])

    def test_strict_requires_explicit_dnp(self):
        self.assertFalse(self.report(PART, dnp={"r1"})["complete"])
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(main([str(self.path), "--strict"]), 1)
            self.assertEqual(main([str(self.path)]), 0)

    def test_cli_writes_new_file_only(self):
        self.report(PART + "%TO.C,C2*%X4Y5D03*")
        out = self.path.with_suffix(".json")
        args = [str(self.path), "--dnp", "C2,R1", "R3", "--strict", "--json", str(out)]
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(main(args), 1)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["dnp_flashes"], 2)
            self.assertEqual(main(args), 2)
            self.assertEqual(main([str(self.path), "--dnp", "R3", "--strict"]), 0)
            self.report("D03*")
            self.assertEqual(main([str(self.path), "--dnp", "R3", "--strict"]), 1)


if __name__ == "__main__":
    unittest.main()
