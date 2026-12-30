"""Проверка выбранных смысловых ограничений в инструкции, справке и карточках."""
import argparse
import csv
import json
import re
from pathlib import Path

import conflicts_installation
import reviewed_rules
from conflicts_bindings import bindings
from conflicts_rules import dimensions, ground_tables, statements
from conflicts_text import Source, clean, clauses, markdown, polarities, quantities, OPPOSITES

ROOT = Path(__file__).resolve().parents[1]
# Entries use ID:modality+clause. The same clause may support distinct claims.
SOURCES = {
    "ГОСТ 2.701-2008": """S-Format:!5.2.1 S-Scale:!5.3.1 S-Flow:!5.3.2 S-Gap:!5.3.4 S-Stroke:!5.4.3 S-Rotate:+5.4.4
            S-Width:!5.5.1 S-Preferred:~5.5.1 S-Path:!5.5.2 S-Link:!5.5.3 P-Separate:!5.7.1
            P-Inline:!5.7.3 P-A4:!5.7.4 P-Zone:!5.7.5 P-Sort:!5.7.6 P-Blank:+5.7.6
            P-Line:+5.7.6 P-Heading:+5.7.6 P-Group:!5.7.7
            S-Serial:!4.4 S-Sheets:~5.3.3 S-Different:~5.3.7 S-Reusable:!5.3.7
            S-Device:!5.3.8 S-One:!5.3.8 S-Many:!5.3.8 S-Break:+5.5.4
            S-Notes:!5.6.5 P-Basis:!5.7.2 P-Extra:~5.7.2""",
    "ГОСТ 2.702-2011": """E1:!5.1.1 E2:!5.2.1 E3:!5.3.1 E-State:!5.3.3 E-Symbol:!5.3.4 E-Number:!5.3.9
            E-Order:!5.3.10 E-Label:!5.3.11 E-Within:+5.3.12 E-SameUnits:!5.3.12 E-SameGroups:!5.3.13
            E-Split:!5.3.14 E-DevicePath:!5.3.15 E-GroupPath:!5.3.16 E-List:!5.3.18 E-Local:!5.3.19
            E-ShortValue:+5.3.20 E-Pin:!5.3.21 E-PartNote:!5.3.22 E-IO:~5.3.23 E-External:+5.3.24
            E-Port:~5.3.25 E-Multi:!5.3.26 E-Sum:!5.3.28 E4:!5.4.1 E5:!5.5.1 E6:!5.6.1 E7:!5.7.1
            E-Adjust:!5.3.27 E-Choice:!5.3.27 E-Inset:+5.3.29 E-Block:!5.3.29 E-Inner:!5.3.29
            E-Reuse:~5.3.29 E-Mount:+5.3.30 E-Place:!5.4.3""",
    "ГОСТ 2.710-81": "E-Code:!2.1",
    "ГОСТ 2.721-74": "E-Ground:!табл.6б",
    "ГОСТ 2.728-74": "E-R:!2",
    "ГОСТ 2.301-68": "F-Paper:!4",
    "ГОСТ 2.304-81": "F-Height:!1.2 F-Size:!2.2 F-Deviation:!2.4",
    "ГОСТ Р 2.104-2023": "F-Frame:+5.1 F-Zones:~5.4 F-ZoneOrder:!5.4",
    "ГОСТ Р 2.316-2023": "T-Place:!6.2 T-Large:+6.3 T-Items:!6.6 T-Spec:!6.8 T-Title:!6.9",
    "ГОСТ Р 2.102-2023": "D-Main:!5.5 D-Set:!5.10 D-SB:!4.2.5 D-VO:!4.2.6 D-GCH:!4.2.8 D-Use:>4.2.30",
    "ГОСТ Р 2.105-2019": """TD-Name:!5.2.1 TD-Force:!5.2.2 TD-Terms:!5.2.3 TD-Signs:!5.2.4 TD-Label:!5.2.5
            TD-Caption:!6.8.4 TD-Table:!6.8.5 TD-Grid:+6.8.5 TD-Explain:!6.12.1 TD-Place:!6.12.2 TD-Number:!6.12.3
            TD-Section:!7.1 TD-Heading:!7.2 TD-Notes:>7.3 TD-Row:!7.4 TD-Align:!7.5 TD-Type:+7.5""",
    "ГОСТ Р 2.106-2019": "D-SP:!4.2.2 D-Family:>4.2.22 D-Tests:!4.11.8",
    "ГОСТ 2.114-2016": "D-TU:!4.4",
    "ГОСТ 2.113-75": """V-Common:!1.2 V-Table:!4.1.1 V-Size:!4.1.8 V-Shared:+4.1.16
            V-Base:!4.2.3 V-Specific:!4.2.7 V-Part:!5.2 V-SpecA:!5.5.1 V-Continue:!5.8""",
    "ГОСТ 2.305-2008": "M-View:!4.4",
    "ГОСТ 2.307-2011": "M-Dim:!4.6",
    "ГОСТ 2.417-91": "B-Board:!5 B-Series:~6",
    "ГОСТ 2.111-2013": "N-Date:!7.1 N-Log:!7.7",
}
EXPECTED = {
    key: (standard, spec[1:], spec[0])
    for standard, entries in SOURCES.items()
    for key, spec in (entry.split(":") for entry in entries.split())
}
# These references include a continuation or a second figure/table. Physical
# pages are specific to the reviewed PDF, even for the same standard edition.
PAGE_SETS = {
    "cfca79056244fa62c012c0f1c62367d8f28ac52687908d8791a3d87b306922a8":
        {"F-Height": "2", "F-Size": "4", "F-Deviation": "4"},
    "57edc9f20b8f991709bfaaac4e038b1ee0d4d40cc4a35a11568d67ca2b0507ca":
        {"S-Format": "6", "S-Gap": "7 8", "S-Link": "9 10", "P-Separate": "10 11", "P-Group": "12 13",
         "S-Serial": "5 6", "S-Reusable": "8", "S-Different": "8"},
    "654ac2bd5d18047d25d08c59ed3260c6bf6fea2640617e2f232b35c870c9afa2":
        {"E-ShortValue":"11 12", "E-Pin":"12", "E-PartNote":"12", "E-IO":"12", "E-External":"12",
         "E-Port": "12 13", "E-Multi": "13 14", "E-Inset":"14 15", "E-Block":"14 15",
         "E-Within":"9", "E-SameUnits":"9", "E-SameGroups":"9", "E-DevicePath":"10","E-GroupPath":"10"},
    "4f59420d38611969f68395fbc06ec080604dd5c403d1b8bcf61aba6beceb89e1":
        {"V-Size":"6", "V-Shared":"8", "V-Base":"9", "V-Specific":"10", "V-Part":"10",
         "V-SpecA":"10 11", "V-Continue":"14"},
    "193d8fe5e5efd722696ee5c6d54fda24c67f91cb6314188608f5b3bcb23b9619": {"F-Paper": "3 4"},
    "6e2fe243e519434b546d25bc610f4cd45687c3103d6cea0cb3967867277a74f7":
        {"F-Zones": "7", "F-ZoneOrder": "7"},
    "41e305caacb03b262d5d3d2669928d4cafe3551a8612c8e50e34616ae559a48b":
        {"TD-Name":"9", "TD-Force":"9", "TD-Terms":"9 10", "TD-Signs":"10", "TD-Label":"10",
         "TD-Caption":"14", "TD-Table":"14", "TD-Grid":"14", "TD-Explain":"23 24",
         "TD-Place":"24", "TD-Number":"24",
         **dict.fromkeys(("TD-Section","TD-Heading","TD-Notes","TD-Row","TD-Align","TD-Type"), "26")},
    "c82f9828f07359f5138adb922e658027023e1bf14c5ed5a8134efe47106e2f08": {"D-Family": "13 39"},
}
# Only anchors whose loss changes the applicability of the rule.
QUALIFIERS = {
    "TD-Signs": (r"в связном тексте", r"плюс", r"минус", r"для формул, таблиц и рисунков действует исключение"),
    "TD-Table": (r"таблицы раздела 6", r"двойной линией", r"полужирным шрифтом", r"при отсутствии горизонтальных линий", r"допускается"),
    "TD-Grid": (r"между строками", r"если .{0,45}удобно"),
    "TD-Explain": (r"требования в него не включай",),
    "TD-Number": (r"единственное примечание не нумеруй", r"несколько примечаний нумеруй"),
    "TD-Heading": (r"раздела или подраздела", r"не менее одной свободной строки выше", r"одну ниже"),
    "TD-Notes": (r"к разделу 6\.12\b",),
    "TD-Row": (r"в бумажной форме со строками", r"один ряд", r"неавтоматизированного"),
    "TD-Align": (r"на уровне первой строки", r"для машинописного способа"),
    "TD-Type": (r"при машинописном способе", r"однострочную запись", r"в последующей графе", r"последней строки"),
    "S-Format": (r"основн\w* формат\w* предпочтительн", r"наглядност", r"удобств"),
    "S-Scale": (r"без масштаба",),
    "S-Sheets": (r"электронн", r"однолистн", r"делени\w* при печати"),
    "S-Serial": (r"одного вида и типа", r"начиная со второй", r"через точку"),
    "S-Reusable": (r"в других изделиях или самостоятельно", r"следует выполнять самостоятельн"),
    "S-Different": (r"несколько разных устройств", r"на каждое"),
    "S-Device": (r"самостоятельн\w* принципиальн", r"одной позици"),
    "S-One": (r"одной принципиальн", r"сквозн\w* нумераци", r"общий перечень"),
    "S-Many": (r"самостоятельн\w* принципиальн", r"только элемент", r"на этой схеме"),
    "S-Break": (r"в пределах одного листа", r"(?<!не )\bзатрудня\w* чтени", r"(?<!не )\bзакончи стрелками"),
    "S-Notes": (r"общие технические указания", r"первого листа", r"по возможности"),
    "P-Basis": (r"обозначени\w* этого документа", r"функциональн\w* групп"),
    "P-Extra": (r"отсутствующ\w* в наименован",),
    "S-Path": (r"наклонн.{0,30}(?<!не )\bдопустим",),
    "S-Link": (r"без стрел|стрелк\w* (?:запрещ|не (?:ставят|применяют))",),
    "P-Separate": (r"электрон.{0,55}(?<!не )\b(?:выполня\w*|оформля\w*) (?:самостоят|отдельн)",
                   r"бумаг.{0,45}(?<!не )\b(?:возмож|разрешен|допус|можно)"),
    "P-Inline": (r"(?:минимум|не менее|от) 12(?:[.,]0+)? мм",),
    "P-A4": (r"\b[аa]4\b",),
    "P-Zone": (r"при .{0,30}зон", r"(?<!не )\bукажи зоны в отдельной графе перечня"),
    "P-Blank": (r"примечани[ею] 1\b", r"(?:число|количество).{0,30}не (?:задан|установ|определен|нормир)"),
    "P-Line": (r"примечани[ею] 2\b", r"(?<!не )\bодного типа", r"(?<!не )\bодинаков\w* параметр",
               r"\bи последовательн\w* номер"),
    "P-Heading": (r"примечани[ею] 3\b", r"(?<!не )\bодинаков\w* наименован", r"\bи буквенн\w* обозначен"),
    "P-Group": (r"(?<!не )\bодинаков\w* устройств", r"без самостоятельной принципиальной схемы",
                r"заголовк", r"на одно устройство", r"одну группу"),
    "E-Local": (r"если .{0,55}включает", r"без обозначения устройства или группы"),
    "E-Multi": (r"адресн\w* таблиц", r"без отдельн\w* контакт", r"(?<!не )по возрастанию"),
    "E-State": (r"отключенн", r"обоснован", r"пояснен"),
    "E-Port": (r"характеристик\w* цепей", r"взамен входного или выходного уго"),
    "E-Label": (r"(?<!не )(?:допуска|разрешен|можно).{0,30}внутри|внутри.{0,35}(?<!не )(?:допуска|разрешен|можно)",),
    "E-ShortValue": (r"около уго резистор\w* и конденсатор", r"упрощенн\w* запись единиц", r"диапазон",
                     r"конденсатор\w*.{0,35}(?<!не )\bуточни спорный верхний предел"),
    "E-Pin": (r"оба источника.{0,15}не дают", r"(?<!не )\b(?:допускаются|разрешены).{0,35}условн",
              r"(?<!не )\bпоясн\w*.{0,20}на поле схемы",r"(?<!не )\bповтор\w*.{0,30}\bкд\b"),
    "E-PartNote": (r"разнесенн\w* изображени", r"(?<!не )\bдай поясняющ\w* надпись",r"у одной составной части",
                   r"(?:либо|или) на поле схемы у совмещенн\w* изображени"),
    "E-IO": (r"(?<!не )\bрекомендуется дать характеристики входных и выходных цепей", r"контрольных контактах",
             r"указать невозможно", r"(?<!не )\bрекомендованы названия цепей и контролируемых величин"),
    "E-External": (r"(?<!не )\bработает только в конкретном изделии",
                   r"(?<!не )\bдопускаются адреса внешних соединений",
                   r"адрес должен задавать однозначное присоединение"),
    "E-Sum": (r"для (?:получения )?(?:заданного|требуемого) (?:значени|параметр)",
              r"(?<!не )\bукажи .{0,25}параметр в примечании"),
    "E-Adjust": (r"при подборе", r"регулирован", r"звездочк", r"на схеме и в перечне", r"сноску"),
    "E-Choice": (r"регулирован", r"разных типов", r"технических требованиях"),
    "E-Within": (r"без самостоятельной", r"в пределах каждого устройства"),
    "E-SameUnits": (r"одинаковых устройствах", r"в пределах этих устройств"),
    "E-SameGroups": (r"одинаковых функциональных группах", r"повторяй позиционные обозначения"),
    "E-DevicePath": (r"в разных местах", r"включай обозначение устройства"),
    "E-GroupPath": (r"разнесенном изображении", r"включи ее обозначение"),
    "E-Inset": (r"внутри прямоугольника", r"(?<!не )допускается", r"таблиц",
                r"вне прямоугольника.{0,55}адресами внешних присоединений"),
    "E-Block": (r"таблице", r"позиционное обозначение", r"заменя"),
    "E-Inner": (r"в прямоугольнике", r"элементы этого устройства", r"в перечень изделия не записывают"),
    "E-Reuse": (r"одинаковых устройств", r"при первом вхождении"),
    "E-Mount": (r"(?<!не )допускается", r"электромонтаж"),
    "E-Place": (r"схеме соединений", r"нескольких листов", r"неизвестного размещения"),
    "E-Code": (r"прописные латинские",),
    "E-Ground": (r"заземлен", r"бесшумн", r"защитн", r"корпус", r"эквипотенциал"),
    "F-Deviation": (r"отклонения размеров букв и цифр ±\s*0[.,]50*\s+мм\b",),
    "F-Height": (r"(?<!не )(?:перпендикулярно|по нормали к) основанию строки",),
    "F-Size": (r"\b1[.,]80*(?: мм)? (?:допускается )?только для (?:типа )?б и не рекоменду",),
    "F-Frame": (r"2а (?:либо|или) (?:снова )?1\b",),
    "F-Zones": (r"графическ\w* кд", r"(?:больше|крупнее|свыше) [аa]4\b",
                r"(?<!не )\bрекомендуется разбивка на зоны", r"(?<!не )\bрекомендуемый шаг отметок",
                r"сторон\w* [аa]4\b"),
    "F-ZoneOrder": (r"при (?:разбиении|разбивке) на зоны", r"(?<!не )\bнанос\w* арабск\w* цифр\w* справа налево",
                    r"прописн\w* латинск\w* букв\w* снизу вверх", r"по горизонтали сквозн",
                    r"возрастани\w* номеров листов от первого"),
    "T-Large": (r"(?:крупнее|больше) [аa]4", r"(?:не менее|от) 10 мм", r"(?:не более|до) 185 мм", r"15(?:-| до )20 мм"),
    "T-Title": (r"при наличии", r"иначе.{0,15}опускают"),
    "D-Main": (r"(?<!не )\bявно выдел\w* основной кд", r"пропуск кода вида рекомендован"),
    "D-Use": (r"\bгост р 2\.601\b",),
    "D-Family": (r"\bгост 2\.113\b", r"группов\w* спецификац"),
    "V-Size": (r"данного рисунка", r"предельные отклонения",
               r"\bне выравнивай (?:количество|число) знаков для (?:разных|различных) исполнений"),
    "V-Shared": (r"одинаковой графике",r"самостоятельные документы другого вида"),
    "V-Base": (r"базовой схеме",r"только элементам",r"для всех исполнений"),
    "V-Specific": (r"групповой схеме исполнений",r"только элементам"),
    "V-Part": (r"групповым или базовым",r"обозначение исполнения этой части"),
    "V-SpecA": (r"основного исполнения", r"номера позиций постоянных", r"в конце раздела",
                r"нет у отдельного исполнения, под его заголовком напиши «отсутствуют»",
                r"нет ни у одного исполнения, в конце групповой спецификации укажи[^.]{0,40}различия"),
    "V-Continue": (r"в начале", r"прочерк", r"единицу",
                   r"для базовой спецификации оставь резерв из нескольких номеров позиций",
                   r"(?<!не )\bпродолжи (?:ее )?нумерацию с учетом резерва"),
    "M-Dim": (r"не (?:дублируй|повторяй) размер одного элемента",
              r"(?<!нет )(?<!без )\bисключени\w* для справочных", r"\b4\.4\b.{0,15}\bб\b.{0,15}\bж\b"),
    "N-Date": (r"на момент контроля",),
}

# Control the force of the specific proposition, not every verb on the card.
# Combined rules (e.g. D-Main) and conditional prohibitions have their own anchors.
RECOMMENDATION = re.compile(r"(?<!не )\b(?:рекомендуется|рекомендован[аоы]?|предпочтител\w*)\b(?! не\b)")
PERMISSION = re.compile(r"(?<!не )\b(?:допуска\w*|разрешен\w*|можно|допустим\w*)\b(?! не\b)")
STRONG_FORCE = re.compile(r"(?<!не )\b(?:обязател\w*|требуется|требует|запрещ\w*|долж\w*)\b")
EXPLICIT_PERMISSIONS = {"S-Break","P-Blank","P-Line","P-Heading","E-ShortValue","E-Inset","E-Mount",
                        "E-Within","V-Shared","T-Large","TD-Grid","TD-Type"}
REVIEWED_SCOPE = {
    **dict.fromkeys(("TD-Caption","TD-Table","TD-Grid"),"Таблица в тексте по разделу 6"),
    **dict.fromkeys(("TD-Section","TD-Heading","TD-Notes","TD-Align"),"Текстовый документ с графами"),
    "TD-Row":"Бумажный текстовый документ со строками", "TD-Type":"Машинописное выполнение документа с графами",
    **dict.fromkeys(("E-ShortValue","E-Pin","E-PartNote","E-IO","E-External","E-Port","E-Multi"),"Э3"),
    **dict.fromkeys(("P-Zone","P-Line","P-Heading","P-Group","E-Sum"),"ПЭ3"),
    "S-One":"Одна Э3", "S-Many":"Самостоятельные Э3 одного изделия",
    "F-Zones":"Графические КД", "F-ZoneOrder":"Графические КД с зонами",
}

REVIEWED_COPIES = {}
for code, spec, digest, pages, scope in (*conflicts_installation.checks(), *reviewed_rules.checks()):
    EXPECTED[code] = spec
    PAGE_SETS.setdefault(digest, {})[code] = pages
    REVIEWED_COPIES[code] = digest
    REVIEWED_SCOPE[code] = scope
    if spec[-1] == "+":
        EXPLICIT_PERMISSIONS.add(code)
QUALIFIERS.update(conflicts_installation.QUALIFIERS)
QUALIFIERS.update(reviewed_rules.QUALIFIERS)

# A local profile or technical check must not be attributed to a standard.
# Use the card as additional context only for related rules.
RELATED = {"separator": "P-Blank", "connector": "E-Port", "port-order": "E-Port",
           "grounds": "E-Ground", "font": "F-Size", "zones": "F-Zones"}
# Locate supporting material by content. Line numbers change on handbook builds.
GUIDES = {
    "S-Gap": ("forms", "просвет соседних линий уго"),
    "S-Width": ("forms", "линий взаимосвязи на схеме диапазон"),
    "S-Preferred": ("forms", "линий взаимосвязи на схеме диапазон"),
    "S-Link": ("multisheet", "обрыв линии межлистовой"),
    "P-Separate": ("forms", "для электронных кд перечень"),
    "P-Inline": ("forms", "для электронных кд перечень"),
    "P-A4": ("forms", "отдельная пэ3"),
    "P-Zone": ("forms", "при зонировании схемы"),
    "P-Blank": ("catalog", "стандарт допускает незаполненные строки"),
    "E-State": ("electrical", "по умолчанию изображай отключенное"),
    "E-Number": ("electrical", "нумеруй с 1"),
    "E-Label": ("electrical", "располагай обозначение справа"),
    "E-Code": ("pe3-print", "прописные латинские буквы"),
    "E-ShortValue": ("electrical", "номиналы, п. 5.3.20"),
    "E-Pin": ("connector-standards", "в обоих источниках"),
    "E-IO": ("connector-standards", "предпочти характеристики цепей"),
    "E-External": ("connector-standards", "адрес внешнего соединения"),
    "E-Port": ("connector-standards", "рекомендована таблица взамен уго"),
    "E-Sum": ("electrical", "общий параметр, п. 5.3.28"),
    "E-Ground": ("grounds", "табл. 6б, поз. 1-5"),
    "F-Frame": ("forms", "э3, последующие"),
    "F-Zones": ("forms", "зоны для графических кд"),
    "F-ZoneOrder": ("forms", "справа налево сквозным рядом по листам"),
    "F-Height": ("forms", "перпендикулярно основанию строки"),
    "F-Size": ("forms", "размер 1,8"),
    "F-Deviation": ("forms", "предельные отклонения размеров букв и цифр"),
    "T-Large": ("technical-requirements", "только для форматов больше а4"),
    "T-Title": ("forms", "заголовок «технические требования»"),
    "connector": ("profile", "компактный профиль"),
    "separator": ("profile", "в оформленном перечне оставляй"),
    "port-order": ("connector-standards", "порядок контактов"),
    "table": ("connector-standards", "в таблицах раздела 6"),
    "zones": ("forms", "зоны для графических кд"),
    "font": ("printfont", "для итоговой кд"),
    "grounds": ("grounds", "не назначай te"),
    "dnp": ("mounting", "исключение из bom проверяй раздельно"),
    "thr": ("mounting", "само по себе не подтверждает thr"),
    "priority": ("SKILL", "локальный шаблон может выбрать"),
    "project": ("profile", "шаблон конкретного проекта"),
    "fit": ("profile", "не считай отсутствие"),
}
# The reviewed text may itself be the primary guide. Use an independent
# description in that case, especially for choices not mandated by a card.
ALTERNATES = {
    "connector": ("connectors", "стартовые ширины"),
    "separator": ("pe3-print", "между соседними группами"),
    "font": ("SKILL", "для всех надписей итоговой"),
    "table": ("pcba", "в обычной таблице установки"),
    "project": ("SKILL", "сначала проверь локальный профиль"),
    "zones": ("SKILL", "зоны для графических кд"),
    "thr": ("SKILL", "само наличие отверстий"),
    "grounds": ("SKILL", "не назначай te"),
}


def guide_sources(sources):
    by_file = {}
    for src in sources:
        by_file.setdefault(src.file, []).append(src)
    guides = {}
    for key, (name, phrase) in (*GUIDES.items(), *ALTERNATES.items()):
        filename = "SKILL.md" if name == "SKILL" else f"references/{name}.md"
        for src in by_file.get(filename, ()):
            if phrase in src.text:
                guides.setdefault(key, []).append(src)
                break
    return guides


def card_checks(row):
    key, text = row["id"], clean(row["rule"])
    if key in REVIEWED_COPIES and row.get("sha256") != REVIEWED_COPIES[key]:
        yield "sha256", "Контрольные страницы относятся к другой копии. Сверь PDF и его SHA-256"
    pages = PAGE_SETS.get(row.get("sha256"), {}).get(key)
    if pages and not set(pages.split()).issubset(row["pages"].split()):
        yield "pages", f"Сверь все опорные страницы этой копии PDF ({pages.replace(' ', ', ')})"
    if key in EXPECTED:
        standard, clause, kind = EXPECTED[key]
        if (row["standard"], row["clause"]) != (standard, clause):
            field = "standard" if row["standard"] != standard else "clause"
            yield field, f"Проверь основание, ожидалось {standard}, {clause}"
        if row["kind"] != kind:
            yield "kind", f"Проверь модальность, ожидалось {kind}, указано {row['kind']}"
    if key == "P-Inline" and not re.search(r"перв\w* лист\w* схем\w*", clean(row.get("scope", ""))):
        yield "scope", "Пункт 5.7.3 относится к перечню на первом листе схемы. Сверь область применения 12 мм"
    if key in REVIEWED_SCOPE and clean(row["scope"]) != clean(REVIEWED_SCOPE[key]):
        yield "scope", "Сверь область контрольной карточки «"+REVIEWED_SCOPE[key]+"»"
    if key == "E-ShortValue" and re.search(r"\b510 у резистора\b",text):
        if not re.search(r"\b510 у резистора означает 510\s+Ом\b",row["rule"]):
            yield "rule", "Сверь единицы в примере сокращённой записи номинала резистора"
    if key in EXPECTED and kind == "~" and (not RECOMMENDATION.search(text) or STRONG_FORCE.search(text)):
        yield "rule", "Сверь рекомендацию. Проверь отрицание, обязательность и запрет"
    if key in EXPLICIT_PERMISSIONS and (not PERMISSION.search(text) or STRONG_FORCE.search(text)):
        yield "rule", "Проверь, сохранено ли разрешение при указанных условиях"
    if key == "S-Preferred" and re.search(r"0[.,]5 мм.{0,20}(?<!не )\bнаруш", clean(row["check"])):
        yield "check", "Толщина 0,5 мм сама по себе укладывается в допустимый диапазон"
    if any(not re.search(p, text) for p in QUALIFIERS.get(key, ())):
        yield "rule", f"Не подтверждено условие или исключение, сверь п. {row['clause']}"


def cards_from(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        names = reader.fieldnames or ()
        if (len(names)!=len(set(names)) or
                not {"id", "standard", "clause", "pages", "kind", "scope", "rule", "check"}.issubset(names)):
            raise ValueError(f"{path.name}. Проверь заголовок карточек")
        try:
            for row in reader:
                if None in row or not all(value and value.strip() for value in row.values()):
                    raise ValueError(f"{path.name}:{reader.line_num}. Проверь число и заполнение полей карточки")
                start = reader.line_num - sum(len(re.findall(r"\r\n|[\r\n]", value)) for value in row.values())
                yield Source("references/rules.csv", start, row["rule"], "rule"), row
        except csv.Error as exc:
            raise ValueError(f"{path.name}:{reader.line_num}. {exc}") from exc


def inventory(root, rows):
    """Match present-tense handbook summaries against actual inventories."""
    path = root / "references/catalog.csv"
    if path.exists():
        with path.open(encoding="utf-8-sig", newline="") as stream:
            catalog = list(csv.DictReader(stream))
        count = len(set(row["Обозначение"] for row in catalog))
        yield (r"\bреестр(?:е)? (?:содержит |насчитывает )?(\d+) (?:разных )?(?:обозначени|запис)",
               count, Source("references/catalog.csv", 1, f"Разных обозначений — {count}", "Обозначение"))
    count = len(set(row["id"] for _, row in rows))
    editions = len(set(row["standard"] for _, row in rows))
    yield (r"карточки содержат (\d+) решени", count,
           Source("references/rules.csv", 1, f"Идентификаторов — {count}", "id"))
    yield (r"карточки содержат \d+ решени\w* по (\d+) редакци", editions,
           Source("references/rules.csv", 1, f"Редакций — {editions}", "standard"))


class Review:
    def __init__(self, rows, guides):
        self.guides = guides
        self.cards = {}
        self.issues = []
        self.modal = {}
        self.sizes = {}
        self.seen = set()
        for src, row in rows:
            key = row["id"]
            if key in self.cards:
                self.report(src, key, "Повтор идентификатора", self.cards[key][0])
            else:
                self.cards[key] = src, row

    def report(self, src, code, message, basis=None):
        """The three original fields are also used by standardwatch.py."""
        # Keep the public diagnostic code stable but link to the rule for
        # the actual table, even when both clauses appear in one paragraph.
        if code == "port-order-multi":
            code, key = "port-order", "E-Multi"
        else:
            key = RELATED.get(code, code)
        issue = dict(src.details(), code=code)
        if key in self.cards:
            card, row = self.cards[key]
            issue["rule"] = {**card.details(), **{k: row[k] for k in ("id", "standard", "clause", "kind", "pages")}}
            same = (card.file, card.line) == (src.file, src.line)
            if basis is None and (code == key or code in {"port-order","zones"}) and not same:
                basis = card
        if basis is None:
            basis = next((other for other in self.guides.get(code, ()) if other != src), None)
        if code in EXPECTED:
            message = code + ". " + message
        if basis:
            issue["basis"] = basis.details()
            message += f". Сверь {basis.location()}"
        issue["message"] = message
        identity = (src.file, src.line, src.field, code, message)
        if identity not in self.seen:
            self.issues.append(issue)
            self.seen.add(identity)

    def compare(self, src, phrase, key=None):
        for action, mode in polarities(phrase):
            prior = self.modal.setdefault((src.scope, action), {})
            for other, (basis, other_key) in prior.items():
                if frozenset((mode, other)) in OPPOSITES:
                    reason = ("Сверь рекомендацию с другим указанием" if {mode, other} & {"recommend", "discourage"}
                              else "Противоположные указания")
                    self.report(src, other_key or key or "modality", f"{reason} для «{action}»", basis)
            prior.setdefault(mode, (src, key))
        for subject, value in quantities(phrase):
            if value.low > value.high:
                self.report(src, key or "bounds", "Нижняя граница размера превышает верхнюю")
                continue
            prior = self.sizes.setdefault((src.scope, subject), {})
            for bound, (basis, other_key) in prior.items():
                if value.disjoint(bound):
                    self.report(src, other_key or key or "bounds",
                                f"Несовместимые размеры для «{subject[0]}»", basis)
            prior.setdefault(value, (src, key))

    def check(self, src, key=None):
        text = src.text
        for phrase in clauses(text):
            self.compare(src, phrase, key)
        for code, reason in dimensions(text, key, scoped=bool(src.scope),
                                       connector_table=src.file == "references/connector-standards.md"):
            self.report(src, code, reason)
        for code, reason in statements(text, scoped=bool(src.scope)):
            self.report(src, code, reason)


def scan(root=None):
    """Local instructions only. Each finding includes file, line and message."""
    root = Path(root) if root is not None else ROOT
    ref = root / "references"
    rows = list(cards_from(ref / "rules.csv"))
    sources = [src for path in [root / "SKILL.md", *sorted(ref.glob("*.md"))] for src in markdown(path, root)]
    review = Review(rows, guide_sources(sources))
    for entry in bindings(root, sources):
        review.report(*entry)
    for entry in ground_tables(sources):
        review.report(*entry)
    for src, row in rows:
        for field, message in card_checks(row):
            review.report(Source(src.file, src.line, row.get(field, ""), field), row["id"], message)
        review.check(src, row["id"])
        review.check(Source(src.file, src.line, row["check"], "check"))
    for key in sorted(EXPECTED.keys() - review.cards.keys()):
        review.report(Source("references/rules.csv", 1, "id"), key, "Отсутствует контрольная карточка")
    totals = list(inventory(root, rows))
    for src in sources:
        review.check(src)
        for pattern, count, basis in totals:
            match = re.search(pattern, src.text)
            if match and int(match[1]) != count and not re.search(
                    r"в версии|в срезе|в прежн|на дату|в \d{4} году|историческ\w* (?:данные|срез)", src.text):
                review.report(src, "inventory", f"Указано {match[1]}, по таблице {count}", basis)
    return review.issues


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--json", action="store_true")
    args = cli.parse_args()
    try:
        issues = scan()
    except (OSError, ValueError, KeyError) as exc:
        cli.error(str(exc))
    if args.json:
        print(json.dumps(issues, ensure_ascii=False, indent=2))
    else:
        for item in issues:
            print("{file}:{line} {message}".format(**item))
        print(f"Замечаний по выбранным проверкам — {len(issues)}")
    raise SystemExit(int(bool(issues)))
