from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from openpyxl import load_workbook, Workbook

import normbook
import norms


class RegisterTests(TestCase):
    def test_external_only_on_official_card(self):
        wb=Workbook()
        cell=wb.active["A1"]
        normbook._write(cell,"=A2")
        self.assertEqual(cell.data_type,"s")
        for u in ["file:///tmp/x","http://protect.gost.ru/gost/details/"+"0"*36,
                  "https://protect.gost.ru.invalid/example","https://protect.gost.ru/gost/details/example"]:
            with self.assertRaises(ValueError):
                normbook._link(cell,u)

    def test_register_offline_and_links(self):
        with TemporaryDirectory() as work:
            folder=Path(work)
            file=folder/"review.xlsx"
            result=normbook.build(file,folder/"empty")
            docs,rules=norms.database()
            self.assertEqual(result["Реестр РФ"],len(docs))
            self.assertEqual(result["Правила"],len(rules))
            self.assertFalse((folder/"empty").exists())
            book=load_workbook(file)
            try:
                self.assertEqual(book["Сводка"]["A5"].hyperlink.location,"'Реестр РФ'!A1")
                self.assertTrue(book["Изменения"]["C5"].hyperlink.target.startswith("https://protect.gost.ru/"))
                card=next(row for row in book["Реестр РФ"].iter_rows(min_row=5) if row[0].value=="ГОСТ 2.701-2008")
                self.assertTrue(card[0].hyperlink.target.startswith("https://protect.gost.ru/"))
                self.assertEqual(card[5].value.date().isoformat(),"2009-07-01")
                self.assertTrue(all(c.data_type!="f" for ws in book for row in ws for c in row))
                with self.assertRaises(ValueError):
                    normbook.save(book,file)
            finally:
                book.close()
