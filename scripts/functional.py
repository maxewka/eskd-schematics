"""Э2 на А4. Сравнение напряжений и логическая обработка одного канала."""
import argparse
import json
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory

from circuit import Circuit
from pe3pdf import Lettering
from symbols import NORMAL, Symbol, arrow, box, catalog, label, ring


# Values of Y indexed by the two-bit word CX, in order 00, 01, 10, 11.
TABLES = {
    "and2":  (0, 0, 0, 1), "nand2": (1, 1, 1, 0),
    "or2":   (0, 1, 1, 1), "nor2":  (1, 0, 0, 0),
    "xor2":  (0, 1, 1, 0), "xnor2": (1, 0, 0, 1),
}
FIELDS = {"code", "name", "title", "comparator", "logic", "polarity", "gate",
          "x_role", "y_role", "threshold_V", "range_V", "duration_us", "events"}


def unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Повтор поля {key}")
        result[key] = value
    return result


def voltage(value):
    if (type(value) not in (int, float) or not 0 <= value < 100
            or round(value, 2) != value):
        raise ValueError("Ожидается напряжение 0…99,99 В с точностью до сотых")
    return value


def simulate(cfg):
    """Return (start, U, C, X, Y) for each right-continuous interval."""
    if not isinstance(cfg, dict):
        raise ValueError("Нужен объект JSON")
    missing = FIELDS - cfg.keys()
    extra = cfg.keys() - FIELDS - {"version", "expected_y", "organization"}
    if missing or extra:
        raise ValueError(f"Пропущенные поля {sorted(missing)}, неизвестные {sorted(extra)}")
    if cfg["gate"] not in tuple(TABLES) or cfg["polarity"] not in ("above", "below"):
        raise ValueError("Проверь функцию gate и полярность above / below")
    span, threshold = voltage(cfg["range_V"]), voltage(cfg["threshold_V"])
    if not 0 < threshold < span:
        raise ValueError("Порог должен лежать внутри диапазона")
    end = cfg["duration_us"]
    if type(end) is not int or not 1 <= end <= 9999:
        raise ValueError("Длительность от 1 до 9999 мкс, целое число")
    events = cfg["events"]
    if not isinstance(events, list) or not events:
        raise ValueError("Нужен непустой список событий")
    rows = []
    for i, event in enumerate(events, 1):
        if not isinstance(event, list) or len(event) != 3:
            raise ValueError(f"Событие {i}. Ожидается [время, напряжение, X]")
        t, u, x = event
        if (type(t) is not int or not 0 <= t < end or
                (t != 0 if not rows else t <= rows[-1][0])):
            raise ValueError(f"Событие {i}. Нужны целые времена от нуля по возрастанию до конца окна")
        if voltage(u) > span or type(x) is not int or x not in (0, 1):
            raise ValueError(f"Событие {i}. Проверь напряжение и уровень X")
        c = int(u < threshold if cfg["polarity"] == "below" else u > threshold)
        y = TABLES[cfg["gate"]][2*c+x]
        rows.append((t, u, c, x, y))
    if "expected_y" in cfg:
        expected = cfg["expected_y"]
        if (not isinstance(expected, list) or len(expected) != len(rows)
                or any(type(v) is not int or v not in (0, 1) for v in expected)):
            raise ValueError("В expected_y нужен бит 0 или 1 на каждое событие")
        for (t, *_, y), wanted in zip(rows, expected):
            if y != wanted:
                raise ValueError(f"В момент {t} мкс получено Y = {y}, ожидалось {wanted}")
    return rows


def compare_symbol():
    # ГОСТ 2.759-82, п. 2.2 позволяет обозначение из ГОСТ 2.743-91, табл. 2, поз. 12.
    return Symbol("comparator", "Компаратор", "2.759-82",
                  {"INV": (-15, -3, -11, -3), "IN": (-15, 6, -9, 6), "OUT": (15, 0, 9, 0)},
                  box(-9, -9, 18, 18) + label(0, -5, "COMP", NORMAL) + ring(-10, -3),
                  fixed=True, size=(38, 28))


def validate_text(cfg):
    font = Lettering()
    for key, h, limit in [("title", 5, 165), ("code", 3.5, 63), ("name", 3.5, 63),
                          ("x_role", 3.5, 72), ("y_role", 3.5, 72), ("version", 2.5, 8),
                          ("comparator", 3.5, 20), ("logic", 3.5, 20), ("organization", 3.5, 45)]:
        if key not in cfg:
            continue
        value = cfg[key]
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            raise ValueError(f"{key} должно быть непустой строкой без крайних пробелов")
        left, _, right, _ = font.bounds(value, h)
        if right-left > limit:
            raise ValueError(f"{key} не помещается на листе")
    if (not cfg["code"].endswith("Э2") or not cfg["code"][:-2].strip()
            or cfg["code"].endswith(("ПЭ2", "ТЭ2"))):
        raise ValueError("Код документа должен оканчиваться на Э2")
    for field, prefix in [("comparator", "DA"), ("logic", "DD")]:
        if not re.fullmatch(prefix+r"[1-9][0-9]*(?:\.[1-9][0-9]*)?", cfg[field]):
            raise ValueError(f"Проверь позицию {field}, например {prefix}1")


def number(value):
    return f"{value:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def signal(sheet, a, b, head):
    # ГОСТ 2.721-74, табл. 1, поз. 1а. Открытая стрелка на линии передачи сигнала.
    x, y = a
    if y != b[1] or not x + 3 < head < b[0]:
        raise ValueError("Проверь геометрию связи между УГО")
    sheet.line(x, y, *b)
    for dy in (-1.6, 1.6):
        sheet.line(head-3, y+dy, head, y)


def diagram(sheet, cfg, gate):
    sheet.data.append('<g id="process">')
    sheet.label(112.5, 28, cfg["title"], 5)
    comp = compare_symbol().place(cfg["comparator"], 78, 55)
    logic = gate.place(cfg["logic"], 145, 58)
    sheet.data.extend([comp.svg, logic.svg])
    sheet.label(78, 41, cfg["comparator"])
    sheet.label(145, 47, cfg["logic"])
    below = cfg["polarity"] == "below"
    for role, name in (("INV", "U" if below else "Uоп"), ("IN", "Uоп" if below else "U")):
        x, y = comp.pins[role]
        signal(sheet, (30, y), (x, y), 40)
        sheet.label(48, y-3.8, name)
    signal(sheet, comp.pins["OUT"], logic.pins["A"], 121)
    sheet.label(109, 51, "C")
    x, y = logic.pins["B"]
    signal(sheet, (30, 75), (124, 75), 40)
    sheet.line(124, 75, 124, y)
    sheet.line(124, y, x, y)
    sheet.label(48, 71, "X")
    signal(sheet, logic.pins["Y"], (195, 58), 189)
    sheet.label(176, 54, "Y")
    sheet.data.append('</g>')


def explain(sheet, cfg, gate):
    sheet.data.append('<g id="truth-table">')
    sheet.label(60, 86, "Таблица истинности")
    sheet.box(30, 92, 60, 40, .5)
    for x in (50, 70):
        sheet.line(x, 92, x, 132, .25)
    from connectors import header_lines
    for y in (*header_lines(100,True),108,116,124):
        sheet.line(30, y, 90, y, .25)
    for j, caption in enumerate("CXY"):
        sheet.label(40+20*j, 96, caption)
    for i, result in enumerate(TABLES[cfg["gate"]]):
        for j, bit in enumerate((i//2, i%2, result)):
            sheet.label(40+20*j, 104+8*i, bit)
    sign = "<" if cfg["polarity"] == "below" else ">"
    lines = ["U — измеряемое напряжение",
             f'Uоп = {number(cfg["threshold_V"])} В',
             f"C = 1 при U {sign} Uоп, иначе C = 0",
             f"Логическая функция — {gate.title}",
             f'X — {cfg["x_role"]}', f'Y — {cfg["y_role"]}']
    for i, text in enumerate(lines):
        sheet.label(104, 87+8.3*i, text, anchor="start", upright=i == 1)
    sheet.data.append('</g>')


def timing(sheet, cfg, rows):
    sheet.data.append('<g id="timing">')
    sheet.label(112.5, 142, "Временная диаграмма")
    span, end = cfg["range_V"], cfg["duration_us"]
    left, right = 54, 190
    width = right-left
    starts = [left + width*t/end for t, *_ in rows] + [right]
    if min(b-a for a, b in zip(starts, starts[1:])) < 2:
        raise ValueError("Интервал уже 2 мм. Сократи окно времени или раздели диаграмму")
    for step in range(9):
        x = left + width*step/8
        sheet.line(x, 149, x, 214, .22)
        if step % 2 == 0:
            sheet.label(x, 218, number(end*step/8), 2.5, upright=True)
    sheet.line(left, 214, 193, 214, .5)
    sheet.data.append(arrow(193, 214, 196, 214, 2.5))
    sheet.label(122, 224, "Время, мкс", 3.5, upright=True)
    for column, (name, base, height, maximum) in enumerate(
            [("U, В", 169, 20, span), ("C", 182, 7, 1),
             ("X", 195, 7, 1), ("Y", 208, 7, 1)], 1):
        sheet.label(34, base-height/2, name, upright=column == 1)
        for y, value in ((base, 0), (base-height, maximum)):
            sheet.line(left-1, y, right, y, .22)
            sheet.label(left-3, y, number(value), 2.5, anchor="end", upright=True)
        sheet.line(left, base, left, base-height-1, .5)
        sheet.data.append(arrow(left, base-height-1, left, base-height-3, 1.8))
        if column == 1:
            y = base-height*cfg["threshold_V"]/span
            sheet.data.append(f'<path d="M{left} {y} H{right}" stroke-dasharray="4 2"/>')
            sheet.label(197, y, "Uоп", 2.5)
        points = [f"M{left} {base-height*rows[0][column]/maximum:.4f}"]
        for i, row in enumerate(rows):
            if i:
                points.append(f"V{base-height*row[column]/maximum:.4f}")
            points.append(f"H{starts[i+1]:.4f}")
        sheet.data.append(f'<path id="trace-{name[0]}" d="{" ".join(points)}" stroke-width="1"/>')
    sheet.label(112.5, 231, "Расчёт без гистерезиса и задержек переключения", 2.5)
    sheet.data.append('</g>')


def draw(cfg):
    rows = simulate(cfg)
    validate_text(cfg)
    gate = catalog()[cfg["gate"]]
    sheet = Circuit("A4")
    sheet.frame(cfg["code"], cfg["name"], 1, 1, cfg.get("version"), "функциональная")
    sheet.label(180, 284.5, cfg.get("organization", "Учебный пример"))
    diagram(sheet, cfg, gate)
    explain(sheet, cfg, gate)
    timing(sheet, cfg, rows)
    return sheet


def check_positions(cfg, sources):
    """Match complete visible designations, including section numbers."""
    found = {cfg["comparator"]: 0, cfg["logic"]: 0}
    for path in sources:
        svg = ET.parse(path).getroot()
        for item in svg.iter():
            if item.get("data-eskd") == "part":
                name = item.get("data-position", item.get("data-ref"))
                if name in found:
                    found[name] += 1
    for name, count in found.items():
        if count != 1:
            raise ValueError(f"{name}. В переданных Э3 найдено совпадений {count}, требуется одно")


def build(source, out, pdf=None, e3=(), *, font=None):
    if out.suffix.lower() != ".svg" or (pdf and pdf.suffix.lower() != ".pdf"):
        raise ValueError("Ожидаются расширения .svg и .pdf")
    for destination in (out, pdf):
        if destination and (destination.exists() or destination.is_symlink()):
            raise FileExistsError(destination)
        if destination and not destination.parent.is_dir():
            raise FileNotFoundError(destination.parent)
    cfg = json.loads(source.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    with TemporaryDirectory() as tmp:
        svg = Path(tmp)/"drawing.svg"
        sheet = draw(cfg)
        if e3:
            check_positions(cfg, e3)
        sheet.write(svg)
        if pdf:
            import fitz
            from pdfcheck import inspect, check_frame, read_version
            rendered = svg.with_suffix(".pdf")
            if font:
                from printfont import render
                render(svg, rendered, font)
            else:
                subprocess.run(["inkscape", str(svg), "--export-area-page", "-o", str(rendered)],
                               check=True, timeout=180)
            with fitz.open(rendered) as doc:
                page = doc[0]
                issues = inspect(page, "A4")[2]
                # The checker uses E3 for the common drawing title block.
                issues += check_frame(page, "E3", electronic="version" in cfg)
                if read_version(page, "E3") != cfg.get("version", ""):
                    issues.append("версия ДЭ")
                if len(doc) != 1 or any(tag not in page.get_text() for tag in
                                        ("функциональная", cfg["comparator"], cfg["logic"])):
                    issues.append("количество листов или подписи элементов")
                if issues:
                    raise ValueError(", ".join(issues))
        with out.open("xb") as stream:
            stream.write(svg.read_bytes())
        if pdf:
            with pdf.open("xb") as stream:
                stream.write(rendered.read_bytes())


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--pdf", type=Path)
    cli.add_argument("--e3", type=Path, action="append", default=[],
                     help="Лист Э3 в SVG от Circuit для сверки позиций. Можно повторять")
    cli.add_argument("--font", type=Path, help="TTF для печати PDF")
    args = cli.parse_args()
    from fontpaths import drawing_font
    try:
        build(args.source, args.out, args.pdf, args.e3, font=drawing_font(args.font) if args.pdf else None)
    except (ValueError, OSError, ET.ParseError, subprocess.SubprocessError) as err:
        cli.exit(1, f"Проверь Э2. {err}\n")
