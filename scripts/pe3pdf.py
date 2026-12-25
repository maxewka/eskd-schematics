"""Печать отдельного ПЭ3 из CSV pe3.py. Требуются ReportLab и fontTools."""
import argparse
import csv
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from fontpaths import drawing_font
import re

from fontpaths import osifont_paths
import stamp as titleblock

from fontTools.ttLib import TTFont as FontMetrics, TTLibError
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont, TTFError
from reportlab.pdfgen.canvas import Canvas

HEADER = ["Поз. обозначение", "Наименование", "Кол.", "Примечание"]
FONTS = osifont_paths()


@dataclass(frozen=True)
class Item:
    prefix: str
    start: int
    end: int
    name: str
    note: str
    zone: str
    adjustable: bool = False

    @property
    def quantity(self):
        return self.end - self.start + 1

    @property
    def label(self):
        first = f"{self.prefix}{self.start}"
        if self.quantity == 1:
            return first + ("*" if self.adjustable else "")
        separator = ", " if self.quantity == 2 else "–"
        return f"{first}{separator}{self.prefix}{self.end}"


def read_items(path, compact=False):
    """Validate the flat pe3.py format. Never remove excluded or DNP items."""
    items = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = next(reader, [])
        if header not in (HEADER, ["Зона"] + HEADER):
            raise ValueError(f"Ожидаются графы {HEADER}, перед ними возможна графа «Зона»")
        zones = header[0] == "Зона"
        for row in reader:
            if not any(cell.strip() for cell in row):
                continue
            if len(row) != len(header):
                raise ValueError(f"Строка {reader.line_num}. Число граф не совпадает с шапкой")
            ref, name, qty, note = (s.strip() for s in row[-4:])
            zone = row[0].strip() if zones else ""
            match = re.fullmatch(r"([A-Z]+)([1-9][0-9]*)([*]?)", ref)
            if not match or qty != "1" or (not name and not note) or (zones and not zone):
                raise ValueError(f"Строка {reader.line_num}. Нужна одна позиция с латинским "
                                 "кодом, наименованием или пояснением, количеством 1 и заполненной зоной при её наличии")
            prefix, n = match[1], int(match[2])
            if match[3] and not note:
                raise ValueError(f"{ref} требует указания допустимых пределов подбора в примечании")
            items.append(Item(prefix, n, n, name, note, zone, bool(match[3])))
    if not items:
        raise ValueError("Нет элементов")
    result = []
    for item in sorted(items, key=lambda x: (x.prefix, x.start)):
        if result and result[-1].prefix == item.prefix:
            prev = result[-1]
            if prev.end >= item.start:
                raise ValueError(f"Повтор позиции {item.label}")
            if (compact and item.name and not prev.adjustable and not item.adjustable
                    and prev.end + 1 == item.start
                    and (prev.name, prev.note, prev.zone) == (item.name, item.note, item.zone)):
                result[-1] = Item(item.prefix, prev.start, item.end, item.name, item.note, item.zone)
                continue
        result.append(item)
    return result


class Lettering:
    """Millimetre ink bounds, including the overhang of slanted glyphs."""

    def __init__(self, path=None):
        path = path or next((p for p in FONTS if p.is_file()), None)
        if not path:
            raise ValueError("Укажи шрифт TrueType с кириллицей через --font")
        self.key = "PE3-" + sha256(path.read_bytes()).hexdigest()[:16]
        with FontMetrics(path) as face:
            cmap = face.getBestCmap()
            if "glyf" not in face or not cmap or ord("Н") not in cmap:
                raise ValueError("Нужен контурный TTF с кириллицей")
            glyphs = face["glyf"]
            cap = glyphs[cmap[ord("Н")]]
            self.em = face["head"].unitsPerEm
            self.cap = cap.yMax - cap.yMin
            self.glyph = {}
            for code, name in cmap.items():
                glyph = glyphs[name]
                box = None
                if glyph.numberOfContours:
                    box = (glyph.xMin, glyph.yMin, glyph.xMax, glyph.yMax)
                self.glyph[chr(code)] = (face["hmtx"][name][0], box)
        pdfmetrics.registerFont(TTFont(self.key, str(path)))

    def bounds(self, text, height):
        x, box = 0, None
        for char in text:
            if char not in self.glyph or (not self.glyph[char][1] and char != " "):
                raise ValueError(f"Нет глифа {char!r} (U+{ord(char):04X}) в шрифте")
            step, bounds = self.glyph[char]
            if bounds:
                a, b, c, d = bounds
                if box is None:
                    box = x + a, b, x + c, d
                else:
                    box = min(box[0], x + a), min(box[1], b), max(box[2], x + c), max(box[3], d)
            x += step
        return tuple(v * height / self.cap for v in (box or (0, 0, 0, 0)))

    def wrap(self, text, width, height=3.5):
        """Wrap at word boundaries without clipping an unbreakable token."""
        lines = []
        for paragraph in text.splitlines():
            line = ""
            # Keep each value with its unit, and respect explicit non-breaking spaces.
            words = re.findall(r"[^ \t]+", paragraph.strip())
            tokens = []
            for token in words:
                if (tokens and re.fullmatch(r"[±+−-]?[0-9]+(?:[.,][0-9]+)?", tokens[-1])
                        and re.fullmatch(r"(?:мк|[пнмкМГТpuµμnmkMG])?(?:Ф|Ом|В|А|Вт|Гн|Гц|с|F|Ω|V|A|W|H|Hz|s|%|°C)[,.;]?", token)):
                    tokens[-1] += " " + token
                else:
                    tokens.append(token)
            for token in tokens:
                word = token.replace("\u00a0", " ").replace("\u202f", " ")
                candidate = f"{line} {word}" if line else word
                left, _, right, _ = self.bounds(candidate, height)
                if right - left > width:
                    if line:
                        lines.append(line)
                    left, _, right, _ = self.bounds(word, height)
                    if right - left > width:
                        raise ValueError(f"Слово {word!r} шире графы. Укажи перенос в исходном CSV")
                    line = word
                else:
                    line = candidate
            if line:
                lines.append(line)
        return lines


@dataclass(frozen=True)
class Block:
    item: Item
    names: list
    notes: list

    @property
    def rows(self):
        return max(len(self.names), len(self.notes))


@dataclass(frozen=True)
class Heading:
    text: str
    rows = 1


def validate_groups(items, groups):
    """Имена групп в исходном задании должны печататься как непустой текст."""
    if groups is None:
        return {}
    if not isinstance(groups, dict) or any(
            not isinstance(prefix, str) or not isinstance(label, str) or not label.strip()
            for prefix, label in groups.items()):
        raise ValueError("Для каждой группы требуется непустой текстовый заголовок")
    missing = set(groups) - {item.prefix for item in items}
    if missing:
        raise ValueError(f"В перечне отсутствуют группы {sorted(missing)}")
    return groups


def paginate(items, groups, font):
    """Keep each entry and any heading above it on the same page."""
    pages, used, previous = [[]], 0, None
    for item in items:
        block = Block(item, font.wrap(item.name, 106), font.wrap(item.note, 33 if item.zone else 41))
        heading = groups.get(item.prefix)
        changed = previous != item.prefix
        extra = int(changed and previous is not None) + int(changed and bool(heading))
        if used + extra + block.rows > (29 if len(pages) == 1 else 32):
            if not used or block.rows + bool(heading) > 32:
                raise ValueError(f"{item.label} не помещается на лист, сократи запись")
            pages.append([])
            used = 0
        if changed and used:
            pages[-1].append(None)  # ровно одна строка между группами на одном листе
            used += 1
        if heading and (changed or not used):
            pages[-1].append(Heading(heading))
            used += 1
        pages[-1].append(block)
        used += block.rows
        previous = item.prefix
    return pages


class Sheet:
    def __init__(self, canvas, font):
        self.c, self.font = canvas, font

    def line(self, x, y, x2, y2, weight=.6):
        self.c.setLineWidth(weight)
        self.c.line(x, 297-y, x2, 297-y2)

    def label(self, x, y, width, text, heights=(3.5, 2.5), *, left=False, vertical=False, room=6.5):
        """Draw within a fixed box in mm, never distort letter proportions."""
        text = str(text)
        if not text:
            return
        for h in heights:
            a, b, c, d = self.font.bounds(text, h)
            if c - a <= width and d - b <= room:
                break
        else:
            raise ValueError(f"Текст {text!r} не помещается в поле {width:g} × {room:g} мм")
        self.c.saveState()
        self.c.translate(x, 297-y)
        if vertical:
            self.c.rotate(90)
        self.c.setFont(self.font.key, h * self.font.em / self.font.cap)
        self.c.drawString(-a if left else -(a+c)/2, -(b+d)/2, text)
        self.c.restoreState()

    def grid(self, first, zones):
        line, label = self.line, self.label
        bottom, count = (252, 29) if first else (277, 32)
        step = (bottom - 20) / count
        self.c.setLineWidth(.6)
        self.c.rect(20, 5, 185, 287)
        offset = 8 if zones else 0
        if zones:
            line(28, 5, 28, bottom)
            label(24, 12.5, 13, "Зона", vertical=True)
        for x in (40, 150, 160):
            line(x+offset, 5, x+offset, bottom)
        line(20, 20, 205, 20)
        line(20, bottom, 205, bottom)
        label(30+offset, 9.5, 18, "Поз.", (2.5,))
        label(30+offset, 15, 18, "обозначение", (2.5,))
        label(95+offset, 12.5, 106, "Наименование")
        label(155+offset, 12.5, 8, "Кол.")
        label(182.5+offset/2, 12.5, 41-offset, "Примечание")
        return step

    def body(self, blocks, first, zones):
        step = self.grid(first, zones)
        offset = 8 if zones else 0
        row = 0
        for part in blocks:
            y = 20 + (row + .5) * step
            if part is None:
                row += 1
            elif isinstance(part, Heading):
                self.label(42+offset, y, 106, part.text, left=True)
                row += 1
            else:
                item = part.item
                if zones:
                    self.label(24, y, 6.5, item.zone)
                self.label(30+offset, y, 18, item.label)
                self.label(155+offset, y, 8, item.quantity)
                for i, name in enumerate(part.names):
                    self.label(42+offset, y+i*step, 106, name, (3.5,), left=True)
                for i, note in enumerate(part.notes):
                    self.label(162+offset, y+i*step, 41-offset, note, (3.5,), left=True)
                row += part.rows
            if row < (29 if first else 32):
                self.line(20, 20+row*step, 205, 20+row*step, .25)
        for n in range(row+1, 29 if first else 32):
            self.line(20, 20+n*step, 205, 20+n*step, .25)

    def stamp(self, number, total, name, code, organization, version, kind="Перечень элементов", *, fields=None):
        """ГОСТ Р 2.104-2023, приложение Б. Форма 2 или 2а."""
        first = number == 1
        y = 252 if first else 277
        line, label = self.line, self.label

        def small(x, cy, width, text, **opts):
            label(x, cy, width, text, (2.5,), room=4.1, **opts)

        # Дополнительные графы 19–23 на поле подшивки.
        line(8, 147, 8, 292)
        line(13, 147, 13, 292)
        line(8, 292, 20, 292)
        for start, end, text in [(147, 182, "Подп. и дата"), (182, 207, "Инв. № дубл."),
                                 (207, 232, "Взам. инв. №"), (232, 267, "Подп. и дата"),
                                 (267, 292, "Инв. № подл.")]:
            line(8, start, 20, start)
            small(10.5, (start+end)/2, end-start-2, text, vertical=True)
        small(102.5, 294.5, 42, "Копировал")
        small(180, 294.5, 40, "Формат А4")

        # Таблица изменений и поле обозначения документа.
        for x in (27, 37, 60, 75, 85):
            line(x, y, x, y+15 if x == 27 else 292)
        line(20, y+5, 85, y+5, .25)
        line(20, y+10, 85, y+10)
        for x, width, text in [(23.5, 6, "Изм."), (32, 9, "Лист"), (48.5, 21, "№ докум."),
                               (67.5, 13, "Подп."), (80, 9, "Дата")]:
            small(x, y+12.5, width, text)
        right = (205 if first else 195) - (10 if version else 0)
        label((85+right)/2, y+7.5, right-89, code, (5, 3.5), room=11)
        if version:
            line(right, y, right, y+15)
            line(right, y+5, right+10, y+5)
            small(right+5, y+2.5, 9, "Вер.")
            label(right+5, y+10, 8, version)
        if not first:
            line(195, y, 195, 292)
            line(195, y+5, 205, y+5)
            small(200, y+2.5, 9, "Лист")
            label(200, y+10, 8, number)
            return

        line(20, 267, 205, 267)
        for i, (text, person) in enumerate(titleblock.roles(fields or {})):
            if i:
                line(20, 267+5*i, 85, 267+5*i, .25)
            small(21, 269.5+5*i, 15, text, left=True)
            small(48.5, 269.5+5*i, 22, person)
        line(155, 267, 155, 292)
        for x in (170, 185):
            line(x, 267, x, 277)
        for x in (160, 165):
            line(x, 272, x, 277, .25)
        for cy in (272, 277):
            line(155, cy, 205, cy)
        for x, text in [(162.5, "Лит."), (177.5, "Лист"), (195, "Листов")]:
            small(x, 269.5, 14, text)
        if total > 1:
            small(177.5, 274.5, 13, 1)
        small(195, 274.5, 18, total)
        title = self.font.wrap(name, 66)
        if not 1 <= len(title) <= 2:
            raise ValueError("Для названия изделия нужны одна или две строки в графе 1")
        for i, text in enumerate(title):
            label(120, (274.5 if len(title) == 1 else 271)+8*i, 66, text)
        label(120, 287 if len(title) == 2 else 284, 66, kind)
        lines = titleblock.organization_lines(organization, fields or {})
        for text, cy in zip(lines, (280.75, 288.25) if len(lines) == 2 else (284.5,)):
            label(180, cy, 46, text)


def generate(source, destination, name, code="ПРИМЕР ПЭ3", *, font_path=None,
             organization="", version="", compact=False, groups=None, stamp=None):
    fields = titleblock.validate(stamp)
    organization = titleblock.clean_organization(organization)
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Требуется непустое название изделия")
    if not isinstance(code, str) or not code.endswith("ПЭ3"):
        raise ValueError("Обозначение должно заканчиваться кириллическим кодом ПЭ3")
    if not isinstance(version, str) or (version and not version.strip()):
        raise ValueError("Версия ПЭ3 должна быть строкой, оставь пустую строку для формы без версии")
    items = read_items(source, compact)
    groups = validate_groups(items, groups)
    font = Lettering(font_path)
    pages = paginate(items, groups, font)
    buffer = BytesIO()
    canvas = Canvas(buffer, pagesize=(210*mm, 297*mm), initialFontName=font.key, invariant=1)
    canvas.setTitle(f"{name}. Перечень элементов. {code}")
    canvas.setAuthor(organization)
    sheet = Sheet(canvas, font)
    for i, blocks in enumerate(pages, 1):
        canvas.scale(mm, mm)
        sheet.body(blocks, i == 1, bool(items[0].zone))
        sheet.stamp(i, len(pages), name, code, organization, version, fields=fields)
        canvas.showPage()
    canvas.save()
    with destination.open("xb") as stream:
        stream.write(buffer.getvalue())
    return len(pages), sum(item.quantity for item in items)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path, help="Четыре графы из pe3.py, возможна первая графа «Зона»")
    cli.add_argument("out", type=Path, help="Новый PDF")
    cli.add_argument("--name", required=True, help="Наименование изделия")
    cli.add_argument("--code", default="ПРИМЕР ПЭ3", help="Полное обозначение документа с кодом ПЭ3")
    cli.add_argument("--organization", default="", help="Графа 9")
    cli.add_argument("--stamp", type=Path, help="JSON с полями участников работы и группы")
    cli.add_argument("--version", default="", help="Версия электронного документа в графе 35")
    cli.add_argument("--font", type=Path, help="Путь к файлу TTF с кириллицей")
    cli.add_argument("--group", action="append", default=[], metavar="КОД=НАЗВАНИЕ",
                     help="Общее наименование группы, например C=Конденсаторы")
    cli.add_argument("--compact", action="store_true", help="Объединить проверенные одинаковые позиции подряд")
    args = cli.parse_args()
    groups = {}
    for pair in args.group:
        key, _, title = pair.partition("=")
        if not title.strip() or key in groups:
            cli.error(f"Ошибочное или повторное название группы {pair}")
        groups[key] = title.strip()
    try:
        pages, count = generate(args.source, args.out, args.name, args.code, font_path=drawing_font(args.font),
                                organization=args.organization, version=args.version,
                                compact=args.compact, groups=groups, stamp=titleblock.load(args.stamp))
    except (ValueError, OSError, csv.Error, TTLibError, TTFError) as exc:
        cli.error(str(exc))
    print(f"ПЭ3, листов {pages}, позиций {count}. Сверь исходные данные и реквизиты перед выпуском.")


if __name__ == "__main__":
    main()
