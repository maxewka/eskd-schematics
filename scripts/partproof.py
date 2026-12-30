"""Conservative reconciliation of individual PE3 entries and schematic properties."""
import re
import partfields

from partfields import (
    _NUMBER, _PREFIX, _UNITS, _ordering_code, part_number, qualified_value, value_si, without_code,
)

_DNP = re.compile(r"\b(?:DNP|DNI|DNF|do\s+not\s+(?:fit|populate|install)|не\s+"
                  r"(?:устанавливать|устанавливается|установлен(?:а|о|ы)?|монтировать|монтируется|ставить|ставится|впаивать|впаян(?:а|о|ы)?))\b", re.I)
_FIT = re.compile(r"\b(?:установить|устанавливать|устанавливается|монтировать|впаять|"
                  r"установлен[аоы]?|монтируется|ставится|ставить|fitted|populate|install)\b",re.I)
_PLACEHOLDER = re.compile(r"\b(?:уточнить|проверить|уточняется|TBD|TODO)\b|\?{2,}", re.I)

# Leading part names only. A mention in a purpose, e.g. «для реле», is
# insufficient to infer the device. Codes here follow references/codes.csv.
_FAMILIES = (
    (r"(?:чип[- ]?)?резистор|resistor", ("R", "RK", "RP", "RS", "RU")),
    (r"терморезистор|термистор", ("RK", "R")),
    (r"потенциометр", ("RP", "R")),
    (r"варистор", ("RU", "R")),
    (r"(?:чип[- ]?)?конденсатор|capacitor", ("C",)),
    (r"катушка индуктивности|дроссель|inductor", ("L", "LL")),
    (r"диод|стабилитрон", ("VD", "V")),
    (r"транзистор|transistor", ("VT", "V")),
    (r"тиристор|симистор", ("VS", "V")),
    (r"микросхема|микросборка", ("D", "DA", "DD", "DS", "DT")),
    (r"вилка|штырь", ("X", "XP", "XW")),
    (r"розетка|гнездо", ("X", "XS", "XW")),
)
_PREFIXES = {prefix for _, group in _FAMILIES for prefix in group}


def _family_note(prefix, name):
    """Only raise a question for two explicit, incompatible identifications."""
    if prefix in _PREFIXES:
        for pattern, group in _FAMILIES:
            match = re.match(rf"(?:{pattern})(?=\s|[,;(]|$)", name, re.I)
            if match:
                if prefix not in group:
                    return f"Сверь вид элемента «{match[0]}» с буквенным кодом {prefix} и УГО"
                break


def _individual(ref, match):
    """Do not promote a tolerance, an interval end or a trailing digit group."""
    before = match.string[:match.start()]
    after = match.string[match.end():]
    if re.search(r"(?:[±+−…]|\.{2,}|[0-9]\s*/|\b(?:от|до|from|to))\s*$", before, re.I):
        return False
    if re.search(r"[-–—]\s*$", before) and not re.fullmatch(r"\D+\s[-–—]\s+", before):
        return False
    if re.match(r"\s*(?:[−…–—-]|\.{2,}|\b(?:до|to)\b)\s*[0-9]", after, re.I):
        return False
    if re.match(r"[0-9]{3}(?![0-9])", match[0]) and re.search(r"(?<![\w.,])[0-9]{1,3}\s+$", before):
        return False
    if after.lstrip().startswith("/"):
        # "1k/2k" names two values, "1k/1%" one. Do not silently drop "/°C".
        tail = after.lstrip()[1:].strip()
        if qualified_value(ref, tail)[0] is None and not qualified_value(ref, match[0] + after)[1]:
            return False
    return True


def ratings(ref, text):
    """Explicit units in prose, or a full unambiguous single value."""
    if not re.fullmatch(r"[RCL][0-9]+", ref):
        return set()
    single, _ = qualified_value(ref, text)
    if single is not None:
        return {single}
    unit = _UNITS[ref[0]]
    pattern = rf"(?<![\w.,+−-])({_NUMBER}\s*{_PREFIX}?{unit})(?!\w)"
    result = {value_si(ref, m[1]) for m in re.finditer(pattern, text) if _individual(ref, m)}
    # Engineering shorthand in a parts description, excluding embedded ordering codes.
    shorthand = r"[0-9]+(?:[.,][0-9]+)?[kKкMmМмR]" if ref[0]=="R" else r"[0-9]+(?:[.,][0-9]+)?(?:мк|[nuµμpнпмm])"
    middle = r"[0-9]+[RmkKкMМGГ][0-9]+|R[0-9]+" if ref[0]=="R" else r"[0-9]+(?:мк|[пнмpnuµμm])[0-9]+"
    for m in re.finditer(rf"(?<![\w.,+−-])({shorthand}|{middle})(?![\w.-])", text):
        if _individual(ref, m):
            result.add(value_si(ref,m[1]))
    spaced = r"([0-9]+(?:[.,][0-9]+)?)\s+(к|К|k|K|М|M)(?![\w.-])"
    if ref.startswith("R"):
        for m in re.finditer(r"(?<![\w.,+−-])"+spaced,text):
            if _individual(ref, m):
                result.add(value_si(ref,m[1]+m[2].replace("К","K")))
    return result - {None}


def _has(text, token):
    if not token:
        return False
    number = r"(?![.,][0-9])" if token[-1].isdigit() else ""
    return bool(re.search(r"(?<!\w)"+re.escape(" ".join(token.split()))+
                          r"(?!\w)"+number, " ".join(text.split())))


def zero_mount_note(note):
    """Only allow an explicit unqualified no-fit note for the zero-count profile."""
    # Do not infer this profile from a missing vendor line or a conditional note.
    return bool(re.fullmatch(
        r"\s*(?:(?:Исх[.]\s*)?[A-Z]+[1-9][0-9]*[.]\s*)?"
        r"(?:Л[.]\s*[1-9][0-9]*[.]\s*)?(?:не\s+устанавливать|DNP)[.]?\s*", note, re.I))


def assess(parts, items):
    """No equivalence by ref alone, no silent exclusion of unpopulated parts."""
    rows = {}
    for item in items:
        if item.start != item.end:
            raise ValueError("Для сверки ПЭ3 нужна одна исходная строка на позицию")
        ref = f"{item.prefix}{item.start}"
        if ref in rows:
            raise ValueError(f"{ref}. Повтор позиции ПЭ3")
        rows[ref] = item
    if set(parts) != set(rows):
        raise ValueError(f'Только Э3 {sorted(set(parts)-set(rows))}, только ПЭ3 {sorted(set(rows)-set(parts))}')
    # A swapped catalogue code such as QX-504 before "220 нФ" is not
    # the thousands group of a supposed 504 220 нФ nominal. Only remove
    # an exact leading code declared by this BOM, and only for the rating.
    # The independent MPN check must still report the swapped part.
    codes = {part['mpn'].strip() for part in parts.values()
             if re.fullmatch(r'[A-Za-z][A-Za-z0-9._]*-[A-Za-z0-9._-]*[0-9]', part['mpn'].strip())}
    result = []
    for ref, row in rows.items():
        part = parts[ref]
        value, mpn, state = part["value"].strip(), part["mpn"].strip(), part["dnp"]
        notes = []

        def flag(level, code, message):
            notes.append(dict(level=level, code=code, message=message))

        name = row.name.strip()
        clean = " ".join(name.split())
        # R123 may be a valid ordering code and look like 0.123 ohm. Mask
        # complete codes only, so a short code cannot erase part of a rating.
        order = part_number(mpn)
        stripped = without_code(name, order)
        source = without_code(value, order)
        masked = stripped if mpn != value else clean
        combined = stripped + " " + row.note
        family = _family_note(row.prefix, stripped.lstrip(" ,;:"))
        if family:
            flag("review", "family", family)
        first, _, tail = stripped.partition(' ')
        text = tail if order and not order.search(clean) and first in codes else stripped
        expected, found = ratings(ref, source), ratings(ref, text)
        if not name or not value:
            flag("review", "missing_name", "Не заполнено наименование ПЭ3 или значение Э3")
        elif row.prefix in _UNITS and not source:
            flag("review", "unit", f"В Value указан только артикул «{value}». Проверь номинал отдельно")
        elif len(expected) == 1 and len(found) == 1:
            if expected != found:
                flag("conflict", "rating", f"Номинал Э3 «{value}» расходится с ПЭ3 «{name}»")
            elif value_si(ref, source) is None and not _has(name, value):
                flag("review", "qualifier", f"Номинал совпадает. Сверь остальные параметры «{value}» и «{name}»")
        elif len(expected) > 1 or len(found) > 1:
            flag("review", "multiple", "Несколько номиналов в одной записи. Проверь диапазон и исполнение")
        elif row.prefix in _UNITS and not expected and (found or re.fullmatch(_NUMBER, value)):
            flag("review", "unit", f"Сверь единицу и номинал Э3 «{value}» с ПЭ3 «{name}»")
        elif row.prefix in _UNITS and expected and not found:
            flag("review", "value", f"Номинал Э3 «{value}» не подтверждён в ПЭ3 «{name}»")
        elif (row.prefix not in _UNITS and re.fullmatch(r"\S+", value)
              and re.search(r"[A-Za-zА-Яа-я]", value) and re.search(r"[0-9]", value)
              and not _ordering_code(value).search(masked)):
            flag("review", "value", f"Сверь полное обозначение исполнения «{value}» с ПЭ3 «{name}»")
        elif not _has(masked, value):
            flag("review", "value", f"Значение Э3 «{value}» не подтверждено в ПЭ3 «{name}»")
        if mpn and order is None:
            flag("review", "mpn", f"Вместо артикула MPN указано «{mpn}». Уточни исполнение")
        elif order and not order.search(clean):
            flag("review", "mpn", f"В наименовании ПЭ3 не найден точный MPN «{mpn}»")
        if row.zone and (_PLACEHOLDER.search(row.zone) or not re.search(r"[0-9A-Za-zА-Яа-я]",row.zone)):
            flag("review","zone","Проверь заполнение зоны и разбивку поля Э3")
        if _PLACEHOLDER.search(combined):
            flag("review", "placeholder", "В ПЭ3 осталась служебная пометка")
        absent = bool(_DNP.search(combined))
        fitted = bool(_FIT.search(_DNP.sub(" ",row.note)))
        if (state == "no" and absent) or (state == "yes" and fitted) or (absent and fitted):
            flag("conflict", "dnp", "Различаются указания о монтаже. Сверь DNP и исполнение")
        elif state == "yes" and not absent:
            flag("review", "lost_dnp", "В Э3 указан DNP. Уточни применяемость в ПЭ3")
        elif state not in ("yes", "no"):
            flag("review", "unknown_dnp", "В схеме не установлен признак DNP")
        if part["in_bom"] != "yes":
            flag("review", "in_bom", "Сверь основание включения в ПЭ3 отдельно от закупочной BOM")
        # A projectaudit record carries named fields even if omitted from Value
        # and from the draft. Older reports and the XML reviewer use separate paths.
        if any(key in part for key in partfields.FIELDS):
            checks = partfields.evidence(ref, dict(part, MPN=mpn), row)
            for record in checks:
                if record["result"] == "same":
                    continue
                label = partfields.LABELS[record["field"]]
                detected = ", ".join(record["detected"]) or "не распознано"
                flag("review", "component_field",
                     f"{label} в Э3 «{record['source']}», в ПЭ3 «{detected}». Сверь исполнение и условия")
            if checks and all(c["result"] == "same" for c in checks) and any(c["origin"] == "Value" for c in checks):
                notes = [issue for issue in notes if issue["code"] != "qualifier"]
        result.append(dict(reference=ref, value=value, mpn=mpn, name=name, note=row.note, zone=row.zone,adjustable=bool(getattr(row,"adjustable",False)),
                           dnp=state, in_bom=part["in_bom"], issues=notes,
                           sheets=sorted({x["page"] for x in part["units"].values()}),
                           rating_si=sorted(str(x.normalize()) for x in expected),
                           printed_si=sorted(str(x.normalize()) for x in found)))
    return result
