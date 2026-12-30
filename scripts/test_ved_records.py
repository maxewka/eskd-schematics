"""One physical observation cannot fill a different position in an operating set."""
from copy import deepcopy
import csv
from pathlib import Path
import tempfile
import unittest

from shopdata import write_csv
import ved
from ved_records import HEADER

EX=Path(__file__).resolve().parents[1]/"examples"
SOURCE=EX/"installation"
CABLE=EX/"interconnect/cable"


class PackingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.folder=Path(tmp.name)/"blank"
        cls.v=ved.build(SOURCE,cls.folder,cable=CABLE,check_only=True)
        with (cls.folder/"packing.csv").open(encoding="utf-8-sig",newline="") as src:
            reader=csv.reader(src,strict=True)
            cls.header=next(reader)
            cls.rows={x[1]:x for x in reader}

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.sample=deepcopy(self.rows)
        for row in self.sample.values():
            row[9:]=["да",row[5],row[6],"УЧ-1","Условная запись","40" if row[4].startswith("Папка №") else ""]

    def compare(self,rows,name="output"):
        path=self.root/(name+".csv")
        write_csv(path,self.header,rows)
        return ved.build(SOURCE,self.root/name,cable=CABLE,records=path)

    def test_blank_rows_and_contents(self):
        self.assertEqual(self.header,list(HEADER))
        self.assertEqual(len(self.rows),17)
        self.assertTrue(all(x[9:]==[""]*6 for x in self.rows.values()))
        self.assertTrue(all(x[0]==self.v["source_id"] for x in self.rows.values()))
        self.assertEqual(self.rows["D01-1"][5:8],["1","Папка № 1","Футляр № 1 / Коробка № 1"])
        self.assertEqual(self.rows["P03"][4:8],["Футляр № 1","","Коробка № 1",""])
        self.assertNotIn("printing",self.v)
        check=self.compare(self.rows.values())
        self.assertFalse(check["ok"])
        self.assertEqual(check["comparison"]["observed"],0)
        self.assertEqual(len(check["comparison"]["missing"]),17)

    def test_complete_rehearsal_is_not_a_release(self):
        v=self.compare(reversed(list(self.sample.values())))
        self.assertTrue(v["ok"])
        self.assertFalse(v["complete"])
        self.assertEqual(v["comparison"]["matching"],17)
        self.assertEqual(v["source_id"],self.v["source_id"])
        self.assertEqual(v["verified_drafts"],0)
        self.assertIn("ПРИМЕР.020ПС ред. 1",v["missing"])
        self.assertIn("ПРИМЕР.020РЭ ред. 1",v["missing"])
        self.assertEqual(set(v["sha256"]),{"REVIEW.md","comparison.csv"})
        self.assertNotIn("УЧ-1",(self.root/"output"/"checks.json").read_text(encoding="utf-8"))

    def test_missing_folder_does_not_remove_its_documents(self):
        self.sample["P01"][9:12]=["нет","",""]
        self.sample["P01"][14]=""
        del self.sample["D01-1"]
        self.sample["D05-2"][11]="Папка № 1"
        self.sample["D12-1"][10]="2"
        check=self.compare(self.sample.values())
        c=check["comparison"]
        self.assertFalse(check["ok"])
        self.assertEqual(c["matching"],13)
        self.assertEqual(c["missing"],["D01-1"])
        self.assertEqual(c["outcomes"]["D05-2"],"иное место")
        self.assertEqual(c["outcomes"]["P01"],"отсутствует")
        self.assertEqual(c["outcomes"]["D12-1"],"иной экземпляр")

    def test_folder_volume_is_distinct_from_number_of_documents(self):
        for count,problem in (("500",None),("501","VE_LIMIT"),("7","VE_SHORT")):
            self.sample["P01"][14]=count
            check=self.compare(self.sample.values(),name="seen"+count)
            self.assertEqual(check["folders"][0]["actual"],int(count))
            if problem is None:
                self.assertTrue(check["ok"])
                self.assertFalse(check["complete"])
            else:
                self.assertFalse(check["ok"])
                self.assertEqual(check["issues"][0]["code"],problem)
        for key,value in (("P03","4"),("P02",""),("D01-1","2"),("P01","2,1")):
            wrong=deepcopy(self.sample)
            wrong[key][14]=value
            with self.subTest(key=key),self.assertRaises(ValueError):
                self.compare(wrong.values(),name="wrong"+key)

    def test_immutable_reference_and_identity(self):
        cases=[(0,"0"*64),(1,"D02-1"),(2,"Другая ВЭ"),(3,"2"),(5,"22"),(6,"Папка № 2"),(8,"да"),
               (9,"есть"),(9,"нет"),(10,""),(10,"2"),(11,""),(12,"Иное изделие"),(13,"=2+2")]
        for n,(index,value) in enumerate(cases):
            bad=deepcopy(self.sample)
            bad["D01-1"][index]=value
            with self.subTest(field=index,value=value),self.assertRaises(ValueError):
                self.compare(bad.values(),str(n))
            self.assertFalse((self.root/str(n)).exists())


if __name__=="__main__":
    unittest.main()
