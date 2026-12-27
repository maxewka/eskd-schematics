"""Compare invented single-node projectaudit reports with the public family example."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from projectaudit import audit
from test_projectaudit import board, schematic, symbol
from variants import export, main

DEMO = Path(__file__).resolve().parents[1] / "examples/variants"
CODES = ("АБВГ.468100.001", "АБВГ.468100.001-01", "АБВГ.468100.001-02")


class AuditFamilyTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.out = self.root / "check.xlsx"

    def write(self, name, text):
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return path

    def report(self, name, mpn="ABC", fp="Lib:0603", dnp="no", source_only=False, ordered=None):
        flags = "(in_bom yes) (on_board yes)" + (f" (dnp {dnp})" if dnp else "")
        sch = self.write("main.kicad_sch", schematic(symbol(mpn=mpn, flags=flags, fp=fp)))
        pcb = self.write("main.kicad_pcb", board(mpn=mpn, flags="dnp" if dnp == "yes" else "", fp=fp))
        bom = self.write("bom.csv", f"Reference,Quantity,DNP,MPN,Footprint\nR1,1,{dnp},{ordered or mpn},{fp}\n")
        doc = audit(sch) if source_only else audit(sch, pcb, bom)
        return self.write(name + ".json", json.dumps(doc, ensure_ascii=False))

    def compare(self, *files, strict=False, status=0):
        args = [str(DEMO), str(self.out)]
        for code, path in reversed(list(zip(CODES, files))):
            args.extend(["--audit", code, str(path)])
        with redirect_stdout(StringIO()):
            self.assertEqual(main(args + (["--strict"] if strict else [])), status)
        self.book = load_workbook(self.out)
        self.addCleanup(self.book.close)
        rows = list(self.book["Сопоставление"].values)
        self.assertEqual(rows[0][5:], CODES)
        return {row[:3]: row[3:] for row in rows[1:]}

    def test_change_at_same_quantity_and_same_node_needs_review(self):
        base = self.report("base")
        changed = self.report("intermediate", mpn="DEF", fp="Lib:1206", dnp="yes")
        data = self.compare(base, changed, base, strict=True, status=1)
        for source in ("Схема", "Плата", "BOM"):
            self.assertEqual(data["R1", source, "MPN"],
                             ("Различаются", "АБВГ.468000.003", "ABC", "DEF", "ABC"))
            self.assertEqual(data["R1", source, "Посадочное место"][3], "Lib:1206")
            self.assertEqual(data["R1", source, "DNP"][2:], ("Нет", "Да", "Нет"))
        self.assertEqual(data["R1", "Схема", "Включение в BOM"][2:], ("Да", "Да", "Да"))
        self.assertEqual(data["H1", "Плата", "Только на плате"][2:], ("Да", "Да", "Да"))

    def test_different_nodes_may_have_different_electronics(self):
        base = self.report("base")
        changed = self.report("different", mpn="DEF", dnp="yes")
        data = self.compare(base, base, changed, strict=True)
        self.assertEqual(data["R1", "Схема", "MPN"][:2], ("Различаются", None))
        self.assertEqual(data["R1", "Схема", "На плате"][:2], ("Совпадают", None))

    def test_unknown_dnp_and_missing_inputs_do_not_establish_presence(self):
        base = self.report("base")
        limited = self.report("limited", source_only=True, dnp="")
        data = self.compare(base, limited, base, strict=True, status=1)
        self.assertEqual(data["R1", "Схема", "DNP"], ("Неполно", None, "Нет", "Не задано", "Нет"))
        self.assertEqual(data["R1", "Плата", "Наличие позиции"],
                         ("Неполно", None, "Есть", "Нет файла", "Есть"))
        self.assertEqual(self.book["Источники"]["E3"].value, "Нет файла")

    def test_presence_in_schematic_is_distinct_from_dnp(self):
        base = self.report("base")
        sch = self.write("two.kicad_sch", schematic(symbol() + symbol("R2", flags="(dnp yes)")))
        extra = self.write("extra.json", json.dumps(audit(sch)))
        data = self.compare(base, extra, base)
        self.assertEqual(data["R2", "Схема", "Наличие позиции"],
                         ("Различаются", "АБВГ.468000.003", "Нет позиции", "Есть", "Нет позиции"))
        self.assertEqual(data["R2", "Схема", "DNP"],
                         ("Неполно", None, "Нет позиции", "Да", "Нет позиции"))

    def test_filtered_bom_omits_dnp_without_proving_a_design_change(self):
        sch = self.write("two.kicad_sch", schematic(symbol() + symbol(
            "R2", flags="(in_bom yes) (on_board yes) (dnp yes)")))
        full = self.write("full.csv", "Reference,DNP,Quantity\nR1,no,1\nR2,yes,0\n")
        fitted = self.write("fitted.csv", "Reference,DNP,Quantity\nR1,no,1\n")
        first = self.write("full.json", json.dumps(audit(sch, bom=full)))
        second = self.write("fitted.json", json.dumps(audit(sch, bom=fitted, fitted=True)))
        data = self.compare(first, second, first)
        self.assertEqual(data["R2", "BOM", "Наличие позиции"][:2], ("Неполно", None))
        self.assertIn("режимы", data["R2", "BOM", "Наличие позиции"][3])
        self.assertEqual(data["R2", "Схема", "DNP"], ("Совпадают", None, "Да", "Да", "Да"))

    def test_filtered_third_bom_does_not_hide_two_disagreeing_full_boms(self):
        sch = self.write("two.kicad_sch", schematic(symbol() + symbol(
            "R2", flags="(in_bom yes) (on_board yes) (dnp yes)")))
        full = self.write("full.csv", "Reference,DNP,Quantity\nR1,no,1\nR2,yes,0\n")
        one = self.write("one.csv", "Reference,DNP,Quantity\nR1,no,1\n")
        first = self.write("full.json", json.dumps(audit(sch, bom=full)))
        second = self.write("omission.json", json.dumps(audit(sch, bom=one)))
        third = self.write("fitted.json", json.dumps(audit(sch, bom=one, fitted=True)))
        data = self.compare(first, second, third, status=1)
        self.assertEqual(data["R2", "BOM", "Наличие позиции"][:2],
                         ("Различия, неполно", "АБВГ.468000.003"))

    def test_bom_conflict_propagates_even_without_strict(self):
        base = self.report("base")
        other = self.report("other", ordered="=2+2")
        data = self.compare(base, base, other, status=1)
        self.assertEqual(data["R1", "BOM", "MPN"][-1], "=2+2")
        self.assertEqual(data["R1", "Схема", "MPN"][-1], "ABC")
        self.assertEqual(self.book["Источники"]["F4"].value, 1)
        self.assertFalse(any(c.data_type == "f" for s in self.book for row in s for c in row))

    def test_rejects_ambiguous_or_incomplete_mapping(self):
        base = self.report("base")
        for codes in (CODES[:2], CODES + (CODES[0],), (*CODES[:2], "АБВГ.468100.001-03")):
            with self.subTest(codes=codes), self.assertRaisesRegex(ValueError, "audit"):
                export(DEMO, self.out, [(code, base) for code in codes])
            self.assertFalse(self.out.exists())

    def test_rejects_malformed_reports_without_leaving_an_output(self):
        base = self.report("base")
        text = base.read_text(encoding="utf-8")
        broken = json.loads(text)
        broken["bom_rows"] = {}
        for data in ("{}", "[]", '{"parts": {}, ' + text[1:], json.dumps(broken),
                     text.replace('"dnp": "no"', '"dnp": 0'), text.replace('"ABC"', '"\\u0001"')):
            other = self.write("broken.json", data)
            with self.subTest(source=data[:50]), self.assertRaises(ValueError):
                export(DEMO, self.out, list(zip(CODES, (base, other, base))))
            self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
