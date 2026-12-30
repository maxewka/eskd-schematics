"""Audit an annotated single-sheet SVG against KiCad board, XML or pin CSV.
All dimensions are in the root SVG user space. No electrical inference from artwork.
"""
import argparse
import csv
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

from inventory import parse, children, props
from netdiff import snapshot
from padnets import PadNetError, net_name, net_table


def add(pins, ref, number, name, same_ok=False):
    key = (ref, number)
    if not ref or not number or not name:
        raise ValueError(f"Не заполнены позиция, контакт или цепь {key}")
    if key in pins and not (same_ok and pins[key] == name):
        raise ValueError(f"Повтор или конфликт цепей {key}")
    pins[key] = name


def read_pins(path, *, unassigned=None):
    """Read net membership, optionally collecting explicit NC candidates in a caller's set.

    Without that set an unassigned pad still blocks all inferences on an SVG.
    Never put independent unassigned pads in a single fictitious 'no net' group.
    """
    pins = {}
    if path.suffix.lower() == ".xml":
        for key, data in snapshot(path)[1].items():
            add(pins, *key, data[0])
    elif path.suffix.lower() == ".kicad_pcb":
        board = parse(path, "kicad_pcb", net_codes=True)
        names = net_table(board)
        missing, seen = set(), set()
        footprints = children(board, "footprint")
        for fp in footprints:
            ref = props(fp).get("reference", "")
            electrical = False
            for pad in children(fp, "pad"):
                if len(pad) < 2 or not isinstance(pad[1], str):
                    raise PadNetError(f"{ref}. Проверь запись номера площадки")
                number = pad[1]
                try:
                    name = net_name(pad, names)
                except PadNetError as exc:
                    raise PadNetError(f"{ref}.{number}. {exc}") from exc
                if not number or (len(pad) > 2 and pad[2] == "np_thru_hole"):
                    if name:
                        raise ValueError(f"{ref}. У площадки без номера или NPTH есть цепь «{name}»")
                    continue
                if not electrical:
                    if not ref.strip() or ref in seen:
                        raise PadNetError(f"Повтор или пустая позиция посадочного места {ref!r}")
                    seen.add(ref)
                    electrical = True
                key = (ref, number)
                if not name:
                    if unassigned is None or not ref:
                        raise ValueError(f"{ref}.{number} без цепи. Сверь NC и подготовь явный CSV.")
                    missing.add(key)
                if key in missing and (name or key in pins):
                    raise PadNetError(f"{ref}.{number} площадки с цепью и без неё")
                if name:
                    if pins.get(key, name) != name:
                        raise PadNetError(f"{ref}.{number} площадки одного вывода имеют разные цепи")
                    add(pins, ref, number, name, same_ok=True)
        if unassigned is not None and footprints:
            # Even a board with no assigned nets must report every lost connection.
            unassigned.update(missing)
            return pins
    elif path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            try:
                reader = csv.reader(stream, strict=True)
                header = [v.strip() for v in next(reader, [])]
                if (not {"Reference","Pin","Net"}.issubset(header)
                        or "" in header or len(header) != len(set(header))):
                    raise ValueError("Нужны однозначные заголовки Reference,Pin,Net")
                for values in reader:
                    if not values:
                        continue
                    if len(values) != len(header):
                        raise ValueError(f"Строка {reader.line_num}. Число полей не совпадает с заголовком")
                    row = dict(zip(header, values))
                    add(pins, row["Reference"].strip(), row["Pin"].strip(), row["Net"].strip())
            except csv.Error as exc:
                raise ValueError(f"Повреждён CSV контактов. {exc}") from exc
    else:
        raise ValueError("Ожидается .kicad_pcb, .xml (kicadxml) или CSV Reference,Pin,Net")
    if not pins:
        raise ValueError("Нет контактов для сверки")
    return pins


def point(x, y):
    p = (float(x), float(y))
    if not all(map(math.isfinite, p)):
        raise ValueError(f"Недопустимые координаты {p}")
    return p


def _coordinates(text):
    """JSON with unique physical pin identifiers and explicit finite coordinate pairs."""
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Повтор контакта в таблице координат")
        return result

    data = json.loads(text, object_pairs_hook=unique)
    if not isinstance(data, dict) or not data or any(
            not key.strip() or not isinstance(xy, list) or len(xy) != 2 or
            not all(type(v) in (float, int) for v in xy) for key, xy in data.items()):
        raise ValueError("Нужны номера контактов и пары чисел в мм")
    return {key:point(*xy) for key, xy in data.items()}


def _verify_symbol(part, group, physical, library):
    """Reconstruct placed lead anchors from the actual straight SVG strokes."""
    import re
    key, ref = group.get("data-symbol"), part.get("data-ref")
    match = re.fullmatch(r"translate\((\S+) (\S+)\) rotate\((0|90|180|270)\)",
                         group.get("transform", ""))
    if not match or group not in list(part):
        raise ValueError(f"{ref}. Проверь преобразование библиотечного УГО")
    cx, cy = point(match[1], match[2])
    angle = int(match[3])
    roles = _coordinates(group.get("data-pins-mm", "{}"))
    if len(roles) != len(physical) or set(roles.values()) != set(physical.values()):
        raise ValueError(f"{ref}. Координаты ролей УГО расходятся с выводами элемента")
    leads = {}
    children = set(group)
    blocked = {"style", "mask", "clip-path", "filter", "visibility", "display", "opacity",
               "stroke-opacity", "stroke-dasharray"}

    def hidden(el):
        width = float(el.get("stroke-width", 1))
        return (bool(blocked.intersection(el.attrib)) or not math.isfinite(width) or width <= 0
                or el.get("stroke", "black").lower() in ("none","transparent","white","#fff","#ffffff"))

    if hidden(part) or hidden(group):
        raise ValueError(f"{ref}. Проверь видимость библиотечного УГО")
    for path in group.iter():
        role = path.get("data-port")
        if role is None:
            continue
        command = re.fullmatch(r"M(\S+) (\S+) L(\S+) (\S+)", path.get("d", ""))
        if (not command or path.tag.rsplit("}",1)[-1] != "path" or path not in children
                or path.get("transform") or role in leads or hidden(path)):
            raise ValueError(f"{ref}. Проверь линию вывода {role}")
        x, y = point(command[1], command[2])
        end = point(command[3], command[4])
        if (x, y) == end:
            raise ValueError(f"{ref}. Нулевая длина вывода {role}")
        leads[role] = (x, y, *end)
        dx, dy = ((x, y), (-y, x), (-x, -y), (y, -x))[angle // 90]
        if roles.get(role) != (cx+dx, cy+dy):
            raise ValueError(f"{ref}. Нарисованный вывод {role} смещён относительно data-pins-mm")
    if set(leads) != set(roles):
        raise ValueError(f"{ref}. Видимые выводы не соответствуют ролям УГО")
    if group.get("data-connector") == "compact":
        if physical != roles or angle or (key in library and not library[key].port_side):
            raise ValueError(f"{ref}. Проверь нумерацию и ориентацию таблицы")
        return
    symbol = library.get(key)
    if symbol:
        if symbol.leads != leads or (symbol.fixed and angle):
            raise ValueError(f"{ref}. Линии выводов не соответствуют библиотечному УГО {key}")
        if symbol.pin_numbers and {n: roles[r] for r,n in symbol.single_pins().items()} != physical:
            raise ValueError(f"{ref}. Номера контактов не соответствуют библиотечному УГО {key}")
        from ugo_shape import body
        body(group, symbol, ref, editable=False)


def _visible(obj, role, parents):
    # Inline styles override presentation attributes. Stroke/fill inherit,
    # whereas a hidden group or zero group opacity suppresses its descendants.
    inherited = {}
    paint = {"wire":"stroke", "junction":"fill"}.get(role)
    while obj is not None:
        attrs = dict(obj.attrib)
        for rule in obj.get("style", "").split(";"):
            prop, sep, value = rule.partition(":")
            if sep:
                attrs[prop.strip().lower()] = value.strip().lower().removesuffix("!important")
        def zero(v):
            return bool(re.fullmatch(r"[+-]?(?:0+\.?0*|\.0+)(?:%|px|mm|pt)?",v.strip()))
        if attrs.get("display", "").strip().lower() == "none" or zero(attrs.get("opacity","1")):
            raise ValueError(f"Проверь видимость скрытых объектов схемы ({role})")
        if attrs.get("transform", "none").strip() != "none":
            raise ValueError("Для электрической геометрии нужны абсолютные координаты без transform")
        for key in ("visibility","stroke","stroke-width","stroke-opacity","fill","fill-opacity"):
            if key in attrs and attrs[key].strip().lower() != "inherit":
                inherited.setdefault(key,attrs[key].strip().lower())
        obj = parents.get(obj)
    if inherited.get("visibility") in ("hidden","collapse"):
        raise ValueError(f"Проверь видимость скрытых объектов схемы ({role})")
    if paint and (inherited.get(paint) in ("none","transparent","white","#fff","#ffffff")
                  or zero(inherited.get(paint+"-opacity","1"))
                  or (role=="wire" and zero(inherited.get("stroke-width","1")))):
        raise ValueError(f"Невидимая электрическая геометрия {role}")


def layout(path):
    """Read only explicitly marked geometry. Reject transformations of the network."""
    svg = ET.parse(path).getroot()
    wires, nodes, contacts = [], set(), {}
    library = None
    parents = {child: parent for parent in svg.iter() for child in parent}
    for obj in svg.iter():
        role = obj.get("data-eskd")
        if role is None:
            continue
        _visible(obj, role, parents)
        parent = obj
        while parent is not None:
            if "transform" in parent.attrib or (parent is not svg and parent.tag.endswith("}svg")):
                raise ValueError("Для электрической геометрии нужны абсолютные координаты без transform")
            parent = parents.get(parent)
        tag = obj.tag.rsplit("}", 1)[-1]
        a = obj.attrib
        if role == "wire" and tag == "line":
            wires.append((point(a["x1"], a["y1"]), point(a["x2"], a["y2"])))
        elif role == "junction" and tag == "circle":
            xy = point(a["cx"], a["cy"])
            if xy in nodes:
                raise ValueError(f"Две точки соединения {xy}")
            nodes.add(xy)
        elif role == "part" and tag == "g":
            ref = a["data-ref"]
            physical = _coordinates(a["data-pins"])
            groups = [el for el in obj.iter() if "data-symbol" in el.attrib]
            if len(groups) > 1:
                raise ValueError(f"{ref}. Нужна одна библиотечная группа на элемент")
            if groups:
                if library is None:
                    from symbols import catalog
                    library = catalog()
                _verify_symbol(obj, groups[0], physical, library)
            for number, xy in physical.items():
                add(contacts, ref, number, xy)
        else:
            raise ValueError(f"Неизвестный объект {tag} / {role}")
    if not wires or not contacts:
        raise ValueError("Нет разметки электрических линий или выводов data-eskd")
    return wires, nodes, contacts


def trace(wires, nodes, contacts, *, with_points=False):
    """Split at ends, junctions and pins. Plain crossings remain disconnected."""
    if len(set(contacts.values())) != len(contacts):
        raise ValueError("Совпали координаты разных выводов")
    ends = set(contacts.values())
    points = ends | nodes | {p for pair in wires for p in pair}
    adj = defaultdict(set)
    by_x, by_y = defaultdict(list), defaultdict(list)
    for x, y in points:
        by_x[x].append((x, y))
        by_y[y].append((x, y))
    for p, q in wires:
        a, b = sorted((p, q))
        if a == b or a[0] != b[0] and a[1] != b[1]:
            raise ValueError(f"Нулевая или наклонная линия {p}–{q}")
        candidates = by_x[a[0]] if a[0] == b[0] else by_y[a[1]]
        on = sorted(v for v in candidates if a <= v <= b)
        for u, v in zip(on, on[1:]):
            if v in adj[u]:
                raise ValueError(f"Провода наложены {u}–{v}")
            adj[u].add(v)
            adj[v].add(u)
    for p in sorted(points):
        degree = len(adj[p])
        if p in ends:
            if degree != 1 or p in nodes:
                raise ValueError(f"У вывода {p} нужен один отрезок без узла")
        elif p in nodes:
            if degree not in (3, 4):
                raise ValueError(f"Лишняя точка соединения {p}")
        elif degree >= 3:
            raise ValueError(f"Неоднозначное ветвление {p}, нужна точка или сквозное пересечение")
        elif degree != 2:
            raise ValueError(f"Свободный конец {p}")
    group = {}
    for p in points:
        if p in group:
            continue
        todo = [p]
        while todo:
            u = todo.pop()
            if u not in group:
                group[u] = p
                todo.extend(adj[u])
    if set(group.values()) != {group[p] for p in ends}:
        raise ValueError("Обнаружена цепь без элементов")
    result = {key: group[p] for key, p in contacts.items()}
    return (result, group) if with_points else result


def verify(expected, drawn):
    if expected.keys() != drawn.keys():
        raise ValueError(f"Пропуски {sorted(expected.keys()-drawn.keys())}, лишние {sorted(drawn.keys()-expected.keys())}")
    seen, reverse = {}, {}
    for key in sorted(expected):
        name, cluster = expected[key], drawn[key]
        if seen.setdefault(name, cluster) != cluster:
            raise ValueError(f"Обрыв цепи {name} у {key}")
        if reverse.setdefault(cluster, name) != name:
            raise ValueError(f"Объединены {reverse[cluster]} и {name} у {key}")


def run():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("--svg", type=Path, help="Схема с разметкой data-eskd")
    cli.add_argument("--export", type=Path, help="Новый CSV с исходными цепями")
    args = cli.parse_args()
    pins = read_pins(args.source)
    if args.svg:
        verify(pins, trace(*layout(args.svg)))
        print("Группы соединённых выводов совпадают.")
    if args.export:
        with args.export.open("x", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["Reference", "Pin", "Net"])
            writer.writerows([*key, pins[key]] for key in sorted(pins))
    print(f"Позиций {len({r for r, _ in pins})}, контактов {len(pins)}, цепей {len(set(pins.values()))}")


if __name__ == "__main__":
    try:
        run()
    except (OSError, ValueError, KeyError, ET.ParseError, TypeError, IndexError) as exc:
        sys.exit(f"Проверка не завершена: {exc}")
