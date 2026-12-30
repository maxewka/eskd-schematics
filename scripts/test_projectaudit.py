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

    def test_explicit_board_and_bom_still_compared_without_schematic_dnp(self):
        self.write(self.root.name, schematic(symbol(flags="(in_bom yes)(on_board yes)")))
        for attr, heading, value, fitted in (("dnp", "Монтаж", "Да", True), ("", "DNP", "1", False)):
            with self.subTest(attr=attr, heading=heading):
                self.write(self.pcb.name, board(flags=attr))
                self.write(self.bom.name, f"Reference,Qty,{heading}\nR1,1,{value}\n")
                doc = audit(self.root, self.pcb, self.bom, fitted=fitted)
                self.assertEqual(codes(doc, "review"), {"dnp_unknown"})
                self.assertEqual(codes(doc, "conflict"), {"board_bom_dnp"})
                self.assertIn(f"графа «{heading}», запись «{value}»", markdown(doc))
                self.assertEqual(doc["summary"]["checks"]["Плата-BOM.dnp"], 1)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main([str(self.root), str(self.dir/"mismatch"), "--board", str(self.pcb),
                                   "--bom", str(self.bom)]), 1)
        self.write(self.bom.name, "Reference,Qty,Монтаж\nR1,1,Да\n")
        doc = audit(self.root, self.pcb, self.bom)
        self.assertEqual(codes(doc, "review"), {"dnp_unknown"})
        self.assertFalse(codes(doc, "conflict"))
        for text, value in ((board(flags="dnp"), ""), (board(flags="dnp board_only"), "Да"),
                            (board(flags="dnp").replace("/R1-id", "/other"), "Да")):
            with self.subTest(value=value, board=text):
                self.write(self.pcb.name, text)
                self.write(self.bom.name, f"Reference,Qty,Монтаж\nR1,1,{value}\n")
                doc = audit(self.root, self.pcb, self.bom)
                self.assertIn("dnp_unknown", codes(doc, "review"))
                self.assertNotIn("Плата-BOM.dnp", doc["summary"]["checks"])
                self.assertFalse(codes(doc, "conflict"))

    def test_assembly_flags_must_agree_before_inheritance(self):
        self.write("child.kicad_sch", schematic(symbol()))
        for key in ("dnp", "in_bom", "on_board"):
            for values in ("(K no)(K yes)", "(K yes)(K no)", "(K wrong)", "(K yes no)", "(K)"):
                flags = values.replace("K", key)
                with self.subTest(key=key, flags=flags):
                    self.write(self.root.name, schematic(symbol(flags=flags)))
                    with self.assertRaisesRegex(ValueError, "R1.*" + key):
                        audit(self.root, self.pcb, self.bom, fitted=True)
                    self.write(self.root.name, schematic(child("A", 2, flags=flags)))
                    with self.assertRaisesRegex(ValueError, "/root-id/A.*" + key):
                        audit(self.root)
        self.write(self.root.name, schematic(symbol(extra="(dnp no)(in_bom yes)(on_board yes)")))
        self.assertFalse(codes(audit(self.root, self.pcb, self.bom), "review"))

    def test_nested_exclusions_and_unknown_sheet_flags(self):
        def nested(parent, middle="", leaf=None):
            self.write(self.root.name, schematic(child("A", 2, flags=parent)))
            inner = child("B", 3, name="leaf.kicad_sch", flags=middle).replace("/root-id", "/root-id/A")
            self.write("child.kicad_sch", schematic(inner))
            self.write("leaf.kicad_sch", schematic(leaf or symbol()))
            return audit(self.root)
        excluded = "(dnp yes)(on_board no)(in_bom no)"
        included = "(dnp no)(on_board yes)(in_bom yes)"
        for middle in ("", included):
            part = nested(excluded, middle)["parts"]["R1"]
            self.assertEqual((part["dnp"], part["on_board"], part["in_bom"]), ("yes", "no", "no"))
        self.assertEqual(codes(nested("", leaf=symbol(flags="")), "review"), {"dnp_unknown"})
        self.assertEqual(codes(nested("(dnp ?)", included), "review"), {"dnp_unknown"})
        self.assertEqual(nested("(dnp ?)", excluded)["parts"]["R1"]["dnp"], "yes")
        with self.assertRaisesRegex(ValueError, "/root-id/A/B.*dnp"):
            nested(excluded, "(dnp yes)(dnp no)")
        with self.assertRaisesRegex(ValueError, "R1.*on_board"):
            nested(excluded, leaf=symbol(extra="(on_board no)"))

    def test_mounting_flag_depends_on_heading(self):
        for heading, fit, omit in (("Монтаж", "да", "нет"), ("Монтаж", "yes", "no"),
                                   ("Fitted", "true", "false"), ("Populate", "1", "0"),
                                   ("Installed", "y", "n"), ("DNP", "no", "yes"),
                                   ("DNI", "0", "1"), ("DNF", "нет", "да"),
                                   ("Монтаж", "Установить", "DNP")):
            with self.subTest(heading=heading, fit=fit):
                header = f"Reference,MPN,Quantity,{heading}\nR1,ABC,1,"
                self.write(self.bom.name, header + fit)
                doc = audit(self.root, self.pcb, self.bom)
                self.assertFalse(codes(doc, "conflict") | codes(doc, "review"))
                self.assertEqual(doc["bom_rows"]["R1"]["dnp"], "no")
                self.write(self.bom.name, header + omit)
                doc = audit(self.root, self.pcb, self.bom)
                self.assertEqual(codes(doc, "conflict"), {"dnp"})
                row = doc["bom_rows"]["R1"]
                self.assertEqual((row["dnp_column"], row["dnp_raw"], row["dnp"]), (heading, omit, "yes"))
                self.assertIn(f"графа «{heading}», запись «{omit}»", markdown(doc))
        with self.assertRaisesRegex(ValueError, "Несколько вариантов"):
            bom_rows(self.write(self.bom.name, "Reference,DNP,Fitted\nR1,no,no\n"))

    def test_blank_mounting_value_does_not_confirm_installation(self):
        self.write(self.bom.name, "Reference,Quantity,Монтаж\nR1,1,\n")
        doc = audit(self.root, self.pcb, self.bom)
        self.assertEqual(doc["bom_rows"]["R1"]["dnp"], "?")
        self.assertEqual(codes(doc, "review"), {"dnp_blank"})
        self.assertNotIn("BOM.dnp", doc["summary"]["checks"])
        self.assertIn("«Монтаж» пуста", markdown(doc))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main([str(self.root), str(self.dir/"strict"), "--strict", "--bom", str(self.bom)]), 1)

    def test_dnp_in_full_and_fitted_bom(self):
        self.write(self.root.name, schematic(symbol() + symbol("R2", flags="(in_bom yes)(on_board yes)(dnp yes)")))
        self.write(self.bom.name, "Reference,MPN,Qty\nR1-R2,ABC,2\n")
        doc = audit(self.root, bom=self.bom)
        self.assertEqual(codes(doc, "review"), {"dnp_missing"})
        self.assertEqual(next(x for x in doc["issues"] if x["code"] == "dnp_missing")["refs"], ["R2"])
        self.assertFalse(codes(doc, "conflict"))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main([str(self.root), str(self.dir/"strict"), "--strict", "--bom", str(self.bom)]), 1)
        self.write(self.bom.name, "Reference,MPN,Qty\nR1,ABC,1\n")
        doc = audit(self.root, bom=self.bom, fitted=True)
        self.assertFalse(codes(doc, "conflict") | codes(doc, "review"))
        self.write(self.root.name, schematic(symbol(flags="(in_bom yes)(on_board yes)")))
        self.write(self.bom.name, "Reference,Fitted,Qty\nR1,no,0\n")
        self.assertEqual(codes(audit(self.root, bom=self.bom, fitted=True), "conflict"), {"fitted_dnp"})
        self.write(self.root.name, schematic(symbol(flags="(on_board yes)(dnp yes)")))
        self.assertEqual(codes(audit(self.root, bom=self.bom, fitted=True), "conflict"), {"unexpected_bom"})

    def test_reports_without_dnp_column_remain_readable(self):
        from variants import read_audit
        doc = audit(self.root, self.pcb, self.bom)
        current = self.write("current.json", json.dumps(doc))
        old_markdown = markdown(doc)
        del doc["bom_rows"]["R1"]["dnp_column"]
        previous = self.write("previous.json", json.dumps(doc))
        self.assertEqual(markdown(doc), old_markdown)
        for path in (current, previous):
            reports, _, levels, fitted = read_audit(path)
            self.assertEqual(reports["bom_rows"]["R1"]["dnp"], "no")
            self.assertFalse(levels["conflict"] or levels["review"] or fitted)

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

    def test_named_group_assignments_are_checked_as_a_whole(self):
        self.write(self.root.name, schematic(symbol(value="4k7") + symbol("R2", value="47k")))
        def compare(value):
            self.write(self.bom.name, f"Reference;Value;Qty\nR1-R2;{value};2\n")
            return audit(self.root, bom=self.bom)
        doc = compare("R2 — 47k. R1 — 4.7 кОм.")
        self.assertEqual(codes(doc, "info"), {"value_named", "value_format"})
        self.assertFalse(codes(doc, "conflict") | codes(doc, "review"))
        self.assertEqual(doc["summary"]["checks"]["BOM.value"], 2)
        self.assertEqual(codes(compare("R1 — 47k. R2 — 4,7 кОм."), "conflict"), {"value"})
        for first, last in (("4k7", "47k"), ("47k", "4k7")):
            doc = compare(f"R1 — {first}. R1 — {last}. R2 — 47k.")
            bad, = [issue for issue in doc["issues"] if issue["level"] == "conflict"]
            self.assertEqual((bad["code"], bad["refs"]), ("value_group", ["R1"]))
            self.assertEqual(doc["summary"]["checks"]["BOM.value"], 1)
        for invalid in ("R1 — 4k7.", "R1 — 4k7. R2 — 47k. R3 — 1k.",
                        "R1 — 4k7. R1 — 4700 Ом. R2 — 47k.", "R1 — 4k7. R2 — 47k"):
            with self.subTest(invalid=invalid):
                self.assertEqual(codes(compare(invalid), "review"), {"value_group"})

    def test_alias_collision(self):
        self.write(self.root.name, schematic(symbol(extra='(property "LCSC Part Number" "C999")')))
        with self.assertRaises(ValueError):
            audit(self.root)

    def test_case_collisions_cannot_overwrite_component_fields(self):
        self.write(self.root.name, schematic(symbol(extra='(property private "mpn" " ABC ")')))
        self.assertFalse(codes(audit(self.root, self.pcb, self.bom), "conflict"))
        for key in ("mpn", "MPN", "lcsc", "VALUE", "footprint", "reference"):
            with self.subTest(key=key):
                extra = f'(property private "{key}" "DIFFERENT")'
                self.write(self.root.name, schematic(symbol(extra=extra)))
                with self.assertRaisesRegex(ValueError, "R1.*DIFFERENT"):
                    audit(self.root)
        self.write(self.root.name, schematic(symbol()))
        self.write(self.pcb.name, board().replace("(attr smd", '(property "mpn" "OTHER") (attr smd'))
        with self.assertRaisesRegex(ValueError, "R1.*ABC.*OTHER"):
            audit(self.root, self.pcb)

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
                     "Reference,Qty\nR1,1\nR1,1", "Reference,Qty\nR1–4,4", "Reference,Qty\nR1,2,3",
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
        repeated, = doc["shared_symbols"]
        self.assertEqual([(i["ref"], i["dnp"], i["in_bom"]) for i in repeated["uses"]],
                         [("R1","no","yes"), ("R2","yes","no")])
        self.assertEqual(codes(doc, "review"), {"sheet_revision"})
        self.write("child.kicad_sch", schematic(symbol()))
        with self.assertRaises(ValueError):
            audit(self.root)

    def test_edit_impact_uses_the_record_not_the_part_number(self):
        self.write(self.root.name, schematic(child("B", 3) + child("A", 2) + symbol("R5")))
        def repeated(a, b):
            return symbol("R?", extra=f'''(instances (project "main"
                (path "/root-id/B" (reference "{b}") (unit 1))
                (path "/root-id/A" (reference "{a}") (unit 1))))''').replace('(uuid "R?-id")','')
        self.write("child.kicad_sch", schematic(repeated("R1","R2")+repeated("R3","R4")))
        self.write(self.bom.name, 'Reference,Value,Quantity\n"R1,R3-R5",4.7k,4\nR2,47k,1\n')
        doc = audit(self.root, bom=self.bom)
        first, second = doc["shared_symbols"]
        self.assertEqual((doc["summary"]["shared_symbols"],doc["summary"]["shared_with_conflicts"]),(2,1))
        self.assertEqual([u["ref"] for u in second["uses"]],["R3","R4"])
        self.assertEqual([(u["ref"],u["page"],u["bom_line"],u["conflicts"]) for u in first["uses"]],
                         [("R1","2",2,[]), ("R2","3",3,["value"])])
        self.assertEqual(first["uses"][1]["sheet_path"],"/root-id/B")
        self.assertIn("child.kicad_sch | 1 | 3 | R2 | 1 | 3 | no | value", markdown(doc))

    def test_invalid_hierarchy(self):
        for body in (child("A", 2, "main.kicad_sch"), child("A", 2, "../out.kicad_sch"),
                     symbol("R?"), symbol() + symbol(),
                     symbol(extra='(instances (project "main" (path "/other" (reference "R2"))))')):
            with self.subTest(body=body), self.assertRaises(ValueError):
                audit(self.write(self.root.name, schematic(body)))

    def test_instance_annotations_belong_to_one_project(self):
        self.write(self.root.name, schematic(child("A", 2) + child("B", 3)))
        a = '(path "/root-id/A" (reference "R1") (unit 1))'
        b = '(path "/root-id/B" (reference "R2") (unit 1))'
        other = '(path "/root-id/B" (reference "R9") (unit 1))'
        def leaf(main, second):
            branches = f'(instances (project "main" {main}) (project "other" {second}))'
            self.write("child.kicad_sch", schematic(symbol("R2", extra=branches)))
        leaf(a + b, other)
        self.assertEqual(set(audit(self.root)["parts"]), {"R1", "R2"})
        leaf(a, b)
        with self.assertRaisesRegex(ValueError, "/root-id/B.*разных проектов"):
            audit(self.root)
        leaf(a + '(path "/root-id/B" (unit 1))', other)
        with self.assertRaisesRegex(ValueError, "/root-id/B.*позиция"):
            audit(self.root)
        leaf(a + b, "")
        renamed = self.write("copy.kicad_sch", self.root.read_text(encoding="utf-8"))
        self.assertEqual(set(audit(renamed)["parts"]), {"R1", "R2"})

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
