"""Engineering checks against selected tables of GOST R 53429. No release decision."""
import argparse
from decimal import Decimal
import json
from pathlib import Path
import re
import sys

import printed

STANDARD = "ГОСТ Р 53429-2009"
# Dimensions in integral micrometres. The slot is class minus one.
# Tables 2, 4, 5 and 6. The row selection depends on the layer, not just class.
WIDTH = (750, 450, 250, 150, 100, 75, 50)
RING = (300, 200, 100, 50, 25, 20, 15)
HOLE = ((200, 150, 80, 50, 50, 30, 30),
        (250, 200, 100, 80, 80, 50, 50),
        (300, 250, 150, 100, 100, 80, 80))
PAD = {"outer": ((350, 250, 150, 100, 50, 30, 20),
                 (400, 300, 200, 150, 80, 50, 30),
                 (450, 350, 250, 200, 150, 100, 80)),
       "inner": ((400, 300, 200, 150, 100, 80, 50),
                 (450, 350, 250, 200, 150, 100, 80),
                 (500, 400, 300, 250, 200, 150, 100))}
POSITION = {"outer": (200, 100, 50, 30, 20, 10, 5),
            "inner": (300, 150, 100, 80, 50, 20, 10)}

# Tables 7–9. The lower limit is included only in the first interval.
# Each value applies up to AND INCLUDING the associated upper bound.
# A dash in the source is None, never 0 or a value from a neighbouring row.
SURFACE = (50, 75, 100, 200, 300, 400, 700, 1200, 2000, 3500, 5000, 7500, 10000, 15000)
BETWEEN = (50, 75, 100, 200, 300, 400, 500, 750, 1500, 2500)
TABLES = {
    7: {"glass": (10, 15, 25, 50, 150, 200, 350, 500, 650),
        "paper": (None, None, None, None, 75, 150, 250, 350, 500)},
    8: {"normal": (None, None, None, 30, 100, 150, 300, 400, 500, 660, 1000, 1300, 1800),
        "humid": (None, None, None, 20, 50, 100, 230, 300, 360, 500, 650, 830, 1160),
        "53600Pa": (None, None, None, 25, 80, 110, 160, 200, 250, 330, 500, 560, 650),
        "666Pa": (None, None, None, 20, 30, 58, 80, 100, 110, 150, 200, 230, 300)},
    9: {"normal": (10, 15, 25, 50, 150, 300, 400, 600, 830, 1160, 1500, 2000, 2300),
        "humid": (6, 9, 15, 30, 100, 200, 300, 360, 430, 600, 830, 1160, 1600),
        "53600Pa": (8, 12, 20, 40, 110, 160, 200, 300, 400, 560, 660, 1000, 1160),
        "666Pa": (5, 8, 10, 30, 50, 80, 100, 130, 160, 210, 250, 300, 330)}
}
LAYERS = {"outer": "наружный слой", "inner": "внутренний слой МПП",
          "adjacent": "соседние слои"}
MATERIALS = {"paper": "целлюлозная бумага", "glass": "стеклоткань", "lavsan": "лавсан"}
ENVIRONMENTS = {"normal": "нормальные условия", "53600Pa": "53 600 Па", "666Pa": "666 Па",
                "humid": "(98 ± 2) % при (40 ± 2) °C", "between": "межслойный диэлектрик"}
STATES = {"within": "в пределах выбранной проверки", "outside": "есть расхождение",
          "unresolved": "нет основания для численного вывода"}
CAUTION = ("Применимость редакции устанавливает разработчик. Проверены только указанные параметры. "
           "Отдельно проверь изоляцию, пути утечки и зазоры, импульсные воздействия, технологию и нагрев. "
           "Результат не разрешает изготовление или включение.")


def exact(value, label, ceiling=1000000):
    """No binary float rounding across table boundaries or hidden truncation."""
    if type(value) not in (str, int, float, Decimal):
        raise ValueError(f"{label}. Нужна положительная величина")
    text = str(value).replace(",", ".")
    if len(text) > 24 or not re.fullmatch(r"[0-9]+(?:[.][0-9]{1,6})?", text):
        raise ValueError(f"{label}. Укажи число не более чем с шестью знаками после запятой")
    number = Decimal(text)
    if not 0 < number <= ceiling:
        raise ValueError(f"{label}. Значение вне расчётного диапазона")
    return number


def slot(accuracy):
    if type(accuracy) is not int or not 1 <= accuracy <= 7:
        raise ValueError("Класс точности должен быть целым числом от 1 до 7")
    return accuracy - 1


def mm(um):
    return float(Decimal(um) / 1000)


def decimals(number):
    return format(Decimal(str(number)).normalize(), "f").replace(".", ",")


def require(value, allowed, label):
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(f"{label}. Допустимы " + ", ".join(allowed))
    return value


def voltage(*, layer, material, environment, gap_mm, working_v):
    """One working-voltage comparison, not dielectric coordination."""
    require(layer, ("outer", "adjacent"), "Расположение")
    require(material, MATERIALS, "Основа")
    gap = 1000 * exact(gap_mm, "Гарантированное расстояние")
    voltage = exact(working_v, "Рабочее напряжение")
    if layer == "adjacent":
        require(material, TABLES[7], "Основа для табл. 7")
        require(environment, ("between",), "В табл. 7 нет граф по внешней среде")
        table, column, bounds = 7, material, BETWEEN
    else:
        table = 8 if material == "paper" else 9
        column = require(environment, TABLES[table], "Условия для наружного слоя")
        bounds = SURFACE
    row = None
    if bounds[0] <= gap <= bounds[-1]:
        row = next(i for i, upper in enumerate(bounds[1:]) if gap <= upper)
    values = TABLES[table][column]
    limit = values[row] if row is not None else None
    status, note = "unresolved", "Расстояние вне приведённых интервалов. Экстраполяция исключена."
    if row is not None:
        note = "В выбранной ячейке прочерк. Численный предел не задан."
    if limit is not None:
        status = "within" if voltage <= limit else "outside"
        note = ("Рабочее напряжение совпадает с пределом. Запаса по таблице нет." if voltage == limit
                else "Учти допуски и наибольшее рабочее напряжение." if voltage < limit
                else "Рабочее напряжение больше предела для заданного расстояния и условий.")
    return dict(status=status, table=table, gap_mm=mm(gap), working_v=float(voltage),
                limit_v=limit, margin_v=float(limit-voltage) if limit is not None else None,
                interval_mm=[mm(bounds[row]), mm(bounds[row+1])] if row is not None else None,
                include_lower=(row == 0) if row is not None else None,
                conditions=" · ".join([LAYERS[layer], MATERIALS[material], ENVIRONMENTS[environment]]),
                refs={7:["PC-LayerVoltage","PC-Dielectric"], 8:["PC-SurfaceVoltage","PC-PaperVolts"],
                      9:["PC-SurfaceVoltage","PC-GlassVolts"]}[table], note=note)

def dimensions(*, accuracy, layer, width_mm, height_mm):
    """Board extents and nominal minima. Class is a given, not inferred."""
    j = slot(accuracy)
    require(layer, POSITION, "Расположение проводящего рисунка")
    sides = [exact(v, "Сторона платы") for v in (width_mm, height_mm)]
    longest = max(sides)
    band = 0 if longest <= 180 else 1 if longest <= 360 else 2
    steps = [Decimal("2.5") if x <= 100 else Decimal("5") if x <= 350 else Decimal("10")
             for x in sides]
    matched = [x % s == 0 for x, s in zip(sides, steps)]
    return dict(status="within" if all(matched) else "outside", sides_mm=list(map(float, sides)),
                steps_mm=list(map(float, steps)), multiple=matched, accuracy=accuracy,
                layer=layer, min_trace_mm=mm(WIDTH[j]), min_spacing_mm=mm(WIDTH[j]),
                min_guaranteed_ring_mm=mm(RING[j]), hole_position_diametral_mm=mm(HOLE[band][j]),
                pad_position_diametral_mm=mm(PAD[layer][band][j]),
                trace_position_diametral_mm=mm(POSITION[layer][j]),
                refs=["PC-Outline","PC-Shape","PC-Conductor","PC-Ring","PC-AxesBands",
                      "PC-CentersTable","PC-TraceTable"],
                note="Сравнена кратность габаритов. Размеры проводников и позиционные допуски приведены для сверки.")


def corridor(*, accuracy, layer, diameter1_mm, diameter2_mm, tracks, trace_mm,
             spacing_mm, centres_mm):
    """Formula 10. Only a nominal corridor with equal track widths and clearances."""
    j = slot(accuracy)
    require(layer, POSITION, "Слой трассировки")
    if type(tracks) is not int or not 1 <= tracks <= 10000:
        raise ValueError("Нужно целое число проводников от 1 до 10 000")
    d1, d2, trace, spacing, centres = (exact(x, name) * 1000 for x, name in (
        (diameter1_mm, "D1"), (diameter2_mm, "D2"), (trace_mm, "Ширина проводника"),
        (spacing_mm, "Интервал"), (centres_mm, "Межцентровое расстояние")))
    tolerance = POSITION[layer][j]
    minimum = (d1+d2)/2 + tracks*trace + (tracks+1)*spacing + tolerance
    reasons = []
    if trace < WIDTH[j]:
        reasons.append("Ширина проводника ниже минимума по табл. 2.")
    if spacing < WIDTH[j]:
        reasons.append("Интервал меньше минимума по табл. 2.")
    if centres < minimum:
        reasons.append("Расстояние между центрами меньше расчётного по формуле 10.")
    return dict(status="outside" if reasons else "within", accuracy=accuracy, layer=layer,
                tracks=tracks, centres_mm=mm(centres), min_centres_mm=mm(minimum),
                trace_mm=mm(trace), spacing_mm=mm(spacing), diameter1_mm=mm(d1), diameter2_mm=mm(d2),
                min_trace_mm=mm(WIDTH[j]), min_spacing_mm=mm(WIDTH[j]), t1_mm=mm(tolerance),
                margin_mm=mm(centres-minimum), reasons=reasons,
                refs=["PC-Corridor","PC-Conductor","PC-TraceTable"],
                note=" ".join(reasons) or "Сверь форму площадок и трассу в САПР с учётом допусков.")


CHECKS = {"dimensions": dimensions, "corridor": corridor, "voltage": voltage}


def interactive_data():
    """Supply the same integer tables to the offline viewer."""
    return dict(standard=STANDARD, width=WIDTH, ring=RING, hole=HOLE, pad=PAD,
                position=POSITION, surface=SURFACE, between=BETWEEN, tables=TABLES,
                layers=LAYERS, materials=MATERIALS, environments=ENVIRONMENTS, caution=CAUTION)


def unique(items):
    values = {}
    for key, value in items:
        if key in values:
            raise ValueError(f"Дублируется поле {key}")
        values[key] = value
    return values


def read(path):
    def invalid(_):
        raise ValueError("Недопустимое число")
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique,
                      parse_float=Decimal, parse_constant=invalid)


def audit(spec):
    if (not isinstance(spec, dict) or set(spec) != {"standard", "checks"}
            or spec["standard"] != STANDARD or not isinstance(spec["checks"], list)
            or not 1 <= len(spec["checks"]) <= 500):
        raise ValueError("Нужны точное обозначение редакции и от одной до 500 проверок")
    cards = printed.database()
    items, used, refs = [], set(), {}
    for row in spec["checks"]:
        if (not isinstance(row, dict) or set(row) != {"id", "kind", "values"}
                or not isinstance(row["values"], dict) or not isinstance(row["id"], str)
                or not re.fullmatch(r"[a-zA-Zа-яА-ЯёЁ0-9][a-zA-Zа-яА-ЯёЁ0-9._-]{0,62}", row["id"])
                or row["id"] in used):
            raise ValueError("Нужны уникальный id, вид проверки и набор параметров")
        used.add(row["id"])
        kind = require(row["kind"], CHECKS, "Вид проверки")
        try:
            result = CHECKS[kind](**row["values"])
        except TypeError as exc:
            raise ValueError(f"{row['id']}. Проверь состав полей {kind}") from exc
        for key in result["refs"]:
            card = cards[key]
            if card["standard"] != STANDARD:
                raise ValueError("Сверь редакцию источника " + key)
            refs[key] = {k:card[k] for k in ("clause", "print_pages", "page_sources")}
        items.append(dict(id=row["id"], kind=kind, **result))
    counts = {state:sum(x["status"]==state for x in items) for state in STATES}
    return dict(standard=STANDARD, checks=items, counts=counts, sources=refs, caution=CAUTION)


def report(data):
    yield "# Печатные платы · " + data["standard"]
    yield ""
    yield data["caution"]
    fmt = decimals
    for r in data["checks"]:
        yield ""
        yield f"## {r['id']} · {STATES[r['status']]}"
        yield ""
        if r["kind"] == "voltage":
            yield r["conditions"] + "."
            yield (f"Гарантированное расстояние {fmt(r['gap_mm'])} мм. Рабочее напряжение "
                   f"{fmt(r['working_v'])} В. Таблица {r['table']}.")
            if r["interval_mm"]:
                a, b = map(fmt, r["interval_mm"])
                yield ("Диапазон " + ("[" if r["include_lower"] else "(") + a + " … " + b + "] мм.")
            if r["limit_v"] is not None:
                yield f"Предел {r['limit_v']} В. Разность предела и рабочего напряжения {fmt(r['margin_v'])} В."
        else:
            yield f"Класс {r['accuracy']}, {LAYERS[r['layer']]}. Минимум проводника и интервала {fmt(r['min_trace_mm'])} мм."
            if r["kind"] == "dimensions":
                for side, step, match in zip(r["sides_mm"], r["steps_mm"], r["multiple"]):
                    yield f"Сторона {fmt(side)} мм. Шаг {fmt(step)} мм. " + ("Кратна." if match else "Проверь кратность.")
                yield f"Гарантийный поясок от {fmt(r['min_guaranteed_ring_mm'])} мм."
                yield ("Позиционные допуски в диаметральном выражении. Ось отверстия "
                       f"{fmt(r['hole_position_diametral_mm'])} мм, центр площадки "
                       f"{fmt(r['pad_position_diametral_mm'])} мм, проводник "
                       f"{fmt(r['trace_position_diametral_mm'])} мм.")
            if r["kind"] == "corridor":
                yield (f"L = ({fmt(r['diameter1_mm'])} + {fmt(r['diameter2_mm'])}) / 2 + "
                       f"{r['tracks']} × {fmt(r['trace_mm'])} + {r['tracks']+1} × {fmt(r['spacing_mm'])} + "
                       f"{fmt(r['t1_mm'])} = {fmt(r['min_centres_mm'])} мм.")
                yield f"По проекту {fmt(r['centres_mm'])} мм. Разность {fmt(r['margin_mm'])} мм."
        yield r["note"]
        yield ""
        yield " · ".join(f"{key} ({data['sources'][key]['clause']}, с. {data['sources'][key]['print_pages']})"
                         for key in r["refs"])


def main(argv=None):
    cli = argparse.ArgumentParser(description="Сверить параметры печатной платы с выбранными таблицами ГОСТ Р 53429-2009.")
    cli.add_argument("input", type=Path)
    cli.add_argument("--json", action="store_true")
    args = cli.parse_args(argv)
    try:
        data = audit(read(args.input))
    except (OSError, KeyError, ValueError, RecursionError, ArithmeticError) as err:
        cli.error(str(err))
    print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
          if args.json else "\n".join(report(data)))
    return int(any(c["status"] != "within" for c in data["checks"]))


if __name__ == "__main__":
    sys.exit(main())
