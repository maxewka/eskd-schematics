"""Построение монохромной диаграммы из CSV или табличного экспорта LTspice."""
import argparse
import csv
import math
import re
import sys
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from html import escape
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from fontpaths import osifont_paths, windows_fonts

# Import ReportLab only for rendering. Reading a table and computing ticks are pure Python.
NUMBER = r"[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?"
AC_PAIR = re.compile(rf"\(\s*({NUMBER})\s*dB\s*,\s*({NUMBER})\s*°\s*\)", re.I)
DASHES = [(), (5, 2), (7, 1.6, .6, 1.6), (1.3, 1.6)]
SUPERSCRIPT = str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")
BASELINE = str.maketrans("⁻⁰¹²³⁴⁵⁶⁷⁸⁹", "-0123456789")


@dataclass(frozen=True)
class Trace:
    column: str
    label: str
    factor: float = 1.0
    component: str = "value"


def number(value, trace):
    """Treat engineering suffixes and complex values as ambiguous without a declared mode."""
    value = value.strip()
    if trace.component != "value":
        pair = AC_PAIR.fullmatch(value)
        if not pair:
            raise ValueError("ожидается пара LTspice (модуль dB, фаза°)")
        value = pair[1 if trace.component == "db" else 2]
    if not re.fullmatch(NUMBER, value):
        raise ValueError(f"ожидается конечное число без суффикса, получено {value[:48]!r}")
    value = value.replace(",", ".")
    result = (float(value) if trace.factor == 1
              else float(Decimal(value) * Decimal(str(trace.factor))))
    if not math.isfinite(result) or (not result and re.search("[1-9]", value.lower().split("e")[0])):
        raise ValueError("переполнение или потеря значащих цифр при пересчёте")
    return result


def read_table(path, traces, encoding=None, delimiter=None):
    """First trace is the common X. Preserve all records, order and exact sampling intervals."""
    with path.open("rb") as f:
        bom = f.read(2)
    if not encoding:
        encoding = "utf-16" if bom in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    with path.open(encoding=encoding, newline="") as f:
        if not delimiter:
            first = f.readline()
            delimiter = "\t" if "\t" in first else ";" if ";" in first else ","
            f.seek(0)
        data = csv.reader(f, delimiter=delimiter, strict=True)
        headers = [h.strip() for h in next(data, [])]
        if len(headers) < 2 or not all(headers) or len(headers) != len(set(headers)):
            raise ValueError("нужны не менее двух уникальных непустых заголовков, проверь разделитель")
        missing = {t.column for t in traces} - set(headers)
        if missing:
            raise ValueError(f"не найдены столбцы {sorted(missing)}. Заголовки файла — {headers}")
        columns = [headers.index(t.column) for t in traces]
        series = [[] for _ in traces]
        for row in data:
            if row and row[0].lstrip().lower().startswith("step information"):
                raise ValueError(f"строка {data.line_num} — раздели прогоны .step до построения")
            if len(row) != len(headers):
                raise ValueError(f"строка {data.line_num} — ожидалось {len(headers)} полей, получено {len(row)}")
            for trace, i, values in zip(traces, columns, series):
                try:
                    v = number(row[i], trace)
                    if trace.component == "phase" and values and abs(v - values[-1]) > 180 * trace.factor:
                        raise ValueError("скачок фазы более 180°. Проверь переход через границу и развёртку фазы")
                    values.append(v)
                except ValueError as exc:
                    raise ValueError(f"строка {data.line_num}, столбец {trace.column!r} — {exc}") from exc
            xs = series[0]
            if len(xs) >= 2 and xs[-1] <= xs[-2]:
                raise ValueError(f"строка {data.line_num} — X должен строго возрастать. Проверь повторы и прогоны")
    if len(series[0]) < 2:
        raise ValueError("нужно не менее двух отсчётов")
    return series


def tick_label(value):
    """Format engineering values without local OS settings or discarded exponents."""
    if value == 0:
        return "0"
    n = Decimal(str(value)).normalize()
    exponent = n.adjusted()
    if -3 <= exponent <= 5:
        return format(n, ",f").replace(",", " ").replace(".", ",")
    mantissa = format(n.scaleb(-exponent), "f").replace(".", ",")
    return mantissa + "·10" + str(exponent).translate(SUPERSCRIPT)


@dataclass
class Axis:
    major: list
    minor: list
    logarithmic: bool

    def position(self, v):
        lo, hi = self.major[0], self.major[-1]
        if self.logarithmic:
            lo, hi, v = map(math.log10, (lo, hi, v))
        return (v - lo) / (hi - lo)


def scale(lo, hi, logarithmic=False, pad=False, target=7):
    """Bound the data by labelled ticks. Do not truncate negative data or force zero."""
    if not math.isfinite(lo) or not math.isfinite(hi) or hi < lo:
        raise ValueError("недопустимые границы шкалы")
    if logarithmic:
        if lo <= 0:
            raise ValueError("логарифмическая шкала требует положительных значений")
        # Rounding log10 near powers of ten can put an endpoint outside the field.
        a = Decimal(str(lo)).adjusted()
        high = Decimal(str(hi))
        b = high.adjusted() + int(high != Decimal(10) ** high.adjusted())
        if a == b:
            a, b = a - 1, b + 1
        if a < -307 or b > 308:
            raise ValueError("слишком большой порядок величины. Измени единицы измерения")
        # Spread labelled decades uniformly, including both endpoints.
        intervals = min(b - a, target)
        powers = [a + round((b - a) * i / intervals) for i in range(intervals + 1)]
        major = [float(f"1e{p}") for p in powers]
        if b - a <= 2:
            major = sorted(major + [float(f"{m}e{p}") for p in range(a, b) for m in (2, 5)])
        minor = [float(f"1e{p}") for p in range(a + 1, b) if p not in powers] if b - a <= 20 else []
        if b - a <= 6:
            minor.extend(float(f"{m}e{p}") for p in range(a, b) for m in range(2, 10)
                         if b - a > 2 or m not in (2, 5))
        return Axis(major, minor, True)
    low, high = map(lambda x: Decimal(str(x)), (lo, hi))
    if low == high:
        span = abs(low) / 10 or Decimal(1)
        low, high = low - span, high + span
    raw = (high - low) / target
    base = Decimal(10) ** raw.adjusted()
    step = min((m * base for m in (1, 2, 5, 10)), key=lambda v: abs((high - low) / v - target))
    start = int((low / step).to_integral_value(rounding=ROUND_FLOOR))
    stop = int((high / step).to_integral_value(rounding=ROUND_CEILING))
    if pad:
        start -= int(low - start * step < step / 10)
        stop += int(stop * step - high < step / 10)
    ticks = [float(step * i) for i in range(start, stop + 1)]
    if not math.isfinite(ticks[-1] - ticks[0]) or len(set(ticks)) != len(ticks):
        raise ValueError("не удаётся разделить отметки. Измени единицы или начало отсчёта")
    return Axis(ticks, [], False)


def manual_scale(spec, lo, hi, logarithmic):
    """Use a shared scale across runs only if all samples fall inside its bounds."""
    if logarithmic:
        raise ValueError("ручной шаг допускается только для линейной шкалы")
    if not all(map(math.isfinite, spec)):
        raise ValueError("границы и шаг должны быть конечными числами")
    start, stop, step = (Decimal(str(v)) for v in spec)
    if step <= 0 or start >= stop:
        raise ValueError("нужны возрастающие границы и положительный шаг")
    count = (stop - start) / step
    if count > 100 or count != count.to_integral_value():
        raise ValueError("шаг должен делить диапазон на целое число интервалов от 1 до 100")
    ticks = [float(start + step * i) for i in range(int(count) + 1)]
    if not math.isfinite(ticks[-1] - ticks[0]) or len(set(ticks)) != len(ticks):
        raise ValueError("не удаётся разделить отметки заданной шкалы")
    if lo < ticks[0] or hi > ticks[-1]:
        raise ValueError(f"данные {lo:g} … {hi:g} выходят за пределы заданной шкалы. Расширь диапазон")
    return Axis(ticks, [], False)


def minor_ticks(axis, span):
    """Keep the same log subdivisions in every decade without merging printed lines."""
    ticks = axis.minor
    for keep in (range(1, 10), (1, 2, 5), (1,)):
        subset = [v for v in ticks if Decimal(str(v)).as_tuple().digits[0] in keep]
        positions = [axis.position(t) * span for t in sorted(axis.major + subset)]
        if all(b - a >= 1.0 for a, b in zip(positions, positions[1:])):
            return subset
    return []


def font_path(request, *, draft=False):
    """The audit index also calls this helper with an explicit, non-drawing face."""
    if request:
        if not request.is_file():
            raise ValueError(f"не найден файл шрифта {request}")
        return request
    if not draft:
        from fontpaths import drawing_font
        return drawing_font()
    candidates = [
        *osifont_paths(italic=False),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        *(folder / "arial.ttf" for folder in windows_fonts()),
        Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
    ]
    for path in candidates:
        if path.is_file():
            return path
    raise ValueError("укажи доступный шрифт TTF с кириллицей через --font")


class Figure:
    """One millimetre geometry model for both vector backends, origin at top left."""

    def __init__(self, width, height, font, *, draft=False):
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont, TTFError
        from reportlab.pdfgen.canvas import Canvas
        from reportlab.lib.units import mm
        from fontTools.ttLib import TTFont as Metrics, TTLibError
        if not draft:
            from drawing_print import print_settings
            self.font_file, self.settings = print_settings(font)
        data = font.read_bytes()
        digest = sha256(data).hexdigest()
        if not draft and self.settings["print_font_sha256"] != digest:
            raise ValueError("Шрифт изменился во время сборки")
        self.key = "ESKDPlot-" + digest[:16]
        try:
            self.font = TTFont(self.key, BytesIO(data))
            with Metrics(BytesIO(data)) as face:
                self.family = escape(face["name"].getDebugName(16) or face["name"].getDebugName(1), quote=True)
                self.style = "italic" if face["head"].macStyle & 2 else "normal"
                self.weight = "bold" if face["head"].macStyle & 1 else "normal"
                cmap = face.getBestCmap()
                if "glyf" not in face or not cmap or ord("Н") not in cmap:
                    raise ValueError("Укажи шрифт TTF с кириллицей")
                glyph = face["glyf"][cmap[ord("Н")]]
                self.cap = 1000 * (glyph.yMax - glyph.yMin) / face["head"].unitsPerEm
                if self.cap <= 0:
                    raise ValueError("Недопустимая высота прописной буквы")
        except (TTFError, TTLibError) as exc:
            raise ValueError(f"не удалось прочесть TTF {font}") from exc
        pdfmetrics.registerFont(self.font)
        self.draft = draft
        self.height = height
        self.stream = BytesIO()
        self.pdf = Canvas(self.stream, pagesize=(width * mm, height * mm),
                          initialFontName=self.key, invariant=1, pageCompression=1)
        self.pdf.setTitle("Диаграмма")
        self.pdf.scale(mm, mm)
        self.pdf.setLineJoin(1)
        self.svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}mm" height="{height}mm" '
                    f'viewBox="0 0 {width} {height}" fill="none" stroke="black" stroke-linejoin="round">']

    def length(self, text, h):
        if not text.strip() or any(ord(ch) < 32 or ord(ch) not in self.font.face.charWidths for ch in text):
            raise ValueError(f"пустая подпись или недоступный символ в {text!r}. Проверь --font")
        return self.font.stringWidth(text, h * 1000 / self.cap)

    def label(self, x, y, text, h=2.5, vertical=False):
        width = self.length(text, h)
        size = h * 1000 / self.cap
        self.pdf.saveState()
        self.pdf.translate(x, self.height - y)
        if vertical:
            self.pdf.rotate(90)
        self.pdf.setFont(self.key, size)
        self.pdf.drawString(-width / 2, -h * .48, text)
        self.pdf.restoreState()
        rotate = ' rotate(-90)' if vertical else ''
        self.svg.append(f'<text transform="translate({x:.5f} {y:.5f}){rotate}" '
                        f'x="{-width/2:.5f}" y="{h*.48:.5f}" font-family="{self.family}" font-style="{self.style}" font-weight="{self.weight}" '
                        f'font-size="{size:.5f}" textLength="{width:.5f}" lengthAdjust="spacingAndGlyphs" xml:space="preserve" '
                        f'stroke="none" fill="black">{escape(text)}</text>')

    def tick(self, value, x=None, y=None, suffix=""):
        """Measure or place a tick. Some Cyrillic fonts lack the raised minus and zero."""
        text = tick_label(value) + suffix
        if self.draft and "·10" in text and any(ord(c) not in self.font.face.charWidths for c in text):
            base, exp = text.split("·10")
            base, exp = base + "·10", exp.translate(BASELINE)
            normal, raised = self.length(base, 2.5), self.length(exp, 1.8)
            if x is not None:
                self.label(x - raised / 2, y, base)
                self.label(x + normal / 2, y - 1.1, exp, 1.8)
            return normal + raised
        if x is not None:
            self.label(x, y, text)
        return self.length(text, 2.5)

    def path(self, points, width, dash=(), fill=False):
        self.pdf.setLineWidth(width)
        self.pdf.setDash(dash)
        p = self.pdf.beginPath()
        commands = []
        for i, (x, y) in enumerate(points):
            (p.lineTo if i else p.moveTo)(x, self.height - y)
            commands.append(f'{"L" if i else "M"}{x:.6f} {y:.6f}')
        if fill:
            p.close()
            commands.append("Z")
        self.pdf.drawPath(p, stroke=int(not fill), fill=int(fill))
        attrs = ' fill="black" stroke="none"' if fill else ''
        if dash:
            attrs += ' stroke-dasharray="' + " ".join(map(str, dash)) + '"'
        self.svg.append(f'<path d="{" ".join(commands)}" stroke-width="{width}"{attrs}/>')

    def line(self, x, y, a, b, width=.35):
        self.path(((x, y), (a, b)), width)

    def whisker(self, x, top, bottom):
        """Draw a vertical measurement interval and its two end caps."""
        if top == bottom:
            return
        self.line(x, top, x, bottom, .45)
        for y in (top, bottom):
            self.line(x - 1.5, y, x + 1.5, y, .45)

    def marker(self, x, y, index):
        # Distinguishable outlines rather than a line connecting discrete samples.
        if index == 0:
            self.pdf.setLineWidth(.38)
            self.pdf.setDash([])
            self.pdf.circle(x, self.height - y, 1.1)
            self.svg.append(f'<circle cx="{x}" cy="{y}" r="1.1" stroke-width=".38"/>')
        elif index == 1:
            self.path([(x-1, y-1), (x+1, y-1), (x+1, y+1), (x-1, y+1), (x-1, y-1)], .38)
        elif index == 2:
            self.path([(x, y-1.3), (x+1.2, y+1), (x-1.2, y+1), (x, y-1.3)], .38)
        else:
            self.line(x-1, y-1, x+1, y+1, .38)
            self.line(x-1, y+1, x+1, y-1, .38)

    def finish(self):
        self.pdf.save()
        data = self.stream.getvalue()
        if not self.draft:
            import pymupdf as fitz
            from drawing_print import check_print
            with fitz.open(stream=data, filetype="pdf") as doc:
                check_print(doc, self.font_file, self.settings)
        return data, ("\n".join(self.svg) + "\n</svg>\n").encode("utf-8")


@dataclass
class Panel:
    traces: list
    label: str
    kind: str
    logarithmic: bool
    values: list
    axis: Axis
    stroke: float
    symbol: bool = False
    suffix: str = ""
    intervals: dict = field(default_factory=dict)


def axis_title(label, phase=False):
    """Put the angular unit directly after the scale values (Р 50-77-88, 5.2)."""
    name, comma, unit = label.rpartition(",")
    if not label.strip() or (comma and (not name.strip() or not unit.strip())):
        raise ValueError("пустая подпись оси или единица после запятой")
    if comma and unit.strip() in ("°", "′", "″"):
        if phase and unit.strip() != "°":
            raise ValueError("фаза LTspice задана в градусах")
        return name.strip(), unit.strip()
    if phase and comma:
        raise ValueError("для фазы LTspice укажи «Фаза» или «Фаза, °»")
    return label.strip(), "°" if phase else ""


# Case matters for milli vs mega. No guessing a unit from the name of a signal.
BASE_UNITS = (("s", "с"), ("Hz", "Гц"), ("A", "А"), ("V", "В"), ("W", "Вт"),
              ("F", "Ф"), ("H", "Гн"), ("Ω", "Ом"), ("J", "Дж"), ("C", "Кл"))
PREFIXES = ({"p": -12, "n": -9, "u": -6, "µ": -6, "μ": -6, "m": -3, "": 0,
             "k": 3, "M": 6, "G": 9},
            {"п": -12, "н": -9, "мк": -6, "м": -3, "": 0, "к": 3, "М": 6, "Г": 9})
UNITS = {prefix + symbol: (pair[0], 10. ** exponent)
         for pair in BASE_UNITS for symbol, prefixes in zip(pair, PREFIXES)
         for prefix, exponent in prefixes.items()}
UNITS.update({"dB": ("dB", 1.), "дБ": ("dB", 1.), "1": ("ratio", 1.), "%": ("ratio", .01),
              "°": ("angle", 1.), "′": ("angle", 1/60), "″": ("angle", 1/3600),
              "rad": ("angle", 180/math.pi), "рад": ("angle", 180/math.pi)})


def source_unit(trace):
    """Known LTspice quantities, unambiguous header endings or an explicit bracketed unit."""
    if trace.component == "db":
        return "dB"
    if trace.component == "phase":
        return "°"
    column = trace.column
    known = {"time": "s", "freq.": "Hz"}.get(column.lower())
    if known:
        return known
    if re.fullmatch(r"[VI]\([^()]+\)", column, re.I):
        return "V" if column[0].upper() == "V" else "A"
    match = re.search(r"\[([^\[\]]+)\]$", column)
    unit = match[1].strip() if match else column.rpartition("_")[2] if "_" in column else ""
    if unit not in UNITS:
        raise ValueError(f"не определена единица столбца {column!r}. Укажи в заголовке, например u_V или u [В]")
    return unit


def check_axis(label, traces, logarithmic, strict):
    """Check declared conversions. Never infer a multiplier from the observed data range."""
    axis_title(label)
    unit = label.rpartition(",")[2].strip() if "," in label else ""
    if logarithmic and (unit.casefold() in ("дб", "db", "дбм", "dbm", "дбв", "dbv")
                        or traces[0].component != "value"):
        raise ValueError("отображай децибелы и фазу LTspice по линейной шкале")
    if traces[0].component == "phase" and not unit and traces[0].factor == 1:
        unit = "°"
    for trace in traces:
        if not strict and trace.component == "value":
            continue
        origin = source_unit(trace)
        if not unit and origin == "1":
            unit = "1"
        if unit not in UNITS:
            raise ValueError(f"укажи поддерживаемую единицу после запятой для {label!r}. Исходная единица {origin}")
        if UNITS[origin][0] != UNITS[unit][0]:
            raise ValueError(f"несовместимые единицы столбца {trace.column!r} и оси — {origin} и {unit}")
        factor = UNITS[origin][1] / UNITS[unit][1]
        if not math.isclose(trace.factor, factor, rel_tol=1e-10):
            raise ValueError(f"для {trace.column!r} при переводе {origin} в {unit} нужен множитель {factor:.12g}")


def error_intervals(values, errors, column):
    """Return bounds in the same display units as values, before any logarithm."""
    limits = []
    for row, (v, e) in enumerate(zip(values, errors), 1):
        if e < 0:
            raise ValueError(f"столбец {column!r}, отсчёт {row} — отрицательная полуширина интервала")
        value, error = Decimal(str(v)), Decimal(str(e))
        lower, upper = float(value - error), float(value + error)
        if not math.isfinite(lower) or not math.isfinite(upper) or (e and not lower < v < upper):
            raise ValueError(f"столбец {column!r}, отсчёт {row} — переполнение или потеря точности интервала")
        limits.append((lower, upper))
    return limits


def dead_times(xs, upper, lower):
    """Dead time by outgoing channel. State at X is the new level held until the next sample."""
    result = ([], [])
    active = last = None
    for t, high, low in zip(xs, upper, lower):
        if high not in (0, 1) or low not in (0, 1):
            raise ValueError(f"при X = {t} ожидаются только логические уровни 0 и 1")
        if high and low:
            raise ValueError(f"обе команды активны при X = {t}")
        now = 0 if high else 1 if low else None
        if now == active:
            continue
        if active is not None:
            last = (active, t)
        if now is not None:
            if last and last[0] != now:
                result[last[0]].append(float(Decimal(str(t)) - Decimal(str(last[1]))))
            last = None
        active = now
    if not any(result):
        raise ValueError("в окне нет завершённых переходов между командами")
    return result


def command_check(xs, panels, args):
    """Check only the supplied digital commands, without extrapolating beyond the time window."""
    limit = args.min_dead_time
    if not args.dead_time:
        if limit is not None:
            raise ValueError("для --min-dead-time укажи пару через --dead-time")
        return []
    if limit is not None and (not math.isfinite(limit) or limit < 0):
        raise ValueError("минимальная пауза должна быть конечной и неотрицательной")
    unit = args.xlabel.rpartition(",")[2].strip()
    if args.log_x or unit not in UNITS or UNITS[unit][0] != "s":
        raise ValueError("для контроля пауз нужна линейная ось времени с единицей")
    check_axis(args.xlabel, [Trace(args.x, args.xlabel, args.xfactor)], False, True)
    if args.dead_time[0] == args.dead_time[1]:
        raise ValueError("нужны два разных столбца команд")
    channels = []
    for name in args.dead_time:
        matches = [(p, trace, ys) for p in panels for trace, ys in zip(p.traces, p.values)
                   if trace.column == name]
        if len(matches) != 1:
            raise ValueError(f"выведи ровно один ряд команд {name!r}")
        p, trace, ys = matches[0]
        if p.kind != "steps" or p.logarithmic or trace.component != "value" or trace.factor != 1:
            raise ValueError(f"для команд {name!r} нужны steps и исходные логические значения без пересчёта")
        channels.append(ys)
    times = dead_times(xs, *channels)
    summary = []
    for i, delays in enumerate(times):
        pair = f"{args.dead_time[i]} → {args.dead_time[1-i]}"
        if not delays:
            if limit is not None:
                raise ValueError(f"{pair} — нет завершённых переходов для контроля минимальной паузы")
            summary.append(f"{pair} — нет завершённых переходов")
        else:
            if limit is not None and min(delays) < limit:
                raise ValueError(f"{pair} — пауза {min(delays):.12g} {unit} меньше заданных {limit:g} {unit}")
            summary.append(f"{pair} — пауз {len(delays)}, от {min(delays):.12g} до {max(delays):.12g} {unit}")
    return summary


def graph_points(xs, ys, steps):
    """For digital samples hold the previous level until the new sample arrives."""
    for i, (x, y) in enumerate(zip(xs, ys)):
        if steps and i:
            yield x, ys[i - 1]
        yield x, y


def visible_runs(xs, ys, earlier, steps):
    """Suppress only exactly shared segments on the same sampling grid (Р 50-77-88, 3.8)."""
    if not earlier:
        yield graph_points(xs, ys, steps)
        return
    paths = [graph_points(xs, series, steps) for series in [ys, *earlier]]
    paired = zip(*paths)
    previous = next(paired)
    run = []
    for current in paired:
        if any((a == previous[0] and b == current[0]) or (b == previous[0] and a == current[0])
               for a, b in zip(previous[1:], current[1:])):
            if run:
                yield run
                run = []
        else:
            if not run:
                run.append(previous[0])
            run.append(current[0])
        previous = current
    if run:
        yield run


def free_segments(start, end, covered):
    """Yield portions of a grid line not occupied by a coincident curve."""
    for a, b in sorted(covered):
        if a > start:
            yield start, a
        start = max(start, b)
    if start < end:
        yield start, end


def legend(fig, panel, x, y, available):
    # Entirely coincident traces share one key and one curve.
    names = {}
    for i, (trace, values) in enumerate(zip(panel.traces, panel.values)):
        index = panel.values.index(values)
        if panel.intervals.get(index) != panel.intervals.get(i):
            raise ValueError(f"совпадающие значения с разными интервалами — {trace.column!r}. Разнеси по панелям")
        names.setdefault(index, []).append(trace.label)
    labels = [", ".join(group) for group in names.values()]
    widths = [fig.length(label, 3.5) for label in labels]
    total = sum(widths) + 18 * len(widths) + 7 * (len(widths) - 1)
    if total > available:
        raise ValueError(f"сократи легенду «{panel.label}» или увеличь ширину рисунка")
    x -= total / 2
    for i, label, width in zip(names, labels, widths):
        if panel.kind == "points":
            if i in panel.intervals:
                fig.whisker(x + 7, y - 2.7, y + 2.7)
            fig.marker(x + 7, y, i)
        else:
            fig.path([(x, y), (x + 15, y)], panel.stroke, DASHES[i])
        fig.label(x + 18 + width / 2, y, label, 3.5)
        x += 25 + width
    return names.keys()


def panel_axes(fig, panel, xaxis, left, top, right, bottom, xunit, xs, xx, grid=True):
    """Marks and numerals are outside the field. Arrows continue past both scales."""
    yaxis = panel.axis
    xminor, yminor = minor_ticks(xaxis, right - left), minor_ticks(yaxis, bottom - top)
    # Omit the underlying grid even in the spaces of a dashed waveform.
    vertical = {t: [] for t in xaxis.major + xminor}
    horizontal = {t: [] for t in yaxis.major + yminor}

    def y_mm(value):
        return bottom - yaxis.position(value) * (bottom - top)

    if panel.kind != "points":
        for values in panel.values:
            for i, (a, b) in enumerate(zip(values, values[1:]), 1):
                if a in horizontal and (panel.kind == "steps" or a == b):
                    horizontal[a].append((xx[i-1], xx[i]))
                if panel.kind == "steps" and a != b and xs[i] in vertical:
                    vertical[xs[i]].append(tuple(sorted([y_mm(a), y_mm(b)])))
    else:
        # Keep a coincident axis or grid line from swallowing the interval and caps.
        for i, limits in panel.intervals.items():
            for tx, x, y, (lo, hi) in zip(xs, xx, panel.values[i], limits):
                if tx in vertical:
                    vertical[tx].append((y_mm(hi) - .8, y_mm(lo) + .8))
                for centre in (lo, hi, y):
                    if centre in horizontal:
                        horizontal[centre].append((x - 2.1, x + 2.1))
    for tick, covered in vertical.items():
        x = left + xaxis.position(tick) * (right - left)
        main = tick == xaxis.major[0]
        width = .5 if main else .2 if tick in xminor else .24
        for a, b in free_segments(top - 5 if main else top, bottom, covered):
            if main or grid:
                fig.line(x, a, x, b, width)
        if tick in xminor:
            fig.line(x, bottom, x, bottom + 1, .2)
        else:
            fig.line(x, bottom, x, bottom + 1.8, .3)
            fig.tick(tick, x, bottom + 5.3, xunit)
    for tick, covered in horizontal.items():
        y = y_mm(tick)
        main = tick == yaxis.major[0]
        width = .5 if main else .2 if tick in yminor else .32 if tick == 0 else .24
        for a, b in free_segments(left, right + 5 if main else right, covered):
            if main or grid:
                fig.line(a, y, b, y, width)
        if tick in yminor:
            fig.line(left - 1, y, left, y, .2)
    previous = math.inf
    for tick in yaxis.major:
        y = bottom - yaxis.position(tick) * (bottom - top)
        if previous - y < 5:
            raise ValueError("увеличь высоту панели, отметки по Y расположены слишком плотно")
        previous = y
        fig.line(left - 1.8, y, left, y, .3)
        if tick == 0 and yaxis.major[0] == 0 and xaxis.major[0] == 0:
            continue  # Both scales share one origin.
        width = fig.tick(tick, suffix=panel.suffix)
        fig.tick(tick, left - 3.6 - width / 2, y, panel.suffix)
    fig.path([(right + 5.8, bottom), (right + 2.6, bottom - .62), (right + 2.6, bottom + .62)], 0, fill=True)
    fig.path([(left, top - 5.8), (left - .62, top - 2.6), (left + .62, top - 2.6)], 0, fill=True)


def readability(panel, series, xx, height):
    """Report likely print ambiguity, using physical distances in the finished figure."""
    warnings = []
    if panel.kind == "steps":
        for i in series:
            ys = panel.values[i]
            changes = [xx[k] for k in range(1, len(ys)) if ys[k] != ys[k-1]]
            if any(b - a <= panel.stroke for a, b in zip(changes, changes[1:])):
                warnings.append(f"«{panel.traces[i].label}» — расстояние между фронтами не больше толщины линии")
    elif panel.kind == "points":
        def level(y):
            return height * panel.axis.position(y)
        cells = {}
        crowded = short = False
        for i in series:
            for k, (x, v) in enumerate(zip(xx, panel.values[i])):
                y = level(v)
                if i in panel.intervals:
                    lo, hi = panel.intervals[i][k]
                    if lo != hi and min(y - level(lo), level(hi) - y) < 1.5:
                        short = True
                if crowded:
                    continue
                a, b = math.floor(x / 2.6), math.floor(y / 2.6)
                crowded = any(math.hypot(x - u, y - w) < 2.6
                              for m in range(a-1, a+2) for n in range(b-1, b+2)
                              for u, w in cells.get((m, n), ()))
                cells.setdefault((a, b), []).append((x, y))
        if crowded:
            warnings.append(f"«{panel.label}» — расстояние между центрами маркеров меньше 2,6 мм")
        if short:
            warnings.append(f"«{panel.label}» — граница интервала ближе 1,5 мм к центру маркера")
    return warnings


def render(xs, panels, args, font=None):
    total_h = (args.height + 27) * len(panels) + 11 + (11 if args.caption else 0)
    if args.a4 and (total_h > 267 or args.width > 185):
        raise ValueError("рисунок не помещается на А4 с полями. Уменьши --width или --height")
    ox, oy = ((20 + (185 - args.width) / 2, (297 - total_h) / 2) if args.a4 else (0, 0))
    draft = getattr(args, "draft", False)
    fig = Figure(210 if args.a4 else args.width, 297 if args.a4 else total_h,
                 font or font_path(args.font, draft=draft), draft=draft)
    if args.caption:
        fig.pdf.setTitle(args.caption)
        fig.svg.append(f"<title>{escape(args.caption)}</title>")
    xlabel, xunit = axis_title(args.xlabel)
    side = max(fig.length(p.label, 3.5) if p.symbol else 3.5 for p in panels)
    min_left = ox + 9.5 + side + max(fig.tick(t, suffix=p.suffix) for p in panels for t in p.axis.major)
    # Choose the finest readable scale without rotating, dropping or truncating tick labels.
    for target in range(8, 1, -1):
        xa = (manual_scale(args.x_ticks, xs[0], xs[-1], args.log_x) if args.x_ticks
              else scale(xs[0], xs[-1], args.log_x, target=target))
        widths = [fig.tick(t, suffix=xunit) for t in xa.major]
        left = max(min_left, ox + widths[0] / 2 + 2)
        right = ox + args.width - max(8, widths[-1] / 2 + 2)
        offsets = [(right - left) * xa.position(t) for t in xa.major]
        if all(b - a >= 2 + (u + v) / 2 for a, b, u, v in
               zip(offsets, offsets[1:], widths, widths[1:])):
            break
    else:
        raise ValueError("значения X перекрываются. Увеличь ширину или измени единицы")
    if right - left < 65:
        raise ValueError("слишком узкое поле построения. Увеличь --width или измени единицы")
    xx = [left + xa.position(x) * (right - left) for x in xs]
    for j, panel in enumerate(panels):
        top = oy + 16 + j * (args.height + 27)
        bottom = top + args.height
        if not panel.symbol and fig.length(panel.label, 3.5) > args.height:
            raise ValueError("сократи подпись Y или увеличь высоту панели")
        fig.svg.append(f'<g id="legend-{j+1}">')
        unique = legend(fig, panel, ox + args.width / 2, top - 11, args.width - 6)
        fig.svg.append(f'</g><g id="axes-{j+1}">')
        # A short symbol stays horizontal. A full quantity name follows the Y axis.
        fig.label(ox + 2.75 + side / 2, (top + bottom) / 2, panel.label, 3.5, vertical=not panel.symbol)
        panel_axes(fig, panel, xa, left, top, right, bottom, xunit, xs, xx, not args.no_grid)
        fig.svg.append('</g>')
        warnings = readability(panel, unique, xx, args.height)
        if warnings and args.strict_readability:
            raise ValueError(". ".join(warnings) + ". Увеличь поле или раздели данные")
        for warning in warnings:
            print("Проверь печать.", warning, file=sys.stderr)
        for i in unique:
            ys = panel.values[i]
            fig.svg.append(f'<g id="curve-{j+1}-{i+1}"><title>{escape(panel.traces[i].label)}</title>')
            if panel.kind == "points":
                if i in panel.intervals:
                    fig.svg.append(f'<g id="intervals-{j+1}-{i+1}">')
                    for x, (lo, hi) in zip(xx, panel.intervals[i]):
                        fig.whisker(x, bottom - args.height * panel.axis.position(hi),
                                    bottom - args.height * panel.axis.position(lo))
                    fig.svg.append('</g>')
                for x, y in zip(xx, ys):
                    fig.marker(x, bottom - args.height * panel.axis.position(y), i)
            else:
                for run in visible_runs(xx, ys, panel.values[:i], panel.kind == "steps"):
                    points = ((x, bottom - args.height * panel.axis.position(y)) for x, y in run)
                    fig.path(points, panel.stroke, DASHES[i])
            fig.svg.append('</g>')
    if fig.length(xlabel, 3.5) > right - left:
        raise ValueError("сократи подпись X или увеличь ширину рисунка")
    fig.label((left + right) / 2, bottom + 14, xlabel, 3.5)
    if args.caption:
        if fig.length(args.caption, 3.5) > args.width - 6:
            raise ValueError("сократи подпись под рисунком или увеличь ширину")
        fig.label(ox + args.width / 2, bottom + 25, args.caption, 3.5)
    return fig.finish()


def plot(args):
    targets = [Path(str(args.prefix) + ext) for ext in (".pdf", ".svg")]
    for path in targets:
        if path.exists():
            raise ValueError(f"файл уже существует — {path}. Выбери другой префикс")
    if not (100 <= args.width <= 1000 and 50 <= args.height <= 500):
        raise ValueError("ширина рисунка 100–1000 мм, высота поля панели 50–500 мм")
    if args.stroke is not None and not .35 <= args.stroke <= 1.4:
        raise ValueError("толщина кривой должна быть в диапазоне 0,35–1,4 мм")
    if bool(args.y2) != bool(args.y2label):
        raise ValueError("для второй панели укажи вместе --y2 и --y2label")
    if not args.y2 and (args.y2_symbol or args.y2_ticks or args.y2_error or args.log_y2 or args.kind2 or args.component2 != "value" or args.y2factor != 1):
        raise ValueError("параметры второй панели заданы без --y2")
    for factor in (args.xfactor, args.yfactor, args.y2factor):
        if not math.isfinite(factor) or factor <= 0:
            raise ValueError("масштабный множитель должен быть конечным положительным числом")
    specs = [(args.y, args.ylabel, args.yfactor, args.kind, args.log_y, args.component)]
    if args.y2:
        specs.append((args.y2, args.y2label, args.y2factor, args.kind2 or args.kind,
                      args.log_y2, args.component2))
    all_traces = [Trace(args.x, args.xlabel, args.xfactor)]
    check_axis(args.xlabel, all_traces, args.log_x, args.check_units)
    panels = []
    uncertainty = []
    for cols, label, factor, kind, logarithmic, component in specs:
        cols = [(c, name.strip()) for c, name in cols]
        if len(cols) > len(DASHES):
            raise ValueError("размести на одной панели не более четырёх кривых")
        if any(len({s[i] for s in cols}) != len(cols) for i in [0, 1]):
            raise ValueError("на одной панели повторяются столбцы или названия серий")
        traces = [Trace(col, name, factor, component) for col, name in cols]
        if component == "db" and "," not in label and label.strip():
            label = label.strip() + ", дБ"
        check_axis(label, traces, logarithmic, args.check_units)
        all_traces.extend(traces)
        errors = args.y2_error if panels else args.y_error
        if errors and (kind != "points" or component != "value"):
            raise ValueError("интервалы допускаются только для чисел с режимом points на соответствующей панели")
        columns = [t.column for t in traces]
        indices = set()
        for series, column in errors:
            if series not in columns or series in indices:
                raise ValueError(f"неизвестный или повторный ряд для интервалов — {series!r}")
            if column == args.x or column in columns:
                raise ValueError(f"задай отдельный столбец для полуширины интервала {series!r}")
            indices.add(series)
            error = Trace(column, series, factor)
            check_axis(label, [error], logarithmic, args.check_units)
            uncertainty.append((len(panels), columns.index(series), error))
        stroke = args.stroke or (1.0 if len(traces) == 1 else .65)
        label, suffix = axis_title(label, component == "phase" and factor == 1)
        symbol = (args.y2_symbol if panels else args.y_symbol) or len(label.split(",")[0].strip()) == 1
        panels.append(Panel(traces, label, kind, logarithmic, [], None, stroke, symbol, suffix))
    sep = {"tab": "\t", "comma": ",", "semicolon": ";"}.get(args.delimiter)
    xs, *all_ys = read_table(args.input, all_traces + [entry[2] for entry in uncertainty], args.encoding, sep)
    for panel in panels:
        n = len(panel.traces)
        panel.values, all_ys = all_ys[:n], all_ys[n:]
    for (j, i, trace), errors in zip(uncertainty, all_ys):
        panel = panels[j]
        panel.intervals[i] = error_intervals(panel.values[i], errors, trace.column)
    timing = command_check(xs, panels, args)
    for panel, bounds in zip(panels, (args.y_ticks, args.y2_ticks)):
        lo, hi = min(map(min, panel.values)), max(map(max, panel.values))
        for limits in panel.intervals.values():
            lo, hi = min(lo, min(a for a, _ in limits)), max(hi, max(b for _, b in limits))
        if bounds:
            panel.axis = manual_scale(bounds, lo, hi, panel.logarithmic)
            continue
        for target in range(min(7, int(args.height / 10)), 1, -1):
            axis = scale(lo, hi, panel.logarithmic, pad=True, target=target)
            positions = [axis.position(t) * args.height for t in axis.major]
            if min(b - a for a, b in zip(positions, positions[1:])) >= 5.1:
                break
        panel.axis = axis
    font = font_path(args.font, draft=getattr(args, "draft", False))
    files = render(xs, panels, args, font)
    for target, content in zip(targets, files):
        with target.open("xb") as f:
            f.write(content)
    print(f"Отсчётов {len(xs)}. Шрифт {font.name}. Панелей {len(panels)}.")
    for trace, values in zip(all_traces, [xs] + [v for panel in panels for v in panel.values]):
        print(f"{trace.column} ({trace.component}) × {trace.factor:g} — {min(values):.9g} … {max(values):.9g}")
    for (_, _, trace), errors in zip(uncertainty, all_ys):
        print(f"Полуширина для {trace.label} по {trace.column} × {trace.factor:g} — {min(errors):.9g} … {max(errors):.9g}")
    for line in timing:
        print(line)
    print(*targets, sep="\n")


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", type=Path, help="таблица с заголовками")
    p.add_argument("prefix", type=Path, help="путь без расширения для пары .pdf и .svg")
    p.add_argument("--encoding", help="кодировка входного файла")
    p.add_argument("--delimiter", choices=["tab", "comma", "semicolon"])
    p.add_argument("--x", required=True, help="столбец общего аргумента")
    p.add_argument("--xlabel", required=True, help="обозначение и единица X, например «t, мкс»")
    p.add_argument("--xfactor", type=float, default=1, help="множитель чисел X для смены единицы")
    p.add_argument("--log-x", action="store_true", help="логарифмическая шкала X")
    p.add_argument("--x-ticks", type=float, nargs=3, metavar=("MIN", "MAX", "STEP"),
                   help="границы и шаг линейной шкалы X после пересчёта единиц")
    p.add_argument("--dead-time", nargs=2, metavar=("HIGH", "LOW"),
                   help="измерить паузы между двумя активными единицей двоичными командами в режиме steps")
    p.add_argument("--min-dead-time", type=float, metavar="T",
                   help="проверить нижнюю границу пауз в обоих направлениях в единицах оси X")
    p.add_argument("--check-units", action="store_true", help="проверить единицы в заголовках и множители осей")
    p.add_argument("--strict-readability", action="store_true",
                   help="остановиться при слишком близких маркерах, границах интервалов или фронтах")
    for i in ["", "2"]:
        g = p.add_argument_group(f"Панель {i or 1}")
        g.add_argument("--y"+i, required=not i, action="append", nargs=2, metavar=("COLUMN", "LABEL"),
                       help="столбец и подпись в легенде, можно повторить до 4 раз")
        g.add_argument("--y"+i+"label", required=not i, help="обозначение и единица Y")
        g.add_argument("--y"+i+"-error", action="append", default=[], nargs=2, metavar=("COLUMN", "DELTA"),
                       help="столбец значений и столбец неотрицательных полуширин в тех же единицах для points")
        g.add_argument("--y"+i+"-symbol", action="store_true", help="расположить формулу Y горизонтально")
        g.add_argument("--y"+i+"factor", type=float, default=1, help="множитель чисел Y")
        g.add_argument("--log-y"+i, action="store_true", help="логарифмическая шкала Y")
        g.add_argument("--y"+i+"-ticks", type=float, nargs=3, metavar=("MIN", "MAX", "STEP"),
                       help="границы и шаг линейной шкалы Y после пересчёта единиц")
        g.add_argument("--kind"+i, choices=["line", "points", "steps"], default=None if i else "line")
        g.add_argument("--component"+i, choices=["value", "db", "phase"], default="value",
                       help="число либо часть пары LTspice (модуль dB, фаза°)")
    p.add_argument("--caption", help="подпись под рисунком, включая его номер при необходимости")
    p.add_argument("--font", type=Path, help="проектный чертёжный TTF вместо GOST")
    p.add_argument("--draft", action="store_true", help="черновик с доступным системным или заданным шрифтом")
    p.add_argument("--width", type=float, default=170., help="ширина рисунка в мм, по умолчанию 170")
    p.add_argument("--height", type=float, default=70., help="высота поля каждой панели в мм, по умолчанию 70")
    p.add_argument("--stroke", type=float, help="толщина кривых в мм для плотных графиков")
    p.add_argument("--no-grid", action="store_true", help="показать деления на осях без координатной сетки")
    p.add_argument("--a4", action="store_true", help="поместить рисунок на вертикальный А4 без штампа")
    return p


if __name__ == "__main__":
    cli = parser()
    try:
        plot(cli.parse_args())
    except ImportError:
        cli.error("для отрисовки нужны reportlab, fontTools и для выпуска PyMuPDF")
    except (ValueError, LookupError, OSError, csv.Error, ArithmeticError) as error:
        cli.error(str(error))
