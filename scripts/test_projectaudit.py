"""Portable offline regression fixtures for projectaudit. No project or CAD install required."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from projectaudit import audit, bom_rows, main, markdown, save, value_si


def component(ref="R1", value="4.7k", mpn="ABC", fp="Lib:0603"):
    return f'''(property "Reference" "{ref}") (property "Value" "{value}")
               (property "Footprint" "{fp}") (property "MPN" "{mpn}") (property "LCSC" "C123")'''


def symbol(ref="R1", flags="(in_bom yes) (on_board yes) (dnp no)", extra="", **kwargs):
    return f'''(symbol (lib_id "Device:R") (uuid "{ref}-id") {component(ref, **kwargs)}
                 {flags} (pin "1") (pin "2") {extra})'''


def schematic(body, rev="R"):
    return f'''(kicad_sch (version 20250114) (generator_version "9.0") (uuid root-id)
               (title_block (rev "{rev}")) (sheet_instances (path "/" (page "1"))) {body})'''


def board(ref="R1", flags="", rev="R", fp="Lib:0603", **kwargs):
    return f'''(kicad_pcb (version 20260201) (generator_version "10.0") (title_block (rev "{rev}"))
           (footprint "{fp}" {component(ref, fp=fp, **kwargs)} (attr smd {flags}) (path "/{ref}-id")
           (pad "1" smd) (pad "2" smd) (pad "2" smd) (pad "" np_thru_hole))
           (footprint "Hole" (property "Reference" "H1") (attr board_only exclude_from_bom)))'''


def child(uid, page, name="child.kicad_sch", flags=""):
    return f'''(sheet (property "Sheetfile" "{name}") (uuid "{uid}") {flags}
               (instances (project "main" (path "/root-id" (page "{page}")))))'''


def codes(doc, level):
    return {i["code"] for i in doc["issues"] if i["level"] == level}


class ProjectTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dir = Path(directory.name)
        self.root = self.write("main.kicad_sch", schematic(symbol()))
        self.pcb = self.write("main.kicad_pcb", board())
        self.bom = self.write("bom.csv", "\ufeffReference,Value,Footprint,MPN,LCSC Part Number,Quantity,DNP\n"
                               "R1,4700 Ом,Lib:0603,ABC,C123,1,no\n")

    def write(self, name, data):
        path = self.dir / name
        path.write_text(data, encoding="utf-8")
        return path

    def test_roundtrip(self):
        doc = audit(self.root, self.pcb, self.bom, revision="R")
        self.assertFalse(codes(doc, "conflict") | codes(doc, "review"))
        self.assertEqual(codes(doc, "info"), {"board_only", "value_format"})
        self.assertEqual(doc["summary"]["shared_board"], 1)
        self.assertEqual(doc["summary"]["checks"]["Плата.path"], 1)
        self.assertEqual(doc["summary"]["checks"]["Плата.pins"], 1)
        self.assertEqual(doc["sheets"][0]["generator"], "9.0")
        self.assertEqual(doc["board"]["generator"], "10.0")
        out = self.dir / "new"
        save(doc, out)
        self.assertEqual(json.loads((out / "audit.json").read_text(encoding="utf-8")), doc)
        self.assertIn("R1 | 1 | 2 |", (out / "audit.md").read_text(encoding="utf-8"))
        with self.assertRaises(FileExistsError):
            save(doc, out)
        self.assertEqual(self.pcb.read_text(encoding="utf-8"), board())

    def test_units(self):
        self.assertEqual(value_si("C1", "0,1 мкФ"), value_si("C1", "100n"))
        self.assertEqual(value_si("L1", "2.2 µH"), value_si("L1", "2200 нГн"))
        self.assertNotEqual(value_si("R5", "10mΩ"), value_si("R5", "10MΩ"))
        self.assertIsNone(value_si("R1", "3,3 Ф"))
        self.assertIsNone(value_si("C1", "10"))
        self.assertIsNone(value_si("R1", "5k ±5%"))
        self.assertIsNone(value_si("C1", "100 nF / 50 В"))

    def test_board_mismatch(self):
        content = board(value="47k", mpn="XYZ", fp="Lib:1210", flags="dnp exclude_from_bom", rev="Q")
        self.write(self.pcb.name, content.replace("/R1-id", "/old").replace('(pad "1"', '(pad "3"'))
        doc = audit(self.root, self.pcb, revision="R")
        self.assertEqual(codes(doc, "conflict"), {"value", "mpn", "footprint", "dnp", "in_bom", "board_rev"})
        self.assertEqual(codes(doc, "review"), {"pins", "instance_path"})
        self.assertEqual(doc["summary"]["bom_refs"], None)
        self.assertIn("BOM не передан", markdown(doc))

    def test_dnp_is_separate_from_bom(self):
        self.write(self.root.name, schematic(symbol(flags="(in_bom yes) (on_board yes) (dnp yes)") +
                                            symbol("R2", flags="(in_bom no) (on_board no) (dnp no)")))
        self.write(self.bom.name, "Обозначения;Количество на плату;Монтаж\nR1;0;DNP\n")
        doc = audit(self.root, bom=self.bom)
        self.assertFalse(codes(doc, "conflict"))
        self.assertEqual(codes(doc, "info"), {"dnp", "off_board", "out_bom", "dnp_zero"})
        self.assertIn("unexpected_bom", codes(audit(self.root, bom=self.bom, fitted=True), "conflict"))
        self.write(self.bom.name, "Reference,Quantity,DNP\nR1,1,\n")
        self.assertIn("dnp_blank", codes(audit(self.root, bom=self.bom), "review"))

    def test_unknown_dnp(self):
        self.write(self.root.name, schematic(symbol(flags="(in_bom yes)(on_board yes)") + symbol("R2")))
        self.write(self.bom.name, "Reference,Quantity\nR2,1\n")
        doc = audit(self.root, bom=self.bom, fitted=True)
        self.assertEqual(codes(doc, "review"), {"absent_bom", "dnp_unknown", "no_details"})
        self.assertFalse(codes(doc, "conflict"))
        self.assertIn("absent_bom", codes(audit(self.root, bom=self.bom), "conflict"))

    def test_substitution(self):
        header = "Обозначения;MPN;LCSC;Монтаж;Примечание\nR1;ALT;C555;Установить;"
        self.write(self.bom.name, header + "Вариант закупки для этой сборки.")
        doc = audit(self.root, bom=self.bom)
        self.assertFalse(codes(doc, "conflict"))
        self.assertEqual(codes(doc, "review"), {"variant_mpn", "variant_lcsc"})
        self.assertIn("ALT", markdown(doc))
        self.write(self.bom.name, header + "Замена запрещена")
        self.assertEqual(codes(audit(self.root, bom=self.bom), "conflict"), {"mpn", "lcsc"})

    def test_grouped_and_supplier(self):
        self.write(self.root.name, schematic(symbol() + symbol("R2")))
        self.write(self.bom.name, 'Comment,Designator,Footprint,LCSC Part #\nABC,"R1,R2",0603,C123\n')
        doc = audit(self.root, bom=self.bom, fitted=True, comment_mpn=True)
        self.assertEqual(doc["summary"]["checks"]["BOM.mpn"], 2)
        self.assertEqual(doc["summary"]["bom_refs"], 2)
        self.assertEqual(codes(doc, "info"), {"short_footprint", "no_quantity"})
        self.assertFalse(codes(doc, "conflict"))

    def test_grouped_labels(self):
        self.write(self.root.name, schematic(symbol("J1", value="X") + symbol("J2", value="Y")))
        self.write(self.bom.name, "Обозначения;Номинал / функция\nJ1,J2;J1 — X. J2 — Y.\n")
        doc = audit(self.root, bom=self.bom)
        self.assertIn("value_named", codes(doc, "info"))
        self.assertFalse(codes(doc, "conflict") | codes(doc, "review"))
        self.write(self.bom.name, "Обозначения;Номинал / функция\nJ1,J2;X / Y\n")
        self.assertEqual(codes(audit(self.root, bom=self.bom), "review"), {"value_group"})

    def test_alias_collision(self):
        self.write(self.root.name, schematic(symbol(extra='(property "LCSC Part Number" "C999")')))
        with self.assertRaises(ValueError):
            audit(self.root)

    def test_board_only_bom(self):
        self.write(self.bom.name, "Reference,MPN\nR1,ABC\nH1,SCREW\n")
        doc = audit(self.root, self.pcb, self.bom)
        self.assertFalse(codes(doc, "conflict"))
        self.assertIn("board_only_bom", codes(doc, "review"))

    def test_risk_boundaries(self):
        self.write(self.root.name, schematic(symbol(value="10mΩ")))
        self.write(self.bom.name, "Reference,Value\nR1,10MΩ\n")
        doc = audit(self.root, bom=self.bom)
        self.assertEqual(codes(doc, "conflict"), {"value"})
        self.write(self.bom.name, "Reference,Value\nR1,10mΩ 5%\n")
        doc = audit(self.root, bom=self.bom)
        self.assertEqual(codes(doc, "review"), {"value_text"})
        self.assertFalse(codes(doc, "conflict"))

    def test_wrong_positions_quantity(self):
        self.write(self.bom.name, 'Reference,Quantity\n"R2,R3",1\n')
        self.write(self.pcb.name, board(ref="R4"))
        doc = audit(self.root, self.pcb, self.bom, revision="Q")
        self.assertEqual(codes(doc, "conflict"), {"absent_board", "extra_board", "quantity", "extra_bom",
                                                  "absent_bom", "expected_rev", "board_rev"})

    def test_invalid_bom(self):
        for data in ("A,B\nR1,2", "Reference,Qty\n", "Reference,Designator\nR1,R2",
                     "Reference,Qty\nR1,1\nR1,1", "Reference,Qty\nR1–R4,4", "Reference,Qty\nR1,2,3",
                     "Reference,Qty\nR1,2.1", "Reference,DNP\nR1,unknown"):
            with self.subTest(data=data), self.assertRaises(ValueError):
                bom_rows(self.write("bad.csv", data))
        with self.assertRaises(ValueError):
            audit(self.root, fitted=True)
        with self.assertRaises(ValueError):
            audit(self.root, bom=self.bom, comment_mpn=True)

    def test_repeated_hierarchy(self):
        self.write(self.root.name, schematic(child("A", 2) + child("B", 3, flags="(dnp yes)(in_bom no)")))
        instances = '''(instances (project "main" (path "/root-id/A" (reference "R1") (unit 1))
                                      (path "/root-id/B" (reference "R2") (unit 1))))'''
        self.write("child.kicad_sch", schematic(symbol("R?", extra=instances), rev="Q"))
        doc = audit(self.root)
        self.assertEqual(doc["summary"]["sheets"], 3)
        self.assertEqual(doc["parts"]["R1"]["dnp"], "no")
        self.assertEqual(doc["parts"]["R2"]["dnp"], "yes")
        self.assertEqual(doc["parts"]["R2"]["in_bom"], "no")
        self.assertEqual(doc["parts"]["R2"]["units"]["1"]["path"], "/B/R?-id")
        self.assertEqual(doc["parts"]["R2"]["units"]["1"]["page"], "3")
        self.assertEqual(codes(doc, "review"), {"sheet_revision"})
        self.write("child.kicad_sch", schematic(symbol()))
        with self.assertRaises(ValueError):
            audit(self.root)

    def test_invalid_hierarchy(self):
        for body in (child("A", 2, "main.kicad_sch"), child("A", 2, "../out.kicad_sch"),
                     symbol("R?"), symbol() + symbol(),
                     symbol(extra='(instances (project "main" (path "/other" (reference "R2"))))')):
            with self.subTest(body=body), self.assertRaises(ValueError):
                audit(self.write(self.root.name, schematic(body)))

    def test_multiunit_and_power(self):
        self.write(self.root.name, schematic(symbol(extra="(unit 1)") + symbol(extra="(unit 2)") +
                                           symbol("#PWR01")))
        self.assertEqual(audit(self.root)["summary"]["parts"], 1)
        self.write(self.root.name, schematic(symbol() + symbol(extra="(unit 2)", mpn="XYZ")))
        with self.assertRaises(ValueError):
            audit(self.root)

    def test_cli_status(self):
        self.write(self.root.name, schematic(symbol(), rev=""))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main([str(self.root), str(self.dir/"regular")]), 0)
            self.assertEqual(main([str(self.root), str(self.dir/"strict"), "--strict"]), 1)
            with self.assertRaises(SystemExit) as caught:
                main([str(self.root), str(self.dir/"regular")])
            self.assertEqual(caught.exception.code, 2)
            self.write(self.root.name, schematic(symbol()))
            self.assertEqual(main([str(self.root), str(self.dir/"conflict"), "--revision", "A"]), 1)


if __name__ == "__main__":
    unittest.main()
