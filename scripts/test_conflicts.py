"""Regression cases for amendments made in temporary copies only."""
import csv
from pathlib import Path
import shutil
import tempfile
import unittest

import conflicts


class ConflictsTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        ref = self.root / "references"
        ref.mkdir()
        self.skill = self.root / "SKILL.md"
        self.skill.write_text("", encoding="utf-8")
        self.notes = ref / "notes.md"
        self.cards = ref / "rules.csv"
        shutil.copyfile(conflicts.ROOT / "references/rules.csv", self.cards)

    def test_published(self):
        self.assertEqual(conflicts.scan(), [])

    def test_changed_cards(self):
        with self.cards.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        changes = {
            "S-Width": ("rule", "Диапазон от 0,25 до 1,0 мм."),
            "S-Sheets": ("kind", "!"),
            "S-Device": ("rule", "Любая группа в перечне всегда одна позиция."),
            "S-One": ("rule", "При разделении создавай отдельные перечни."),
            "S-Many": ("rule", "Записывай все позиции в каждый перечень."),
            "S-Break": ("kind", "!"),
            "S-Notes": ("rule", "Общие указания только над основной надписью."),
            "P-Basis": ("rule", "Наименование берут из прайса поставщика."),
            "P-Extra": ("kind", "!"),
            "E-Adjust": ("rule", "Все резисторы со звёздочкой."),
            "E-Choice": ("kind", "+"),
            "E-Inset": ("pages", "14"),
            "E-Block": ("rule", "Заменившей УГО таблице присвой номер контакта."),
            "E-Inner": ("kind", "+"),
            "E-Reuse": ("rule", "Схема всегда только при первом вхождении."),
            "E-Mount": ("kind", "!"),
            "E-Place": ("rule", "Размещение произвольно."),
            "S-Preferred": ("kind", "!"),
            "S-Gap": ("rule", "Между линиями одного УГО 1, между отдельными УГО 3, между параллельными связями 2."),
            "E-Port": ("rule", "Таблица обязательна."),
            "P-Blank": ("rule", "Примечание требует две пустые строки."),
            "P-Inline": ("scope", "ПЭ3"),
            "P-Line": ("rule", "Общая строка для элементов одного типа с одинаковыми параметрами и непоследовательными номерами."),
            "P-Heading": ("rule", "Общее наименование при одинаковых наименованиях без сверки букв."),
            "P-Group": ("pages", "12"),
            "E-Multi": ("rule", "В адресной таблице без отдельных контактов укажи номера по убыванию."),
            "E-Local": ("rule", "Всегда записывай полный путь вместе с позицией."),
            "S-Path": ("rule", "Отдельные наклонные участки недопустимы."),
            "F-Frame": ("rule", "Графический КД начинает форма 1, далее 2а."),
            "M-Dim": ("rule", "Повторять размер запрещено без исключений."),
            "D-Use": ("kind", "~"),
            "E-Sum": ("clause", "5.3.25"),
        }
        with self.cards.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
            writer.writeheader()
            for row in rows:
                if row["id"] in changes:
                    field, value = changes[row["id"]]
                    row[field] = value
                writer.writerow(row)
        issues = conflicts.scan(self.root)
        for n, row in enumerate(rows, 2):
            if row["id"] in changes:
                with self.subTest(key=row["id"]):
                    self.assertTrue(any(i["file"] == "references/rules.csv" and i["line"] == n
                                        and row["id"] in i["message"] for i in issues), issues)

    def test_changed_instructions(self):
        bad = [
            "По ГОСТ требуется ровно одна пустая строка между группами.",
            "Между буквенными группами оставляй **две пустые строки**.",
            "Для связей диапазон 0,2–1,0 мм, обязательно 0,3–0,4 мм.",
            "Между соседними параллельными линиями связи от 1,5 мм.",
            "Для электронных КД перечень можно поместить на первом листе.",
            "Э3 на последующих листах допускает только форму 2а.",
            "В межлистовом переходе поставь стрелку.",
            "По п. 5.3.25 обязательна таблица взамен УГО.",
            "Головка и строки по 7 мм, «Конт.» 10 мм.",
            "По ГОСТ 2.702-2011 требуется сетка 25 × 24 мм.",
            "Два контакта обычно занимают 25 × 25 мм.",
            "На формате А4 допустим правый верхний угол для ТТ.",
            "На формате больше А4 допустим верхний правый угол с отступом от верхней рамки от 5 мм.",
            "Размер шрифта 1,8 допускается для типа А.",
            "В таблицах раздела 6 головку отделяют одинарной линией.",
            "По п. 6.8.5 высота строк не менее 6 мм.",
            "Отдельная ПЭ3 выполняется на А3.",
            "В печатной копии Э3 используй PDF из SVG с OSIFont.",
            "Для ПЭ3 нужен `osifont-italic.ttf`.",
        ]
        for path in (self.skill, self.notes):
            path.write_text("\n".join(bad), encoding="utf-8")
        issues = conflicts.scan(self.root)
        for name in ("SKILL.md", "references/notes.md"):
            self.assertEqual({i["line"] for i in issues if i["file"] == name}, set(range(1, len(bad)+1)))

    def test_scope_and_modality(self):
        self.skill.write_text("""На бумажной схеме допускается перечень на первом листе.
В шаблоне Э3 на последующих листах только форма 2а.
Внутри листа при разрыве поставь стрелки.
Для связей диапазон 0.20–1.00 мм, рекомендуется 0,3–0,40 мм.
Для ПЭ3 нужна одна пустая строка между группами по предпочтению пользователя.
ГОСТ не требует ровно одну пустую строку.
В черновике используй OSIFont. Для старого макета OSIFont укажи явно.
~~~text
Между группами оставь две пустые строки.
~~~
""", encoding="utf-8")
        self.assertEqual(conflicts.scan(self.root), [])

    def test_cross_document_negation(self):
        self.skill.write_text("На Э3 допускается выделять цепь цветом.", encoding="utf-8")
        self.notes.write_text("На Э4 нельзя выделять цепь цветом.\nНа Э3 нельзя выделять цепь цветом.",
                              encoding="utf-8")
        issues = conflicts.scan(self.root)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["line"], 2)
        self.assertIn("SKILL.md:1", issues[0]["message"])


if __name__ == "__main__":
    unittest.main()
