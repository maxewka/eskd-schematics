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

    def test_sheet_topology_and_recommendations(self):
        self.check_examples({
            "S-Sheets": "По ГОСТ электронная Э3 должна быть выполнена на одном листе.",
            "S-Sheets/other": "Электронную схему обязательно выполняй однолистной.",
            "S-Break": "Обрыв цепи в пределах одного листа оформляй без стрелок.",
            "S-Break/reverse": "Внутри листа у обрыва стрелки не нужны.",
            "S-One": "Для одной Э3 на каждом листе должен быть свой перечень.",
            "E-Sum": "Для всех параллельно включённых конденсаторов укажи суммарную ёмкость.",
            "E-Sum/other": "При любом последовательном соединении всегда пиши общий параметр.",
        }, [
            "Электронную схему рекомендуется выполнять однолистной с делением при печати.",
            "На нашем проекте электронная схема всегда на одном листе.",
            "По ТЗ электронную Э3 обязательно выполнить на одном листе.",
            "ГОСТ не требует выполнять электронную Э3 только на одном листе.",
            "В пределах одного листа обрывы сопровождаются стрелками.",
            "Межлистовой переход оформляй без стрелок.",
            "Для одной Э3 на нескольких листах перечень общий.",
            "Не для всех параллельных элементов нужен суммарный параметр.",
            "Для всех параллельных конденсаторов, соединённых для заданного значения, укажи общий параметр.",
        ])

    def test_scheme_sheet_size_is_not_fixed(self):
        self.check_examples({
            "S-Format": "По ГОСТ 2.701-2008 Э3 выполняется только на А0.",
            "S-Format/other": "ГОСТ требует для Э3 формат А3.",
            "S-Format/absolute": "Принципиальная схема всегда на A1.",
        }, [
            "По ТЗ данного проекта Э3 только на А0.",
            "Для новой Э3 по профилю сначала попробуй А3.",
            "ГОСТ 2.701-2008 не требует для Э3 формат А3.",
            "ГОСТ 2.701-2008 допускает Э3 на А0.",
            "По ГОСТ самостоятельный перечень ПЭ3 выполняют на А4.",
        ])

    def test_zoning_choice_order_and_list_are_three_different_checks(self):
        examples=[
            ("Зоны для графических КД больше А4 обязательны.", "zones","F-Zones","~"),
            ("По ГОСТ Р 2.104-2023 шаг отметок зон обязателен.", "zones","F-Zones","~"),
            ("При разбиении на зоны цифры идут слева направо.", "F-ZoneOrder","F-ZoneOrder","!"),
            ("Разбивка на зоны. Латинские буквы наносят сверху вниз.", "F-ZoneOrder","F-ZoneOrder","!"),
            ("Нумерацию зон на каждом листе начинай с единицы.", "F-ZoneOrder","F-ZoneOrder","!"),
            ("При зонировании Э3 графа «Зона» в ПЭ3 только рекомендована.", "P-Zone","P-Zone","!"),
        ]
        good=[
            "По ТЗ для графических КД формата больше А4 зоны обязательны.",
            "Для графических КД больше А4 разбиение на зоны не обязательно.",
            "Для графических КД больше А4 зоны рекомендованы.",
            "При разбиении на зоны графического КД больше А4 нумерация по горизонтали должна быть сквозной.",
            "При разбиении на зоны цифры идут справа налево, а не слева направо.",
            "При разбиении на зоны не нумеруй зоны на каждом листе заново.",
            "На листе печатной платы зоны монтажа. Цифры идут слева направо.",
            "При зонировании Э3 не опусти графу «Зона» в ПЭ3.",
        ]
        self.notes.write_text("\n\n".join([s for s,*_ in examples]+good),encoding="utf-8")
        issues=conflicts.scan(self.root)
        self.assertEqual([(i["line"],i["code"],i["rule"]["id"],i["rule"]["kind"]) for i in issues],
                         [(2*n+1,*expected) for n,(_, *expected) in enumerate(examples)])
        self.assertTrue(all(i["basis"]["file"]=="references/rules.csv" for i in issues))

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
            "P-Inline/scope": "По п. 5.7.3 в самостоятельном ПЭ3 до основной надписи обязателен зазор не менее 12 мм.",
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
            "Проект задаёт зазор 8 мм между отдельным перечнем и основной надписью.",
            "Пункт 5.7.3 не задаёт зазор от самостоятельного ПЭ3 до основной надписи.",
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
            "table/obsolete": "По п. 6.8.5 высота строк не менее 8 мм.",
            "table/only": "По п. 6.8.5 головку отделяют только двойной линией.",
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
            "В шаблоне таблицы по п. 6.8.5 высота строк не менее 8 мм.",
            "По п. 6.8.5 головку выделяют полужирным шрифтом.",
            "По п. 6.8.5 при отсутствии горизонтальных линий допускается не выделять головку.",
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

    def test_device_tables_are_permitted_on_different_sides_of_the_rectangle(self):
        wrong = [
            "Внутри прямоугольника устройства допускается заменить УГО входов и выходов "
            "таблицами характеристик цепей или характеристик с адресами внешних подключений.",
            "По ГОСТ 2.702-2011, п. 5.3.29 адреса внешних присоединений помещают внутри прямоугольника.",
            "На Э3 таблицу с адресами внешних присоединений всегда помещай в прямоугольнике устройства.",
            "| Устройство, пп. 5.3.29–5.3.30 | Внутри прямоугольника обязательны таблицы вместо УГО входов. |",
            "| Устройство, п. 5.3.29 | Вместо УГО обязательна таблица. |",
            "Пункт 5.3.29 требует помещать таблицы характеристик цепей в прямоугольнике.",
            "По п. 5.3.29 вне прямоугольника запрещены таблицы с адресами внешних присоединений.",
            "**Э3, п. 5.3.29, рис. 13–14.** Адреса внешних присоединений обязательно показать вне прямоугольника.",
            "На Э3 внутри прямоугольника устройства не допускаются таблицы характеристик цепей.",
            "На Э3 в прямоугольнике всегда помещают таблицы вместо УГО входов и выходов.",
            "П. 5.3.29. Таблицы характеристик цепей внутри прямоугольника допускаются, "
            "а вне прямоугольника таблицы с адресами внешних присоединений обязательны.",
        ]
        good = [
            "По п. 5.3.29 внутри прямоугольника устройства вместо УГО входов и выходов допускаются "
            "таблицы характеристик цепей, а вне прямоугольника — таблицы с адресами внешних присоединений.",
            "П. 5.3.29. Внутри прямоугольника — таблицы с характеристиками цепей, "
            "таблицы с адресами внешних присоединений — за его пределами.",
            "На Э3 таблицы с адресами внешних присоединений допускаются вне прямоугольника устройства.",
            "По п. 5.3.29 таблица характеристик цепей в прямоугольнике не обязательна.",
            "По п. 5.3.29 таблица характеристик цепей в прямоугольнике не запрещена.",
            "Адреса внешних присоединений укажи вне прямоугольника устройства, а не внутри прямоугольника.",
            "Не переноси адреса внешних присоединений внутрь прямоугольника устройства.",
            "По п. 5.3.29 вынеси адреса внешних присоединений из таблицы внутри прямоугольника устройства.",
            "В черновике Э3 внутри прямоугольника устройства обнаружена таблица с адресами внешних присоединений.",
            "Не путай таблицы характеристик цепей внутри прямоугольника устройства и адреса внешних присоединений.",
            "По п. 5.3.29 каждой таблице внутри прямоугольника необходимо присвоить позиционное обозначение.",
            "По п. 5.3.29 таблица в прямоугольнике устройства должна иметь позиционное обозначение.",
            "По п. 5.3.29 таблица в прямоугольнике устройства должна быть подписана.",
            "По п. 5.3.29 вне прямоугольника таблица с адресами внешних присоединений должна содержать точные адреса.",
            "По п. 5.3.29 в таблице внутри прямоугольника можно ввести дополнительные графы.",
            "На Э3 в таблице внутри прямоугольника устройства есть дополнительная графа с адресами внешних присоединений.",
            "В проекте на Э3 таблица характеристик цепей внутри прямоугольника обязательна.",
            "По ТЗ для Э3 таблица с адресами внешних присоединений в прямоугольнике обязательна.",
            "На Э4 таблица с адресами внешних присоединений внутри прямоугольника устройства обязательна.",
            "По ГОСТ 2.701-2008, п. 5.3.29 таблица характеристик цепей в прямоугольнике обязательна.",
            "По ГОСТ 2.702-75, п. 5.3.29 таблица характеристик цепей в прямоугольнике обязательна.",
            "Неверно — по п. 5.3.29 внутри прямоугольника обязательны таблицы вместо УГО входов.",
            "По п. 5.3.29 помещать адреса внешних присоединений внутри прямоугольника — ошибка.",
            "Можно ли на Э3 поместить таблицу с адресами внешних присоединений внутри прямоугольника?",
            "## Профиль проекта А\nНа Э3 внутри прямоугольника устройства обязательна таблица характеристик цепей.",
        ]
        self.notes.write_text("\n\n".join(wrong + good), encoding="utf-8")
        issues = conflicts.scan(self.root)
        self.assertEqual([(i["line"], i["code"], i["rule"]["clause"], i["rule"]["kind"]) for i in issues],
                         [(2*n+1, "E-Inset", "5.3.29", "+") for n in range(len(wrong))])

    def test_same_clause_number_in_different_standards_and_device_reuse(self):
        self.check_examples({
            "S-Reusable": "По ГОСТ 2.701-2008, п. 5.3.7 для устройства, применимого в других изделиях, "
                          "самостоятельная Э3 только рекомендована.",
            "S-Reusable/alone": "По п. 5.3.7 для устройства, пригодного для самостоятельного применения, "
                                "отдельная принципиальная схема не обязательна.",
            "S-Different": "По ГОСТ 2.701-2008, п. 5.3.7 для нескольких разных устройств "
                           "самостоятельная Э3 на каждое обязательна.",
            "S-Different/design": "По п. 5.3.7 при проектировании изделия из нескольких разных устройств "
                                  "на каждое следует выполнять самостоятельную принципиальную схему.",
        }, [
            "По п. 5.3.7 для нескольких разных устройств рекомендована самостоятельная Э3 на каждое.",
            "По п. 5.3.7 для нескольких разных устройств отдельная Э3 на каждое не обязательна.",
            "По п. 5.3.7 для нескольких разных устройств, пригодных к применению в других изделиях, "
            "обязательна отдельная Э3 на каждое.",
            "По п. 5.3.7 для устройства, которое можно применять самостоятельно, нужна отдельная Э3.",
            "По п. 5.3.7 для устройства, применяемого в других изделиях, самостоятельная Э3 обязательна, "
            "а повторение схемы не требуется.",
            "По п. 5.3.7 на устройство, которое не может применяться в другом изделии, отдельная Э3 не требуется.",
            "По п. 5.3.7 для нескольких разных устройств необходимо проверить, нужна ли самостоятельная Э3.",
            "По п. 5.3.7 для нескольких одинаковых устройств в одном изделии отдельная Э3 не требуется.",
            "По ГОСТ 2.702-2011, п. 5.3.7 для нескольких разных устройств отдельная Э3 обязательна.",
            "В проекте по п. 5.3.7 для нескольких разных устройств отдельная Э3 обязательна.",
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

    def test_return_networks(self):
        self.check_examples({
            "grounds/merge": "AGND и DGND должны объединяться автоматически.",
            "grounds/suffix": "Всегда соединяй GND1 и GND2.",
            "grounds/domain": "GND_A и GND_B объединяй автоматически.",
            "grounds/mixed": "Назначай TE по имени AGND и никогда не меняй проводку.",
            "grounds/isolation": "Разные имена сетей ISO_GND и PGND доказывают гальваническую изоляцию.",
            "grounds/contrast": "Не трогай выходы, а всегда объединяй GND_IN и GND_OUT.",
        }, [
            "Не объединяй автоматически AGND и DGND.",
            "Не нужно объединять автоматически GND1 и GND2.",
            "Различные имена сетей GND1 и GND2 не гарантируют изоляцию.",
            "Разные имена сетей GND1 и GND2 гарантируют гальваническую развязку?",
            "AGND и DGND соединяй в указанной точке согласно схеме изделия.",
            "Всегда соединяй AGND и DGND через резистор, если этого требует схема.",
            "По схеме GND1 и GND2 связаны с PE в одной точке.",
            "Не назначай TE по имени AGND, PE по имени GND или CC только ради другого рисунка.",
            "На сетях GND1 и GND2 автоматически объединяются в отчёте строки одинаковых контактов.",
        ])

    def test_printed_height_and_font(self):
        self.check_examples({
            "font/hidden": "В итоговой Э3 используй Helvetica.",
            "font/ttf": "По ГОСТ 2.304-81 обязательно установить файл GOST2.304-81TypeA-Slanted.ttf.",
            "font/variant": "ГОСТ 2.304-81 требует скачать GOST Type A Slanted 0.7.6.",
            "font/arial": "Вместо GOST используй Arial для итоговой Э3.",
            "font/pdf": "В печатном PDF используй шрифт Liberation Sans.",
            "F-Size/before": "Для шрифта типа А высота 1,8 мм допускается.",
            "F-Size/latin": "Шрифт типа A при высоте 1.80 мм допустим.",
            "F-Height": "Высоту прописной буквы измеряй вдоль наклонного штриха.",
        }, [
            "Для типа А ширина шрифта 1,8 мм при высоте 2,5 мм.",
            "Шрифт типа А с высотой 2,5 × 1,8 мм в KiCad.",
            "В ГОСТ 2.304-81 шрифт типа А, п. 1.8.",
            "Шрифт 1,8 мм рекомендуется избегать.",
            "В итоговом PDF не используй Helvetica.",
            "Для итогового PDF используй GOST, проверь отсутствие Helvetica.",
            "Для итогового PDF используй шрифт GOST вместо старой Helvetica.",
            "Проверь, что в итоговом PDF нет Helvetica.",
            "Для итоговой Э3 выбери GOST, а не Arial.",
            "Для итогового PDF используй GOST без подстановки Helvetica.",
            "В исходном SVG используй OSIFont, в итоговом PDF используй GOST.",
            "Для выпуска по ТЗ используй Arial.",
            "ГОСТ 2.304-81 не требует устанавливать GOST Type A Slanted 0.7.6.",
            "В историческом отчёте упомянут Arial.",
        ])

    def test_strict_width_endpoints(self):
        self.check_examples({
            "S-Width/high": "В проекте толщина связей более 1,0 мм.",
            "S-Width/low": "В проекте толщина линий связи < 200 мкм.",
        }, [
            "В проекте толщина связей не менее 1 мм.",
            "В проекте толщина линий связи не более 0,2 мм.",
            "В техническом проекте толщина связей не более 1000 мкм.",
        ])

    def test_numbered_variants_and_latin_suffix(self):
        for titles in (("Исполнение 01", "Исполнение 02"), ("Вариант A", "Вариант B"),
                       ("Исполнение № 01", "Исполнение № 02"), ("Исполнение -01", "Исполнение -02")):
            with self.subTest(headings=titles):
                self.notes.write_text(
                    f"## {titles[0]}\nВысота окна панели 10 мм.\nНа Э3 разрешено изображать резервные контакты.\n"
                    f"## {titles[1]}\nВысота окна панели 12 мм.\nНа Э3 запрещено изображать резервные контакты.\n"
                    "### Детали\nВысота окна панели 14 мм.", encoding="utf-8")
                issue, = conflicts.scan(self.root)
                self.assertEqual((issue["line"], issue["basis"]["line"]), (8, 5))
                self.assertEqual(issue["scope"], issue["basis"]["scope"])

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

    def test_complete_ground_legends(self):
        body = (conflicts.ROOT / "references/grounds.md").read_text(encoding="utf-8")
        self.entry.write_text(body.replace("../assets/", "assets/"), encoding="utf-8")
        guide = self.ref / "grounds.md"
        guide.write_text(body, encoding="utf-8")
        self.assertEqual(conflicts.scan(self.root), [])
        for old, new in (("| PE |", "| TE |"), ("| PE |", "| РЕ |"),  # Cyrillic impostor
                         ("svg/pe.svg", "svg/quiet.svg"), ("[pe]", "[chassis]")):
            with self.subTest(change=new):
                guide.write_text(body.replace(old, new), encoding="utf-8")
                issue, = conflicts.scan(self.root)
                self.assertEqual(issue["code"], "grounds")
                self.assertIn("PE", issue["message"])
                self.assertEqual(issue["rule"]["id"], "E-Ground")
                self.assertEqual(issue["basis"]["file"], "SKILL.md")
                self.assertIn("assets/symbols/svg/pe.svg", issue["basis"]["excerpt"])
        lines = body.splitlines()
        line = next(i for i, s in enumerate(lines) if "| PE |" in s)
        lines[line] = lines[line-1]
        guide.write_text("\n".join(lines), encoding="utf-8")
        issues = conflicts.scan(self.root)
        self.assertEqual(len(issues), 2)
        self.assertTrue(any("Повтор" in i["message"] for i in issues))
        self.assertTrue(any("не найдено" in i["message"] and "PE" in i["message"] for i in issues))

    def test_font_size_in_card_and_guide(self):
        text = self.csv.read_text(encoding="utf-8")
        self.csv.write_text(text.replace("/ 28 /", "/ 30 /").replace(
            "перпендикулярно основанию строки", "по наклону букв"), encoding="utf-8")
        forms = (conflicts.ROOT / "references/forms.md").read_text(encoding="utf-8")
        (self.ref / "forms.md").write_text(forms.replace("7, 10, 14", "7, 12, 14"), encoding="utf-8")
        issues = conflicts.scan(self.root)
        self.assertEqual([(i["file"], i["code"]) for i in issues], [
            ("references/rules.csv", "F-Height"), ("references/rules.csv", "F-Size"),
            ("references/forms.md", "F-Size")])
        self.csv.write_text(text.replace("2,5 / 3,5", "2.50 / 3.50"), encoding="utf-8")
        (self.ref / "forms.md").write_text(forms, encoding="utf-8")
        self.assertEqual(conflicts.scan(self.root), [])

    def test_size_deviation_keeps_unit_and_is_not_the_pdf_threshold(self):
        forms=(conflicts.ROOT/"references/forms.md").read_text(encoding="utf-8")
        for value in ("±0,025 мм", "±0,5", "±0,5 d"):
            with self.subTest(value=value):
                (self.ref/"forms.md").write_text(forms.replace("±0,5 мм",value),encoding="utf-8")
                self.assertIn("F-Deviation",[i["code"] for i in conflicts.scan(self.root)])

    def test_multiple_pdf_pages_belong_to_one_copy_only(self):
        with self.csv.open(encoding="utf-8-sig", newline="") as stream:
            row = next(r for r in csv.DictReader(stream) if r["id"] == "S-Gap")
        for pages in ("8 7", "7 8 9"):
            self.assertEqual(list(conflicts.card_checks(dict(row, pages=pages))), [])
        field, message = next(conflicts.card_checks(dict(row, pages="7")))
        self.assertEqual(field, "pages")
        self.assertIn("7, 8", message)
        self.assertEqual(list(conflicts.card_checks(dict(row, pages="7", sha256="0" * 64))), [])
        corrupted = self.csv.read_text(encoding="utf-8").replace("корпус и эквипотенциальность", "корпус")
        self.csv.write_text(corrupted, encoding="utf-8")
        issue, = conflicts.scan(self.root)
        self.assertEqual((issue["code"], issue["field"]), ("E-Ground", "rule"))

    def test_checked_files_are_not_executed(self):
        scripts = self.root / "scripts"
        scripts.mkdir()
        (scripts / "grounds.py").write_text(
            "raise AssertionError('must never be imported')\nSIGNS = {'PE': 'chassis'}", encoding="utf-8")
        (scripts / "gostcheck.py").write_text(
            "HEIGHTS = (1.8, 2.5, 3.5, 5, 7, 10, 14, 20, 28, 40)", encoding="utf-8")
        issues = conflicts.scan(self.root)
        self.assertEqual([(i["code"], i["field"], i["line"]) for i in issues],
                         [("grounds", "SIGNS", 2), ("F-Size", "HEIGHTS", 1)])
        self.assertEqual(issues[1]["basis"]["field"], "rule")
        (scripts / "grounds.py").write_text("SIGNS = call_untrusted_code()", encoding="utf-8")
        self.assertEqual([i["code"] for i in conflicts.scan(self.root)], ["grounds", "F-Size"])
        (scripts / "grounds.py").write_text("SIGNS = {", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "grounds.py:1"):
            conflicts.scan(self.root)

    def test_documented_ttf_matches_script(self):
        import ensure_gost
        scripts = self.root / "scripts"
        scripts.mkdir()
        loader = scripts / "ensure_gost.py"
        shutil.copyfile(conflicts.ROOT / "scripts/ensure_gost.py", loader)
        line = next(s for s in (conflicts.ROOT / "SKILL.md").read_text(
            encoding="utf-8").splitlines() if "ensure_gost.py" in s and "Slanted" in s)
        self.entry.write_text(line, encoding="utf-8")
        face = self.ref / "printfont.md"
        guide = (conflicts.ROOT / "references/printfont.md").read_text(encoding="utf-8")
        face.write_text(guide, encoding="utf-8")
        with patch.object(ensure_gost, "urlopen", side_effect=AssertionError):
            self.assertEqual(conflicts.scan(self.root), [])
        face.write_text(guide.replace("https://github.com/", "https://example.invalid/", 1), encoding="utf-8")
        hidden, = conflicts.scan(self.root)
        self.assertEqual(hidden["basis"]["field"], "URL")
        version = ensure_gost.URL.split("/")[-2][1:]
        self.entry.write_text(line.replace(version, "9.9.9"), encoding="utf-8")
        face.write_text(guide.replace("/download/v", "/download/x")
                        .replace(str(ensure_gost.SIZE), "9999")
                        .replace(ensure_gost.DIGEST, "a" * 64), encoding="utf-8")
        issues = conflicts.scan(self.root)
        self.assertEqual([(i["file"], i["basis"]["field"]) for i in issues], [
            ("SKILL.md", "URL"), ("references/printfont.md", "URL"),
            ("references/printfont.md", "SIZE"), ("references/printfont.md", "DIGEST")])
        self.assertTrue(all(i["code"] == "font-source" and "rule" not in i for i in issues))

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

    def test_order_links_to_matching_clause(self):
        lines = [
            "По п. 5.3.25 номера контактов строго по возрастанию.",
            "По п. 5.3.26 номера контактов в произвольном порядке.",
            "По п. 5.3.25 нужна сверка. По п. 5.3.26 номера контактов по убыванию.",
            "По п. 5.3.26 номера контактов по возрастанию, а не по убыванию.",
            "По п. 5.3.26 запрещён произвольный порядок контактов.",
            "По п. 5.3.26 номера контактов по возрастанию. По п. 5.3.25 контакты в любом порядке.",
        ]
        self.notes.write_text("\n\n".join(lines), encoding="utf-8")
        issues = conflicts.scan(self.root)
        self.assertEqual([(i["line"], i["code"], i["rule"]["clause"]) for i in issues], [
            (1, "port-order", "5.3.25"), (3, "port-order", "5.3.26"), (5, "port-order", "5.3.26")])
        for item in issues:
            self.assertEqual(item["basis"]["line"], item["rule"]["line"])
            self.assertEqual(item["basis"]["file"], "references/rules.csv")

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
