"""Журнал проверки платы. Решения по замечаниям принимает ответственный."""
from io import BytesIO
from pathlib import Path
import re
import textwrap

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins
from openpyxl.worksheet.properties import PageSetupProperties


CHECKS = (("name", "Проверка", 28), ("status", "Состояние", 22), ("detail", "Результат", 56))
ISSUES = (("level", "Уровень", 16), ("source", "Источник", 18), ("code", "Код", 23),
          ("location", "Место", 26), ("message", "Наблюдение", 46), ("action", "Что проверить", 42),
          ("number", "№", 9))
MANUAL = ((None, "Решение", 22), (None, "Ответственный", 22), (None, "Подтверждение", 23))
INK, NAVY, TEAL, WHITE = "153146", "153548", "00655F", "FFFFFF"
HIGHLIGHT = {
    "conflict": "FADAD6", "review": "FFEAC4", "info": "DFEBF4",
    "есть замечания": "FADAD6", "частично": "FFEAC4", "нет данных": "E3E8EF", "проверено": "D3EEE3",
}
HEADER = 6


def _text(record, key):
    value = record[key]
    if not isinstance(value, str):
        raise ValueError(f"В поле {key} требуется строка")
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", value):
        raise ValueError(f"В поле {key} есть недопустимый для Excel символ XML")
    # Openpyxl silently truncates long strings. Check before assigning a value.
    if len(value.encode("utf-16-le")) // 2 > 32767:
        raise ValueError(f"В поле {key} превышен предел длины ячейки Excel")
    return value


def _cell(ws, row, col, value, *, bg, color=INK, bold=False, size=10, end=None):
    if end and end > col:
        ws.merge_cells(start_row=row, end_row=row, start_column=col, end_column=end)
    c = ws.cell(row, col)
    c.number_format = "@"
    if value is not None:
        c.value = value
        # A leading "=" or an error literal must survive round-trip as plain text.
        c.data_type = "s"
    c.font = Font(name="Liberation Sans", size=size, bold=bold, color=color)
    c.fill = PatternFill("solid", fgColor=bg)
    c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True, indent=1)
    c.border = Border(bottom=Side(style="thin", color="B9CED8"), right=Side(style="thin", color=WHITE))


def _height(value, width):
    lines = sum(max(1, len(textwrap.wrap(s, max(6, width - 5)))) for s in value.split("\n"))
    return min(405, 10 + 15 * lines)


def _sheet(wb, board, title, rows, fields, legend):
    ws = wb.create_sheet(title)
    spec = fields + MANUAL
    n = len(spec)
    last = get_column_letter(n)
    if len(rows) + HEADER > 1048576:
        raise ValueError(f"Превышено число строк Excel на листе «{title}»")
    ws.sheet_view.showGridLines = False
    ws.sheet_view.zoomScale = 85
    ws.sheet_properties.tabColor = TEAL if fields == CHECKS else NAVY
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4 if fields == CHECKS else ws.PAPERSIZE_A3
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.page_margins = PageMargins(left=.28, right=.28, top=.32, bottom=.42, header=.13, footer=.19)
    ws.oddFooter.left.text = "Журнал проверки платы   /   " + title
    ws.oddFooter.right.text = "Лист &P из &N"
    ws.oddFooter.left.size = ws.oddFooter.right.size = 9
    ws.print_title_rows = f"1:{HEADER}"
    ws.freeze_panes = f"C{HEADER + 1}"
    ws.print_area = f"A1:{last}{HEADER + len(rows)}"
    ws.auto_filter.ref = f"A{HEADER}:{last}{HEADER + len(rows)}"
    for i, (_, label, width) in enumerate(spec, 1):
        ws.column_dimensions[get_column_letter(i)].width = width
        _cell(ws, HEADER, i, label, bg=NAVY if i <= len(fields) else TEAL, color=WHITE, bold=True)
    _cell(ws, 1, 1, f"Печатная плата   /   {title}    •    Записей {len(rows)}",
          end=n, bg=NAVY, color=WHITE, size=15, bold=True)
    _cell(ws, 2, 1, "Файл", bg="E1E9EF", bold=True)
    _cell(ws, 2, 2, _text(board, "file"), end=3, bg="F1F6F9")
    _cell(ws, 2, 4, "Ревизия", bg="E1E9EF", bold=True)
    _cell(ws, 2, 5, _text(board, "revision"), end=n, bg="F1F6F9")
    _cell(ws, 3, 1, "SHA-256", bg="E1E9EF", bold=True)
    _cell(ws, 3, 2, _text(board, "sha256"), end=n, bg="F1F6F9")
    _cell(ws, 4, 1, legend, end=n, bg="F1F6F9")
    _cell(ws, 5, 1, "Голубые графы заполняет ответственный. Укажите решение и основание. "
          "Журнал не даёт разрешения на изготовление или включение платы.",
          end=n, bg="FFF1D8", color="783918", bold=True)
    file_h = _height(board["file"], sum(v[2] for v in spec[1:3]))
    rev_h = _height(board["revision"], sum(v[2] for v in spec[4:]))
    for i, h in enumerate((33, max(file_h, rev_h), 25, 28, 33, 30), 1):
        ws.row_dimensions[i].height = h
    for i, row in enumerate(rows, HEADER + 1):
        bg = WHITE if i % 2 else "F3F7F9"
        height = 40
        for j, (key, _, width) in enumerate(spec, 1):
            if key is None:
                _cell(ws, i, j, None, bg="E5F5FE" if i % 2 else "D9EFFB")
                continue
            value = str(i-HEADER) if key == "number" else _text(row, key)
            height = max(height, _height(value, width))
            badge = key in ("status", "level")
            _cell(ws, i, j, value, bg=HIGHLIGHT.get(value, bg) if badge else bg, bold=badge)
        ws.row_dimensions[i].height = height


def write(doc, path):
    """Write a new XLSX file. Validation and rendering precede exclusive creation."""
    path = Path(path)
    if path.exists():
        raise FileExistsError(path)
    wb = Workbook()
    wb.remove(wb.active)
    wb.properties.title = "Журнал проверки печатной платы"
    _sheet(wb, doc["board"], "Проверки", doc["checks"], CHECKS,
           "Отметьте непроверенные участки и запросите недостающие данные. "
           "Подробности приведены на листе «Замечания».")
    _sheet(wb, doc["board"], "Замечания", doc["issues"], ISSUES,
           "conflict — противоречие данных     •     review — требуется проверка     •     info — для сведения")
    stream = BytesIO()
    wb.save(stream)
    with path.open("xb") as target:
        target.write(stream.getbuffer())
