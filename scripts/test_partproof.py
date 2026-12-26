"""Mutations inspired by hand edits to a PE3, no user documents needed."""
import unittest
from types import SimpleNamespace as Row

from partproof import value_si as si, assess, ratings


class Ratings(unittest.TestCase):
    def compare(self, name, value="1 кОм", ref="R1", mpn="", dnp="no", included="yes", note=""):
        parts = {ref:dict(value=value, mpn=mpn, dnp=dnp, in_bom=included,
                          units={"1":{"page":"2"}, "2":{"page":"1"}})}
        item = Row(prefix=ref[:-1], start=1, end=1, name=name, note=note, zone="")
        row = assess(parts,[item])[0]
        self.assertEqual(row["sheets"],["1","2"])
        return {i["code"]:i["level"] for i in row["issues"]}

    def test_equivalent(self):
        for ref, a, b in [("R1","4R7","4,7 Ом"), ("R1","R47","0.47 Ω"), ("R1","0R","0"),
                          ("C1","4n7","4700 пФ"), ("L1","2u2","2200 нГн"), ("R1","1K0","1000"),
                          ("C1","0,1 мкФ","100nF"), ("C1","100 μF","0,1 мФ")]:
            with self.subTest(a=a):
                self.assertIsNotNone(si(ref,a))
                self.assertEqual(si(ref,a),si(ref,b))
                self.assertEqual(self.compare(a,b,ref),{})
        self.assertFalse(self.compare("C0G 100 нФ 50 В ±5%", "0,1 мкФ","C1"))
        self.assertFalse(self.compare("Чип 4,7 кОм ±1 %", "4K7"))

    def test_wrong_rating(self):
        for name,value in [("33 МОм","1 кОм"), ("Резистор 10 мОм 1 %","10M"),
                           ("0,5 Ом","5R0"), ("1 Ω","1.00000000000000000000000000000001 Ω")]:
            self.assertEqual(self.compare(name,value)["rating"],"conflict")
        self.assertEqual(self.compare("100 нФ","100 мкФ","C1")["rating"], "conflict")

    def test_ambiguity(self):
        for value in ["4K7A","2.2–2.4","100 мкФ","1k 1%","1E+6","0x20","R","1-10"]:
            self.assertIsNone(si("R1",value))
        self.assertIsNone(si("C1","4M7"))
        self.assertEqual(self.compare("1 кОм или 2 кОм")["multiple"],"review")
        self.assertEqual(self.compare("1 кОм", "1 кОм ±1 %")["qualifier"], "review")
        self.assertEqual(self.compare("1000 мкФ")["value"],"review")
        self.assertEqual(ratings("R1","RC0603FR-0710KL Z10Ω 10ΩLM"),set())

    def test_order_code(self):
        self.assertIn("mpn",self.compare("R1234 1 кОм",mpn="R123"))
        self.assertNotIn("mpn",self.compare("R123 1 кОм",mpn="R123"))
        self.assertIn("value",self.compare("MPN-1 кОм","1 кОм",mpn="MPN-1 кОм"))
        self.assertIn("value",self.compare("IRFZ44N2","IRFZ44N","V1"))
        self.assertIn("placeholder",self.compare("1 кОм",note="Уточнить тип"))

    def test_bare_number_does_not_confirm_a_rating(self):
        for ref, name in (("C1", "Конденсатор 100 В 1 мкФ"), ("C1", "Конденсатор 100 нФ"),
                          ("C1", "100"), ("L1", "Дроссель 100 мА"), ("L1", "100 мкГн")):
            with self.subTest(name=name):
                self.assertEqual(self.compare(name, "100", ref), {"unit": "review"})
        self.assertIn("value", self.compare("Резистор 100 мВт", "100"))
        self.assertFalse(self.compare("Резистор 100 Ом 100 мВт", "100"))
        self.assertFalse(self.compare("Конденсатор 100 В 1 мкФ", "1000 нФ", "C1"))

    def test_family_at_start_of_description(self):
        for ref, value, name in (("R1","1 кОм","Конденсатор 1 кОм"),
                                 ("C1","1 нФ","ЧИП-РЕЗИСТОР 1 нФ"),
                                 ("L1","5 мкГн","capacitor 5 мкГн"),
                                 ("VT1","Q123","Диод Q123"),
                                 ("XS1","Вход","Вилка Вход")):
            with self.subTest(ref=ref):
                self.assertEqual(self.compare(name, value, ref), {"family":"review"})
        self.assertIn("family", self.compare("AB1, Конденсатор 1 кОм", mpn="AB1"))
        for ref, value, name in (("R1","1 кОм","Резистор 1 кОм для конденсатора"),
                                 ("C1","1 нФ","Чип-конденсатор 1 нФ"),
                                 ("L1","5 мкГн","Катушка индуктивности 5 мкГн"),
                                 ("VT1","Q123","Транзистор Q123"),
                                 ("XS1","Вход","Гнездо Вход"),
                                 ("XS1","Вход","Соединитель Вход"),
                                 ("DA1","U12","Микросхема U12")):
            with self.subTest(ref=ref):
                self.assertFalse(self.compare(name, value, ref))

    def test_exact_ordering_options_and_punctuation(self):
        for other in ("ABC-1/TR", "ABC-1.A", "ABC-1#TR", "ABC-1+", "ABC-1‑T",
                      "ABC-1−T", "RE-ABC-1", "ABC-1_2", "АBC-1", "abc-1"):
            with self.subTest(other=other):
                self.assertIn("mpn", self.compare("1 кОм "+other, mpn="ABC-1"))
        for name in ("Резистор (ABC-1) 1 кОм", "ABC-1, 1 кОм", "1 кОм ABC-1."):
            self.assertFalse(self.compare(name, mpn="ABC-1"))
        self.assertFalse(self.compare("1 кОм ABC-1#TR", mpn="ABC-1#TR"))
        self.assertIn("value", self.compare("Микросхема LM358-N", "LM358", "DA1"))
        self.assertIn("mpn", self.compare("1 кОм —", mpn="—"))

    def test_mask_only_the_complete_part_number(self):
        self.assertFalse(self.compare("Резистор R123 1 кОм", mpn="R123"))
        self.assertFalse(self.compare("Резистор DNP-151 1 кОм", mpn="DNP-151"))
        self.assertEqual(self.compare("R123", value="0,123 Ом", mpn="R123"), {"value":"review"})
        self.assertEqual(self.compare("R123 10 кОм", value="1 кОм", mpn="R123"), {"rating":"conflict"})
        self.assertEqual(self.compare("Резистор 100 кОм", mpn="10"),
                         {"mpn":"review", "rating":"conflict"})

    def test_mount_is_not_purchase(self):
        for note in ("DNI","не устанавливать","Не монтировать","DNP","do not fit"):
            self.assertEqual(self.compare("1 кОм",note=note)["dnp"],"conflict")
            self.assertFalse(self.compare("1 кОм",note=note,dnp="yes"))
        self.assertEqual(self.compare("1 кОм",dnp="yes",note="Установить")["dnp"],"conflict")
        self.assertEqual(self.compare("1 кОм",dnp="yes")["lost_dnp"],"review")
        self.assertEqual(self.compare("1 кОм",included="no"),{"in_bom":"review"})
        self.assertEqual(self.compare("1 кОм",dnp="?"),{"unknown_dnp":"review"})

    def test_lookalike_codes_and_inconsistent_assembly(self):
        self.assertIn("mpn",self.compare("Резистор ABC-1-A 1 кОм",mpn="ABC-1"))
        self.assertIn("rating",self.compare("Резистор 1,5 к",value="1"))
        self.assertIn("dnp",self.compare("1 кОм",note="Не ставится"))
        for note in ("DNP. Установить.","Не устанавливать, установить на плату"):
            self.assertIn("dnp",self.compare("1 кОм",dnp="yes",note=note))
        self.assertIn("multiple",self.compare("4k7 10k","4k7"))
        self.assertIn("multiple",self.compare("100n 1u","100n","C1"))

    def test_reject_duplicate_and_unexpanded(self):
        item=Row(prefix="C",start=1,end=1)
        for items in ([item],[item,item],[Row(prefix="C", start=1, end=2)]):
            with self.assertRaises(ValueError):
                assess({},items)


if __name__=="__main__":
    unittest.main()
