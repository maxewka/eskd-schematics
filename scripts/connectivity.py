"""Audit an annotated single-sheet SVG against KiCad board, XML or pin CSV.
All dimensions are in the root SVG user space. No electrical inference from artwork.
"""
import argparse
import csv
import json
import math
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

from inventory import parse, children, props
from netdiff import snapshot


def add(pins, ref, number, name, same_ok=False):
    key = (ref, number)
    if not ref or not number or not name:
        raise ValueError(f"Не заполнены позиция, контакт или цепь {key}")
    if key in pins and not (same_ok and pins[key] == name):
        raise ValueError(f"Повтор или конфликт цепей {key}")
    pins[key] = name


def read_pins(path):
    """Return a map of electrical (original reference, pin) to net name."""
    pins = {}
    if path.suffix.lower() == ".xml":
        for key, data in snapshot(path)[1].items():
            add(pins, *key, data[0])
    elif path.suffix.lower() == ".kicad_pcb":
        board = parse(path, "kicad_pcb")
        old_nets = {node[1]: node[2] for node in children(board, "net") if len(node) >= 3}
        for fp in children(board, "footprint"):
            ref = props(fp).get("reference", "")
            for pad in children(fp, "pad"):
                if not pad[1]:
                    continue  # Mechanical pads with no terminal number
                nets = children(pad, "net")
                if not nets:
                    raise ValueError(f"{ref}.{pad[1]} без цепи. Сверь NC и подготовь явный CSV.")
                if len(nets) != 1:
                    raise ValueError(f"{ref}.{pad[1]} имеет несколько цепей")
                node = nets[0]
                name = node[2] if len(node) >= 3 else old_nets.get(node[1], node[1])
                add(pins, ref, pad[1], name, same_ok=True)
    elif path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                add(pins, row["Reference"].strip(), row["Pin"].strip(), row["Net"].strip())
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


def layout(path):
    """Read only explicitly marked geometry. Reject transformations of the network."""
    svg = ET.parse(path).getroot()
    wires, nodes, contacts = [], set(), {}
    parents = {child: parent for parent in svg.iter() for child in parent}
    for obj in svg.iter():
        role = obj.get("data-eskd")
        if role is None:
            continue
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
            for number, xy in json.loads(a["data-pins"]).items():
                add(contacts, ref, str(number), point(*xy))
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
