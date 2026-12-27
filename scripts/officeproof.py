"""Сверка CSV, книги pe3xlsx.py и готового PDF по видимым ячейкам. Только чтение."""
import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
from contextlib import ExitStack
import csv
from io import BytesIO
import json
from pathlib import Path
import struct
import sys
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

import pymupdf as fitz
from fontTools.ttLib import TTFont, TTLibError
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException

import ensure_gost
import gostcheck
import listcheck
import pdfcheck
from pe3xlsx import DIGIT_PX, MM, PX_PER_MM
import printfont
import visualaudit


def _static_book(path):
    """Проверить контейнер до openpyxl. Одни и те же байты для обеих сверок."""
    source = BytesIO(Path(path).read_bytes())
    with ZipFile(source) as book:
        names = book.namelist()
        if len(set(names)) != len(names) or sum(f.file_size for f in book.infolist()) > 64*1024*1024:
            raise ValueError("Ожидается книга без повторных файлов, до 64 МиБ в распакованном виде")
        for name in names:
            if not name.endswith((".xml", ".rels")) or name.startswith(("xl/drawings/", "xl/charts/")):
                raise ValueError(f"{name}. Вложение вне профиля статической книги ПЭ3")
            data = book.read(name)
            if b"<!DOCTYPE" in data.upper() or b"\0" in data:
                raise ValueError(f"{name}. Недопустимый формат XML")
            for tag in ET.fromstring(data).iter():
                local = tag.tag.split("}")[-1]
                if (local in {"oleObject", "hyperlink", "externalReference", "drawing", "legacyDrawing"}
                        or local == "Relationship" and tag.get("TargetMode") == "External"):
                    raise ValueError(f"{name}. Внешняя ссылка или объект вне профиля ПЭ3")
    return source


def _grid(sheet):
    """Восстановить координаты бланка в мм и адреса объединённых ячеек."""
    x = [sheet.page_margins.left * 25.4]
    y = [sheet.page_margins.top * 25.4]
    for col in range(1, sheet.max_column+1):
        dim = sheet.column_dimensions[get_column_letter(col)]
        x.append(x[-1]+dim.width*DIGIT_PX/PX_PER_MM)
    for row in range(1, sheet.max_row+1):
        y.append(y[-1]+sheet.row_dimensions[row].height/MM)
    anchors = {pos: (group.min_row, group.min_col)
               for group in sheet.merged_cells.ranges for pos in group.cells}

    def address(rect):
        pos = bisect_right(y, (rect.y0+rect.y1)/(2*MM)), bisect_right(x, (rect.x0+rect.x1)/(2*MM))
        return anchors.get(pos, pos)
    return address


def _shape(face, name):
    """Сравниваем контур, включая составные глифы. Номера в поднаборе меняются."""
    glyphs = face["glyf"]
    points, ends, flags = glyphs[name].getCoordinates(glyphs)
    return face["head"].unitsPerEm, points, ends, flags


def _font_check(page, face, subsets, spans):
    """Проверить прямую связь кода Unicode и рисунка по GID в печатной операции."""
    cmap = face.getBestCmap()
    fonts = [subsets[xref] for xref, *_ in page.get_fonts()]
    pairs = {(code, gid) for span in spans for code, gid, *_ in span["chars"]
             if 0 <= code <= 0x10ffff and not chr(code).isspace()}
    # texttrace не указывает xref. При разных контурах одного GID нельзя
    # брать совпадение из потенциально неиспользуемого поднабора.
    for code, gid in pairs:
        candidates = [font for font in fonts if 0 < gid < len(font.getGlyphOrder())]
        if code not in cmap or not candidates:
            return False
        expected = _shape(face, cmap[code])
        if any(_shape(font, font.getGlyphName(gid)) != expected for font in candidates):
            return False
    return True


def _characters(text):
    return Counter("".join(text.split()))


def _match(page, sheet, face, cap_ratio, spans, report):
    address = _grid(sheet)
    family = face["name"].getDebugName(1)
    style = face["head"].macStyle
    cells = {(c.row, c.column): c for row in sheet for c in row if c.value is not None}
    seen = defaultdict(list)
    by_order = {s["seqno"]: s for s in spans}
    visible = Counter()
    for label in visualaudit.visible_labels(page):
        rect = label.rect * page.rotation_matrix
        pos = address(rect)
        cell = cells.get(pos)
        visible.update(_characters(label.text))
        if cell is None:
            report("extra", "Лишняя видимая надпись", actual=label.text,
                   xy_mm=[round(v/MM, 2) for v in rect.tl])
            continue
        if any(address(g * page.rotation_matrix) != pos for g in label.glyphs):
            report("overflow", "Знаки попали в соседнюю ячейку", cell=cell.coordinate)
        rotated = cell.alignment.textRotation == 90
        span = by_order[label.order]
        direction = fitz.Point(span["dir"]) * page.rotation_matrix - fitz.Point() * page.rotation_matrix
        if (cell.alignment.textRotation not in (0, 90)
                or abs(direction - fitz.Point((0, -1) if rotated else (1, 0))) > .001):
            report("rotation", "Проверь поворот надписи", cell=cell.coordinate)
        if not cell.font.sz or abs(span["size"]-cell.font.sz)*cap_ratio/MM > .025:
            report("size", "Высота отличается от заданной в XLSX", cell=cell.coordinate,
                   xlsx_pt=cell.font.sz, pdf_pt=round(span["size"], 3))
        seen[pos].append((-rect.y1 if rotated else rect.x0, label.text))

    matched = 0
    for pos, cell in cells.items():
        font = cell.font
        if (font.name != family or bool(font.italic) != bool(style & 2) or bool(font.bold) != bool(style & 1)):
            report("xlsx_font", "Отличается семейство или начертание в XLSX", cell=cell.coordinate,
                   expected=family, actual=font.name)
        actual = " ".join(text for _, text in sorted(seen[pos]))
        expected = str(cell.value)
        if actual.split() != expected.split():
            report("text", "Нет видимой надписи либо отличается текст в PDF",
                   cell=cell.coordinate, expected=expected, actual=actual)
        else:
            matched += 1
    # get_text может пропустить текст вне листа и повторы, texttrace — нет.
    traced = Counter(chr(code) for s in spans for code, *_ in s["chars"]
                     if 0 <= code <= 0x10ffff and not chr(code).isspace())
    if (traced != visible or _characters(page.get_text()) != visible
            or any(s["type"] not in (0, 1) or s.get("opacity", 1) <= .01 for s in spans)):
        report("layers", "Проверь невидимые, перекрытые, обрезанные и повторные надписи")
    return len(cells), matched


def verify(table, xlsx, pdf, font=None, *, groups=None, type_b=False):
    """Проверка формы на всех листах. Файлы не изменяются, нет экспорта и загрузки шрифтов."""
    source = _static_book(xlsx)
    checked = listcheck.check(table, source, groups=groups)
    font = Path(font) if font is not None else ensure_gost.ensure(offline=True)
    info = printfont.describe(font)
    gostcheck.verify_metrics(info)
    review, heights, counts, matches = [], [], [], []
    with ExitStack() as stack:
        face = stack.enter_context(TTFont(font))
        cap = face["glyf"][face.getBestCmap()[ord("Н")]]
        cap_ratio = (cap.yMax-cap.yMin)/face["head"].unitsPerEm
        book = load_workbook(source, keep_links=False)
        stack.callback(book.close)
        doc = stack.enter_context(fitz.open(pdf))
        if not doc.is_pdf or doc.needs_pass or not len(doc):
            raise ValueError("Нужен открытый PDF хотя бы с одним листом")
        if len(doc) != checked["pages"]:
            review.append(dict(code="pages", message="Число страниц PDF отличается от числа листов XLSX",
                               expected=checked["pages"], actual=len(doc)))
        try:
            printfont.check_face(doc, info["postscript"])
        except ValueError as exc:
            review.append(dict(code="pdf_font", message=str(exc)))
            subsets = {}
        else:
            refs = {xref for page in doc for xref, *_ in page.get_fonts()}
            subsets = {xref: stack.enter_context(TTFont(BytesIO(doc.extract_font(xref)[3]))) for xref in refs}
        for i, sheet in enumerate(book.worksheets):
            if i >= len(doc):
                counts.append(sum(c.value is not None for row in sheet for c in row))
                matches.append(0)
                continue
            page = doc[i]

            def report(code, message, **values):
                review.append(dict(code=code, message=message, page=i+1, sheet=sheet.title, **values))

            zones = sheet["C1"].value == "Зона"
            _, version = listcheck._page(sheet, i+1, checked["pages"])
            problems = pdfcheck.inspect(page, "A4")[2]
            problems += pdfcheck.check_frame(page, "PE3", not i, bool(version), zones)
            for problem in problems:
                report("page", problem)
            # Эти объекты могут добавить новое значение в пустую ячейку,
            # не затронув ни одной уже напечатанной текстовой операции.
            if (page.get_image_info() or any(kind != fitz.PDF_ANNOT_LINK for _, kind, *_ in page.annot_xrefs())
                    or any(item[0] == "c" for path in page.get_drawings() for item in path["items"])):
                report("graphics", "Сверь вручную изображения, аннотации и текст в кривых")
            spans = page.get_texttrace()
            if subsets and not _font_check(page, face, subsets, spans):
                report("glyph", "Контуры отличаются от TTF либо неоднозначен выбор встроенного поднабора")
            total, matched = _match(page, sheet, face, cap_ratio, spans, report)
            counts.append(total)
            matches.append(matched)
            heights.extend(f"{sheet.title}. {text}" for text in
                           gostcheck.height_notes(gostcheck.heights(page, cap_ratio, type_b)))
    return {**checked, "cells_by_page": counts, "matched_by_page": matches,
            "printed_cells": sum(matches), "postscript": info["postscript"],
            "height_notes": heights, "review": review}


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("csv", type=Path)
    cli.add_argument("xlsx", type=Path)
    cli.add_argument("pdf", type=Path)
    cli.add_argument("--font", type=Path, help="Согласованный TTF. По умолчанию локальный GOST 0.7.6")
    cli.add_argument("--type-b", action="store_true", help="Учитывать 1,8 мм в ряду высот типа Б")
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--group", action="append", default=[], metavar="КОД=НАЗВАНИЕ",
                       help="Укажи все ожидаемые заголовки групп")
    group.add_argument("--no-groups", action="store_true", help="Заголовков групп быть не должно")
    args = cli.parse_args(argv)
    groups = {}
    for pair in args.group:
        prefix, _, label = pair.partition("=")
        if not prefix or not label.strip() or prefix in groups:
            cli.error(f"Проверь заголовок {pair!r}")
        groups[prefix] = label.strip()
    try:
        result = verify(args.csv, args.xlsx, args.pdf, args.font, type_b=args.type_b,
                        groups=groups if groups or args.no_groups else None)
    except (OSError, ValueError, TypeError, KeyError, IndexError, RuntimeError, ArithmeticError, BadZipFile,
            csv.Error, TTLibError, struct.error, InvalidFileException, ET.ParseError) as exc:
        print(f"Проверка ПЭ3 · {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(bool(result["review"] or result["height_notes"]))


if __name__ == "__main__":
    raise SystemExit(main())
