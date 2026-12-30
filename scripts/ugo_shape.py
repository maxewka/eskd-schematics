"""Reconcile editable symbols with their generator, not with a rendered bitmap.

The drawing profile intentionally accepts only the native library primitives.
This detects edits within a labelled SVG group. It cannot recognise arbitrary
unlabelled artwork, occlusion by objects elsewhere, or a stale input pin map.
"""
import json
import math
import re
import xml.etree.ElementTree as ET

from connectivity import _coordinates, point
from symbols import catalog, connector

SVG = "{http://www.w3.org/2000/svg}"
PLACEMENT = re.compile(r"translate\((\S+) (\S+)\) rotate\((0|90|180|270)\)")
VARIABLE = {"id", "transform", "data-pins-mm"}
FONT = {"font-family", "font-size", "font-style", "font-weight"}
BLOCKED = {"opacity", "display", "visibility", "style", "class", "clip-path", "mask",
           "filter", "stroke-dasharray", "stroke-opacity", "fill-opacity", "transform"}


def body(group, symbol, ref, *, editable=True):
    """Fixed body and lead strokes. The wrapper's placement is checked separately."""
    expected = ET.fromstring(symbol.svg()).find(SVG+"g")
    def attrs(el):
        return {k:v for k,v in el.attrib.items() if k not in VARIABLE}
    if (group.tag != SVG+"g" or attrs(expected) != attrs(group)
            or len(group) != len(expected) or (group.text or "").strip()):
        raise ValueError(f"{ref}. Состав или оформление УГО {symbol.key} отличается от библиотеки")
    for pos, (got, original) in enumerate(zip(group, expected), start=1):
        a,b = got.attrib, original.attrib
        if not editable and original.tag == SVG+"text":
            # Circuit print preparation can substitute the face. The print
            # profile checks the actual fonts and heights independently.
            a,b = ({k:v for k,v in el.attrib.items() if k not in FONT}
                   for el in (got, original))
        if (got.tag != original.tag or a != b or got.text != original.text
                or len(got) or (got.tail or "").strip()):
            what = "подпись" if original.tag == SVG+"text" else "линия или знак"
            raise ValueError(f"{ref}. УГО {symbol.key}, объект {pos}. Изменена графика ({what})")


def _table(group, part):
    from connectorcheck import read_grid
    data = read_grid(group, part)
    left = data["side"] == "left"
    pairs = [tuple(row if left else row[::-1]) for row in data["cells"][1:]]
    return connector(pairs, left, double=data["header"]=="double")


def _one(group, part, bounds, library):
    key, label = group.get("data-symbol"), group.get("id")
    ref = part.get("data-ref") if part is not None else label
    if key not in library or not ref or not label:
        raise ValueError(f"{ref}. Неизвестное УГО или нет обозначения ({key})")
    symbol = _table(group, part) if key == "conn" else library[key]
    placement = PLACEMENT.fullmatch(group.get("transform", ""))
    if not placement:
        raise ValueError(f"{ref}. Проверь положение, поворот и масштаб")
    x, y = point(*placement.group(1,2))
    angle = int(placement[3])
    actual = _coordinates(group.get("data-pins-mm", "{}"))
    wanted = symbol.place(label, x, y, angle).pins
    if actual != wanted or len(set(actual.values())) != len(wanted):
        raise ValueError(f"{ref}. Координаты ролей УГО не согласованы с поворотом и выводами")
    x0,y0,x1,y1 = bounds
    if any(not (x0 <= u <= x1 and y0 <= v <= y1) for u,v in actual.values()):
        raise ValueError(f"{ref}. Вывод за пределами листа")
    body(group, symbol, ref)
    mapping = {}
    if part is not None:
        physical = _coordinates(part.get("data-pins", "{}"))
        back = {xy:number for number,xy in physical.items()}
        if len(physical) != len(wanted) or set(actual.values()) != set(back):
            raise ValueError(f"{ref}. Набор физических выводов не соответствует линиям УГО")
        mapping = {k:back[v] for k,v in actual.items()}
        if symbol.pin_numbers and mapping != symbol.single_pins():
            raise ValueError(f"{ref}. Сверь номера выводов с исполнением корпуса")
    return dict(ref=ref, symbol=key, angle=angle, pins=mapping,
                roles=list(wanted), numbers_checked=bool(part is not None and symbol.pin_numbers))


def _bounds(root):
    if root.tag != SVG+"svg":
        raise ValueError("Ожидался исходный SVG")
    box = [float(x) for x in root.get("viewBox","").split()]
    sizes = [root.get(k,"") for k in ("width","height")]
    if (len(box)!=4 or not all(map(math.isfinite, box))
            or not all(w > 0 and s.endswith("mm") and math.isclose(float(s[:-2]),w)
                       for s,w in zip(sizes,box[2:]))):
        raise ValueError("Масштаб SVG должен быть 1 единица на 1 мм")
    return box[0],box[1],box[0]+box[2],box[1]+box[3]


def plan(path):
    def unique(pairs):
        d = dict(pairs)
        if len(d) != len(pairs):
            raise ValueError("Повтор позиции или роли в карте")
        return d
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    if not data or not isinstance(data,dict):
        raise ValueError("Нужна непустая карта контактов по позициям")
    for ref, row in data.items():
        if (not ref.strip() or not isinstance(row,dict) or set(row)!={"symbol","source","pins"}
                or any(not isinstance(row[k],str) or not row[k].strip() for k in ("symbol","source"))
                or not isinstance(row["pins"],dict) or not row["pins"]
                or any(not role.strip() or not isinstance(n,str) or not n.strip()
                       for role,n in row["pins"].items())
                or len(set(row["pins"].values())) != len(row["pins"])):
            raise ValueError(f"{ref}. Проверь ключ УГО, источник и однозначную карту роль → номер")
    return data


def inspect(path, expected=None, *, library=None):
    """Check all marked library groups. Keep other Circuit parts visible in the report."""
    library = library if library is not None else catalog()
    root = ET.parse(path).getroot()
    bounds = _bounds(root)
    parents = {child:parent for parent in root.iter() for child in parent}
    if any(e.tag.rsplit("}",1)[-1] in ("style", "use", "script", "image", "foreignObject")
           for e in root.iter()):
        raise ValueError("Нужен исходный SVG библиотеки без внешних объектов и CSS")
    rows, skipped, seen, ids = [], [], set(), set()
    for part in root.iter():
        if part.get("data-eskd") == "part":
            groups = [el for el in part.iter() if "data-symbol" in el.attrib]
            ref = part.get("data-ref")
            if not ref or ref in seen or len(groups)>1 or (groups and groups[0] not in list(part)):
                raise ValueError(f"{ref}. Проверь позицию и вложенность библиотечной группы")
            seen.add(ref)
            if not groups:
                skipped.append(ref)
        ident = part.get("id")
        if ident is not None:
            if ident in ids:
                raise ValueError(f"Повтор id {ident}")
            ids.add(ident)
    for group in root.iter():
        if "data-symbol" not in group.attrib:
            continue
        parent = parents.get(group)
        part = parent if parent is not None and parent.get("data-eskd")=="part" else None
        while parent is not None:
            if (parent.tag not in (SVG+"g", SVG+"svg") or
                    (parent is not root and parent.tag == SVG+"svg") or
                    "data-symbol" in parent.attrib or BLOCKED.intersection(parent.attrib)):
                raise ValueError(f"{group.get('id')}. Проверь видимость и преобразования родительских групп")
            parent = parents.get(parent)
        item = _one(group, part, bounds, library)
        if expected is not None:
            ref = item["ref"]
            if ref not in expected or item["symbol"] != expected[ref]["symbol"]:
                raise ValueError(f"{ref}. Позиция или ключ УГО не совпадает с картой")
            if not item["pins"] or item["pins"] != expected[ref]["pins"]:
                actual, required = item["pins"], expected[ref]["pins"]
                differences = ", ".join(
                    f"{role} {actual.get(role,'—')} (в карте {required.get(role,'—')})"
                    for role in sorted(set(actual)|set(required)) if actual.get(role)!=required.get(role))
                raise ValueError(f"{ref}. Назначение контактов расходится с картой. {differences}")
            item.update(source=expected[ref]["source"], numbers_checked=True)
        rows.append(item)
    keys = {item["ref"] for item in rows}
    if not rows or len(keys)!=len(rows):
        raise ValueError("Нет библиотечных УГО или повторяется позиция")
    if expected is not None and (keys != set(expected) or skipped):
        raise ValueError("Состав листа расходится с картой или есть элементы без библиотечного УГО")
    return dict(checked=rows, outside_library=skipped,
                needs_pin_map=[row["ref"] for row in rows if row["pins"] and not row["numbers_checked"]])
