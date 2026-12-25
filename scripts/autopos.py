"""Opt-in placement of position designations on a completed Circuit sheet."""
from math import isfinite
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET


def measure(root, nodes):
    # Inkscape reports visual bounds in CSS pixels. The Circuit viewBox uses mm.
    used = {e.get("id") for e in root.iter()}
    prefix = "eskdprobe"
    while any(name and name.startswith(prefix) for name in used):
        prefix += "x"
    for i, node in enumerate(nodes):
        node.set("id", prefix + str(i))
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "measure.svg"
        ET.ElementTree(root).write(path, encoding="utf-8")
        rows = subprocess.run(["inkscape", str(path), "--query-all"], check=True,
                              capture_output=True, text=True, timeout=60).stdout
    bounds = {}
    for row in rows.splitlines():
        key, *values = row.split(",")
        if not key.startswith(prefix):
            continue
        x, y, w, h = [float(v)*25.4/96 for v in values]
        if not all(map(isfinite, (x, y, w, h))) or min(w, h) <= 0 or key in bounds:
            raise ValueError("Неоднозначная геометрия листа")
        bounds[key] = (x, y, x+w, y+h)
    if len(bounds) != len(nodes):
        raise ValueError("Не удалось измерить все объекты. Проверь видимость и шрифт")
    return [bounds[node.get("id")] for node in nodes]


def overlaps(a, b):
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def options(part, ink, field, obstacles):
    l, t, r, b = part
    w, h = ink[2]-ink[0], ink[3]-ink[1]
    # Distances in mm are library choices, not limits imposed by GOST.
    sides = ("above", "right") if r-l >= b-t else ("right", "above")
    for side in sides:
        for gap in (2, 4, 6, 8, 10, 12):
            offsets = (0,) if side == "above" else (0, -4, 4)
            for offset in offsets:
                if side == "above":
                    left, top = (l+r-w)/2, t-gap-h
                else:
                    left, top = r+gap, (t+b-h)/2+offset
                box = (left-1, top-1, left+w+1, top+h+1)
                if (box[0] >= field[0] and box[1] >= field[1] and
                        box[2] <= field[2] and box[3] <= field[3] and
                        not any(overlaps(box, other) for other in obstacles)):
                    yield box, (round(left-ink[0], 4), round(top-ink[1], 4), side)


def position(sheet, refs):
    """Add labels only after the whole request fits. Never move a wire or part."""
    from circuit import Circuit
    if isinstance(refs, str):
        raise ValueError("Передай список позиций")
    refs = list(refs)
    if not refs or any(not isinstance(k, str) or not k for k in refs) or len(set(refs)) != len(refs):
        raise ValueError("Нужны уникальные позиции")
    root = ET.fromstring("\n".join(sheet.data + ["</svg>"]))
    items = [e for e in root if e.get("id") != "frame"]
    parts = {e.get("data-ref"): i for i, e in enumerate(items) if e.get("data-eskd") == "part"}
    labels = {''.join(e.itertext()).strip() for e in items if e.tag.endswith("}text")}
    probe = Circuit(sheet.fmt)
    names = {}
    for ref in refs:
        if ref not in parts:
            raise ValueError(f"{ref}. Нет элемента")
        elem = items[parts[ref]]
        name = elem.get("data-position")
        if (not name or name in labels or elem.get("data-connector") or
                any(''.join(e.itertext()).strip() == name for e in elem.iter() if e.tag.endswith("}text"))):
            raise ValueError(f"{ref}. Проверь существующую подпись или таблицу")
        names[ref] = name
        probe.label(0, 0, name)
    samples = list(ET.fromstring("\n".join(probe.data + ["</svg>"])))
    root.extend(samples)
    bounds = measure(root, items + samples)
    # Reserve the full first-sheet stamp even on a continuation sheet.
    field = (21, 6, sheet.w-6, sheet.h-6)
    obstacles = bounds[:len(items)] + [(20, 5, 90.5, 19.5),
                                       (sheet.w-190.5, sheet.h-60.5, sheet.w, sheet.h)]
    choices = {ref: list(options(bounds[parts[ref]], ink, field, obstacles))
               for ref, ink in zip(refs, bounds[len(items):])}
    result = {}
    occupied = []
    for ref in sorted(refs, key=lambda k: (len(choices[k]), k)):
        for box, placement in choices[ref]:
            if not any(overlaps(box, other) for other in occupied):
                occupied.append(box)
                result[ref] = placement
                break
        else:
            raise ValueError(f"{ref}. Автоматически разместить подпись не удалось. Проверь вручную")
    for ref in refs:
        x, y, _ = result[ref]
        sheet.label(x, y, names[ref])
    return result
