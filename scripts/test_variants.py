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


if __name__=="__main__":
    unittest.main()
