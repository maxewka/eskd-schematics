"""One changed characteristic must be traceable across the ordered part and the issue."""
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest

import compare_xml
import issuecad
from listdata import Item
import partfields
import partproof
import pe3review
from projectaudit import audit, markdown
from test_projectaudit import schematic, symbol, board, codes
from test_issuedelta import records, delta


class Ratings(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "main.kicad_sch"
        self.order = self.root.with_suffix(".csv")
        self.pcb = self.root.with_suffix(".kicad_pcb")

    def compare(self, sch, order, *, ref="R1", field="", header="", column="", fp=None):
        self.root.write_text(schematic(symbol(ref=ref, value=sch, extra=field)), encoding="utf-8")
        self.order.write_text(f"Reference;Value;MPN;Quantity{header}\n{ref};{order};ABC;1{column}\n", encoding="utf-8")
        if fp:
            self.pcb.write_text(fp, encoding="utf-8")
        return audit(self.root, self.pcb if fp else None, self.order)

    def test_nominal_conflicts_are_not_demoted_by_qualifiers(self):
        for ref, a, b in (("R1","5 мОм / 1 Вт","5 МОм / 1 Вт"),
                          ("C1","10u 16V X7R","10n 16V X7R"), ("L1","10 µH ±20%","100 µH ±20%")):
            with self.subTest(ref=ref):
                data = self.compare(a, b, ref=ref)
                self.assertEqual(codes(data, "conflict"), {"value"})
                self.assertFalse(codes(data, "review"))
                self.assertIn("2 |", markdown(data))

    def test_normalization_across_columns(self):
        data = self.compare("4k7", "4700 Ом / 1000 мВт / ±1%",
                            field='(property "Power" "1 W") (property "Допуск" "±1 %")')
        self.assertEqual(codes(data, "info"), {"value_format"})
        self.assertFalse(codes(data,"review") | codes(data,"conflict"))
        self.assertEqual([x["result"] for x in data["parameter_checks"]], ["same", "same"])
        self.assertIn("Характеристики R, C, L", markdown(data))
        self.assertIn("Схема → BOM", markdown(data))

    def test_qualifier_alone_changes(self):
        for ref, name, key, a, b in (
                ("R1","Мощность","Power","1 W","0,25 Вт"), ("R1","Допуск","Tolerance","1%","5%"),
                ("C1","Напряжение","Voltage","50 В","16 V"), ("C1","Диэлектрик","Dielectric","X7R","X5R")):
            value = "5mΩ" if ref == "R1" else "100n"
            with self.subTest(key=key):
                data = self.compare(value, value, ref=ref, field=f'(property "{name}" "{a}")',
                                    header=";"+key, column=";"+b)
                self.assertEqual(codes(data,"conflict"), {"parameter"})
                self.assertEqual(data["summary"]["checks"]["BOM."+key], 1)
                item, = data["parameter_checks"]
                self.assertEqual((item["field"],item["result"],item["left"],item["right"]), (key,"different",a,b))
                self.assertIn(name, markdown(data))
                reverse = self.compare(value+" "+a, value, ref=ref, header=";"+name, column=";"+b)
                self.assertEqual(codes(reverse,"conflict"), {"parameter"})
                self.assertNotIn("value_format", codes(reverse,"info"))

    def test_disagreeing_temperatures_and_signs_are_questions(self):
        for a,b in (("125 мВт при 40 °С", "100 mW at 70 °C"), ("125 mW", "125 mW at 70 °C"),
                    ("±5%", "5%"), ("±0,1 Ом", "±0,1%")):
            with self.subTest(a=a):
                d = self.compare("5 Ом "+a, "5R "+b)
                self.assertEqual(codes(d,"review"), {"parameter_condition"})
                self.assertFalse(codes(d,"conflict"))

    def test_unsupported_and_inconsistent_are_not_green(self):
        for text in ("125 mW", "0.5–1 W", "1/4 W", "125 V"):
            d = self.compare("1k 1W", "1k 1W", field=f'(property "Power" "{text}")')
            self.assertIn("source_parameter", codes(d,"review"))
            self.assertEqual(d["parameter_checks"][0]["result"], "unsupported")
        unknown = self.compare("1k 1W", "1k", header=";Power", column=";")
        self.assertIn("parameter_blank",codes(unknown,"review"))

    def test_no_inference_from_part_number_or_family(self):
        for name, value in (("R1","R123"),("C1","100n"),("L1","10uH")):
            self.assertIsNone(partfields.component_rating(name, dict(value=value,mpn=value))[0])
        self.assertEqual(partfields.component_rating("U1", dict(value="10",Power="5W")), (None, {}))
        self.assertFalse(codes(self.compare("10–20 Ом", "10 Ом"),"conflict"))

    def test_decimal_commas_do_not_absorb_lists_of_qualifiers(self):
        for ref, a, b in (
                ("R1","4,7 кОм, ±1 %, 0,25 Вт","4k7 ±1% 250mW"),
                ("C1","100n,16V,X7R","0,1 мкФ 16 В X7R"),
                ("C1","4,7 пФ,±0,25 пФ,50 В","4p7 ±250pF 50 V")):
            with self.subTest(value=a):
                d = self.compare(a, b, ref=ref)
                self.assertEqual(len(d["parameter_checks"]), 2)
                if "0,25 пФ" in a:
                    self.assertIn("parameter", codes(d,"conflict"))
                else:
                    self.assertEqual({x["result"] for x in d["parameter_checks"]},{"same"})
        for value in ("1,5 W", "1/2 W", "2,5 В", "1k,,25 V", "1k,2 Вт,5 Вт", "1k,1 W,"):
            self.assertEqual(partfields.qualified_value("R1", value), (None,[]), value)

    def test_ambiguous_properties(self):
        with self.assertRaisesRegex(ValueError,"Power"):
            self.compare("10k","10k",field='(property "POWER" "1 W") (property "Мощность" "2 W")')
        with self.assertRaisesRegex(ValueError,"Power"):
            self.compare("10k","10k",header=";Power;Мощность",column=";1 W;1 W")

    def test_direct_board_bom_conflict_when_source_is_silent(self):
        fp=board().replace("(attr smd", '(property "Power" "2 W")(attr smd')
        d=self.compare("4.7k","4.7k",fp=fp,header=";Power",column=";1 W")
        self.assertEqual(codes(d,"conflict"), {"parameter"})
        self.assertEqual(d["summary"]["checks"]["Плата-BOM.Power"],1)
        self.assertEqual(d["parameter_checks"][-1]["source"],"Плата")
        stale=self.compare("4.7k","4.7k",fp=fp.replace("/R1-id","/old"),header=";Power",column=";1 W")
        self.assertNotIn("parameter",codes(stale,"conflict"))
        self.assertIn("instance_path",codes(stale,"review"))

    def test_order_with_only_a_named_attribute(self):
        self.root.write_text(schematic(symbol(extra='(property "Power" "1 W")')), encoding="utf-8")
        self.order.write_text('Reference;Мощность\nR1;1000 мВт\n', encoding="utf-8")
        report = audit(self.root, bom=self.order)
        self.assertNotIn("no_details", codes(report, "review"))
        self.assertEqual(report["parameter_checks"][0]["result"], "same")

    def test_named_group_conditions_are_individual(self):
        self.root.write_text(schematic(symbol(value="1k 1W")+symbol("R2",value="1k 1W")),encoding="utf-8")
        self.order.write_text('Reference;Value\nR1,R2;R1 — 1k 1W. R2 — 1k 500mW.\n', encoding="utf-8")
        d=audit(self.root,bom=self.order)
        self.assertEqual([(i["code"],i["refs"]) for i in d["issues"] if i["level"]=="conflict"],
                         [("parameter",["R2"])])

    def test_draft_keeps_unambiguous_attributes_and_never_takes_them_from_the_order(self):
        import issue
        from pe3pdf import read_items
        a = self.compare("1k 1W", "1k", field='(property "Power" "1000 мВт") (property "Допуск" "±5%")',
                         header=";Power;Voltage", column=";250 mW;25 V")
        target = self.root.with_suffix(".draft.csv")
        issue.draft(a["parts"], target)
        items = read_items(target)
        self.assertEqual(items[0].name, "ABC 1k 1W ±5%")
        self.assertFalse(partproof.assess(a["parts"], items)[0]["issues"])
        self.assertIn("parameter", codes(a, "conflict"))
        for ref, source in (
            ("C1",dict(value="100n",Voltage="16 V",Dielectric="X7R")),
            ("R1",dict(value="4k7",Power="125 мВт при 40 °С",Tolerance="1 %")),
            ("L1",dict(value="10uH",Tolerance="±2 µH"))):
            with self.subTest(ref=ref):
                result = partfields.draft_value(ref, source)
                self.assertEqual(result, " ".join(source.values()))
                self.assertEqual(partfields.draft_value(ref, dict(source,value=result)), result)
        for ref, source in (
            ("C1",dict(value="100n 50V",Voltage="25 V")),
            ("R1",dict(value="1k",Power="0.5–1 W",Tolerance="1%")),
            ("R1",dict(value="R123",mpn="R123",Power="1 W")),
            ("U1",dict(value="ABC",Voltage="5 V"))):
            self.assertEqual(partfields.draft_value(ref, source), source["value"])

    def test_pe3_recheck_records_missing_attribute(self):
        d = self.compare("1k", "1k", field='(property "Мощность" "1 Вт")')
        def check(name):
            row,=partproof.assess(d["parts"],[Item("R",1,1,"ABC, "+name,"","")])
            return row["issues"]
        self.assertFalse(check("1 кОм, 1000 мВт"))
        for name in ("1 кОм","1 кОм, 0,25 Вт"):
            item,=check(name)
            self.assertEqual(item["code"],"component_field")
            self.assertIn("1 Вт",item["message"])

    def test_xml_matches_canonical_fields_and_detects_stale_value(self):
        xml=self.root.with_suffix(".xml")
        block="""<export><components><comp ref="R1"><value>1k</value>
        <property name="MPN" value="ABC"/><property name="LCSC" value="C123"/>
        <footprint>Lib:0603</footprint><fields><field name="Мощность">1 W</field></fields>
        <units><unit><pins><pin num="1"/><pin num="2"/></pins></unit></units></comp>
        </components><nets><net name="A" code="1"><node ref="R1" pin="1"/></net>
        <net name="B" code="2"><node ref="R1" pin="2"/></net></nets></export>"""
        xml.write_text(block,encoding="utf-8")
        copy = self.root.with_suffix(".updated.xml")
        copy.write_text(block.replace("Мощность", "Power"), encoding="utf-8")
        args = SimpleNamespace(original=xml, updated=copy, csv=None, old="old", new="new",
                               ignore_sheet_path=False)
        for label in ("Power", "Мощность", "мощность", "POWER"):
            self.assertTrue(compare_xml.compare(SimpleNamespace(**vars(args), fields=[label]))["ok"])
        self.assertIn("Power", compare_xml.compare(args)["checked_fields"])
        copy.write_text(block.replace("1 W", "0.5 W"), encoding="utf-8")
        self.assertFalse(compare_xml.compare(args)["ok"])
        x,pins,_=compare_xml.load(xml,ratings=True)
        self.assertEqual(x["R1"]["Power"],"1 W")
        a=self.compare("1k","1k",field='(property "Power" "0.25 W")')
        report=dict(review=[])
        pe3review.check_origin(a["parts"], x, {"R1":"R7"},report)
        item,=report["review"]
        self.assertEqual((item["field"],item["ref"],item["original"]),("Power","R7","R1"))
        self.assertIn("Power",issuecad.mismatch(a["parts"],x,pins)[0])
        xml.write_text(block.replace("<fields>",'<property name="power" value="500mW"/><fields>'),encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"Power"):
            compare_xml.load(xml,ratings=True)

    def test_issue_delta_has_separate_coverage_for_older_versions(self):
        old,new=records(),records()
        for data in (old,new):
            for part in data[2]["parts"].values():
                part.update(dict.fromkeys(partfields.FIELDS,""))
        old[2]["parts"]["R1"]["Power"]="1 W"
        new[2]["parts"]["R1"]["Power"]="0.25 W"
        change=delta(old,new)
        self.assertEqual(change["status"],"changed")
        self.assertEqual(set(change["parts"]["fields"]),{"Power"})
        self.assertTrue(change["topology"]["equal"])
        del old[2]["parts"]["R1"]["Power"]
        partial=delta(old,new)
        self.assertEqual(partial["status"],"unchecked")
        self.assertEqual(partial["unchecked_attributes"],{"Power":["R1"]})
        self.assertFalse(partial["parts"]["fields"])
        self.assertTrue(partial["topology"]["equal"])
        del new[2]["parts"]["R1"]["Power"]
        self.assertEqual(delta(old,new)["unchecked_attributes"],{"Power":["R1"]})
