"""Deceptively similar claims in temporary synthetic handbook fragments."""
import csv
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import conflicts


class LanguageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ref = self.root / "references"
        self.ref.mkdir()
        self.entry = self.root / "SKILL.md"
        self.notes = self.ref / "notes.md"
        self.csv = self.ref / "rules.csv"
        shutil.copyfile(conflicts.ROOT / "references/rules.csv", self.csv)
        self.entry.write_text("", encoding="utf-8")

    def check_examples(self, bad, good):
        """One short paragraph per case, including expected rule attribution."""
        lines = list(bad.values()) + list(good)
        self.notes.write_text("\n\n".join(lines), encoding="utf-8")
        issues = conflicts.scan(self.root)
        grouped = {}
        for issue in issues:
            grouped.setdefault(issue["line"], []).append(issue["code"])
        for n, (code, text) in enumerate(bad.items()):
            with self.subTest(bad=text):
                self.assertIn(code.split("/")[0], grouped.get(2*n+1, []))
        for n, text in enumerate(good, len(bad)):
            with self.subTest(good=text):
                self.assertNotIn(2*n+1, grouped)

    def test_graphics(self):
        self.check_examples({
            "S-Width": "Для линий связи диапазон толщины от 0,1 до 1 мм.",
            "S-Width/project": "В проекте принята толщина линий связи 1100 мкм.",
            "S-Width/single": "Толщина проводника на схеме только 0,35 мм по ГОСТ.",
            "S-Preferred": "Рекомендуемая толщина связей от 0,35 до 0,45 мм.",
            "S-Gap/1": "Минимум между линиями одного УГО 0,8 мм.",
            "S-Gap/2": "Расстояние между отдельными УГО должно быть не менее 1,9 мм.",
            "S-Gap/3": "Достаточно 2 мм между соседними параллельными линиями связи.",
            "S-Gap/strict": "По ГОСТ между параллельными связями более 3 мм.",
            "S-Link": "На межлистовом переходе стрелка обязательна.",
            "S-Link/negated": "На межлистовом переходе стрелка не запрещена.",
            "S-Link/other": "На другой лист веди линию со стрелкой.",
            "S-Path": "На принципиальной схеме наклонные участки запрещены.",
            "F-Size": "Шрифт 1,8 мм рекомендуется для типа Б.",
        }, [
            "По ГОСТ 2.701-2008 для связей диапазон 0,20…1,00 мм, предпочтительно 300–400 мкм.",
            "Для связей рекомендуется толщина от 0.3 мм до 400 мкм.",
            "В проекте толщина связей от 0,35 до 0,45 мм.",
            "Толщина связей 0,5 мм допустима, хотя она не входит в рекомендованный диапазон.",
            "На плате толщина медных проводников от 18 до 35 мкм.",
            "Толщина линий рамки от 0,5 до 1,4 мм, у связей другие правила.",
            "В проекте между отдельными УГО не менее 3 мм.",
            "Между параллельными связями оставлено 5 мм.",
            "Неверно — между параллельными связями 2 мм.",
            "Не уменьшай расстояние между отдельными УГО до 1 мм.",
            "Зазор между отдельными УГО 1 мм недопустим.",
            "Для связей не допускается диапазон от 0,1 до 0,15 мм.",
            "На Э3 обрыв внутри одного листа со стрелкой не путай с межлистовым переходом.",
            "Между параллельными размерными линиями минимум 7 мм.",
            "У межлистовой связи не ставь стрелку.",
            "При переходе на другой лист линия со стрелкой не допускается.",
            "Внутри одного листа при вынужденном обрыве поставь стрелки.",
            "В шаблоне наклонные участки запрещены.",
            "Размер шрифта 1,8 мм для типа А не допускается.",
            "Размер 1,8 мм для типа Б не рекомендуется.",
        ])

    def test_list_and_title(self):
        self.check_examples({
            "P-Inline": "На бумажной схеме до основной надписи от перечня зазор не менее 8 мм.",
            "P-Separate": "Для электронного КД перечень на первом листе разрешён.",
            "P-Separate/omit": "Отдельный перечень в электронной документации не требуется.",
            "P-A4": "Выполняй самостоятельную ПЭ3 на А3.",
            "P-Blank": "ГОСТ 2.701-2008 предписывает одну незаполненную строку между группами.",
            "separator/omit": "Между буквенными группами допускается не оставлять пустую строку.",
            "separator": "Между группами в ПЭ3 две свободные строки.",
            "P-Zone": "При зонировании схемы графа «Зона» в ПЭ3 необязательна.",
            "F-Frame": "На втором листе Э3 форма 1 недопустима.",
            "F-Frame/reordered": "Форма 1 на следующих листах Э3 не допускается.",
            "F-Frame/2": "На последующих листах Э3 допускается исключительно форма 2а.",
            "T-Title": "Заголовок «Технические требования» ставь всегда.",
            "T-Large": "На листе А4 допускается верхний правый угол для ТТ.",
            "T-Large/max": "Верхний правый угол, от верхней рамки 10 мм, ширина колонки до 190 мм.",
        }, [
            "На первом листе бумажной схемы возможен перечень.",
            "Для Э3 используй А3, для ПЭ3 используй А4.",
            "На бумажной схеме зазор от перечня до основной надписи не менее 12 мм.",
            "В электронной КД не допускается размещать перечень на первом листе.",
            "В электронной КД перечень не на первом листе, а отдельно.",
            "В ПЭ3 на новом листе не нужна пустая строка между группами.",
            "Внутри группы не оставляй пустых строк.",
            "Две пустые строки между группами запрещены.",
            "Не оставляй две пустые строки между буквенными группами.",
            "Три пустые строки между группами не требуются.",
            "Между группами нельзя оставлять две пустые строки.",
            "По условиям проекта между группами оставляй две пустые строки.",
            "В импортном CSV между группами две пустые строки.",
            "ГОСТ не требует ровно одну пустую строку в перечне.",
            "Между буквенными группами оставь не две пустые строки, а одну.",
            "Для последующих листов Э3 допускается не только форма 2а.",
            "На последующих листах ПЭ3 применяется только форма 2а.",
            "На последующих листах в программе генератора только форма 2а.",
            "Для А4 не ставь ТТ в правый верхний угол.",
            "На листе А4 правый верхний угол для ТТ недопустим.",
            "Заголовок ТТ не всегда нужен.",
        ])

    def test_connectors_and_project(self):
        self.check_examples({
            "connector": "По ГОСТ 2.702-2011 ширина графы «Конт.» обязательна 10 мм.",
            "connector/size": "«Конт.» 11 мм, «Цепь» от 14 мм.",
            "priority": "Шаблон проекта отменяет обязательные требования ГОСТ.",
            "project": "Локальный профиль изделия игнорируй.",
            "fit": "Отсутствие DNP означает установку.",
            "E-Port/modal": "По п. 5.3.25 вместо УГО должна быть таблица.",
            "E-Port": "По п. 5.3.25 таблица взамен УГО обязательна.",
            "port-order": "По п. 5.3.25 контакты строго по возрастанию.",
            "table": "По п. 6.8.5 высота строки должна быть не менее 7,9 мм.",
            "table/head": "По п. 6.8.5 головку отделяют одинарной линией.",
            "E-Number": "Позиционные обозначения нумеруй с нуля.",
            "E-Code": "Для буквенных кодов элементов используй кириллицу.",
            "E-Pin": "Контактам присвой условные номера без пояснения.",
            "E-Sum": "При соединении для заданного значения общий параметр не указывай.",
            "grounds": "Назначай PE по имени GND.",
            "thr": "Наличие отверстия само по себе подтверждает THR.",
            "dnp": "DNP и исключение из BOM — одно и то же.",
            "font": "По умолчанию для выпуска Э3 выбери OSIFont.",
        }, [
            "По требованию проекта «Конт.» 12 мм, «Цепь» 18 мм.",
            "Для длинных номеров «Конт.» 16 мм после расширения.",
            "По договору с заказчиком обязательна таблица вместо УГО.",
            "В шаблоне таблица вместо УГО обязательна.",
            "Таблица по п. 5.3.25 не обязательна.",
            "По п. 5.3.26 номера контактов строго по возрастанию.",
            "Для таблицы по п. 6.8.5 высота строк не менее 8 мм.",
            "Для кода документа используй кириллицу, для буквенных кодов элементов латиницу.",
            "Условные номера контактов без пояснения не допускаются.",
            "Не назначай PE по имени GND.",
            "AGND и DGND объединяй в указанной точке согласно схеме изделия.",
            "Наличие отверстия само по себе не подтверждает THR.",
            "DNP и исключение из BOM не одно и то же.",
            "Для черновика используй OSIFont, для выпуска GOST.",
            "Для выпуска не используй OSIFont.",
            "Для итоговой Э3 используй GOST, а не OSIFont.",
            "Не игнорируй локальный профиль проекта.",
            "Профиль проекта не отменяет обязательные требования ГОСТ.",
            "Шаблон не выше требований ГОСТ.",
            "Отсутствие DNP не означает установку.",
            "В исходном SVG используй OSIFont для метрик.",
        ])

    def test_polarity_and_scope(self):
        self.entry.write_text(
            "На Э3 допускается показать резервный контакт.\n"
            "Для Э4 требуется нанести маркировку жгута.\n"
            "На Э2 не требуется наносить отдельную стрелку.\n", encoding="utf-8")
        self.notes.write_text(
            "Запрещено изображать резервный контакт на Э3.\n"
            "Для Э4 допускается не наносить маркировку жгута.\n"
            "На Э2 необходимо наносить отдельную стрелку.\n"
            "Запрещено изображать резервный контакт на Э4.\n"
            "При наличии зоны на Э3 нельзя показывать резервный контакт.\n"
            "На Э2 разрешено наносить отдельную стрелку.\n"
            "Не запрещено показывать резервный контакт на Э3.\n", encoding="utf-8")
        issues = conflicts.scan(self.root)
        pairs = [(r["line"], r["basis"]["file"], r["basis"]["line"]) for r in issues]
        self.assertIn((1, "SKILL.md", 1), pairs)
        self.assertIn((2, "SKILL.md", 2), pairs)
        self.assertIn((3, "SKILL.md", 3), pairs)
        self.assertFalse(any(n in (4, 5, 6) for n, _, _ in pairs))

    def test_recommendation_is_neither_a_requirement_nor_a_ban(self):
        self.entry.write_text(
            "На Э3 рекомендуется отмечать резервные контакты.\n"
            "На Э4 не рекомендуется наносить отдельную стрелку.\n", encoding="utf-8")
        self.notes.write_text(
            "На Э3 не требуется отмечать резервные контакты.\n"
            "На Э4 разрешено наносить отдельную стрелку.\n"
            "На Э3 запрещается отмечать резервные контакты.\n"
            "На Э4 требуется нанести отдельную стрелку.\n", encoding="utf-8")
        issues = conflicts.scan(self.root)
        self.assertEqual([(i["line"], i["basis"]["line"]) for i in issues], [(3, 1), (4, 2)])
        self.assertTrue(all("рекомендацию" in i["message"] for i in issues))

    def test_equivalent_units_and_closed_ends(self):
        self.entry.write_text(
            "Высота окна панели должна быть не менее 10 мм.\n"
            "Диаметр отверстия корпуса от 2 до 3 мм.\n"
            "Зазор между клеммами X1 не более 500 мкм.", encoding="utf-8")
        self.notes.write_text(
            "Высота окна панели меньше 1 см.\n"
            "Диаметр отверстия корпуса 3000 мкм.\n"
            "Зазор между клеммами X1 ≥ 0,51 мм.\n"
            "Высота окна панели 10 мм.\n"
            "Зазор между клеммами X2 ≥ 0,51 мм.", encoding="utf-8")
        results = conflicts.scan(self.root)
        self.assertEqual([(i["line"], i["basis"]["line"]) for i in results if i["basis"]["file"] == "SKILL.md"],
                         [(1, 1), (3, 3)])

    def test_rule_basis_and_standardwatch(self):
        import standardwatch
        self.notes.write_text("На межлистовом переходе поставь стрелку.", encoding="utf-8")
        with patch.object(conflicts, "ROOT", self.root), patch.object(standardwatch, "fetch", side_effect=AssertionError):
            result = standardwatch.run(self.root/"rf", "local")
        saved = json.loads((self.root/"rf/report.json").read_text(encoding="utf-8"))
        self.assertEqual(result["conflicts"], saved["conflicts"])
        issue, = [v for v in saved["conflicts"] if v["file"] == "references/notes.md"]
        self.assertIn("поставь стрелку", issue["excerpt"])
        self.assertIn("без стрелки", issue["basis"]["excerpt"])
        self.assertEqual(issue["basis"]["file"], "references/rules.csv")
        self.assertEqual(issue["rule"]["id"], "S-Link")
        self.assertEqual(issue["rule"]["clause"], "5.5.3")
        self.assertEqual(issue["rule"]["kind"], "!")
        self.assertIn("references/rules.csv:", issue["message"])

    def test_profile_attribution(self):
        (self.ref/"profile.md").write_text(
            "В оформленном перечне оставляй одну пустую строку между группами.", encoding="utf-8")
        self.notes.write_text("В ПЭ3 между группами оставляй две пустые строки.", encoding="utf-8")
        issue, = conflicts.scan(self.root)
        self.assertEqual(issue["basis"]["file"], "references/profile.md")
        self.assertEqual(issue["rule"]["kind"], "+")
        self.assertEqual(issue["rule"]["id"], "P-Blank")

    def test_profile_is_itself_corrupted(self):
        (self.ref/"profile.md").write_text(
            "Компактный профиль. «Конт.» 11 мм, «Цепь» от 15 мм.", encoding="utf-8")
        (self.ref/"connectors.md").write_text(
            "«Конт.» у проводов. Стартовые ширины 10 и 15 мм.", encoding="utf-8")
        issue, = conflicts.scan(self.root)
        self.assertEqual(issue["file"], "references/profile.md")
        self.assertEqual(issue["basis"]["file"], "references/connectors.md")
        self.assertEqual(issue["rule"]["id"], "E-Port")

    def test_profile_headings(self):
        self.notes.write_text("""## Профиль проекта Л

Для ПЭ3 требуются две пустые строки между группами.
Высота окна панели 10 мм.
На Э3 разрешено изображать резервные контакты.

### Условные знаки

Таблица вместо УГО обязательна.

## Профиль проекта Б

Высота окна панели 12 мм.
На Э3 не допускается показывать резервные контакты.
Для связей выбрана толщина 0,15 мм.
По ГОСТ таблица вместо УГО обязательна.

## Общие настройки

Между группами в ПЭ3 две пустые строки.
""", encoding="utf-8")
        issues = conflicts.scan(self.root)
        self.assertEqual([i["code"] for i in issues], ["S-Width", "E-Port", "separator"])
        self.assertIn("проекта б", issues[0]["scope"])
        self.assertNotIn("scope", issues[-1])

    def test_corrupted_live_paragraphs(self):
        source = conflicts.ROOT / "references"
        # Later advice to widen the columns must not hide a changed initial size.
        examples = [
            ("profile", "«Конт.» 10 мм", "«Конт.» 11 мм", "connector"),
            ("profile", "25 × 24 мм", "27 × 24 мм", "connector"),
            ("connector-standards", "по возрастанию", "по убыванию", "port-order"),
            ("forms", "рекомендовано 0,3", "обязательно 0,3", "S-Width"),
            ("forms", "отдельных УГО от 2", "отдельных УГО от 1", "S-Gap"),
            ("multisheet", "без стрелки", "со стрелкой", "S-Link"),
        ]
        lines = []
        for name, old, new, _ in examples:
            docs = (source / f"{name}.md").read_text(encoding="utf-8").splitlines()
            lines.append(next(line for line in docs if old in line).replace(old, new))
        self.notes.write_text("\n\n".join(lines), encoding="utf-8")
        issues = conflicts.scan(self.root)
        self.assertEqual([(i["line"], i["code"]) for i in issues],
                         [(2*n+1, item[-1]) for n, item in enumerate(examples)])

    def test_inventories(self):
        (self.ref/"catalog.csv").write_text("Обозначение\nДокумент А\nДокумент Б\n", encoding="utf-8")
        self.notes.write_text(
            "В реестре 1 разных обозначений.\n"
            "Сводный реестр содержит 2 записи.\n"
            "В версии 3.0 в реестре 1 разных обозначений.\n"
            "Карточки содержат 1 решение по 2 редакциям.", encoding="utf-8")
        self.assertEqual([(i["line"], i["basis"]["field"]) for i in conflicts.scan(self.root)],
                         [(1, "Обозначение"), (4, "id"), (4, "standard")])

    def test_wrapped_and_quoted(self):
        self.notes.write_text(
            "<!-- Между группами две пустые строки. -->\n"
            "Неверно — между группами две пустые строки.\n"
            "Между группами две пустые строки?\n"
            "~~~txt\nМежду группами две пустые строки.\n~~~\n"
            "Между группами\nоставляй две пустые строки.\n", encoding="utf-8")
        self.assertEqual([i["line"] for i in conflicts.scan(self.root)], [7])

    def test_csv_quotes_and_multiline(self):
        with self.csv.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        rows[0]["check"] += "\nПримечание, только для теста."
        second = next(i for i, row in enumerate(rows) if row["id"] == "P-Blank")
        rows[second]["kind"] = "!"
        with self.csv.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
        issue, = conflicts.scan(self.root)
        self.assertEqual(issue["line"], second + 3)
        self.assertEqual(issue["rule"]["id"], "P-Blank")


if __name__ == "__main__":
    unittest.main()
