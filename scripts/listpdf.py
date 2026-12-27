#!/usr/bin/env python3
"""Read back the physical cells and internal rules of a pe3pdf.py listing."""
import argparse
from bisect import bisect_right
from collections import defaultdict
import csv
from io import BytesIO
from pathlib import Path
import sys

import pymupdf as fitz
from fontTools.ttLib import TTLibError
from reportlab.lib.units import mm
from reportlab.pdfbase.ttfonts import TTFError
from reportlab.pdfgen.canvas import Canvas

from pe3pdf import HEADER, Heading, Lettering, Sheet, paginate, read_items, validate_groups


MM = 25.4 / 72
# Tolerance for round-tripping drawing coordinates. Not a manufacturing allowance.
EPS = 0.02


def _plan(blocks, groups):
    """Expand wrapped blocks. The required blank between groups is checked separately."""
    rows, boundaries = [], {0}
    previous = None
    gap = 0
    heading = None
    for part in blocks:
        if part is None:
            if heading:
                raise ValueError("Разрыв между заголовком и первой позицией")
            gap += 1
            rows.append(("",) * 5)
        elif isinstance(part, Heading):
            if heading:
                raise ValueError("Два заголовка подряд")
            heading = part.text
            rows.append(("", "", heading, "", ""))
        else:
            item = part.item
            changed = previous != item.prefix
            if gap != int(changed and previous is not None):
                raise ValueError(f"{item.label}. Неверный разделитель групп")
            expected_heading = groups.get(item.prefix) if changed else None
            if heading != (expected_heading or None):
                raise ValueError(f"{item.label}. Проверь заголовок группы")
            previous, heading, gap = item.prefix, None, 0
            for index in range(part.rows):
                rows.append((item.zone if not index else "", item.label if not index else "",
                             part.names[index] if index < len(part.names) else "",
                             str(item.quantity) if not index else "",
                             part.notes[index] if index < len(part.notes) else ""))
        boundaries.add(len(rows))
    if gap or heading:
        raise ValueError("В конце страницы остался разделитель или заголовок")
    return rows, boundaries


def _black(color):
    # В штатном PDF чёрный текст и линии на белой бумаге.
    return color is not None and len(color) in (1, 3) and max(color) < .01


def _check_grid(page, bottom, step, n, columns, boundaries):
    """A wrapped name and its following lines share a box without inner rules."""
    horizontal = set()
    vertical = set()
    frame = False
    for path in page.get_drawings():
        if (not path.get("stroke_opacity") or path["stroke_opacity"] < .99
                or not _black(path.get("color"))):
            continue
        width = path["width"] * MM
        for primitive in path["items"]:
            if primitive[0] == "re" and abs(width-.6) < EPS:
                coords = zip(primitive[1], (20, 5, 205, 292))
                frame |= all(abs(v*MM - mm_pos) < EPS for v, mm_pos in coords)
            if primitive[0] != "l":
                continue
            x, y = (v * MM for v in primitive[1])
            xx, yy = (v * MM for v in primitive[2])
            if (abs(x - 20) < EPS and abs(xx - 205) < EPS and abs(y - yy) < EPS
                    and 20 - EPS <= y <= bottom + EPS):
                index = round((y - 20) / step)
                if abs(20 + index * step - y) > EPS:
                    raise ValueError(f"Лист {page.number+1}. Смещена горизонтальная линия")
                if abs(width - (.6 if index in (0, n) else .25)) < EPS:
                    horizontal.add(index)
            if (abs(y - 5) < EPS and abs(yy - bottom) < EPS and abs(x - xx) < EPS
                    and abs(width-.6) < EPS):
                vertical.add(round(x, 2))
    if not frame:
        raise ValueError(f"Лист {page.number+1}. Проверь внешнюю рамку ПЭ3")
    if horizontal != boundaries | set(range(max(boundaries) + 1, n + 1)):
        raise ValueError(f"Лист {page.number+1}. Границы строк ПЭ3 не соответствуют переносам")
    if vertical != set(columns):
        raise ValueError(f"Лист {page.number+1}. Проверь вертикальные границы граф ПЭ3")


def _read(page, rows, boundaries, zones):
    if (page.rotation or abs(page.rect.width * MM - 210) > EPS or
            abs(page.rect.height * MM - 297) > EPS):
        raise ValueError(f"Лист {page.number+1}. Нужен вертикальный формат А4 без поворота")
    n, bottom = (29, 252) if page.number == 0 else (32, 277)
    step = (bottom - 20) / n
    columns = [28, 48, 158, 168] if zones else [40, 150, 160]
    _check_grid(page, bottom, step, n, columns, boundaries)

    cells = defaultdict(list)
    headers = defaultdict(list)
    for span in page.get_texttrace():
        for code, glyph, origin, _ in span["chars"]:
            x, y = (v * MM for v in origin)
            if not (20 <= x < 205 and 5 <= y < bottom):
                continue
            row = int((y - 20) / step) if y >= 20 else -1
            col = bisect_right(columns, x) + int(not zones)
            if (span["type"] != 0 or span["opacity"] < .99 or not _black(span["color"])
                    or glyph <= 0 or not 0 <= code <= 0x10ffff or code == 0xfffd):
                where = "заголовок" if row < 0 else f"строка {row+1}"
                raise ValueError(f"Лист {page.number+1}, {where}. Нечитаемый символ")
            if row < 0:
                # «Зона» повёрнута на 90°, у обозначения две отдельные строки.
                key = (-y, x) if col == 0 else (y, x)
                headers[col].append((key, chr(code)))
            else:
                cells[row, col].append((x, chr(code)))

    captions = ["Зона" if zones else "", "Поз.обозначение", *HEADER[1:]]
    for col, expected in enumerate(captions):
        text = "".join(c for _, c in sorted(headers[col]))
        if text != expected:
            raise ValueError(f"Лист {page.number+1}. Проверь заголовок графы «{expected}»")

    for index in range(n):
        expected = rows[index] if index < len(rows) else ("",) * 5
        for col, field in enumerate(["Зона", *HEADER]):
            actual = "".join(c for _, c in sorted(cells[index, col], key=lambda v: v[0]))
            if actual != expected[col]:
                raise ValueError(f"Лист {page.number+1}, строка {index+1}, графа «{field}». "
                                 f"Ожидалось {expected[col]!r}, прочитано {actual!r}")


def _reference(pages, font, zones):
    """Эталон с той же гарнитурой. Только таблица, без реквизитов и временных файлов."""
    buffer = BytesIO()
    canvas = Canvas(buffer, pagesize=(210*mm, 297*mm), initialFontName=font.key, invariant=1)
    sheet = Sheet(canvas, font)
    for index, blocks in enumerate(pages):
        canvas.scale(mm, mm)
        sheet.body(blocks, index == 0, zones)
        canvas.showPage()
    canvas.save()
    return fitz.open(stream=buffer.getvalue(), filetype="pdf")


def _appearance(page, reference):
    """Лишь извлечения букв недостаточно. Плашки и обрезка сохраняют текстовый слой."""
    bottom = 277 if page.number else 252
    # Отступ в полмиллиметра от рамки отделяет поля подшивки и штамп.
    clip = fitz.Rect(20.5*mm, 5.5*mm, 204.5*mm, (bottom-.5)*mm)
    options = dict(clip=clip, matrix=fitz.Matrix(2, 2), colorspace=fitz.csGRAY, annots=True)
    actual = page.get_pixmap(**options)
    expected = reference.get_pixmap(**options)
    if actual.irect != expected.irect:
        raise ValueError(f"Лист {page.number+1}. Смещена область таблицы")
    got, wanted = actual.samples, expected.samples
    if got == wanted:
        return
    # Однотипные версии движка рисуют исходную форму одинаково.
    # Не принимаем слабые различия сглаживания за пропавшую букву.
    for offset, (a, b) in enumerate(zip(got, wanted)):
        if abs(a - b) >= 32:
            row, col = divmod(offset, actual.stride)
            x, y = (actual.x+col)*MM/2, (actual.y+row)*MM/2
            raise ValueError(f"Лист {page.number+1}. Отличается вид таблицы около "
                             f"x={x:.1f}, y={y:.1f} мм от левого верхнего угла листа")


def check(source, pdf, *, compact=False, groups=None, font_path=None):
    """Verify the actual PE3 body against its CSV and the original print settings."""
    items = read_items(Path(source), compact=compact)
    groups = validate_groups(items, groups)
    font = Lettering(Path(font_path) if font_path else None)
    pages = paginate(items, groups, font)
    zones = bool(items[0].zone)
    counts = dict(pages=len(pages), positions=sum(i.positions for i in items),
                  entries=len(items), rows=0, separators=0, headings=0, continuations=0,
                  positions_by_page=[])
    try:
        with fitz.open(str(pdf)) as doc, _reference(pages, font, zones) as reference:
            if not doc.is_pdf or doc.needs_pass or len(doc) != len(pages):
                raise ValueError(f"Нужен открытый PDF. Ожидается листов {len(pages)}, получено {len(doc)}")
            for page, blocks in zip(doc, pages):
                rows, boundaries = _plan(blocks, groups)
                _read(page, rows, boundaries, zones)
                _appearance(page, reference[page.number])
                counts["rows"] += len(rows)
                counts["separators"] += blocks.count(None)
                counts["headings"] += sum(isinstance(b, Heading) for b in blocks)
                counts["continuations"] += len(rows) - len(blocks)
                counts["positions_by_page"].append(sum(
                    b.item.positions for b in blocks if b is not None and not isinstance(b, Heading)))
    except (fitz.FileDataError, RuntimeError) as exc:
        raise ValueError("Не удалось прочитать PDF ПЭ3") from exc
    return counts


def main(argv=None):
    from fontpaths import drawing_font
    cli = argparse.ArgumentParser(description="Сверить напечатанные строки ПЭ3 с исходным CSV")
    cli.add_argument("source", type=Path)
    cli.add_argument("pdf", type=Path)
    cli.add_argument("--font", type=Path, help="Исходный шрифт TTF при печати")
    cli.add_argument("--compact", action="store_true")
    cli.add_argument("--group", action="append", default=[], metavar="КОД=НАЗВАНИЕ")
    args = cli.parse_args(argv)
    groups = {}
    for pair in args.group:
        key, _, title = pair.partition("=")
        if not key or not title.strip() or key in groups:
            cli.error(f"Проверь название группы {pair}")
        groups[key] = title.strip()
    try:
        result = check(args.source, args.pdf, compact=args.compact, groups=groups,
                       font_path=drawing_font(args.font))
    except (ValueError, OSError, csv.Error, TTLibError, TTFError) as exc:
        print(f"Проверка не завершена. {exc}", file=sys.stderr)
        return 2
    print(f'ПЭ3 · листов {result["pages"]} · позиций {result["positions"]} · '
          f'записей {result["entries"]} · разделителей {result["separators"]}')
    return 0


if __name__ == "__main__":
    sys.exit(main())
