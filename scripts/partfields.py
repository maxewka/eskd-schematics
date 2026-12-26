"""Narrow comparisons of R/C/L qualifications in a KiCad export and a PE3.

No inference from the ordering code. All matches describe the stated text
only. A rating at one temperature must not stand in for another condition.
"""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
import re

from partproof import _ordering_code, _decimal, value_si

FIELDS = ('Voltage', 'Power', 'Tolerance', 'Dielectric')
_NUMBER = r'(?:[0-9]+(?:[.,][0-9]+)?|[.,][0-9]+)'
_SCALE = r'(?:мк|[uµμmмkкMМ])'
_MATERIALS = {'полипропилен': 'polypropylene', 'полиэстер': 'polyester'}
_CLASS = (
    r'(?:X5R|X6S|X7[RSUT]|X8[LR]|Y5V|Z5U|C0G|NP0|'
    r'(?i:polypropylene|полипропилен|polyester|полиэстер))'
)
_TOKEN = re.compile(
    rf'(?P<class>{_CLASS})|'
    rf'(?P<pm>±\s*)?(?P<number>{_NUMBER})\s*'
    rf'(?P<scale>{_SCALE})?(?P<unit>Вт|В|V|W|%)'
    rf'(?:\s*(?:при|at|@)\s*(?P<temp>[+−-]?{_NUMBER})\s*°\s*[CС])?'
)
# These are observations in a document, not instructions to change units.
_FIELDS = {'В': 'Voltage', 'V': 'Voltage', 'W': 'Power', 'Вт': 'Power', '%': 'Tolerance'}


@dataclass(frozen=True)
class Spec:
    kind: str
    raw: str
    amount: object
    temp: object = None
    explicit_pm: bool = False


def _spec(m):
    if m['class']:
        label = m[0]
        if label.lower() in _MATERIALS or label.lower() in _MATERIALS.values():
            label = _MATERIALS.get(label.lower(), label.lower())
        return Spec('Dielectric', m[0], label)
    kind = _FIELDS[m['unit']]
    if kind == 'Tolerance' and (m['scale'] or m['temp']):
        return None
    if kind != 'Tolerance' and m['pm']:
        return None
    temp = Decimal(m['temp'].replace(',', '.').replace('−', '-')) if m['temp'] else None
    return Spec(kind, m[0], _decimal(m['number'], m['scale'] or ''), temp, bool(m['pm']))


def _value_specs(ref, value):
    """Only accept a fully parsed value with one nominal followed by scalar attributes."""
    if len(value) > 140 or value_si(ref, value) is not None:
        return []
    for split in reversed(list(re.finditer(r'\s*[/;]\s*|\s+|(?=±)', value))):
        base = value[: split.start()].strip()
        if value_si(ref, base) is None:
            continue
        tail = value[split.end() :]
        specs = []
        while tail:
            token = _TOKEN.match(tail)
            spec = _spec(token) if token else None
            if spec is None or any(s.kind == spec.kind for s in specs):
                return []
            specs.append(spec)
            tail = tail[token.end() :]
            if tail:
                sep = re.match(r'\s*[/;]\s*|\s+', tail)
                if not sep or sep.end() == len(tail):
                    return []
                tail = tail[sep.end() :]
        return specs
    return []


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
            rf'(?:{_SCALE}|п|p|н|n)?(?:Ω|Ом|ohms?|Гн|H|Ф|F)$',
            left,
        )
        previous = next((x for x in _TOKEN.finditer(left) if x.end() == len(left)), None)
        if not primary and not (previous and _spec(previous)):
            return False
    if right and right[0] not in ',;)' and right != '.':
        following = _TOKEN.match(right)
        if not following or not _spec(following):
            return False
    return True


def _written(text):
    """Do not match characters inside stock numbers, a fraction or a range."""
    for match in _TOKEN.finditer(text):
        before, after = text[: match.start()], text[match.end() :]
        token = _spec(match)
        if token is None:
            continue
        if before and (before[-1].isalnum() or before[-1] in '_.'):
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
    if any(not clean for _, clean in seen) or len({s.amount for s, _ in seen}) > 1:
        return 'ambiguous'
    if any(s.amount != expected.amount for s, _ in seen):
        return 'different'
    if any(s.temp != expected.temp or (expected.explicit_pm and not s.explicit_pm) for s, _ in seen):
        return 'condition'
    return 'same'


def evidence(ref, part, item):
    if not re.fullmatch(r'[RCL][1-9][0-9]*', ref):
        return []
    name = ' '.join(item.name.split())
    note = ' '.join(item.note.split())
    masked = _ordering_code(part['MPN'].strip()) if part.get('MPN', '').strip() else None
    printed = defaultdict(list)
    for line in (name, note):
        text = masked.sub(' ', line) if masked else line
        for token, scalar in _written(text):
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
            if previous.amount != spec.amount or (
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
        m = _TOKEN.fullmatch(raw)
        spec = _spec(m) if m else None
        add(field, field, raw, spec if spec and spec.kind == field else None)
    for spec in _value_specs(ref, part['value'].strip()):
        add('Value', spec.kind, spec.raw, spec)
    return rows
