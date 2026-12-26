"""Review cues from visible E3 ink. No inference of approval or signatures."""
from collections.abc import Mapping
import re

MM = 25.4 / 72

# ГОСТ Р 2.104-2023, форма 1, графа 10. Offsets from the upper edge
# of the six rows. Aliases help recognise labels, not prescribe new forms.
_ROLES = {
    0: ("Разраб.", {"разр", "разраб", "разработ", "разработал", "разработчик"}),
    1: ("Пров.", {"пров", "провер", "проверил", "проверяющий"}),
    2: ("Т. контр.", {"тк", "тконтр", "тконтроль", "техконтр", "техконтроль",
                       "технконтр", "технологическийконтроль"}),
    4: ("Н. контр.", {"нк", "нконтр", "нконтроль", "нормконтр", "нормоконтр",
                       "нормоконтроль", "нормоконтролер"}),
    5: ("Утв.", {"утв", "утверд", "утвердил", "утверждаю"}),
}

# Stick to explicit singular references. Do not interpret decimals, ranges,
# product numbers, sheet stock thicknesses, or pointers to another document.
_SHEET = re.compile(r"(?<!\w)(?:лист(?:е|а|у|ом)?|л\.)\s*(?:№|N)?\s*(\d{1,8})(?!\w)", re.I)
_POSITION = re.compile(r"(?<!\w)(?i:поз\.|позици(?:я|ю|и|ей))\s*([A-Z]+[1-9][0-9]*)\*?(?![\w*])")
_AFTER_POSITION = re.compile(r"\s*[,()]?\s*(?:на\s+)?", re.I)
_CONTINUED = re.compile(r"\s*(?:[.]\d|[,/…–—−-]\s*\d|(?:мм|см|м|кг|г)\b|[×хx]\s*\d)", re.I)
_OTHER = re.compile(
    r"\b(?:ГОСТ|ОСТ|ТУ|СТО|РЭ|ТЗ|ПЭ\d|Э[124567]|СП|СБ|ЧР|PDF|IEC|ISO|DIN|"
    r"черт[её]ж\w*|перечн\w*|спецификаци\w*|паспор\w*|руководств\w*|"
    r"соседн\w* документ\w*|друг\w* (?:схем\w*|документ\w*)|[A-ZА-Я]{2,}\.\d+[\w.]*)\b", re.I)


def _notes(text, total, references):
    if _OTHER.search(text):
        return
    for match in _SHEET.finditer(text):
        n = int(match[1])
        if 1 <= n <= total or _CONTINUED.match(text, match.end()):
            continue
        if re.search(r"\d\s*$", text[:match.start()]) and match[0].lower().startswith("л."):
            continue
        yield "sheet_link", f"Сверь ссылку на лист {n} в «{text}». В Э3 листов {total}"
    if references is None:
        return
    for match in _POSITION.finditer(text):
        ref = match[1]
        if _CONTINUED.match(text, match.end()) or text[match.end():].startswith(("/", "-", ":")):
            continue
        if ref not in references:
            yield "position_link", f"В «{text}» указана позиция {ref}. В составе Э3 она не найдена"
            continue
        row = references[ref] if isinstance(references, Mapping) else None
        if not isinstance(row, Mapping) or not row.get("sheets"):
            continue
        follow = _AFTER_POSITION.match(text, match.end())
        sheet = _SHEET.match(text, follow.end())
        if sheet and not _CONTINUED.match(text, sheet.end()):
            n = int(sheet[1])
            pages = [str(p) for p in row["sheets"]]
            if 1 <= n <= total and str(n) not in pages:
                where = "листе" if len(pages) == 1 else "листах"
                yield "position_sheet", f"Сверь «{text}». Позиция {ref} найдена на {where} {', '.join(pages)}"


def inspect(labels, width, height, page, total, *, references=None):
    """Yield (code, message) for review. Label boxes are in points, sheet sizes in mm.

    Pass all project reference names or a reference → trace row mapping.
    Only the latter supports checking a position against a specific page.
    """
    roles = {i: [] for i in _ROLES}
    for label in labels:
        a, b, c, d = label.rect
        x, y = (a+c)*MM/2, (b+d)*MM/2
        right, up = width-x, height-y
        text = " ".join(label.text.split())
        if not text or not (20 < x < width-5 and 5 < y < height-5):
            continue
        if right < 190 and up < (60 if page == 1 else 20):
            if page == 1 and 173 < right < 190 and up < 35:
                i = int((35-up)//5)
                if i in roles:
                    roles[i].append((x, text))
            continue
        if x < 90 and y < 19:
            # A4 and larger landscape forms use a 180° copy of the code.
            boxes = getattr(label, "glyphs", ())
            if len(boxes) >= 2 and (width >= height or (abs(width-210)<1 and abs(height-297)<1)):
                dx, dy = (boxes[-1][k]+boxes[-1][k+2]-boxes[0][k]-boxes[0][k+2] for k in (0,1))
                if dx >= -abs(dy):
                    yield "turn26", "Сверь поворот обозначения в графе 26 на 180°"
            continue
        yield from _notes(text, total, references)
    if page == 1:
        for i, (expected, aliases) in _ROLES.items():
            read = " ".join(text for _, text in sorted(roles[i]))
            code = re.sub(r"[.\s]", "", read.casefold()).replace("ё", "е")
            if code not in aliases:
                yield "stamp_role", (f"Форма 1, графа 10, строка {i+1}. Сверь «{expected}». "
                                     f"Прочитано «{read or '—'}»")
