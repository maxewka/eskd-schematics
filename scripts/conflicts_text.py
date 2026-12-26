"""Conservative Russian claim extraction for the local ESKD handbook."""
from dataclasses import dataclass
from decimal import Decimal
import re


def clean(text):
    text = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", text)
    text = text.casefold().replace("ё", "е").replace("**", "").replace("`", "")
    return " ".join(re.sub("[‑–—−]", "-", text).split())


@dataclass(frozen=True)
class Source:
    file: str
    line: int
    raw: str
    field: str = ""
    scope: str = ""

    @property
    def text(self):
        return clean(self.raw)

    def location(self):
        return f"{self.file}:{self.line}"

    def details(self):
        obj = dict(file=self.file, line=self.line, excerpt=self.raw.strip())
        if self.field:
            obj["field"] = self.field
        if self.scope:
            obj["scope"] = self.scope
        return obj


def markdown(path, root):
    """Ignore code and HTML comments. Preserve the first line of wrapped prose."""
    filename = path.relative_to(root).as_posix()
    fence = None
    comment = False
    pending = None
    headings = {}
    for n, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if fence:
            if line.strip().startswith(fence) and not line.strip().strip(fence[0]):
                fence = None
            continue
        if comment:
            _, end, line = line.partition("-->")
            comment = not end
        line = re.sub(r"<!--.*?-->", "", line)
        if "<!--" in line:
            line = line.partition("<!--")[0]
            comment = True
        marker = re.match(r"\s*(`{3,}|~{3,})", line)
        if marker:
            fence = marker[1]
        if marker or re.match(r"\s*\[.*?\]:", line):
            line = ""
        line = line.strip()
        independent = not line or re.match(r"(?:[|#>]|[-+*] |\d+[.)] )", line)
        if pending and not independent:
            line = pending.raw + " " + line
            n = pending.line
            pending = None
        elif pending:
            yield pending
            pending = None
        if line:
            heading = re.match(r"^(#{1,6}) (.*)", line)
            if heading:
                level, title = len(heading[1]), clean(heading[2])
                headings = {i: name for i, name in headings.items() if i < level}
                if re.match(r"^(?:локальный )?(?:профиль (?:проекта|изделия)|требования заказчика|"
                            r"для проекта|(?:исполнение|вариант) (?:№ *)?-?(?:[a-zа-я]?\d+[a-zа-я]?|[a-zа-я])|"
                            r"пример расчета)\b", title):
                    headings[level] = title
            current = Source(filename, n, line, scope=" / ".join(headings.values()))
            if line.startswith(("|", "#")) or line.endswith((".", "!", "?", ":", ";")):
                yield current
            else:
                pending = current
    if pending:
        yield pending


EXAMPLE_ERROR = re.compile(
    r"^(?:ошибка|ошибочно|неверно|неправильно|контрпример|антипример|пример ошибки|было)\s*[:\-]"
)
REJECTED_VALUE = re.compile(
    r"\b(?:(?<!не )запрещ\w*|недопустим\w*|нельзя|ошибочн\w*|не (?:допуска\w*|разрешен\w*|"
    r"применяй|уменьшай|увеличивай|используй|указывай|принимай|выбирай))\b"
)


def clauses(text):
    # A standard, a drawing or an item number stays with its following phrase.
    for part in re.split(r"(?<!\bп)(?<!\bпп)(?<!\bрис)(?<!\bсм)(?<!\bтабл)\. +|[;|]", text):
        s = re.sub(r"^(?:\d+[)]|[-+*])\s+", "", part.strip()).strip(" .")
        if not s or s.endswith("?") or EXAMPLE_ERROR.match(s):
            continue
        yield s


# "Не требуется" allows omission. A negative recommendation alone is
# compatible with permission, but warrants review against a requirement.
MODES = {
    "forbid": ("не допускается", "не разрешается", "нельзя", "запрещается", "запрещено",
               "недопустимо", "не должен", "не должна", "не должны", "не должно"),
    "allow": ("допускается", "разрешается", "разрешено", "можно", "допустимо",
              "не запрещается", "не запрещено"),
    "must": ("должен", "должна", "должны", "должно", "необходимо", "требуется",
             "следует", "обязательно", "обязательна", "обязателен", "обязательны"),
    "recommend": ("рекомендуется", "рекомендовано", "предпочтительно"),
    "discourage": ("не рекомендуется", "не рекомендовано", "нежелательно"),
    "optional": ("не нужно", "не обязательно", "необязательно", "не требуется",
                 "не обязательна", "не обязателен", "не обязательны"),
}
MODE = {form: key for key, forms in MODES.items() for form in forms}
MODAL = re.compile(r"\b(" + "|".join(sorted(MODE, key=len, reverse=True)) + r")\b")
OPPOSITES = {frozenset(pair) for pair in (
    ("forbid", "allow"), ("forbid", "must"), ("optional", "must"),
    ("recommend", "forbid"), ("discourage", "must"), ("recommend", "discourage"))}
# Only aliases with the same engineering meaning in a complete proposition.
ALIASES = {
    r"\b(?:показывать|изобразить|изображать|показать)\b": "изображать",
    r"\b(?:ставить|указывать|указать|проставлять|проставить)\b": "указывать",
    r"\b(?:нанести|наносить)\b": "наносить",
    r"\b(?:совместить|совмещать)\b": "совмещать",
    r"\b(?:помещать|поместить|разместить|размещать)\b": "размещать",
    r"\b(?:объединить|объединять)\b": "объединять",
    r"\bпозиционн\w* обозначени\w*\b": "позиционное обозначение",
    r"\b(?:на|для) (?:схеме |схемы )?(э[1-7]|пэ3|тэ4)\b": r"\1",
    r"\bусловн\w* графическ\w* обозначени\w*\b": "уго",
}


def polarities(phrase):
    """Yield a comparable proposition and one modality. Retain all qualifiers."""
    parts = MODAL.split(phrase)
    if len(parts) != 3:
        return
    left, word, right = parts
    if left.endswith("не ") or re.search(r"\b(?:кроме|исключая|например|но|однако)\b", phrase):
        return
    mode = MODE[word]
    if right.startswith(" не "):
        # 'Допускается не показывать' and 'не требуется показывать'.
        right = right[3:]
        mode = {"allow": "optional", "optional": "allow", "forbid": "must", "must": "forbid",
                "recommend": "discourage", "discourage": "recommend"}[mode]
    action = " ".join((left + " " + right).split())
    if len(action.split()) < 3 or "«" in action and "»" not in action:
        return
    for pattern, replacement in ALIASES.items():
        action = re.sub(pattern, replacement, action)
    # "На Э3 ...", "... на Э3" and "для Э3 ..." retain the same document.
    if re.search(r"\b(?:э[1-7]|пэ3|тэ4)$", action):
        body, doc = action.rsplit(" ", 1)
        action = doc + " " + body
    yield action, mode


NUM = r"\d+(?:[.,]\d+)?"
UNIT = r"(?:мм|мкм|mm|µm|μm|см)"
SCALE = {"мм": Decimal(1), "mm": Decimal(1), "см": Decimal(10),
         "мкм": Decimal(".001"), "μm": Decimal(".001"), "µm": Decimal(".001")}


def decimal(value):
    return Decimal(value.replace(",", "."))


@dataclass(frozen=True)
class Interval:
    low: Decimal
    high: Decimal
    left_closed: bool = True
    right_closed: bool = True

    def disjoint(self, other):
        for a, b in ((self, other), (other, self)):
            if a.high < b.low or a.high == b.low and not (a.right_closed and b.left_closed):
                return True
        return False

    def contains(self, point):
        return not self.disjoint(Interval(point, point))


MEASURE = re.compile(
    r"(?<![\w.,])(?P<op>не менее|не меньше|не ниже|как минимум|не более|не больше|не выше|"
    r"максимум|минимум|больше|более|меньше|менее|свыше|ровно|от|до|>=|<=|≤|≥|>|<|=)?\s*"
    rf"(?P<first>{NUM})\s*(?P<u1>{UNIT})?"
    rf"(?:\s*(?:-|до|…|\.\.\.)\s*(?P<second>{NUM})\s*(?P<u2>{UNIT})?)?"
    r"(?!\w|[.,]\d)"
)


def interval(match):
    """Convert both endpoints to mm. Keep strict bounds distinct."""
    u1, u2 = match["u1"], match["u2"]
    a = decimal(match["first"]) * SCALE[u1 or u2 or "мм"]
    op = match["op"]
    if match["second"]:
        b = decimal(match["second"]) * SCALE[u2 or u1 or "мм"]
        return Interval(a, b)
    if op in ("более", "больше", "свыше", ">"):
        return Interval(a, Decimal("Infinity"), left_closed=False)
    if op in ("меньше", "менее", "<"):
        return Interval(Decimal("-Infinity"), a, right_closed=False)
    if op in ("до", "максимум", "не более", "не больше", "не выше", "≤", "<="):
        return Interval(Decimal("-Infinity"), a)
    if op and op not in ("=", "ровно"):
        return Interval(a, Decimal("Infinity"))
    return Interval(a, a)


def quantities(phrase):
    """Compare explicit mm specifications only when all other words agree."""
    values = [m for m in MEASURE.finditer(phrase) if m["u1"] or m["u2"]]
    if len(values) != 1 or REJECTED_VALUE.search(phrase) or re.search(
            r"\b(?:если|пример|например|около|примерно|рекоменд\w*|допуск\w*|ошибк\w*)\b|[±×/]", phrase):
        return
    m = values[0]
    obj = phrase[:m.start()].strip(" -=,")
    if len(obj.split()) < 3 or not re.search(
            r"\b(?:шаг|диаметр|высот\w*|ширин\w*|толщин\w*|отступ\w*|просвет\w*|зазор\w*|расстояни\w*)\b", obj):
        return
    obj = re.sub(r" (?:долж\w* быть|составляет|равн[ао]?|долж\w* составлять)$", "", obj)
    yield (obj, phrase[m.end():].strip()), interval(m)
