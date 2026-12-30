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
            docs,rules=norms.search_database()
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
                self.assertTrue(card[8].hyperlink.location.startswith("'Правила'!A"))
                entries={row[0].value:row for row in book["Правила"].iter_rows(min_row=5)}
                self.assertEqual(entries["MC-List"][3].value,"—")
                self.assertEqual(entries["MC-List"][4].value,rules["MC-List"]["print_pages"])
                self.assertEqual(entries["E-Multi"][4].value,"—")
                printed=entries["U-PhoneWall"]
                self.assertEqual((printed[2].value,printed[4].value),("табл.1, п.11б","2"))
                link=printed[4].hyperlink.location.split("!")[1]
                dst=book["Страницы"][link].row
                self.assertEqual(book["Страницы"][f"B{dst}"].value,2)
                self.assertEqual(book["Страницы"][f"E{dst}"].value,rules["U-PhoneWall"]["page_sources"]["2"]["sha256"])
                self.assertIsNone(book["Страницы"][f"D{dst}"].hyperlink)
                self.assertTrue(all(c.data_type!="f" for ws in book for row in ws for c in row))
                with self.assertRaises(ValueError):
                    normbook.save(book,file)
            finally:
                book.close()
