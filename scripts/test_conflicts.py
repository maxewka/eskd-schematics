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

    def test_text_rules_preserve_special_cases_and_continuations(self):
        rows={row["id"]:row for _,row in conflicts.cards_from(self.cards)}
        for key,field,invalid in (
            ("TD-Table","scope","Любая таблица Э3"), ("TD-Table","rule","Высота строки ровно 8 мм."),
            ("TD-Grid","kind","!"), ("TD-Grid","rule","Внутренние линии можно всегда не проводить."),
            ("TD-Explain","pages","23"), ("TD-Terms","pages","9"),
            ("TD-Signs","rule","Знак диаметра во всех документах заменяй словом."),
            ("TD-Notes","kind","!"), ("TD-Notes","clause","6.12.3"),
            ("TD-Number","rule","Все примечания имеют номера."),
            ("TD-Row","scope","Все текстовые документы"), ("TD-Row","clause","6.12.7.4"),
            ("TD-Heading","rule","Оставь две строки сверху и снизу."),
            ("TD-Align","rule","В соседней графе начинай с любой строки."),
            ("TD-Type","kind","!"), ("TD-Type","rule","На любом носителе можно начать с последней строки.")):
            with self.subTest(key=key,field=field):
                row = dict(rows[key],**{field:invalid})
                self.assertIn(field,[name for name,_ in conflicts.card_checks(row)])

    def test_shared_designs_keep_scope_and_force(self):
        rows={row["id"]:row for _,row in conflicts.cards_from(self.cards)}
        for key,field,invalid in (
            ("S-Reusable","kind","~"), ("S-Different","kind","!"),
            ("S-Serial","rule","Нумерация с первого листа через точку."),
            ("E-Within","rule","Всегда нумеруй в пределах листа."),
            ("E-DevicePath","clause","5.3.16"), ("E-GroupPath","clause","5.3.15"),
            ("E-Inset","rule","Внутри прямоугольника допускается таблица адресов внешних присоединений."),
            ("F-Deviation","rule","Предельные отклонения размеров букв и цифр ±0,025 мм."),
            ("F-Deviation","pages","3"),
            ("V-SpecA","pages","10"), ("V-Shared","kind","!"),
            ("V-Part","rule","Укажи общее обозначение для любой части."),
            ("V-Continue","rule","Начинай нумерацию с единицы.")):
            with self.subTest(key=key):
                row = dict(rows[key],**{field:invalid})
                self.assertIn(field,[name for name,_ in conflicts.card_checks(row)])

    def test_transition_kind_is_distinct_from_shared_number_and_url(self):
        from conflicts_bindings import transition_bindings
        from conflicts_text import markdown
        ref = self.root / "references"
        shutil.copyfile(conflicts.ROOT / "references/official.json", ref / "official.json")
        shutil.copyfile(conflicts.ROOT / "references/eskd-index.csv", ref / "eskd-index.csv")
        page = ref / "transitions.md"
        original = (conflicts.ROOT / "references/transitions.md").read_text(encoding="utf-8")

        def issues(text):
            page.write_text(text, encoding="utf-8")
            return [x[1] for x in transition_bindings(self.root, list(markdown(page, self.root)))]

        self.assertEqual(issues(original), [])
        for label, wrong in [('Прямая замена', 'Применение в РФ'),
                             ('Применение в РФ', 'Прямая замена'),
                             ('Совпадение номера', 'Прямая замена'),
                             ('Указание по РФ в каталоге института', 'Применение в РФ'),
                             ('Без пары в выборке', 'Совпадение номера')]:
            with self.subTest(label=label):
                damaged = original.replace(f'| {label} |', f'| {wrong} |', 1)
                self.assertEqual(issues(damaged), ['transition-kind'])
        row = next(s for s in original.splitlines() if s.startswith('| [ГОСТ 2.605-68]'))
        self.assertEqual(issues(original.replace(row, '')), ['transition'])
        self.assertEqual(issues(original + '\n' + row), ['transition'])
        self.assertEqual(issues(original.replace('/gost/details/', '/wrong/', 1)), ['transition-url'])
        self.assertIn('transition', issues(original.replace('[ГОСТ 2.605-68]', '[ГОСТ 2.301-68]')))
        self.assertIn('transition-kind', issues(original.replace(row.split('|')[1], ' — ')))
        self.assertIn('transition-date', issues(original.replace('01.10.2027', '01.09.2027')))
        self.assertIn('transition-date', issues(original.replace('с правом досрочного применения', '')))
        index = ref / "eskd-index.csv"
        raw = index.read_text(encoding="utf-8")
        for bad in ["2027-09-01,ГОСТ Р 2.611-2026", "2027-10-01,ГОСТ Р 2.610-2026"]:
            index.write_text(raw.replace('2027-10-01,ГОСТ Р 2.611-2026', bad), encoding='utf-8')
            self.assertEqual(issues(original), ["transition-kind"])
        index.unlink()
        self.assertIn("transition", issues(original))

    def test_inverted_modality_and_lost_exceptions_with_unchanged_kind(self):
        rows={row["id"]:row for _,row in conflicts.cards_from(self.cards)}
        changes=[
            ("S-Sheets","рекомендуется","не рекомендуется"),
            ("S-Sheets","рекомендуется","рекомендуется не"),
            ("P-Extra","рекомендуется","не рекомендуется"),
            ("E-Reuse","рекомендуется","не рекомендуется"),
            ("E-Port","рекомендована","не рекомендована"),
            ("B-Series","предпочтителен","обязателен"),
            ("P-Blank","допускает","не допускает"),
            ("S-Break","допускается","не допускается"),
            ("S-Break","затрудняет","не затрудняет"),
            ("P-Line","разрешена","запрещена"),
            ("P-Line","и последовательными","или последовательными"),
            ("P-Heading","примечанию 3","примечанию 2"),
            ("P-Heading","допускается","обязательно"),
            ("P-Zone","укажи зоны","не указывай зоны"),
            ("P-Separate","возможен","невозможен"),
            ("P-Separate","выполняют","не выполняют"),
            ("F-Zones","рекомендуется разбивка","не рекомендуется разбивка"),
            ("F-Zones","Рекомендуемый шаг","Обязательный шаг"),
            ("F-ZoneOrder","наносите","не наносите"),
            ("F-ZoneOrder","справа налево","слева направо"),
            ("F-ZoneOrder","снизу вверх","сверху вниз"),
            ("F-ZoneOrder","сквозная","не сквозная"),
            ("E-ShortValue","допускается","обязательна"),
            ("E-ShortValue","510 Ом","510 кОм"),
            ("E-ShortValue","уточни спорный верхний предел","верхний предел установлен"),
            ("E-Pin","допускаются","не допускаются"),
            ("E-Pin","поясни","не поясняй"),
            ("E-Pin","повторяй","не повторяй"),
            ("E-PartNote","либо на поле","только на поле"),
            ("E-IO","Рекомендуется","Не рекомендуется"),
            ("E-IO","рекомендованы","не рекомендованы"),
            ("E-External","работает только","работает"),
            ("E-External","Адрес должен","Адрес может"),
            ("E-External","допускаются","обязательны"),
            ("E-Sum","укажи","не указывай"),
            ("D-Main","рекомендован","обязателен"),
            ("D-Use","2.601","2.610"),
            ("D-Family","2.113","2.114"),
            ("V-Size","Не выравнивай","Выравнивай"),
            ("V-SpecA","под его заголовком","в конце раздела"),
            ("V-SpecA","нет ни у одного исполнения","нет у одного исполнения"),
            ("V-Continue","Для базовой спецификации","Для спецификации исполнения"),
            ("V-Continue","нескольких номеров позиций","одного номера позиции"),
            ("M-Dim","Есть исключения","Нет исключения"),
            ("M-Dim","б и ж","б"),
        ]
        for key,before,after in changes:
            with self.subTest(key=key,after=after):
                row=rows[key]
                self.assertIn(before,row["rule"])
                changed=dict(row,rule=row["rule"].replace(before,after))
                self.assertIn("rule",{field for field,_ in conflicts.card_checks(changed)})
        for key,extra in [("P-Extra"," Это не обязательно."),("E-Port"," Это не требуется."),
                          ("P-Line"," Применение не обязательно."),("E-Reuse"," Иные варианты не запрещены.")]:
            with self.subTest(valid=key):
                row=rows[key]
                self.assertEqual(list(conflicts.card_checks(dict(row,rule=row["rule"]+extra))),[])

    def test_scope_and_empty_source_fields(self):
        rows={row["id"]:row for _,row in conflicts.cards_from(self.cards)}
        for key,scope in [("E-ShortValue","ПЭ3"),("E-External","Э5"),("S-One","Э3"),
                          ("E-Sum","Э3"),("F-ZoneOrder","Графические КД")]:
            with self.subTest(key=key):
                field,reason=next(conflicts.card_checks(dict(rows[key],scope=scope)))
                self.assertEqual(field,"scope")
                self.assertIn(rows[key]["scope"],reason)
        original=self.cards.read_text(encoding="utf-8-sig")
        for altered in [original.replace(",pages,",",pages,pages,",1),
                        original.replace(",5.3.20,11 12,",",5.3.20,   ,")]:
            self.cards.write_text(altered,encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"rules.csv"):
                conflicts.scan(self.root)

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
