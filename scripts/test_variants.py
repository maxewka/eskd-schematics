import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from openpyxl import load_workbook
from variants import export

DEMO = Path(__file__).resolve().parents[1]/"examples/variants"


class FamilyTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for file in DEMO.glob("*.csv"):
            (self.root/file.name).write_bytes(file.read_bytes())
        self.path = self.root/"use.csv"
        self.out = self.root/"test.xlsx"

    def change(self, old, new, error):
        data = self.path.read_text(encoding="utf-8")
        self.assertIn(old, data)
        self.path.write_text(data.replace(old,new,1), encoding="utf-8")
        with self.assertRaisesRegex(ValueError,error):
            export(self.root,self.out)
        self.assertFalse(self.out.exists())

    def test_book(self):
        export(self.root,self.out)
        wb=load_workbook(self.out)
        self.assertEqual(wb.sheetnames, ["Документы", "Состав", "Параметры"])
        self.assertEqual(wb["Состав"]["C5"].value,"Постоянные")
        self.assertEqual(wb["Состав"]["C3"].value,"Переменные")
        self.assertEqual(wb["Документы"]["B4"].value,wb["Документы"]["B2"].value)
        wb.close()
        with self.assertRaises(FileExistsError):
            export(self.root,self.out)

    def test_wrong_lid(self):
        self.change("735200.002-01;1","735200.002;1","Различается L")

    def test_same_length_missing_cut(self):
        self.change("735100.001-02;1","735100.001-01;1","Вырез")

    def test_document(self):
        self.change("001СБ","002СБ","комплект")

    def test_duplicate(self):
        self.change(";2;Корпус",";1;Корпус","позицию")

    def test_missing(self):
        self.change(self.path.read_text(encoding="utf-8").splitlines()[-1]+"\n","","Пропущены")

    def test_zero(self):
        self.change("изделие;4","изделие;0","количество")

    def test_unlisted(self):
        self.change("735100.001;1","735100.011;1","составную")

    def test_formula(self):
        self.change("изделие;4","изделие;=4","заполнение")

    def test_incomplete(self):
        self.path=self.root/"parts.csv"
        self.change("Есть;B","Есть;—","интерфейс")

    def test_list_is_not_a_schematic(self):
        self.change("001Э3", "001ПЭ3", "обозначение Э3")

    def test_unknown_values_do_not_establish_a_fit(self):
        for filename, old, new, field in [
                ("parts.csv", "160 ±0,3", "?", "L, мм"),
                ("parts.csv", ";B\n", ";?\n", "Интерфейс"),
                ("use.csv", "АБВГ.468100.001;", "—;", "исполнение"),
                ("use.csv", "Стандартное изделие", "нет данных", "Компонент")]:
            with self.subTest(field=field):
                path = self.root/filename
                original = path.read_text(encoding="utf-8")
                self.assertIn(old, original)
                path.write_text(original.replace(old, new), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, field):
                    export(self.root, self.out)
                self.assertFalse(self.out.exists())
                path.write_text(original, encoding="utf-8")

    def test_zero_across_family_is_not_a_common_fitted_part(self):
        self.path.write_text(self.path.read_text(encoding="utf-8").replace("Стандартное изделие;4", "—;0"),
                             encoding="utf-8")
        export(self.root, self.out)
        wb = load_workbook(self.out)
        self.addCleanup(wb.close)
        self.assertEqual(wb["Состав"]["C5"].value, "Не входит ни в одно")

    def test_substitution_quantity_and_nonmatching_suffixes(self):
        data = self.path.read_text(encoding="utf-8")
        # Same count, different extra component. The drawing and list may cover different groups.
        data = data.replace("Стандартное изделие;4", "Винт-А;4", 1)
        data = data.replace("Стандартное изделие;4", "—;0", 1)
        data = data.replace("АБВГ.468100.001-02ПЭ3", "АБВГ.468100.001ПЭ3")
        # Parent -02 selects enclosure -07 and lid -01, independently.
        parts = self.root / "parts.csv"
        parts.write_text(parts.read_text(encoding="utf-8").replace("735100.001-02", "735100.001-07"),
                         encoding="utf-8")
        data = data.replace("735100.001-02", "735100.001-07")
        long_pos = "99999999999999999"
        self.path.write_text(data.replace(";4;Винт", f";{long_pos};Винт"), encoding="utf-8")
        export(self.root, self.out)
        wb = load_workbook(self.out)
        self.addCleanup(wb.close)
        rows = list(wb["Состав"].values)
        self.assertEqual(rows[4][0], long_pos)
        self.assertEqual(rows[4][2:], ("Переменные", "Винт-А\n4 шт.", "Не входит", "Стандартное изделие\n4 шт."))
        self.assertEqual(rows[0][-1], "АБВГ.468100.001-02")
        self.assertEqual(rows[2][-1], "АБВГ.735100.001-07\n1 шт.")
        self.assertEqual(rows[3][-1], "АБВГ.735200.002-01\n1 шт.")
        self.assertEqual(rows[2][2], "Переменные")

    def test_changed_quantity_only(self):
        self.path.write_text(self.path.read_text(encoding="utf-8").replace("изделие;4", "изделие;6", 1),
                             encoding="utf-8")
        export(self.root, self.out)
        wb = load_workbook(self.out)
        self.addCleanup(wb.close)
        self.assertEqual(wb["Состав"]["C5"].value, "Переменные")


if __name__=="__main__":
    unittest.main()
