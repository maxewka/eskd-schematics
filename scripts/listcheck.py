"""Сверка строк файла ПЭ3 из pe3xlsx.py с исходной таблицей CSV."""
import argparse
import csv
import json
from math import isfinite
import re
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.utils import get_column_letter, quote_sheetname, range_boundaries
from openpyxl.utils.exceptions import InvalidFileException

from pe3pdf import read_items
from pe3xlsx import DIGIT_PX, MM, PX_PER_MM


def _fold(text):
    return " ".join(text.split())


def _raw_cells(path):
    """Check before loading. Openpyxl discards non-anchor values in merged cells."""
    with ZipFile(path) as archive:
        for name in archive.namelist():
            if name == "xl/sharedStrings.xml":
                if ET.fromstring(archive.read(name)).find(".//{*}rPr") is not None:
                    raise ValueError(f"{name}. Особое форматирование части текста")
            if not name.startswith("xl/worksheets/") or not name.endswith(".xml"):
                continue
            root = ET.fromstring(archive.read(name))
            # При чтении повторное определение может вытеснить скрытую строку или графу.
            rows = [int(row.get("r", "0")) for row in root.findall("./{*}sheetData/{*}row")]
            columns = [int(col.get("min", "0")) for col in root.findall("./{*}cols/{*}col")]
            if len(set(rows)) != len(rows) or len(set(columns)) != len(columns):
                raise ValueError(f"{name}. Повторное определение строки или графы")
            occupied = set()
            addresses = set()
            for cell in root.findall("./{*}sheetData/{*}row/{*}c"):
                address = cell.get("r", "")
                if not re.fullmatch(r"[A-Z]+[1-9][0-9]*", address) or address in addresses:
                    raise ValueError(f"{name}. Неверный или повторный адрес {address!r}")
                addresses.add(address)
                if cell.find("{*}f") is not None or cell.get("t") == "e":
                    raise ValueError(f"{name}, {address}. Формула или ошибка Excel")
                if cell.find("./{*}is/{*}r/{*}rPr") is not None:
                    raise ValueError(f"{name}, {address}. Особое форматирование части текста")
                value = cell.find("{*}v")
                if (value is not None and value.text) or cell.find("{*}is") is not None:
                    occupied.add(address)
            if (root.find(".//{*}conditionalFormatting") is not None
                    or root.find("{*}autoFilter") is not None):
                raise ValueError(f"{name}. Условное форматирование или автофильтр могут скрыть записи")
            covered = set()
            for merged in root.findall("./{*}mergeCells/{*}mergeCell"):
                ref = merged.get("ref", "")
                left, top, right, bottom = range_boundaries(ref)
                if (not all((left, top, right, bottom)) or right > 24 or bottom > 50
                        or left > right or top > bottom):
                    raise ValueError(f"{name}. Объединение вне сетки ПЭ3 {ref!r}")
                for r in range(top, bottom+1):
                    for c in range(left, right+1):
                        if (r, c) in covered:
                            raise ValueError(f"{name}. Пересечение объединений {ref}")
                        covered.add((r, c))
                        if (r, c) != (top, left) and f"{get_column_letter(c)}{r}" in occupied:
                            raise ValueError(f"{name}. Скрытая запись внутри объединения {ref}")


def _page(sheet, number, total):
    """Check the printable envelope and page counters of the pe3xlsx forms."""
    title = sheet.title
    if sheet.sheet_state != "visible":
        raise ValueError(f"{title}. Скрытый лист")
    first = number == 1
    # The generator splits rows at the boundaries of titles, filing fields and stamp.
    if (sheet.max_column > 24 or (first and not 45 <= sheet.max_row <= 47)
            or (not first and sheet.max_row != 43)):
        raise ValueError(f"{title}. Данные или размеры листа выходят за границы формы ПЭ3")
    area = f"{quote_sheetname(title)}!$A$1:${get_column_letter(sheet.max_column)}${sheet.max_row}"
    if sheet.print_area != area:
        raise ValueError(f"{title}. Проверь область печати, ожидается {area}")
    setup = sheet.page_setup
    props = sheet.sheet_properties.pageSetUpPr
    if (str(setup.paperSize) != str(sheet.PAPERSIZE_A4) or setup.orientation != "portrait"
            or props is None or not props.fitToPage or (setup.fitToWidth, setup.fitToHeight) != (1, 1)
            or sheet.row_breaks.brk or sheet.col_breaks.brk or sheet.print_title_rows or sheet.print_title_cols):
        raise ValueError(f"{title}. Ожидается одна вертикальная страница А4 без разрывов и повторов")
    options = sheet.print_options
    if options.headings or options.gridLines or options.horizontalCentered or options.verticalCentered:
        raise ValueError(f"{title}. Отключи печать заголовков, сетки и центрирование страницы")
    margins = sheet.page_margins
    for side, mm in dict(left=8, right=1, top=5, bottom=0, header=0, footer=0).items():
        actual = getattr(margins, side)*25.4
        if not isfinite(actual) or abs(actual - mm) > .05:
            raise ValueError(f"{title}. Проверь поля печати листа ПЭ3")
    if any((sheet.oddHeader, sheet.oddFooter, sheet.evenHeader, sheet.evenFooter,
            sheet.firstHeader, sheet.firstFooter)):
        raise ValueError(f"{title}. На бланке ПЭ3 обнаружены колонтитулы")
    if sheet.sheet_format.zeroHeight or any(d.hidden or d.height == 0 for d in sheet.row_dimensions.values()):
        raise ValueError(f"{title}. Скрытая строка")
    if any(d.hidden or d.width == 0 for d in sheet.column_dimensions.values()):
        raise ValueError(f"{title}. Скрытая графа")
    if (set(sheet.row_dimensions) != set(range(1, sheet.max_row+1))
            or sorted((d.min, d.max) for d in sheet.column_dimensions.values())
            != [(i, i) for i in range(1, sheet.max_column+1)]):
        raise ValueError(f"{title}. Проверь границы строк и граф сетки ПЭ3")
    heights = [d.height for d in sheet.row_dimensions.values()]
    widths = [d.width for d in sheet.column_dimensions.values()]
    if (any(v is None or not isfinite(v) or v <= 0 for v in heights + widths)
            or abs(sum(heights) / MM - 291) > .3 or abs(sum(widths)*DIGIT_PX / PX_PER_MM - 197) > .3):
        raise ValueError(f"{title}. Размеры сетки отличаются от формы ПЭ3")
    for row in sheet:
        for c in row:
            if c.value is None:
                continue
            if c.data_type in ("f", "e") or c.number_format not in ("General", "@", "0"):
                raise ValueError(f"{title}, {c.coordinate}. Формула, ошибка или особый формат значения")
            color = c.font.color
            white = color and (color.tint == 1
                               or color.type == "indexed" and color.indexed in (1, 9)
                               or color.type == "rgb" and color.rgb[-6:].upper() == "FFFFFF")
            same_fill = getattr(c.fill, "patternType", None) == "solid" and color == c.fill.fgColor
            if white or same_fill or (c.font.sz is not None and not c.font.sz >= 1):
                raise ValueError(f"{title}, {c.coordinate}. Проверь видимость надписи на белом листе")
            if isinstance(c.value, str) and not c.value.strip():
                raise ValueError(f"{title}, {c.coordinate}. Вместо текста одни пробелы")
    if [c.value for c in sheet[2] if c.value is not None] != ["обозначение"]:
        raise ValueError(f"{title}. Лишняя запись в заголовке")
    margin = [c.value for row in sheet for c in row[:2] if c.value is not None]
    if margin != ["Подп. и дата", "Инв. № дубл.", "Взам. инв. №", "Подп. и дата", "Инв. № подл."]:
        raise ValueError(f"{title}. Проверь поля подшивки и лишние записи слева от перечня")
    if [c.value for c in sheet[sheet.max_row] if c.value is not None] != ["Копировал", "Формат А4"]:
        raise ValueError(f"{title}. Проверь последнюю строку бланка")
    return _stamp(sheet, number, total)


def _stamp(sheet, number, total):
    """Проверить структуру общих граф формы 2 и 2а, без оценки содержания реквизитов."""
    first = number == 1
    title = sheet.title
    # Form 2 starts on physical row 36, form 2a on row 40.
    stamp = 36 if first else 40
    labels = sheet[stamp + 3 if first else stamp]
    expected = ["Лист", "Листов"] if first else ["Лист"]
    tail = [c for c in labels if c.value is not None][-len(expected):]
    if [c.value for c in tail] != expected:
        raise ValueError(f"{title}. Не найдены графы нумерации листов")
    values = [sheet.cell(c.row + 1, c.column).value for c in tail]
    wanted = [1 if total > 1 else None, total] if first else [number]
    if values != wanted or any(type(v) is not int for v in values if v is not None):
        raise ValueError(f"{title}. Проверь значения в графах нумерации листов")
    top = [c for c in sheet[stamp] if c.value is not None]
    if not top or not isinstance(top[0].value, str) or not top[0].value.endswith("ПЭ3"):
        raise ValueError(f"{title}. Не найдено обозначение документа ПЭ3")
    versions = [sheet.cell(stamp+1, c.column).value for c in top[1:] if c.value == "Вер."]
    if versions and (len(versions) != 1 or not isinstance(versions[0], str)):
        raise ValueError(f"{title}. Не заполнена версия ПЭ3")
    expected = (["Вер."] if versions else []) + ([] if first else ["Лист"])
    lower = [c.value for c in sheet[stamp + 1] if c.value is not None]
    changes = [c.value for c in sheet[stamp + 2] if c.value is not None]
    if ([c.value for c in top[1:]] != expected or lower != versions + ([] if first else [number])
            or changes != ["Изм.", "Лист", "№ докум.", "Подп.", "Дата"]):
        raise ValueError(f"{title}. Проверь верхние строки основной надписи")
    if first:
        captions = [row[0].value for row in sheet.iter_rows(
            min_col=top[0].column, max_col=top[0].column,
            min_row=stamp+3, max_row=sheet.max_row-1) if row[0].value is not None]
        if (len(captions) not in (2, 3) or captions[-1] != "Перечень элементов"
                or any(not isinstance(text, str) for text in captions)):
            raise ValueError(f"{title}. Проверь название изделия и документа")
    return top[0].value, versions


def _rows(sheet, first, zones):
    """Физическая строка Excel может быть только частью строки бланка."""
    titles = ["Поз.", "Наименование", "Кол.", "Примечание"]
    if zones:
        titles.insert(0, "Зона")
    header = [c for c in sheet[1] if c.value is not None]
    if [c.value for c in header] != titles:
        raise ValueError(f"{sheet.title}. Проверь заголовки и графу зоны")
    cols = [c.column for c in header]
    ref = cols[-4]
    if cols[0] != 3 or sheet.cell(2, ref).value != "обозначение":
        raise ValueError(f"{sheet.title}. Проверь заголовок позиции")
    # Границы граф и строк по Page.body. Общий размер страницы может
    # сохраниться даже при сжатии одной строки за счёт соседней.
    widths = ([8] if zones else []) + [20, 110, 10, 37 if zones else 45]
    ends = cols[1:] + [sheet.max_column+1]
    for start, stop, mm in zip(cols, ends, widths):
        width = sum(sheet.column_dimensions[get_column_letter(i)].width for i in range(start, stop))
        if abs(width*DIGIT_PX/PX_PER_MM - mm) > .3:
            raise ValueError(f"{sheet.title}. Проверь ширину графы {get_column_letter(start)} сетки ПЭ3")
    merged = {(m.min_row, m.min_col): (m.max_row, m.max_col) for m in sheet.merged_cells.ranges}
    remaining = 29 if first else 32
    step = (232 if first else 257) / remaining
    height = 0
    for row in sheet.iter_rows(min_row=3):
        anchor = row[cols[0]-1]
        if isinstance(anchor, MergedCell):
            if any(c.value is not None for c in row[cols[0]-1:]):
                raise ValueError(f"{sheet.title}. Запись внутри объединённой строки")
            continue
        if not remaining:
            if (anchor.border.top is None or anchor.border.top.style != "medium"
                    or sheet.cell(anchor.row+2, cols[0]).value != "Изм."):
                raise ValueError(f"{sheet.title}. Проверь нижнюю границу перечня")
            return
        remaining -= 1
        where = f"{sheet.title}, строка {anchor.row}"
        last = merged.get((anchor.row, cols[0]), (anchor.row, cols[0]))[0]
        for start, stop in zip(cols, ends):
            if merged.get((anchor.row, start), (anchor.row, start)) != (last, stop-1):
                raise ValueError(f"{where}. Проверь объединение графы {get_column_letter(start)}")
        height += step
        actual = sum(sheet.row_dimensions[i].height for i in range(1, last+1)) / MM
        if abs(actual - 15 - height) > .3:
            raise ValueError(f"{where}. Проверь высоту строки сетки ПЭ3")
        if any(c.data_type == "f" or c.column not in cols for c in row
               if c.value is not None and c.column >= cols[0]):
            raise ValueError(f"{where}. Формула или запись вне граф")
        cells = [row[col-1].value for col in cols]
        if not zones:
            cells.insert(0, None)
        zone, label, name, qty, note = cells
        texts = (zone, label, name, note)
        if any(t is not None and not isinstance(t, str) for t in texts):
            raise ValueError(f"{where}. Текстовые поля должны храниться как текст")
        begin = bool(anchor.border.top and anchor.border.top.style)
        yield where, begin, zone or "", label or "", name or "", qty, note or ""
    raise ValueError(f"{sheet.title}. Недостаточно строк для бланка ПЭ3")


def _entries(sheet, first, zones):
    """Собрать строки продолжения, не приписывая позиции заголовок новой группы."""
    pending = None
    previous = None
    blanks = 0
    heading = False
    for where, begin, zone, label, name, qty, note in _rows(sheet, first, zones):
        if not begin:
            if pending is None or zone or label or qty is not None or not (name or note):
                raise ValueError(f"{where}. Ошибка продолжения позиции")
            pending["name"] += " " + name
            pending["note"] += " " + note
            continue
        if pending is not None:
            yield pending
            pending = None
        if not label:
            if zone or qty is not None or note or heading:
                raise ValueError(f"{where}. Ожидалась позиция")
            if name:
                heading = name
            else:
                blanks += 1
            continue
        if type(qty) is not int or qty < 0:
            raise ValueError(f"{where}. Проверь количество для {label}")
        prefix = label.split(",", 1)[0].split("–", 1)[0].rstrip("0123456789*")
        separator = previous is not None and prefix != previous
        if blanks != int(separator) or (heading and previous == prefix):
            raise ValueError(f"{where}. Проверь разделитель групп перед {label}")
        pending = dict(where=where, zone=zone, label=label, name=name, qty=qty,
                       note=note, separator=separator, heading=heading or None)
        previous, blanks, heading = prefix, 0, False
    if pending is not None:
        yield pending
    if previous is None or heading:
        raise ValueError(f"{sheet.title}. Пустой лист или заголовок без позиций")


def _span(entry, offsets, offset):
    """The printed labels determine consumption. A bad count must not move the cursor."""
    label = entry['label']
    bounds = re.split(r', |–', label)
    if (len(bounds) not in (1, 2) or offsets.get(bounds[0]) != offset or
            bounds[-1] not in offsets or (len(bounds) == 2 and offsets[bounds[-1]] <= offset)):
        issue = "Недопустимое объединение позиций" if len(bounds) > 1 else "Нарушена последовательность позиций"
        raise ValueError(f"{entry['where']}. {issue} ПЭ3 у {label}")
    return offsets[bounds[-1]] + 1


def _compare(entry, items):
    """Сопоставить диапазон со следующими N позициями исходного CSV."""
    where = entry["where"]
    first = items[0]
    label = first.label
    if len(items) > 1:
        for i, item in enumerate(items):
            if (item.prefix != first.prefix or item.start != first.start+i
                    or item.adjustable or item.zero_mount or not item.name
                    or (item.name, item.note, item.zone) != (first.name, first.note, first.zone)):
                raise ValueError(f"{where}. Недопустимое объединение позиций от {label}")
        label += (", " if len(items) == 2 else "–") + items[-1].label
    if entry["label"] != label:
        raise ValueError(f"{where}. При количестве {len(items)} ожидалось {label}, получено {entry['label']}")
    for item in items:
        for field, title in (("zone", "Зона"), ("name", "Наименование"), ("note", "Примечание")):
            if _fold(entry[field]) != _fold(getattr(item, field)):
                raise ValueError(f"{where}. {item.label}, отличается графа «{title}»")


def check(csv_path, xlsx_path, *, groups=None):
    """Сверить заново открытую книгу с несвёрнутым перечнем."""
    items = read_items(Path(csv_path))
    if groups is not None and (not isinstance(groups, dict) or any(
            not isinstance(prefix, str) or not isinstance(label, str) or not label.strip()
            for prefix, label in groups.items())):
        raise ValueError("Для каждой группы требуется непустой текстовый заголовок")
    _raw_cells(xlsx_path)
    book = load_workbook(xlsx_path, keep_links=False)
    offsets = {item.label: i for i, item in enumerate(items)}
    quantities = []
    offset = entries = separators = 0
    counts, headings = [], {}
    try:
        if len(book.sheetnames) != len(book.worksheets):
            raise ValueError("Вместе с перечнем обнаружен отдельный лист диаграммы")
        for i, sheet in enumerate(book.worksheets):
            current = _page(sheet, i+1, len(book.worksheets))
            if not i:
                original = current
            elif current != original:
                raise ValueError(f"{sheet.title}. Обозначение или версия ПЭ3 отличаются от первого листа")
            start = offset
            previous = None
            for entry in _entries(sheet, i == 0, bool(items[0].zone)):
                end = _span(entry, offsets, offset)
                group = items[offset:end]
                _compare(entry, group)
                expected_qty = sum(item.quantity for item in group)
                if entry["qty"] != expected_qty:
                    delta = entry["qty"] - expected_qty
                    quantities.append(f"{entry['where']}. {entry['label']}, количество в книге "
                                      f"{entry['qty']}, в CSV {expected_qty}, разница {delta:+d}")
                prefix = items[offset].prefix
                if prefix != previous:
                    observed = entry["heading"]
                    expected = headings.setdefault(prefix, observed) if groups is None else groups.get(prefix)
                    if observed != expected:
                        raise ValueError(f"{entry['where']}. Проверь заголовок группы {prefix}")
                    previous = prefix
                offset = end
                entries += 1
                separators += int(entry["separator"])
            counts.append(offset-start)
    finally:
        book.close()
    if quantities:
        raise ValueError("\n".join(quantities))
    if offset != len(items):
        raise ValueError(f"В книге отсутствуют позиции начиная с {items[offset].label}")
    if groups is not None and set(groups) - {item.prefix for item in items}:
        raise ValueError("Задан заголовок отсутствующей группы")
    return dict(positions=offset, pages=len(counts), positions_by_page=counts,
                entries=entries, separators=separators)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("csv", type=Path)
    cli.add_argument("xlsx", type=Path)
    cli.add_argument("--group", action="append", default=[], metavar="КОД=НАЗВАНИЕ",
                     help="Ожидаемый заголовок. Перечисли все заданные группы")
    cli.add_argument("--no-groups", action="store_true", help="Заголовков групп быть не должно")
    args = cli.parse_args()
    if args.no_groups and args.group:
        cli.error("Выбери --group или --no-groups")
    groups = {}
    for pair in args.group:
        prefix, _, label = pair.partition("=")
        if not prefix or not label.strip() or prefix in groups:
            cli.error(f"Проверь заголовок {pair!r}")
        groups[prefix] = label.strip()
    try:
        expected = groups if groups or args.no_groups else None
        print(json.dumps(check(args.csv, args.xlsx, groups=expected), ensure_ascii=False))
    except (ValueError, OSError, csv.Error, ET.ParseError, InvalidFileException, BadZipFile) as exc:
        cli.error(str(exc))
