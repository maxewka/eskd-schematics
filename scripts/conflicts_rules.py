"""Engineering checks with separate scopes for publication, profile and standards."""
from decimal import Decimal
import re

from conflicts_text import EXAMPLE_ERROR, MEASURE, NUM, REJECTED_VALUE, clauses, decimal, interval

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
            valid = (value.low, value.high) == (Decimal(".2"), Decimal(1))
            if local and not card:
                valid = value.low >= Decimal(".2") and value.high <= Decimal(1)
            if not valid:
                yield "S-Width", "Допустимый диапазон толщины связей 0,2–1,0 мм"
            continue
        if value.high < Decimal(".2") or value.low > Decimal(1):
            if not NEGATIVE.search(phrase):
                yield "S-Width", "Толщина за пределами 0,2–1,0 мм"
        elif not local and (mandatory or re.search(r"только|по гост|минимальн|максимальн", context)):
            if not value.contains(Decimal(".2")) or not value.contains(Decimal(1)):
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
            if re.search(r"таблиц\w* (?:разъема|соединителя)|техническ\w* требован", phrase):
                continue
            for m in MEASURE.finditer(phrase):
                if not (m["u1"] or re.search(r"зазор\w* $", phrase[:m.start()])):
                    continue
                if re.search(r"зазор|минимум|не менее|расстояни", phrase[:m.end()]) and minimum_error(
                        m, 12, scoped or LOCAL.search(phrase)):
                    yield "P-Inline", "Для перечня на первом листе до основной надписи не менее 12 мм"
    if "6.8.5" in text and "2.105-2026" not in text:
        for match in re.finditer(r"высот\w* строк\w* (?:должна быть )?", text):
            m = MEASURE.match(text[match.end():])
            if m and minimum_error(m, 8, LOCAL.search(text)):
                yield "table", "В общей таблице по п. 6.8.5 минимальная высота строки 8 мм"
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
            yield "P-Blank", "Стандарт допускает резерв. Точное число разделительных строк выбрал пользователь"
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
                r"граф\w* .?зона", s) and re.search(r"не нужн|не обязател|необязател|опусти|не добавляй", s):
            yield "P-Zone", "При разбиении схемы на зоны нужна графа «Зона»"
    if not local and not re.search(r"переч|пэ3|текстов|тэ4|спецификац", s):
        only = re.search(r"(?:только|исключительно|обязательн\w*) (?:форм\w* )?2[аa]|"
                         r"форм\w* 2[аa] (?:обязательн\w*|единственн\w*)|"
                         r"форм\w* 1\b.{0,38}(?:нельзя|запрещ|недопуст|не допуска)|"
                         r"(?:запрещено|нельзя) (?:повторять )?форм\w* 1", s)
        if only and re.search(r"последующ|втором|второго|следующ\w* лист", s) and not re.search(
                r"не (?:только|обязательн|исключительн)|не запрещен|также (?:форм\w* )?1\b", s):
            yield "F-Frame", "Для последующих графических листов допустима также форма 1"
    if "зон" in s and "графическ" in s and REQUIRED.search(s) and not local and re.search(
            r"(?:больше|крупнее|свыше) [аa]4", s):
        yield "zones", "Зоны для графических КД крупнее А4 рекомендованы"
    if re.search(r"на (?:формате |листе )?[аa]4\b", s) and re.search(
            r"прав\w* верхн\w* угол|верхн\w* прав\w* угол", s) and not negative and re.search(
            r"тт\b|техническ\w* требован|6\.3", s):
        yield "T-Large", "Вариант размещения ТТ в верхнем правом углу относится к форматам крупнее А4"
    if re.search(r"заголов\w* .?(?:тт\b|техническ\w* требован)", s) and re.search(
            r"(?<!не )\bвсегда|независимо от наличия|даже без тх|без технической характеристики обязател", s) and not negative:
        yield "T-Title", "Заголовок ТТ нужен при наличии технической характеристики"


def schematic(s, local, negative):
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


def tables(s, local, norm, negative):
    if re.search(r"5\.3\.25|взамен уго|вместо уго|для всех разъемов", s) and not local:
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
    if re.search(r"6\.8\.5|в таблицах раздела 6", s) and "головк" in s and not negative and re.search(
            r"отделя\w*.{0,35}одинарн|требует одинарн|обязательн\w* одинарн", s):
        yield "table", "В общей таблице по п. 6.8.5 головку отделяют двойной линией"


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
    if re.search(r"\b(?:agnd|dgnd|gnd|pgnd)\b", s) and re.search(
            r"автоматически объединяй|объединяй автоматически|всегда объединяй|"
            r"(?:назначай|присвой) (?:te|pe) по имени|всегда (?:означает|обозначает) (?:pe|te)\b", s):
        yield "grounds", "Имя сети само по себе не подтверждает соединение или вид заземления"


def statements(text, scoped=False):
    if "5.3.26" in text and "контакт" in text and re.search(
            r"(?<!не )по убыванию|строго в обратном порядке", text):
        yield "port-order", "Проверь порядок номеров контактов в таблице по п. 5.3.26"
    for phrase in clauses(text):
        # Keep distinct media, documents and kinds of line breaks apart.
        for s in re.split(r", (?:а )?(?=(?:для )?(?:пэ3|э[1-7]|на бумаге|на другой лист|внутри листа)\b)", phrase):
            yield from statement(s, scoped)


def statement(s, scoped):
    norm = NORM.search(s)
    local = scoped or LOCAL.search(s)
    if norm and re.search(r"гост.{0,30}(?:требует|запрещает)|по гост|стандарт предписывает", s):
        local = False
    negative = NEGATIVE.search(s)
    yield from list_rules(s, local, norm)
    yield from documents(s, local, negative)
    yield from schematic(s, local, negative)
    yield from tables(s, local, norm, negative)
    yield from engineering(s, negative)
    if re.search(r"профил|шаблон", s) and re.search(
            r"(?<!не )выше (?:любых |обязательных )?требований гост|"
            r"(?<!не )имеет приоритет (?:над|перед) (?:обязательными требованиями )?гост|"
            r"(?<!не )отменяет обязательн\w* требован", s):
        yield "priority", "Профиль выбирает допустимый вариант. Конфликт с применимым требованием нужно разобрать"
    if re.search(r"локальн\w* профил|профил\w* (?:проекта|изделия)", s) and re.search(
            r"игнорируй|никогда не учитывай|всегда уступает (?:базовому|стартовому)", s) and "не игнорируй" not in s:
        yield "project", "Сверь согласованный профиль изделия до применения стартовых предпочтений"
    if re.search(r"1[.,]8(?: мм)? ", s) and re.search(r"шрифт|тип[а]? [аб]\b", s) and not negative and (
            re.search(r"для (?:типа )?а\b|(?<!не )\bрекомендуется", s) and "2.304-2026" not in s):
        yield "F-Size", "Размер 1,8 допускается только для типа Б и не рекомендуется"
    if "osifont" in s and re.search(
            r"для пэ3 нужен|печатн\w* копии э3 используй|для (?:итогов\w*|выпуска).*используй|"
            r"используй.*для выпуска|по умолчанию для (?:итогов\w*|выпуска)", s) and not negative and not re.search(
            r"чернов|старого|архив|не osifont|рабоч\w* svg|метрик|проект\w* (?:потребовал|требует|задал)", s):
        yield "font", "Для выпуска по умолчанию нужен GOST, проверь указание OSIFont"
