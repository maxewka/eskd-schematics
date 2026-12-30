"""Narrow comparisons of R/C/L qualifications in a KiCad export and a PE3.

No inference from the ordering code. All matches describe the stated text
only. A rating at one temperature must not stand in for another condition.
"""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
import re

_EXPONENTS = {"": 0, "R": 0, "p": -12, "п": -12, "n": -9, "н": -9,
              "u": -6, "µ": -6, "μ": -6, "мк": -6, "m": -3, "м": -3,
              "k": 3, "K": 3, "к": 3, "M": 6, "М": 6, "G": 9, "Г": 9}
_UNITS = {"R": r"(?:[ΩΩ]|(?i:ohms?|ом))", "C": "(?:F|Ф)", "L": "(?:H|Гн)"}
_PREFIX = r"(?:мк|[пнмкpnuµμmkKMМGГ])"
# In "100 нФ,25 В" the comma after the unit separates fields.
_NUMBER = r"(?:[0-9]+(?:[.,][0-9]+)?|(?<![\w%])[.,][0-9]+)"
_PM = r"(?:±|\+/[-−])"
_PHYSICAL = '|'.join(_UNITS.values())
LABELS = {'Voltage': 'Напряжение', 'Power': 'Мощность',
          'Tolerance': 'Допуск', 'Dielectric': 'Диэлектрик'}
FIELDS = tuple(LABELS)
ALIASES = {k: (k.lower(), v.lower()) for k, v in LABELS.items()}
_KEYS = {label: k for k, names in ALIASES.items() for label in names}
_SCALE = r'(?:мк|[uµμmмkкMМ])'
_MATERIALS = {'полипропилен': 'polypropylene', 'полиэстер': 'polyester'}
_CLASS = (
    r'(?:X5R|X6S|X7[RSUT]|X8[LR]|Y5V|Z5U|C0G|NP0|'
    r'(?i:polypropylene|полипропилен|polyester|полиэстер))'
)
_TOKEN = re.compile(
    rf'(?P<class>{_CLASS})|'
    rf'(?P<pm>{_PM}\s*)?(?P<number>{_NUMBER})\s*'
    rf'(?:(?P<scale>{_SCALE})?(?P<unit>Вт|В|V|W|%)|'
    rf'(?P<delta_scale>{_PREFIX})?(?P<delta_unit>{_PHYSICAL}))'
    rf'(?:\s*(?:при|at|@)\s*(?P<temp>[+−-]?{_NUMBER})\s*°\s*[CС])?'
)
# A single signed deviation is evidence to retain, not a scalar tolerance.
# Only recognize it in printed text. Keep signs on voltages and ranges out
# of this rule and leave the grammar for source values unchanged.
_PRINTED_TOKEN = re.compile(
    rf'(?P<deviation>[+−-]\s*{_NUMBER}\s*(?:%|{_PREFIX}?(?:{_PHYSICAL}))(?!\w))|{_TOKEN.pattern}'
)
# These are observations in a document, not instructions to change units.
_FIELDS = {'В': 'Voltage', 'V': 'Voltage', 'W': 'Power', 'Вт': 'Power', '%': 'Tolerance'}
_EMPTY_MPN = re.compile(r"[-—–?~]+|n/?a|none|null|нет|не\s+(?:задан|указан)|TBD|TODO", re.I)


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


def without_code(text, order):
    clean = " ".join(text.split())
    return order.sub(" ", clean).strip() if order else clean


def canonical_field(name):
    """Canonicalize only the explicitly supported characteristics."""
    return _KEYS.get(name.lower(), name)


def attributes(pairs, ref):
    """Canonical source keys, literal values. Never let the last alias win."""
    data = {}
    for label, value in pairs:
        key = canonical_field(label)
        if key not in LABELS:
            continue
        value = value.strip()
        if key in data and data[key] != value:
            raise ValueError(f"{ref}. Разные значения {key} в полях одного объекта")
        data[key] = value
    return {key: data.get(key, '') for key in FIELDS}


def _decimal(value, prefix):
    # Avoid rounding different ratings into equality under a short decimal context.
    sign, digits, exponent = Decimal(value.replace(",", ".")).as_tuple()
    return Decimal((sign, digits, exponent + _EXPONENTS[prefix]))


def value_si(ref, text):
    """Only one unqualified R/C/L rating. Keep the case of m and M significant."""
    if not re.fullmatch(r"[RCL][0-9]+", ref) or not text or len(text) > 96:
        return None
    kind = ref[0]
    unit = _UNITS[kind]
    token = text.strip()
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


@dataclass(frozen=True)
class Spec:
    kind: str
    raw: str
    amount: object
    temp: object = None
    explicit_pm: bool = False
    absolute: str = ''


def _spec(m):
    if m['class']:
        label = m[0]
        if label.lower() in _MATERIALS or label.lower() in _MATERIALS.values():
            label = _MATERIALS.get(label.lower(), label.lower())
        return Spec('Dielectric', m[0], label)
    temp = Decimal(m['temp'].replace(',', '.').replace('−', '-')) if m['temp'] else None
    if m['delta_unit']:
        if not m['pm']:
            return None
        kind = next(k for k, unit in _UNITS.items() if re.fullmatch(unit, m['delta_unit']))
        return Spec('Tolerance', m[0], _decimal(m['number'], m['delta_scale'] or ''),
                    temp, explicit_pm=True, absolute=kind)
    kind = _FIELDS[m['unit']]
    if kind == 'Tolerance' and m['scale']:
        return None
    if kind != 'Tolerance' and m['pm']:
        return None
    return Spec(kind, m[0], _decimal(m['number'], m['scale'] or ''), temp, bool(m['pm']))


# Commas adjacent to digits can be decimal separators. Split lists only
# after an explicit unit, prefix, tolerance or material marker.
_SEP = r'(?:\s*[/;]\s*|(?<=[^\d.,\s])\s*,\s*(?![.,])|\s+)'


def qualified_value(ref, value):
    """Only accept a fully parsed value with one nominal followed by scalar attributes."""
    nominal = value_si(ref, value)
    if len(value) > 140 or nominal is not None:
        return nominal, []
    for split in reversed(list(re.finditer(rf'{_SEP}|(?={_PM})', value))):
        base = value[: split.start()].strip()
        nominal = value_si(ref, base)
        if nominal is None:
            continue
        # "1/8 W" may be a power fraction. The slash alone does not make 1 an ohm.
        if '/' in split[0] and re.fullmatch(_NUMBER, base):
            return None, []
        tail = value[split.end() :]
        specs = []
        while tail:
            token = _TOKEN.match(tail)
            spec = _spec(token) if token else None
            if spec is None or spec.absolute not in ('', ref[0]) or any(s.kind == spec.kind for s in specs):
                return None, []
            specs.append(spec)
            tail = tail[token.end() :]
            if tail:
                sep = re.match(r'\s*[/;]\s*|\s*,\s*(?![.,])|\s+', tail)
                if not sep or sep.end() == len(tail):
                    return None, []
                tail = tail[sep.end() :]
        if specs:
            return nominal, specs
    return None, []


def _value_specs(ref, value):
    return qualified_value(ref, value)[1]


def single_spec(ref, kind, raw):
    """One named characteristic with the correct dimension for this field."""
    m = _TOKEN.fullmatch(raw) if len(raw) <= 140 else None
    spec = _spec(m) if m else None
    return spec if spec and spec.kind == kind and spec.absolute in ('', ref[0]) else None


@dataclass(frozen=True)
class Attribute:
    origin: str
    raw: str
    spec: Spec | None
    problem: str = ''


def relation(a, b):
    """Compare two complete specifications, not just numbers or substrings."""
    if a is None or b is None:
        return 'unsupported'
    if (a.kind, a.absolute, a.temp, a.explicit_pm) != (b.kind, b.absolute, b.temp, b.explicit_pm):
        return 'condition'
    return 'same' if a.amount == b.amount else 'different'


def component_rating(ref, data, value=None):
    """Read nominal and attributes jointly, retaining contradictory statements."""
    if not re.fullmatch(r'[RCL][0-9]+', ref):
        return None, {}
    token = data.get('value', '') if value is None else value
    code = part_number(data.get('mpn', ''))
    nominal, specs = qualified_value(ref, without_code(token, code))
    result = {s.kind: Attribute('Value', s.raw, s) for s in specs}
    for key in FIELDS:
        raw = data.get(key, '').strip()
        if raw in {'', '-', '—', '~'}:
            continue
        spec = single_spec(ref, key, raw)
        if key in result:
            embedded = result[key]
            state = relation(embedded.spec, spec)
            if state != 'same':
                result[key] = Attribute('Value + ' + key, f'{embedded.raw} / {raw}', None, state)
                continue
        result[key] = Attribute(key, raw, spec, '' if spec else 'unsupported')
    return nominal, result


def draft_value(ref, data):
    """Carry over only independent, unambiguous fields of the schematic."""
    raw = data['value']
    nominal, stated = component_rating(ref, data)
    if nominal is None or any(item.problem for item in stated.values()):
        return raw
    order = part_number(data.get('mpn', ''))
    embedded = {s.kind for s in _value_specs(ref, without_code(raw, order))}
    extra = [stated[k].raw for k in FIELDS if k in stated and k not in embedded]
    if not extra:
        return raw
    proposed = ' '.join([raw, *extra])
    # Never create a new ambiguous value, even with a long original string.
    number, specs = qualified_value(ref, without_code(proposed, order))
    if (number != nominal or {s.kind for s in specs} != stated.keys()
            or any(relation(s, stated[s.kind].spec) != 'same' for s in specs)):
        return raw
    return proposed


def _printed_spec(match):
    if match['deviation']:
        return Spec('Tolerance', match[0], None)
    return _spec(match)


def _standalone(before, after):
    """Require a field boundary or an adjacent known rating on either side.

    A list of banned words cannot cover every qualifier ("per pair", "rms",
    temperature in brackets, operating mode, a derating statement, etc.).
    Prefer another question over silently dropping one of these conditions.
    """
    left = before.rstrip()
    right = after.lstrip()
    if left and left[-1] not in ',;(':
        primary = re.search(
            r'(?:^|[\s,;(])[0-9]+(?:[.,][0-9]+)?\s*'
            rf'{_PREFIX}?(?:{_PHYSICAL})$',
            left,
        )
        previous = next((x for x in _PRINTED_TOKEN.finditer(left) if x.end() == len(left)), None)
        if not primary and not (previous and _printed_spec(previous)):
            return False
    if right and right[0] not in ',;)' and right != '.':
        following = _PRINTED_TOKEN.match(right)
        if not following or not _printed_spec(following):
            return False
    return True


def _written(text):
    """Do not match characters inside stock numbers, a fraction or a range."""
    for match in _PRINTED_TOKEN.finditer(text):
        before, after = text[: match.start()], text[match.end() :]
        token = _printed_spec(match)
        if token is None:
            continue
        if match['deviation']:
            yield token, False
            continue
        if before and not token.explicit_pm and (before[-1].isalnum() or before[-1] in '_.'):
            continue
        if after and (after[0].isalnum() or after[0] == '_'):
            continue
        # A leading comma between fields can otherwise become a decimal point.
        if match[0][0] in ',.' and before:
            continue
        yield token, _standalone(before, after)


def _result(expected, seen):
    """Avoid interpreting a bare number as an exact temperature-qualified rating."""
    if not seen:
        return 'missing'
    if any(not clean for _, clean in seen) or len({(s.amount, s.absolute) for s, _ in seen}) > 1:
        return 'ambiguous'
    if any(s.absolute != expected.absolute or s.temp != expected.temp
           or (expected.explicit_pm and not s.explicit_pm) for s, _ in seen):
        return 'condition'
    if any(s.amount != expected.amount for s, _ in seen):
        return 'different'
    return 'same'


def evidence(ref, part, item):
    if not re.fullmatch(r'[RCL][1-9][0-9]*', ref):
        return []
    order = part_number(part.get('MPN', ''))
    printed = defaultdict(list)
    for line in (item.name, item.note):
        text = without_code(line, order)
        specs = _value_specs(ref, text)
        parsed = ((s, True) for s in specs) if specs else _written(text)
        for token, scalar in parsed:
            printed[token.kind].append((token, scalar))
    rows = []
    stated = {}

    def add(source, kind, raw, spec):
        values = printed[kind]
        result = _result(spec, values) if spec else 'unsupported'
        record = dict(
            ref=ref,
            origin=source,
            field=kind,
            source=raw,
            detected=[v.raw for v, _ in values],
            result=result,
        )
        if spec and kind in stated:
            previous = stated[kind]
            if previous.absolute != spec.absolute or previous.amount != spec.amount or (
                previous.temp is not None and spec.temp is not None and previous.temp != spec.temp
            ):
                record['other_source'] = previous.raw
        if spec:
            stated[kind] = spec
        rows.append(record)

    for field in FIELDS:
        raw = part.get(field, '').strip()
        if raw in {'', '-', '—', '~'}:
            continue
        add(field, field, raw, single_spec(ref, field, raw))
    for spec in _value_specs(ref, without_code(part['value'], order)):
        add('Value', spec.kind, spec.raw, spec)
    return rows
