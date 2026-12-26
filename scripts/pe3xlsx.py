"""Редактируемый ПЭ3 в XLSX. Один рабочий лист на каждую страницу А4."""
import argparse
import csv
from io import BytesIO
from pathlib import Path
from fontpaths import drawing_font

from fontTools.ttLib import TTFont, TTLibError
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, Side
from openpyxl.utils import get_column_letter
from reportlab.pdfbase.ttfonts import TTFError

import stamp as titleblock
from pe3pdf import FONTS, Heading, Lettering, paginate, read_items

MAIN = Side(style="medium", color="000000")
THIN = Side(style="thin", color="000000")
MM = 72 / 25.4
PX_PER_MM = 96 / 25.4
# Калибровка Calc по рамке 185 мм в PDF при стиле Normal по умолчанию в openpyxl.
# Другой редактор или подстановка шрифта могут изменить фактический размер при печати.
DIGIT_PX = 7.395


class Page:
    """Сначала задаём поля в мм, затем строим общую сетку Excel по их границам."""

    def __init__(self, font, family, italic):
        self.font = font
        self.family = family
        self.italic = italic
        self.cells = []

    def box(self, x, y, right, bottom, text="", height=3.5, *, left=False, rotate=False,
            above=MAIN, below=MAIN, before=MAIN, after=MAIN):
        border = Border(top=above, bottom=below, left=before, right=after)
        alignment = Alignment(horizontal="left" if left else "center", vertical="center",
                              textRotation=90 if rotate else 0, indent=int(left and height > 2.5),
                              shrinkToFit=True)
        width, room = (bottom-y, right-x) if rotate else (right-x, bottom-y)
        for h in (height, 2.5 if height <= 3.5 else 3.5):
            a, b, c, d = self.font.bounds(str(text), h)
            if c-a <= width - 1 and d-b <= room - .7:
                break
        else:
            raise ValueError(f"В поле {width:g} × {room:g} мм не помещается {text!r}")
        style = Font(name=self.family, italic=self.italic, color="000000",
                     size=round(h * MM * self.font.em / self.font.cap, 2))
        self.cells.append((x, y, right, bottom, text, style, border, alignment))

    def body(self, blocks, first, zones):
        off = 8 if zones else 0
        count, end = (29, 252) if first else (32, 277)
        x = [20+off, 40+off, 150+off, 160+off, 205]
        if zones:
            self.box(20, 5, 28, 20, "Зона", rotate=True)
        self.box(x[0], 5, x[1], 12.5, "Поз.", 2.5, below=None)
        self.box(x[0], 12.5, x[1], 20, "обозначение", 2.5, above=None)
        for j, caption in enumerate(("Наименование", "Кол.", "Примечание"), 1):
            self.box(x[j], 5, x[j+1], 20, caption)

        def row(index, zone="", ref="", name="", qty="", note="", *, begin=True, finish=True):
            step = (end - 20) / count
            y, y2 = 20 + index*step, 20 + (index+1)*step
            edges = dict(above=MAIN if index == 0 else THIN if begin else None,
                         below=MAIN if index+1 == count else THIN if finish else None)
            if zones:
                self.box(20, y, 28, y2, zone, **edges)
            for j, value in enumerate((ref, name, qty, note)):
                self.box(x[j], y, x[j+1], y2, value, left=j in (1, 3), **edges)

        n = 0
        for part in blocks:
            if part is None or isinstance(part, Heading):
                row(n, name=part.text if part else "")
                n += 1
                continue
            for i in range(part.rows):
                item = part.item
                row(n, item.zone if i == 0 else "", item.label if i == 0 else "",
                    part.names[i] if i < len(part.names) else "", item.quantity if i == 0 else "",
                    part.notes[i] if i < len(part.notes) else "", begin=i == 0, finish=i+1 == part.rows)
                n += 1
        for index in range(n, count):
            row(index)

    def stamp(self, number, total, name, code, organization, version, *, fields=None):
        first = number == 1
        y = 252 if first else 277
        for start, end, label in [(147, 182, "Подп. и дата"), (182, 207, "Инв. № дубл."),
                                  (207, 232, "Взам. инв. №"), (232, 267, "Подп. и дата"),
                                  (267, 292, "Инв. № подл.")]:
            self.box(8, start, 13, end, label, 2.5, rotate=True)
            self.box(13, start, 20, end, rotate=True)
        for x, right, label in [(85, 120, "Копировал"), (155, 205, "Формат А4")]:
            self.box(x, 292, right, 296, label, 2.5, before=None, after=None, below=None)

        for x, right, label in [(20, 27, "Изм."), (27, 37, "Лист"), (37, 60, "№ докум."),
                                (60, 75, "Подп."), (75, 85, "Дата")]:
            self.box(x, y, right, y+5, below=THIN)
            self.box(x, y+5, right, y+10, above=THIN)
            self.box(x, y+10, right, y+15, label, 2.5)
        right = (205 if first else 195) - (10 if version else 0)
        self.box(85, y, right, y+15, code, 5)
        if version:
            self.box(right, y, right+10, y+5, "Вер.", 2.5)
            self.box(right, y+5, right+10, y+15, version)
        if not first:
            self.box(195, y, 205, y+5, "Лист", 2.5)
            self.box(195, y+5, 205, y+15, number)
            return
        for i, (label, person) in enumerate(titleblock.roles(fields or {})):
            top = 267 + i*5
            for x, right in [(20, 37), (37, 60), (60, 75), (75, 85)]:
                text = {20: label, 37: person}.get(x, "")
                self.box(x, top, right, top+5, text, 2.5, left=x == 20,
                         above=THIN if i else MAIN, below=THIN if i < 4 else MAIN)
        for x, right, label in [(155, 170, "Лит."), (170, 185, "Лист"), (185, 205, "Листов")]:
            self.box(x, 267, right, 272, label, 2.5)
        for x in (155, 160, 165):
            self.box(x, 272, x+5, 277, before=MAIN if x == 155 else THIN, after=MAIN if x == 165 else THIN)
        self.box(170, 272, 185, 277, 1 if total > 1 else "", 2.5)
        self.box(185, 272, 205, 277, total, 2.5)
        title = self.font.wrap(name, 66)
        if not 1 <= len(title) <= 2:
            raise ValueError("Для названия изделия нужны одна или две строки в графе 1")
        edges = [267, 280, 292] if len(title) == 1 else [267, 275, 283, 292]
        for i, caption in enumerate(title + ["Перечень элементов"]):
            self.box(85, edges[i], 155, edges[i+1], caption,
                     above=MAIN if i == 0 else None, below=MAIN if i == len(title) else None)
        lines = titleblock.organization_lines(organization, fields or {})
        if len(lines) == 2:
            self.box(155, 277, 205, 284.5, lines[0], below=None)
            self.box(155, 284.5, 205, 292, lines[1], above=None)
        else:
            self.box(155, 277, 205, 292, lines[0] if lines else "")

    def write(self, sheet):
        xs = sorted({v for x, _, right, *_ in self.cells for v in (x, right)})
        ys = sorted({v for _, y, _, bottom, *_ in self.cells for v in (y, bottom)})
        col = {x: j for j, x in enumerate(xs)}
        row = {y: i for i, y in enumerate(ys)}
        for j, (x, right) in enumerate(zip(xs, xs[1:]), 1):
            sheet.column_dimensions[get_column_letter(j)].width = (right-x) * PX_PER_MM / DIGIT_PX
        # Округление границ от верхнего края убирает накопленную погрешность по высоте.
        pixels = [round((y-ys[0])*PX_PER_MM) for y in ys]
        for i, (top, bottom) in enumerate(zip(pixels, pixels[1:]), 1):
            sheet.row_dimensions[i].height = (bottom-top) * 72 / 96
        for x, y, right, bottom, text, font, border, alignment in self.cells:
            ca, cb = col[x]+1, col[right]
            ra, rb = row[y]+1, row[bottom]
            cell = sheet.cell(ra, ca)
            cell.font, cell.border, cell.alignment = font, border, alignment
            if text != "":
                if isinstance(text, str) and (not text.strip() or len(text.encode("utf-16-le")) // 2 > 32767):
                    raise ValueError(f"{cell.coordinate}. Пустая или слишком длинная строка для Excel")
                cell.value = text
                if isinstance(text, str):
                    cell.data_type = "s"  # Включая строки, начинающиеся с «=», и коды ошибок.
            if ca != cb or ra != rb:
                sheet.merge_cells(start_row=ra, start_column=ca, end_row=rb, end_column=cb)
        sheet.sheet_view.showGridLines = False
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.orientation = sheet.ORIENTATION_PORTRAIT
        sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
        sheet.page_setup.fitToWidth = sheet.page_setup.fitToHeight = 1
        sheet.page_margins.left, sheet.page_margins.right = 8/25.4, 1/25.4
        sheet.page_margins.top, sheet.page_margins.bottom = 5/25.4, 0
        sheet.page_margins.header = sheet.page_margins.footer = 0
        sheet.print_area = f"A1:{get_column_letter(len(xs)-1)}{len(ys)-1}"


def generate(source, destination, name, code="ПРИМЕР ПЭ3", *, font_path=None,
             organization="", version="", compact=False, groups=None, stamp=None):
    fields = titleblock.validate(stamp)
    organization = titleblock.clean_organization(organization)
    if destination.suffix.lower() != ".xlsx":
        raise ValueError("Нужно расширение .xlsx")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Требуется непустое название изделия")
    if not isinstance(code, str) or not code.endswith("ПЭ3"):
        raise ValueError("Обозначение должно заканчиваться кириллическим кодом ПЭ3")
    if not isinstance(version, str) or (version and not version.strip()):
        raise ValueError("Версия ПЭ3 должна быть строкой, оставь пустую строку для формы без версии")
    items = read_items(source, compact)
    if groups is None:
        groups = {}
    if not isinstance(groups, dict) or any(
            not isinstance(prefix, str) or not isinstance(label, str) or not label.strip()
            for prefix, label in groups.items()):
        raise ValueError("Для каждой группы требуется непустой текстовый заголовок")
    missing = set(groups) - {item.prefix for item in items}
    if missing:
        raise ValueError(f"В перечне отсутствуют группы {sorted(missing)}")
    path = font_path or next((p for p in FONTS if p.is_file()), None)
    lettering = Lettering(path)
    with TTFont(path) as face:
        family = face["name"].getDebugName(1)
        italic = bool(face["head"].macStyle & 2)
    pages = paginate(items, groups, lettering)
    book = Workbook()
    book.remove(book.active)
    book.properties.title = f"{name}. Перечень элементов. {code}"
    book.properties.creator = organization
    for i, blocks in enumerate(pages, 1):
        page = Page(lettering, family, italic)
        page.body(blocks, i == 1, bool(items[0].zone))
        page.stamp(i, len(pages), name, code, organization, version, fields=fields)
        page.write(book.create_sheet(f"Лист {i}"))
    buffer = BytesIO()
    book.save(buffer)
    with destination.open("xb") as stream:
        stream.write(buffer.getvalue())
    return len(pages), sum(item.positions for item in items)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path, help="Четыре графы из pe3.py, возможна первая графа «Зона»")
    cli.add_argument("out", type=Path, help="Новый XLSX")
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
