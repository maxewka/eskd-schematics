"""Engineering checks with separate scopes for publication, profile and standards."""
from decimal import Decimal
import posixpath
import re

from conflicts_text import EXAMPLE_ERROR, MEASURE, NUM, REJECTED_VALUE, Interval, clauses, clean, decimal, interval

LOCAL = re.compile(
    r"\b(?:проект\w*|по тз|заказчик\w*|генератор\w*|шаблон\w*|макет\w*|пример\w*|"
    r"образц\w*|эскиз\w*|в (?:нашем|этом) изделии|в данном исполнении|локальн\w* профил\w*)\b"
)
NORM = re.compile(r"\b(?:гост|стандарт\w*|норматив\w*)\b|\bпо п(?:ункту)?\.?(?= \d)")
REQUIRED = re.compile(
    r"(?<!не )\b(?:обязател\w*|долж\w*|требу(?:ет|ется|ются)|предписыва\w*|необходимо|"
    r"требование|строго|единственн\w*|всегда|непременно|не допускается иное)\b"
)
NEGATIVE = re.compile(
    r"\b(?:не (?:назначай|присвой|объединяй|меняй|допуска\w*|разреш\w*|долж\w*|предписыва\w*|требу\w*|став\w*|"
    r"следует|используй|указывай|рисуй|изображай|добавляй|ставится|выполняй)|"
    r"нельзя|запрещ\w*|недопустим\w*|исключен(?:а|о|ы)?)\b"
)
GAPS = {
    r"лини(?:ями|й) (?:одного |внутри (?:одного )?)?уго": (1, "линиями одного УГО"),
    r"(?:отдельн|разн|соседн)\w* уго": (2, "отдельными УГО"),
    r"параллельн\w* (?:лини\w* )?(?:взаимо)?связ\w*": (3, "параллельными линиями связи"),
}
LINK_WIDTH = Interval(Decimal(".2"), Decimal(1))
CAP_HEIGHTS = (Decimal("2.5"), Decimal("3.5"), 5, 7, 10, 14, 20, 28, 40)
HEIGHT_SERIES = re.compile(
    rf"\bряд(?: высот(?: в мм)?)?\s*[-:]?\s*({NUM}(?:\s*(?:/|, )\s*{NUM}){{3,}})"
)
PROFILE = {
    r"головка и (?:каждая )?строк[аи] (?:\| )?по ": ("8", "высота строки"),
    r"«конт\.?» (?:\| )?(?:от )?": ("10", "ширина «Конт.»"),
    r"«цепь» (?:\| )?(?:от )?": ("15", "ширина «Цепь»"),
    r"высота (?:прописной буквы|букв) ": ("2.5", "высота букв"),
}


def width_checks(phrase, key, scoped):
    """Distinguish a standard range, preferred values and a local choice."""
    card = key in ("S-Width", "S-Preferred")
    if not card:
        if REJECTED_VALUE.search(phrase):
            return
        if not re.search(r"связ(?:ей|ями|и|ь)|проводник\w* на схеме", phrase):
            return
        if not re.search(r"толщин|диапазон|рекоменд|5\.5\.1", phrase):
            return
        if re.search(r"плат[аеыу]|медн\w*|дорожк\w*|рамк\w*|размерн\w* лини", phrase):
            return
    local = (scoped or LOCAL.search(phrase) or "профил" in phrase) and not NORM.search(phrase)
    previous = 0
    found = False
    for m in MEASURE.finditer(phrase):
        before, after = phrase[:m.start()].rstrip(), phrase[m.end():].lstrip()
        if not m["u1"] and not m["u2"] and not card:
            # Years, item, sheet and figure numbers are not measurements.
            if not m["second"] or re.search(r"гост( р)?$|п\.$|рис\.$|лист\w*$|рисунок$", before):
                continue
            if decimal(m["second"]) > 100:
                continue
        if found and not re.search(r"рекоменд|обязател|допустим|диапазон|предел|требован|предпочтител", before[previous:]):
            continue
        context = before[previous:]
        previous = m.end()
        if re.search(r"зазор|просвет|расстоян|высот|длин|ширин\w* граф", context):
            continue
        found = True
        value = interval(m)
        recommended = re.search(r"рекоменд\w*|предпочтител\w*", context) or re.match(
            r"(?:- )?(?:рекоменд\w*|предпочтител\w*)", after)
        mandatory = REQUIRED.search(context) or re.match(r"(?:- )?обязательн\w*", after)
        if card and (bool(recommended) != (key == "S-Preferred") or
                     re.search(r"не рекоменд|не допуска|запрещ", phrase)):
            yield key, "Сверь модальность допустимого диапазона и рекомендации"
        if value.low > value.high:
            yield key or "S-Width", "Нижняя граница толщины выше верхней"
            continue
        if recommended and not local:
            if value.low != Decimal(".3") or value.high != Decimal(".4") or mandatory:
                yield "S-Preferred", "Рекомендован диапазон 0,3–0,4 мм, допустимы также иные значения"
            continue
        if m["second"] or card:
            valid = value == LINK_WIDTH
            if local and not card:
                valid = value.low >= LINK_WIDTH.low and value.high <= LINK_WIDTH.high
            if not valid:
                yield "S-Width", "Допустимый диапазон толщины связей 0,2–1,0 мм"
            continue
        if value.disjoint(LINK_WIDTH):
            if not NEGATIVE.search(phrase):
                yield "S-Width", "Толщина за пределами 0,2–1,0 мм"
        elif not local and (mandatory or re.search(r"только|по гост|минимальн|максимальн", context)):
            if not value.contains(LINK_WIDTH.low) or not value.contains(LINK_WIDTH.high):
                yield "S-Width", "Проверь сужение допустимого диапазона 0,2–1,0 мм"
    if card and not found:
        yield key, "Не удалось сверить диапазон толщины"


def minimum_error(m, expected, local):
    """A stricter project minimum is compatible with a standard lower bound."""
    value = interval(m)
    if value.high < expected or value.low < expected:
        return True
    if local or not m["op"]:
        return False
    return value.low != expected or not value.left_closed


def gap_checks(text, key, scoped):
    local = (scoped or LOCAL.search(text) or "профил" in text) and not NORM.search(text)
    for pattern, (minimum, subject) in GAPS.items():
        found = False
        for match in re.finditer(pattern, text):
            before, after = text[:match.start()], text[match.end():]
            # "между отдельными УГО — не менее 2 мм" or "2 мм между отдельными УГО".
            suffix = re.sub(r"^\s*(?:[-:]\s*)?(?:долж\w* быть |составляет |равно )?", "", after)
            m = MEASURE.match(suffix)
            if not m:
                m = next((v for v in MEASURE.finditer(before[-65:])
                          if re.fullmatch(r"\s*(?:- )?(?:между )?(?:соседними )?", before[-65:][v.end():])), None)
            if not m:
                continue
            found = True
            is_minimum = key == "S-Gap" or re.search(r"миним|5\.3\.4|по гост", text)
            if minimum_error(m, minimum, local) or (
                    is_minimum and not local and interval(m).low != minimum):
                yield "S-Gap", f"Минимум между {subject} {minimum} мм, проверь «{m[0].strip()}»"
        if key == "S-Gap" and not found:
            yield key, f"Не найден минимум между {subject}"


def profile_checks(text, *, connector_table=False):
    context = connector_table or re.search(
        r"«конт\.?»|«цепь»|клеммник|таблиц\w* контакт|компактн\w* профил|головка и (?:каждая )?строк", text)
    # A later instruction to widen columns does not cancel the starting sizes.
    for phrase in re.split(r"(?<!\bп)(?<!\bрис)\. +|;", text):
        yield from profile_sizes(phrase, context)


def profile_sizes(text, context):
    """Templates may grow to fit a designation. Test starting sizes only."""
    if LOCAL.search(text) and "по умолчанию" not in text:
        return
    if re.search(r"расшир|удлин|длинн|увелич|добавочн|дополнительн\w* граф|не помеща", text):
        return
    if context:
        for obj, (value, label) in PROFILE.items():
            for n in re.findall(obj + f"({NUM}) мм", text):
                if decimal(n) != Decimal(value):
                    yield "connector", f"Стартовая {label} {value.replace('.', ',')} мм, указано {n} мм"
    if "стартовые ширины" in text and "конт." in text:
        for a, b in re.findall(rf"стартовые ширины ({NUM}) и ({NUM}) мм", text):
            if (decimal(a), decimal(b)) != (10, 15):
                yield "connector", "Стартовые ширины граф 10 и 15 мм"
    if re.search(r"двухконтакт|двух (?:коротких строк|контактов)|два контакта", text):
        for w, h in re.findall(rf"({NUM})\s*[×хx]\s*({NUM}) мм", text):
            if (decimal(w), decimal(h)) != (25, 24):
                yield "connector", "Начальная сетка двух контактов 25 × 24 мм"


def dimensions(text, key=None, *, connector_table=False, scoped=False):
    if EXAMPLE_ERROR.match(text) or text.endswith("?"):
        return
    if "2.304-81" in text and "предельные отклонения размеров букв и цифр" in text:
        if not re.search(r"предельные отклонения размеров букв и цифр\s*(?:[—–-]\s*)?±\s*0[.,]50*\s+мм\b", text):
            yield "F-Deviation", "Сверь ±0,5 мм по п. 2.4 ГОСТ 2.304-81. Порог программы имеет другое назначение"
    if key == "F-Size" or "2.304-81" in text and "основанию строки" in text:
        # A complete height series in the 1981 edition, not a local subset.
        height_row = HEIGHT_SERIES.search(text)
        if height_row:
            heights = tuple(decimal(n) for n in re.findall(NUM, height_row[1]))
            if heights != CAP_HEIGHTS and heights != (Decimal("1.8"), *CAP_HEIGHTS):
                yield "F-Size", "Сверь ряд высот шрифта по п. 2.2 ГОСТ 2.304-81"
        elif key == "F-Size":
            yield key, "Не найден ряд высот шрифта"
    if key in ("S-Width", "S-Preferred"):
        yield from width_checks(text, key, scoped)
    elif key == "S-Gap":
        yield from gap_checks(text, key, scoped)
    else:
        for phrase in clauses(text):
            yield from width_checks(phrase, None, scoped)
            if ("уго" in phrase or "параллельн" in phrase) and not REJECTED_VALUE.search(phrase):
                yield from gap_checks(phrase, None, scoped)
    if key == "P-Inline" or re.search(r"переч\w*|на бумажной схеме|5\.7\.3", text):
        for phrase in clauses(text):
            if not (key == "P-Inline" or "основной надписи" in phrase or "основной надписью" in phrase):
                continue
            # The 12 mm dimension belongs to a list placed on the first
            # drawing sheet. It cannot be inferred for a standalone document.
            separate = re.search(r"(?:самостоятельн|отдельн)\w* (?:переч\w*|пэ3)\b", phrase)
            other_table = re.search(r"таблиц\w* (?:разъема|соединителя)", phrase)
            if separate or other_table:
                if ("5.7.3" in phrase and re.search(r"зазор|расстояни|отступ", phrase)
                        and not re.search(r"не (?:распростран|относит|применя|требу|зада|устанавл|нуж|определя)|"
                                          r"необязател|не обязател|не по п\.", phrase)):
                    yield "P-Inline", "Пункт 5.7.3 задаёт расстояние для перечня на первом листе схемы"
                continue
            if re.search(r"техническ\w* требован", phrase):
                continue
            for m in MEASURE.finditer(phrase):
                if not (m["u1"] or re.search(r"зазор\w* $", phrase[:m.start()])):
                    continue
                if re.search(r"зазор|минимум|не менее|расстояни", phrase[:m.end()]) and minimum_error(
                        m, 12, scoped or LOCAL.search(phrase)):
                    yield "P-Inline", "Для перечня на первом листе до основной надписи не менее 12 мм"
    if ("6.8.5" in text and "2.105-2026" not in text and not scoped and not LOCAL.search(text)
            and not re.search(r"исключен|исключило|ранн\w* издан|до изменения|отменен|снят|не зада|не устан", text)):
        if re.search(r"(?:высот\w* строк\w*|минимум строк\w*).{0,45}\d+(?:[.,]\d+)?\s*мм", text):
            yield "table", "В п. 6.8.5 с Изм. № 2 исключён общий минимум высоты строки"
    if "верхн" in text and "угол" in text and "рамк" in text:
        for obj, target in ((r"верхней рамки ", 10), (r"ширин\w* (?:каждой )?(?:колонки )?", 185),
                            (r"промежут\w* ", None)):
            for match in re.finditer(obj, text):
                m = MEASURE.match(text[match.end():])
                if not m:
                    continue
                value = interval(m)
                if target == 10 and minimum_error(m, 10, LOCAL.search(text)):
                    yield "T-Large", "От верхней рамки до ТТ не менее 10 мм"
                if target == 185 and (value.high > 185 or m["op"] and not LOCAL.search(text)
                                      and (value.high != 185 or not value.right_closed)):
                    yield "T-Large", "Ширина колонки ТТ до 185 мм"
                if not target and m["second"] and (value.low, value.high) != (15, 20):
                    yield "T-Large", "Между колонками ТТ 15–20 мм"
    if not scoped:
        yield from profile_checks(text, connector_table=connector_table)


def list_rules(s, local, norm):
    """Distinguish a flat list, its page break and unformatted input data."""
    blank = re.search(r"(?:пуст\w*|свободн\w*|незаполненн\w*|разделительн\w*) строк|строк\w* разделител", s)
    grouped = re.search(r"групп|буквенн\w* код|пэ3|переч|bom", s)
    if blank and (norm or "5.7.6" in s):
        if (REQUIRED.search(s) or "по гост" in s) and not re.search(
                r"не требует|не предписыв|не обязательн|не задан|не устанавли|не фиксиру|"
                r"пользовател|профил|предпочтен|не регламент|не нормиру|допускает|допускается", s):
            yield "P-Blank", "Стандарт допускает резерв. Число разделительных строк задано профилем"
    if re.search(r"(?:буквенн\w* групп|групп\w* (?:в )?пэ3)", s) and "раздел" in s:
        blank = blank or re.search(r"двумя строками|две строки|2 строки", s)
    if not grouped or local or norm and re.search(r"не требу|не предписыв|не обязател", s):
        return
    if re.search(r"внутри (?:одной )?групп|после (?:последней записи|заголовка)|"
                 r"на (?:границе|стыке) (?:листов|страниц)|на нов\w* (?:лист|страниц)|"
                 r"в начале (?:листа|страниц)|при переносе|при переходе (?:через|на) |"
                 r"5\.7\.7|функциональн\w* групп|csv|импорт|иерархи|внутри устройства", s):
        return
    if re.search(r"\bне (?:две|три|2|3|несколько) (?:пуст|свободн)", s):
        return
    wrong_count = re.search(r"\b(?:две|двух|двумя|три|четыре|несколько|ноль|[02-9]|\d{2,}) "
                            r"(?:пуст|свободн|разделительн|строк)", s)
    omit = re.search(r"без пуст|\bне оставля\w*|\bне нужн\w*|\bне требу\w*|"
                     r"\bне ставится|\bубери пуст", s)
    if wrong_count and (omit or REJECTED_VALUE.search(s)):
        return
    no_separator = re.search(r"без разделител|не ставь разделител|не разделяй|разделитель не (?:нужен|ставят)", s)
    if (blank and (wrong_count or omit)) or (no_separator and "групп" in s):
        yield "separator", "Между буквенными группами в пределах листа одна пустая строка"


def documents(s, local, negative):
    if re.search(r"переч|пэ3", s):
        if "электронн" in s and not re.search(r"бумажн|на бумаге|печатн\w* копи", s):
            inline = re.search(r"на (?:первом|1-м) листе|на (?:самой )?схеме|встроить|поместить в схем", s)
            optional = re.search(r"(?:не обязател\w*|не нуж\w*|не требу\w*|только рекоменд\w*|по желанию)"
                                 r".{0,30}(?:отдельн|самостоятельн)|(?:отдельн|самостоятельн).{0,65}"
                                 r"(?:не обязател\w*|не нуж\w*|не требу\w*|лишь рекоменд\w*|по желанию)|"
                                 r"не выполня\w* (?:отдельн|самостоятельн)", s)
            if optional or inline and not negative and not re.search(r"не на |вместо размещения|отдельн\w* документ", s):
                yield "P-Separate", "В электронной КД перечень выполняют самостоятельным документом"
        if re.search(r"пэ3|самостоятельн\w* переч|отдельн\w* переч", s) and re.search(
                r"(?:используй|выполня\w*|оформ\w*|формат\w*) (?:на )?[аa][0123]\b|"
                r"(?:\bпэ3|отдельн\w* перечень|самостоятельн\w* перечень) (?:на|только на) [аa][0123]\b", s) and not negative and not re.search(
                r"формат\w* схемы|\bэ[34] на|на листе схемы", s):
            yield "P-A4", "Для самостоятельного перечня проверь формат А4"
        if re.search(r"при зонировании|при разбиении.{0,30}на зоны|схема разбита на зоны", s) and re.search(
                r"граф\w* .?зона", s) and re.search(
                r"не нужн|не обязател|необязател|(?<!не )\bопусти|не добавляй|"
                r"(?:лишь|только) рекоменд|(?:можно|допускается) (?:не (?:добавлять|указывать)|опустить)",s):
            yield "P-Zone", "При разбиении схемы на зоны нужна графа «Зона»"
    if not local and not re.search(r"переч|пэ3|текстов|тэ4|спецификац", s):
        only = re.search(r"(?:только|исключительно|обязательн\w*) (?:форм\w* )?2[аa]|"
                         r"форм\w* 2[аa] (?:обязательн\w*|единственн\w*)|"
                         r"форм\w* 1\b.{0,38}(?:нельзя|запрещ|недопуст|не допуска)|"
                         r"(?:запрещено|нельзя) (?:повторять )?форм\w* 1", s)
        if only and re.search(r"последующ|втором|второго|следующ\w* лист", s) and not re.search(
                r"не (?:только|обязательн|исключительн)|не запрещен|также (?:форм\w* )?1\b", s):
            yield "F-Frame", "Для последующих графических листов допустима также форма 1"
    if "зон" in s and not local and not re.search(
            r"при (?:разбиении|разбивке|зонировании)|если|граф\w* .?зона|не (?:обязательн|требу)", s):
        if ("графическ" in s and re.search(r"(?:больше|крупнее|свыше) [аa]4\b",s)
                and (REQUIRED.search(s) or re.search(r"\bне рекоменд",s))):
            yield "zones", "Зоны для графических КД крупнее А4 рекомендованы"
        elif "шаг" in s and re.search(r"отмет\w*|разбивк\w* на зоны",s) and NORM.search(s) and REQUIRED.search(s):
            yield "zones", "Шаг отметок для разбиения на зоны приведён как рекомендация"
    if re.search(r"на (?:формате |листе )?[аa]4\b", s) and re.search(
            r"прав\w* верхн\w* угол|верхн\w* прав\w* угол", s) and not negative and re.search(
            r"тт\b|техническ\w* требован|6\.3", s):
        yield "T-Large", "Вариант размещения ТТ в верхнем правом углу относится к форматам крупнее А4"
    if re.search(r"заголов\w* .?(?:тт\b|техническ\w* требован)", s) and re.search(
            r"(?<!не )\bвсегда|независимо от наличия|даже без тх|без технической характеристики обязател", s) and not negative:
        yield "T-Title", "Заголовок ТТ нужен при наличии технической характеристики"


def schematic(s, local, negative):
    if not local and re.search(r"\bэлектронн\w* (?:принципиальн\w* )?(?:схем|э3\b)|"
                               r"\bэ3 в электронн\w* (?:форм|вид)", s):
        if (re.search(r"\bоднолистн|на одном листе|(?:в |на )?один лист\b",s)
                and re.search(r"(?<!не )\b(?:обязател\w*|только|всегда|исключительно|требует|должн\w*)\b",s)
                and not (negative or re.search(r"не (?:только|всегда|обязател|требует)|"
                                               r"по (?:заданию|требованию)|для печати на",s))):
            yield "S-Sheets", "Один электронный лист с делением при печати рекомендован, конкретный формат выбирают отдельно"
    if (re.search(r"в пределах (?:одного )?листа|внутри (?:одного )?листа|на том же листе",s)
            and re.search(r"разрыв\w*|обрыв\w*|обрыва\w*|прерванн\w* лини",s)
            and re.search(r"без стрел|стрелк\w* (?:не став|не нуж|не треб|запрещ)",s)
            and not re.search(r"межлистов|на другой лист|не обрывай|не оставляй|нельзя без|недопустим",s)):
        yield "S-Break", "При допустимом обрыве в пределах листа концы обозначают стрелками"
    if (not local and not negative and re.search(r"одн(?:ой|а|у) (?:принципиальн\w* схем\w*|э3)\b",s)
            and re.search(r"на (?:кажд\w*|нескольких) лист",s)
            and re.search(r"(?:кажд\w* лист\w*|на лист).{0,30}(?:свой|отдельн\w*|самостоятельн\w*) (?:пэ3|перечень)",s)):
        yield "S-One", "У одной многостраничной Э3 общий перечень"
    if (not local and not negative and
            re.search(r"(?:любы\w*|все\w*) (?:параллельн\w*|последовательн\w*) (?:включенн\w* |соединенн\w* )?"
                      r"(?:резистор|конденсатор|элемент)|любо\w* (?:параллельн\w*|последовательн\w*) соединен",s)
            and re.search(r"суммарн\w* (?:значен|параметр|емкост|сопротивлен)|общ\w* параметр",s)
            and re.search(r"(?<!не )\b(?:запиш\w*|пиши|внеси|укаж\w*|обязател\w*|всегда|требует)",s)
            and not re.search(r"для (?:получения )?(?:общего|заданного|требуемого)|если |не для всех|не всегда",s)):
        yield "E-Sum", "Установи назначение группы. Общие узлы сами по себе не подтверждают подбор суммарного значения"
    if (not local and not negative and re.search(r"\bэ3\b|принципиальн\w* схем", s)
            and not re.search(r"\bпэ3\b|перечен|не обязател|не только|не всегда|"
                              r"выбранн\w* формат|по заданию|по требованию", s)
            and (NORM.search(s) or re.search(r"\bвсегда\b|\bвсе схемы\b", s))
            and re.search(r"(?:только|строго|исключительно|всегда|обязательн\w*|требует)"
                          r" (?:для э3 )?(?:на )?(?:лист\w* )?(?:формат\w* )?[аa][0-4]\b|"
                          r"(?:формат )?[аa][0-4] (?:для э3 )?обязател", s)):
        yield "S-Format", "Выбор формата Э3 зависит от изделия, обращения и удобства чтения"
    if re.search(r"межлистов|на другой лист|между листами|у обрыва", s) and not re.search(
            r"внутри (?:одного )?листа|в пределах (?:одного )?листа|не путай|поток\w* на э1", s):
        if re.search(r"стрелк\w* не запрещен", s) or not negative and re.search(
                r"\bсо? стрелк|\b(?:став\w*|постав\w*|нужна|требуется|добав\w*|рису\w*|нарису\w*|"
                r"покаж\w*|укаж\w*|разрешен\w*|допустим\w*|допуска\w*) стрелк|"
                r"стрелк\w* (?:обязательн|допустим|разрешен|ставят|нужн)", s):
            yield "S-Link", "Межлистовой обрыв выполняют без стрелки"
    if not local and re.search(r"не допускаются наклонные|наклонные участки (?:запрещены|недопустимы)|"
                               r"диагонали всегда запрещены", s) and not re.search(r"плат[аеыу]|трассиров", s):
        yield "S-Path", "Отдельные наклонные участки допустимы"
    if re.search(r"позиционн\w* обозначен|буквенн\w* код|позици\w* элемент", s):
        if not negative and re.search(r"\b(?:начи\w*|нумер\w*) (?:от|с) (?:0|нуля|нулями)\b", s):
            yield "E-Number", "В пределах буквенного кода нумерация начинается с единицы"
        if not negative and "код документа" not in s and "кода документа" not in s and re.search(r"кириллиц|русски\w* букв|строчн\w* латинск", s) and re.search(
                r"пиши|используй|разрешен|допуска|обязат|составляй|назначай", s):
            yield "E-Code", "Для позиций применяют прописные латинские буквы и арабские цифры"
    if re.search(r"вывод\w*|контакт\w*", s) and re.search(r"условн\w* (?:номер|обозначени)", s) and re.search(
            r"без пояснен|даже при наличии (?:маркировки|обозначен)|по своему усмотрению", s) and not negative:
        yield "E-Pin", "Условная нумерация требует отсутствия маркировки у обоих источников и пояснения"
    if re.search(r"5\.3\.28|заданн\w* (?:параметр|значени)|требуем\w* (?:значени|величин)", s) and re.search(
            r"суммарн\w* параметр|общ\w* параметр|эквивалентн\w* параметр", s) and re.search(
            r"не нуж|необязат|не обязат|не указыва|можно опустить|не требу", s):
        yield "E-Sum", "Для специально набранного значения укажи общий параметр в примечании"


def zone_order(s):
    """The decision to zone a drawing and the order once zoned have different force."""
    if NEGATIVE.search(s) or re.search(r"ошибочн|неверн|не (?:веди|начинай|нумеруй|наноси|повторяй)",s):
        return
    if re.search(r"\b(?:цифр\w*|номера зон)\b[^,;]{0,40}(?<!не )\bслева направо\b|"
                 r"\b(?:букв\w*|латинские прописные)\b[^,;]{0,40}(?<!не )\bсверху вниз\b|"
                 r"\b(?:строчные латинские|кириллические|русские) буквы\b",s):
        yield "F-ZoneOrder", "Проверь арабские цифры справа налево и прописные латинские буквы снизу вверх"
    if (re.search(r"нумераци\w* (?:зон|по горизонтали)|номера зон|цифр\w* зон",s)
            and re.search(r"на каждом листе.{0,28}(?:заново|с единицы|с 1\b)|"
                          r"(?:заново|с единицы|с 1\b).{0,28}на каждом листе|не сквозн",s)):
        yield "F-ZoneOrder", "Проверь сквозную нумерацию зон по горизонтали от первого листа"


def inset_tables(s, cited):
    """5.3.29 permits two placements. A chosen table has its own labelling rules."""
    inside = re.search(r"\b(?:внутри|внутрь|в) прямоугольник[ае]?\b", s)
    outside = re.search(r"\b(?:вне|снаружи|за ним|за (?:его )?(?:пределами|границами))\b", s)
    addresses = re.search(r"\bадрес\w* внешн\w* (?:(?:при)?соединени|подключени)", s)
    table = re.search(r"\bтаблиц(?:а|у|ы|ей|ами)?\b", s)
    if not (inside or outside or cited and table) or (inside and outside):
        return
    # A column, contact label, position or address quality is a different object.
    if re.search(r"\b(?:граф[аеуы]|графах|столбц\w*|позици\w*|маркировк\w*|однозначн\w*|"
                 r"номер\w*|дополнительн\w*|не (?!допуск|разреш|долж))", s):
        return
    if inside and addresses:
        # A report of an existing layout is not a general instruction.
        claim = cited or NORM.search(s) or REQUIRED.search(s) or re.search(
            r"\b(?:допуска\w*|допустим\w*|разреш\w*|можно|следует|укажи|покажи|помести|размести|"
            r"(?:помеща|размеща|располага|указыва|показыва|заменя)(?:й|ют))\b", s)
        if claim and not (NEGATIVE.search(s) or re.search(r"без адрес|в отличие от|из таблиц", s)):
            yield "E-Inset", ("По п. 5.3.29 внутри прямоугольника допускаются таблицы характеристик цепей, "
                              "вне его — таблицы с адресами внешних присоединений")
        return
    if not (table or cited and outside and addresses):
        return
    if not (cited or addresses or re.search(r"\bуго\b|характеристик\w* цеп|вход\w* и выход", s)):
        return
    # Bind the modal to using or placing a table, e.g. «должна быть помещена».
    if re.search(r"\b(?:обязательн[аоы]|требу(?:ет|ется|ются)|предписыва\w*|необходимо|следует|всегда|"
                 r"долж(?:на|ны|но|ен)|запрещ\w*|нельзя|недопустим\w*|не (?:допуска\w*|разреш\w*)|"
                 r"только|исключительно)(?: быть)?(?:$| (?:таблиц|внутри|вне|в прямоугольник|вместо уго|"
                 r"взамен уго|помещ|помест|размещ|размест|располаг|изображ|показ|замен|примен|использ|указ))", s):
        yield "E-Inset", "Пункт 5.3.29 допускает применение таблиц при изображении устройства прямоугольником"


def device_schemes(s):
    """5.3.7 distinguishes different devices from ones suitable for reuse elsewhere."""
    scheme = r"(?:самостоятельн|отдельн|собственн)\w* (?:э3|принципиальн\w* схем\w*|схем\w* принципиальн\w*)"

    def governs(mode):
        return re.search(rf"\b(?:{scheme}(?: на каждое)? {mode}|"
                         rf"{mode}(?: (?:выполн\w*|разработ\w*))? {scheme})\b", s)

    reuse = re.search(r"\bв друг(?:ом|ой|их) (?:издели|установк)|самостоятельн\w* (?:применени|использовани)|"
                      r"(?:примен|использ)\w* самостоятельно\b", s)
    if reuse:
        if re.search(r"\bнельзя\b|\bне (?!требу|нужн|обязательн|выполня)", s):
            return
        if governs(r"(?:не ?обязательн\w*|не требу\w*|не нужн\w*|(?:(?:лишь|только) )?рекоменд\w*|"
                   r"(?:можно|допускается|разрешается|разрешено) не выполнять)"):
            yield "S-Reusable", ("На устройство, пригодное для применения в другом изделии или самостоятельно, "
                                 "следует выполнять самостоятельную принципиальную схему")
    elif (re.search(r"\bнескольк\w* (?:разн|различн)(?:ых|ым|ыми) устройств", s)
          and governs(r"(?:обязательн[аоы]|необходимо|требу(?:ет|ется|ются)|должн\w*(?: быть)?|следует|нужна)")
          and not re.search(r"\bне\b|рекоменд|повторн", s)):
        yield "S-Different", "Для нескольких разных устройств самостоятельная принципиальная схема на каждое рекомендована"


def device_claims(text, scoped):
    # A clause number may be in the first cell of a Markdown row. Keep the
    # predicates separate, especially when both tables are in the same sentence.
    if scoped or LOCAL.search(text.replace("при проектировании", "")) or re.search(
            r"\b(?:профил\w*|договор\w*|клиент\w*|ошиб\w*|неверн\w*|неправильн\w*|некорректн\w*|"
            r"будто|антипример|контрпример|пэ3|тэ4|э[124-7]|схем\w* (?:соединений|подключения)|"
            r"сборочн\w* чертеж\w*)\b", text):
        return
    editions = set(re.findall(r"\bгост ((?:р )?\d+\.\d+(?:-\d+)?)", text))
    sections = set(re.findall(r"\b5\.\d+\.\d+\b", text))
    cited = "5.3.29" in sections
    if editions <= {"2.702", "2.702-2011"} and (cited or not sections and re.search(
            r"\bэ3\b|2\.702\b|прямоугольник[ае] устройства|\bуго\b|таблиц\w* .{0,30}адрес\w* внешн", text)):
        for phrase in clauses(text):
            for part in re.split(r", (?:а|но) ", phrase):
                yield from inset_tables(part, cited)
    if editions <= {"2.701", "2.701-2008"} and "5.3.7" in sections:
        for phrase in clauses(text):
            if "устройств" in phrase:
                yield from device_schemes(phrase)


def tables(s, local, norm, negative, inset=False):
    if not local and ("5.3.25" in s or not inset and re.search(r"взамен уго|вместо уго|для всех разъемов", s)):
        if re.search(r"таблиц\w*", s) and not negative and (
                re.search(r"(?<!не )\bобязательн\w* (?:применя\w* )?таблиц|"
                          r"таблиц\w*.{0,45}(?<!не )\bобязательн|(?<!не )требует таблиц|"
                          r"(?:должна быть|необходимо (?:применять|использовать)) таблиц|"
                          r"всегда (?:используй|применяй) таблиц|только таблиц", s)
                and not re.search(r"не только|не обязательн|рекоменд\w* таблиц", s)):
            yield "E-Port", "Таблица взамен входного или выходного УГО рекомендована"
        if "5.3.25" in s and "по возрастанию" in s and re.search(
                r"обязательн|только|строго", s) and "5.3.26" not in s and not negative:
            yield "port-order", "Различай порядок контактов в пп. 5.3.25 и 5.3.26"
    if (norm or "5.3.25" in s) and re.search(r"«конт\.?»|«цепь»|25\s*[×хx]\s*24|головк\w* и строк", s):
        if (REQUIRED.search(s) or "по гост" in s) and not negative and not re.search(
                r"профил|предпочтен|шаблон|не (?:зада|устанавл|определя)|пользовател", s):
            yield "connector", "Размеры сетки относятся к профилю, в п. 5.3.25 они не установлены"
    if (re.search(r"6\.8\.5|в таблицах раздела 6", s) and "головк" in s and not negative
            and "2.105-2026" not in s and not LOCAL.search(s) and
            not re.search(r"полужирн|организаци|если нет|при отсутствии|до изменения|ранн\w* издан", s) and
            re.search(r"отделя\w*.{0,35}одинарн|требует одинарн|обязательн\w* одинарн|"
                      r"(?:только|непременно|обязательн\w*|строго|исключительно).{0,20}двойн", s)):
        yield "table", "Проверь варианты выделения головки по п. 6.8.5 с Изм. № 2"


# The two complete legends have a fixed layout. A label and its actual SVG
# destination can disagree even when plain-text excerpts look identical.
GROUND_LEGEND = {
    "общее обозначение заземления": ("E", "earth"),
    "бесшумное заземление": ("TE", "quiet"),
    "защитный провод с заземлением": ("PE", "pe"),
    "соединение с корпусом": ("MM", "chassis"),
    "эквипотенциальный провод": ("CC", "equipotential"),
}


def ground_tables(sources):
    """Audit the documented conductor role, label and target as a single row."""
    legends = {}
    problems = []
    for header in sources:
        if header.file not in {"SKILL.md", "references/grounds.md"} or not re.match(
                r"^\|\s*назначение\s*\|\s*провод\s*\|\s*образец уго\s*\|", header.text):
            continue
        rows = {src.line: src for src in sources if src.file == header.file}
        seen = {}
        line = header.line + 2  # Skip the Markdown separator.
        while (row := rows.get(line)) and row.raw.startswith("|"):
            line += 1
            cells = [c.strip() for c in row.raw.strip("|").split("|")]
            name = clean(cells[0])
            if name not in GROUND_LEGEND:
                continue
            if name in seen:
                yield row, "grounds", f"Повтор назначения «{cells[0]}»", seen[name]
                continue
            seen[name] = row
            role, symbol = GROUND_LEGEND[name]
            link = re.fullmatch(r"\[([^]]+)\]\(([^)]+)\)", cells[2]) if len(cells) >= 3 else None
            expected = f"assets/symbols/svg/{symbol}.svg"
            if (not link or cells[1].strip("*`") != role or link[1] != symbol or
                    posixpath.normpath(posixpath.join(posixpath.dirname(row.file), link[2])) != expected):
                problems.append((row, role, f"Для «{cells[0]}» сверь провод {role} и ссылку на {symbol}.svg "
                                 "по таблице 2 ГОСТ 2.709-89 и таблице 6б ГОСТ 2.721-74"))
            else:
                legends[role] = row
        for name, (role, _) in GROUND_LEGEND.items():
            if name not in seen:
                problems.append((header, role, f"В таблице не найдено назначение «{name}» для {role}"))
    for row, role, message in problems:
        yield row, "grounds", message, legends.get(role)


NETWORK_NAME = re.compile(r"\b(?:[adps]?gnd|iso[_-]?gnd|0v)(?:[_-][a-z0-9]+|\d+|in|out|prim|sec)?\b")
MERGE = r"(?:(?:объединяй|соединяй|замыкай)(?:те)?|объединить|соединить|замкнуть)"


def ground_rules(s):
    """Unconditional aliases and isolation claims need independent evidence."""
    if not NETWORK_NAME.search(s) or re.search(
            r"\bне\b|нельзя|запрещ|недопустим|если|по (?:схеме|проекту|тз)|согласно|"
            r"в указанной точке|через (?:резистор|перемычку|net[- ]tie)", s):
        return
    if re.search(rf"\b(?:всегда|автоматически) {MERGE}\b|\b{MERGE} (?:автоматически|всегда)\b|"
                 r"\bдолжны (?:объединяться|соединяться|замыкаться) автоматически\b|"
                 r"\b(?:назначай|присвой|назначить|присвоить) (?:te|pe) по (?:одному )?имени|"
                 r"\bвсегда (?:означает|обозначает) (?:pe|te)\b", s):
        yield "grounds", "Имя сети само по себе не подтверждает соединение или вид заземления"
    if re.search(r"(?:разн|различн)\w* (?:имена|названия|метки)\b", s) and re.search(
            r"\b(?:доказывают|подтверждают|гарантируют|обеспечивают) (?:гальваническую )?(?:изоляцию|развязку)", s):
        yield "grounds", "Различие имён цепей не доказывает гальваническую изоляцию"


def engineering(s, negative):
    if negative:
        return
    if re.search(r"\b(?:thr|pin-in-paste)\b", s) and re.search(r"отверсти|сло\w* paste", s) and re.search(
            r"само по себе (?:подтверждает|означает|доказывает)|автоматически (?:означает|подтверждает)|"
            r"достаточно (?:наличия |одного )?(?:металлизированного |сквозного )?отверстия", s):
        yield "thr", "Для THR нужно подтверждение применимости технологии к компоненту и процессу"
    if re.search(r"отсутствие (?:признака |отметки )?dnp (?:означает|подтверждает|разрешает|гарантирует) (?:монтаж|установку)", s):
        yield "fit", "Отсутствия DNP недостаточно для подтверждения установки"
    if re.search(r"\bdnp\b", s) and re.search(r"исключ\w* из bom", s) and re.search(
            r"равносильн|одно и то же|эквивалентн|автоматически означа", s) and "не " not in s:
        yield "dnp", "Различай исключение из BOM и решение не устанавливать позицию"


SUBSTITUTION = re.compile(r"\b(?:osifont|helvetica|arial|liberation sans)\b")
FINAL_PRINT = re.compile(
    r"\b(?:итогов|финальн|печатн)\w* (?:копи\w*|документ\w*|чертеж\w*|кд|pdf|э[1-7]|пэ3|тэ4)\b|"
    r"\bдля выпуска\b|\bдля пэ3 нужен\b"
)


def lettering(s, scoped):
    if NEGATIVE.search(s):
        return
    # Width, point size and SVG settings do not establish printed capital height.
    h = re.search(r"(?<![\d.,])1[.,]80*(?: мм)?(?![\d.,]\d|\w)", s)
    if h and "2.304-2026" not in s and re.search(r"шрифт|тип[аеу]? [абa]\b|type a\b", s):
        width = re.search(r"(?:ширин\w*|толщин\w*|кегл\w*|зазор\w*|отступ\w*|[×хx]|п\.)[^,;]{0,24}$", s[:h.start()])
        other = re.search(r"не (?:для |тип|рекоменд)|(?:только |исключительно )для (?:типа )?б|"
                          r"вместо|рекомендуется (?:не |избегать|отказаться)", s)
        if not width and not other and re.search(
                r"\b(?:тип[аеу]? [аa]|type a|для а|(?<!не )рекомендуется)\b", s):
            yield "F-Size", "Размер 1,8 допускается только для типа Б и не рекомендуется"
    if re.search(r"высот\w* (?:прописн\w*|заглавн\w*)", s) and re.search(
            r"измер\w* (?:вдоль наклонн\w* штриха|параллельно основанию строки)", s):
        yield "F-Height", "Высоту прописной измеряют перпендикулярно основанию строки"
    # A specific font file is the skill's default, not mandated by the GOST.
    if re.search(r"(?:(?:гост(?: р)?(?: 2\.304(?:-81)?)?|стандарт) (?:прямо )?(?:требует|предписывает)|"
                 r"по гост 2\.304-81 (?:обязател\w*|необходимо|требуется))"
                 r"[^,]{0,80}(?:\.ttf\b|metrolog\b|type a slanted \d+\.\d+)", s):
        yield "font", "Выбор конкретного файла шрифта относится к настройке навыка"
    face = SUBSTITUTION.search(s)
    if not face or scoped or not FINAL_PRINT.search(s):
        return
    if re.search(r"чернов|старого|архив|(?:рабоч|исходн)\w* svg|метрик|по тз|по требованию заказчика|"
                 r"проект\w* (?:потребовал|требует|задал)|задан\w* проектом", s):
        return
    # Bind the imperative to the font it selects. A request to replace Helvetica
    # with GOST or to check for residual Helvetica is not a request to print it.
    prefix = s[:face.start()]
    if re.search(r"(?<!не )\b(?:используй|применяй|выбери|подставь|оставь|нужен|по умолчанию)"
                 r"(?: для выпуска)?(?: pdf из svg с)?(?: (?:системн\w* )?шрифт\w*| гарнитур\w*| -)? [«\"]?$",
                 prefix):
        yield "font", f"Для выпуска по умолчанию нужен GOST, проверь указание {face[0]}"


def statements(text, scoped=False):
    multi = False
    zoned = False
    inset = "5.3.29" in text or "прямоугольник" in text and "5.3.25" not in text
    if inset or "5.3.7" in text:
        yield from device_claims(text, scoped)
    for phrase in clauses(text):
        # A heading such as "5.3.26, рис. 11." can precede the instruction.
        # Stop carrying the scope at the next clause or table type.
        sections = re.findall(r"\b5\.\d+\.\d+\b", phrase)
        if sections:
            multi = sections[-1] == "5.3.26"
        if re.search(r"полигон|медн\w*|плат[аеыу]\b|зон\w* (?:монтажа|пайки|запрета)|"
                     r"позиционн\w* обозначен|маркировк\w* контакт",phrase):
            zoned = False
        elif re.search(r"\bзон\w*\b",phrase) and re.search(
                r"графическ|разбиени\w* на зоны|разбивк\w* на зоны|лист|зонирован|"
                r"(?:цифр\w*|букв\w*|номера|нумераци\w*) зон\b|2\.104-2023",phrase):
            zoned = True
        if zoned:
            yield from zone_order(phrase)
        if (multi and "контакт" in phrase and "5.3.25" not in sections
                and re.search(r"(?<!не )по убыванию|(?<!не )в (?:обратном|произвольном|любом) порядке|"
                              r"порядок (?:номеров )?контактов (?:любой|произвольн\w*)|"
                              r"по возрастанию (?:необязательн\w*|не (?:обязательн\w*|требу\w*))", phrase)
                and not (NEGATIVE.search(phrase) or re.search(r"ошибочн|неверн|не следует", phrase))):
            yield "port-order-multi", "Проверь порядок номеров контактов в таблице по п. 5.3.26"
        # A prohibition in a different instruction must not mask a direct order.
        if NETWORK_NAME.search(phrase):
            for part in re.split(r"(?:, (?:а |но )?| и (?:никогда )?)(?=не |всегда |автоматически |назначай )", phrase):
                yield from ground_rules(part)
        if SUBSTITUTION.search(phrase):
            for part in re.split(r", (?:а )?(?=(?:для |в |на )?(?:исходн|итогов|финальн|печатн|выпуск|чернов))", phrase):
                yield from lettering(part, scoped)
        else:
            yield from lettering(phrase, scoped)
        # Keep distinct media, documents and kinds of line breaks apart.
        for s in re.split(r", (?:а )?(?=(?:для )?(?:пэ3|э[1-7]|на бумаге|на другой лист|внутри листа)\b)", phrase):
            yield from statement(s, scoped, inset)


def statement(s, scoped, inset=False):
    norm = NORM.search(s)
    local = scoped or LOCAL.search(s)
    if norm and re.search(r"гост.{0,30}(?:требует|запрещает)|по гост|стандарт предписывает", s):
        local = False
    negative = NEGATIVE.search(s)
    yield from list_rules(s, local, norm)
    yield from documents(s, local, negative)
    yield from schematic(s, local, negative)
    yield from tables(s, local, norm, negative, inset)
    yield from engineering(s, negative)
    if re.search(r"профил|шаблон", s) and re.search(
            r"(?<!не )выше (?:любых |обязательных )?требований гост|"
            r"(?<!не )имеет приоритет (?:над|перед) (?:обязательными требованиями )?гост|"
            r"(?<!не )отменяет обязательн\w* требован", s):
        yield "priority", "Профиль выбирает допустимый вариант. Конфликт с применимым требованием нужно разобрать"
    if re.search(r"локальн\w* профил|профил\w* (?:проекта|изделия)", s) and re.search(
            r"игнорируй|никогда не учитывай|всегда уступает (?:базовому|стартовому)", s) and "не игнорируй" not in s:
        yield "project", "Сверь согласованный профиль изделия до применения стартовых предпочтений"
