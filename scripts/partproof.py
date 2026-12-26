"""Conservative reconciliation of individual PE3 entries and schematic properties."""
from decimal import Decimal
import re

_SCALE = {"": 0, "R": 0, "p": -12, "п": -12, "n": -9, "н": -9,
          "u": -6, "µ": -6, "μ": -6, "мк": -6, "m": -3, "м": -3,
          "k": 3, "K": 3, "к": 3, "M": 6, "М": 6, "G": 9, "Г": 9}
_UNITS = {"R": r"(?:Ω|(?i:ohms?|ом))", "C": "(?:F|Ф)", "L": "(?:H|Гн)"}
_PREFIX = r"(?:мк|[пнмкpnuµμmkKMМGГ])"
_NUMBER = r"(?:[0-9]+(?:[.,][0-9]+)?|[.,][0-9]+)"
_DNP = re.compile(r"\b(?:DNP|DNI|DNF|do\s+not\s+(?:fit|populate|install)|не\s+"
                  r"(?:устанавливать|устанавливается|установлен(?:а|о|ы)?|монтировать|монтируется|ставить|ставится|впаивать|впаян(?:а|о|ы)?))\b", re.I)
_FIT = re.compile(r"\b(?:установить|устанавливать|устанавливается|монтировать|впаять|"
                  r"установлен[аоы]?|монтируется|ставится|ставить|fitted|populate|install)\b",re.I)
_PLACEHOLDER = re.compile(r"\b(?:уточнить|проверить|уточняется|TBD|TODO)\b|\?{2,}", re.I)
_EMPTY_MPN = re.compile(r"[-—–?]+|n/?a|none|null|нет|не\s+(?:задан|указан)|TBD|TODO", re.I)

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


def _decimal(value, prefix):
    # Avoid rounding different ratings into equality under a short decimal context.
    sign, digits, exponent = Decimal(value.replace(",", ".")).as_tuple()
    return Decimal((sign, digits, exponent + _SCALE[prefix]))


def value_si(ref, text):
    """Only one unqualified R/C/L rating. Keep the case of m and M significant."""
    if not re.fullmatch(r"[RCL][0-9]+", ref) or not text or len(text) > 96:
        return None
    kind = ref[0]
    unit = _UNITS[kind]
    token = text.strip().replace("Ω", "Ω")
    match = re.fullmatch(rf"({_NUMBER})\s*({_PREFIX})?({unit})?", token)
    if match:
        number, prefix, suffix = match.groups()
        if kind != "R" and not suffix and not prefix:
            return None
        return _decimal(number, prefix or "")
    # Embedded decimal markers. Do not guess whether 4M7 on a capacitor means µF.
    marker = r"[RmkKкMМGГ]" if kind == "R" else r"(?:мк|[пнмpnuµμm])"
    match = re.fullmatch(rf"([0-9]*)({marker})([0-9]+)(?:\s*{unit})?", token)
    if match and (match[1] or match[2] == "R"):
        return _decimal((match[1] or "0") + "." + match[3], match[2])
    if kind == "R" and re.fullmatch(r"[0-9]+R", token):
        return _decimal(token[:-1], "")
    return None


def ratings(ref, text):
    """Explicit units in prose, or a full unambiguous single value."""
    single = value_si(ref, text)
    if single is not None:
        return {single}
    if not re.fullmatch(r"[RCL][0-9]+", ref):
        return set()
    unit = _UNITS[ref[0]]
    pattern = rf"(?<![\w.,+−-])({_NUMBER}\s*{_PREFIX}?{unit})(?!\w)"
    result = {value_si(ref, m[1]) for m in re.finditer(pattern, text.replace("Ω","Ω"))}
    # Engineering shorthand in a parts description, excluding embedded ordering codes.
    shorthand = r"[0-9]+(?:[.,][0-9]+)?[kKкMmМмR]" if ref[0]=="R" else r"[0-9]+(?:[.,][0-9]+)?(?:мк|[nuµμpнпмm])"
    middle = r"[0-9]+[RmkKкMМGГ][0-9]+|R[0-9]+" if ref[0]=="R" else r"[0-9]+(?:мк|[пнмpnuµμm])[0-9]+"
    for m in re.finditer(rf"(?<![\w.,+−-])({shorthand}|{middle})(?![\w./-])", text):
        result.add(value_si(ref,m[1]))
    spaced = r"([0-9]+(?:[.,][0-9]+)?)\s+(к|К|k|K|М|M)(?![\w./-])"
    if ref.startswith("R"):
        for m in re.finditer(r"(?<![\w.,+−-])"+spaced,text):
            result.add(value_si(ref,m[1]+m[2].replace("К","K")))
    return result - {None}


def _ordering_code(token):
    # Keep every ordering suffix. A final full stop can punctuate a sentence.
    edge = r"\w/+#@\\‐‑‒–—−-"
    return re.compile(rf"(?<![.{edge}])" + re.escape(" ".join(token.split())) +
                      rf"(?![{edge}]|\.\w|,[0-9])")


def part_number(token):
    """Only exact, unambiguous source order codes are suitable for cross-checks."""
    token = token.strip()
    if not token or _EMPTY_MPN.fullmatch(token):
        return None
    return _ordering_code(token)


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
        stripped = order.sub(" ", clean).strip() if order else clean
        masked = stripped if mpn != value else clean
        combined = stripped + " " + row.note
        family = _family_note(row.prefix, stripped.lstrip(" ,;:"))
        if family:
            flag("review", "family", family)
        expected, found = ratings(ref, value), ratings(ref, masked)
        if not name or not value:
            flag("review", "missing_name", "Не заполнено наименование ПЭ3 или значение Э3")
        elif len(expected) == 1 and len(found) == 1:
            if expected != found:
                flag("conflict", "rating", f"Номинал Э3 «{value}» расходится с ПЭ3 «{name}»")
            elif value_si(ref, value) is None and not _has(name, value):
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
        result.append(dict(reference=ref, value=value, mpn=mpn, name=name, note=row.note, zone=row.zone,adjustable=bool(getattr(row,"adjustable",False)),
                           dnp=state, in_bom=part["in_bom"], issues=notes,
                           sheets=sorted({x["page"] for x in part["units"].values()}),
                           rating_si=sorted(str(x.normalize()) for x in expected),
                           printed_si=sorted(str(x.normalize()) for x in found)))
    return result
