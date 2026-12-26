"""Проверка интервалов между осями параллельных отрезков на схеме KiCad 10.

Пример из корня комплекта: python scripts/check_clearances.py KiCad
Требуется пакет sexpdata. Порог --min задан для оформления этого выпуска.
Учитываются только участки с перекрытием проекций положительной длины.
В расчёт входят провода, видимые выводы, прямоугольные контуры УГО,
ортогональные ломаные выводов A, DA, DD и прямые участки полилиний
по отношению к другим элементам, в том числе символы земли и питания.
Собственные внутренние условные знаки и разделители полей исключены.
Надписи, дуги, наклонные линии и толщина штриха не учитываются.
"""
from pathlib import Path
from dataclasses import dataclass
from collections import Counter, defaultdict
import math
import argparse
import re
import sexpdata as sp
from inventory import property_pair

S = sp.Symbol
EPS = .0001


def items(node, key):
    return [c for c in node if isinstance(c, list) and c[0] == S(key)]


def first(node, key, default=None):
    return next((c for c in node if isinstance(c, list) and c[0] == S(key)), default)


def value(node, key, default=None):
    return first(node, key, [None, default])[1]


def point(v):
    return tuple(round(float(c), 5) for c in v[1:3])


def placed(c, p):
    x, y = point(first(c, "at"))
    turns = round(first(c, "at")[3] / 90)
    dx, dy = p
    dx, dy = [(dx, -dy), (-dy, -dx), (-dx, dy), (dy, dx)][turns % 4]
    if value(c, "mirror") == S("x"):
        dy = -dy
    if value(c, "mirror") == S("y"):
        dx = -dx
    return (round(x + dx, 5), round(y + dy, 5))


@dataclass(frozen=True)
class Segment:
    kind: str
    label: str
    axis: int
    pos: float
    low: float
    high: float

    def name(self):
        return f'{self.label} {"xy"[self.axis]}={self.pos:g} [{self.low:g}…{self.high:g}]'


def _rect_outline(pts):
    """Recognize a box drawn as a closed four-edge orthogonal polyline."""
    if len(pts) != 5 or pts[0] != pts[-1] or len(set(pts)) != 4:
        return None
    if not all((a[0] == b[0]) != (a[1] == b[1]) for a, b in zip(pts, pts[1:])):
        return None
    xs, ys = (sorted({p[i] for p in pts}) for i in (0, 1))
    if len(xs) == len(ys) == 2:
        return xs[0], ys[0], xs[1], ys[1]
    return None


def _identity(component):
    pairs = [property_pair(p) for p in items(component, "property")]
    refs = [v for k, v in pairs if k.casefold() == "reference"]
    if len(refs) != 1 or not refs[0]:
        raise ValueError("Требуется одно позиционное обозначение Reference")
    labels = [v.strip() for k, v in pairs
              if k.casefold() in {"позиция", "позиция ескд", "поз. обозначение", "eskd"}]
    ic = any(re.fullmatch(r"(?:A|DA|DD)\d+(?:[.]\d+|[A-Z])?", v)
             for v in refs + labels)
    # The board designator stays the identity even when a printed alias
    # determines which geometric checks apply.
    return refs[0], ic


def scan(path):
    raw = path.read_text(encoding="utf-8")
    sch = sp.loads(raw)
    lib = {c[1]: c for c in items(first(sch, "lib_symbols"), "symbol")}
    segments = []
    devices = set()
    bent = set()

    def add(kind, label, p, q):
        if p == q:
            return
        if p[0] != q[0] and p[1] != q[1]:
            raise ValueError(f"{path.stem} {label}: {p}, {q}")
        axis = int(p[0] != q[0])
        lo, hi = sorted((p[1-axis], q[1-axis]))
        segments.append(Segment(kind, label, axis, p[axis], lo, hi))

    for w in items(sch, "wire"):
        pts = [point(v) for v in items(first(w, "pts"), "xy")]
        for a, b in zip(pts, pts[1:]):
            add("wire", "wire", a, b)
    symbols = [(c, *_identity(c)) for c in items(sch, "symbol")]
    counts = Counter(r for _, r, _ in symbols)
    for c, ref, ic in symbols:
        if counts[ref] > 1 or value(c, "unit", 1) != 1:
            ref += "." + str(value(c, "unit", 1))
        if ic:
            devices.add(ref)
        vertices = {}
        lines = []
        boxes = []
        for sub in items(lib[value(c, "lib_id")], "symbol"):
            unit, style = map(int, sub[1].split("_")[-2:])
            if unit not in [0, value(c, "unit", 1)] or style not in [0, value(c, "body_style", 1)]:
                continue
            for r in items(sub, "rectangle"):
                x, y = placed(c, point(first(r, "start")))
                u, v = placed(c, point(first(r, "end")))
                boxes.append((min(x, u), min(y, v), max(x, u), max(y, v)))
                for i in [x, u]:
                    add("box", ref, (i, y), (i, v))
                for j in [y, v]:
                    add("box", ref, (x, j), (u, j))
            for pin in items(sub, "pin"):
                if value(pin, "hide") == S("yes") or ref.startswith("#"):
                    continue
                x, y, angle = first(pin, "at")[1:4]
                length = value(pin, "length")
                dx = round(math.cos(math.radians(angle)))
                dy = round(math.sin(math.radians(angle)))
                p = placed(c, (x, y))
                q = placed(c, (x+length*dx, y+length*dy))
                label = ref + ":" + str(value(pin, "number"))
                add("pin", label, p, q)
                vertices[q] = label
            for line in items(sub, "polyline"):
                lines.append([placed(c, point(v)) for v in items(first(line, "pts"), "xy")])
        if ic and not boxes:
            outlines = [r for pts in lines if (r := _rect_outline(pts))]
            if outlines:
                # A rectangle inside a larger one is not another package.
                boxes = [r for r in outlines if all(
                    r[0] <= u[0] and r[1] <= u[1] and u[2] <= r[2] and u[3] <= r[3]
                    for u in outlines)]
        if ic and len(boxes) != 1:
            raise ValueError(f"{path.stem} {ref} — проверьте контур микросхемы")
        # Контактная линия может продолжать вывод за пределами прямоугольника.
        # Одна только общая точка со стороной не делает перегородку выводом.
        for pts in lines:
            if len(pts) < 2:
                continue
            outside = any(not any(x0-EPS <= px <= x1+EPS and y0-EPS <= py <= y1+EPS
                                  for x0, y0, x1, y1 in boxes) for px, py in pts)
            rectilinear = all(a[0] == b[0] or a[1] == b[1] for a, b in zip(pts, pts[1:]))
            matches = [label for p, label in vertices.items()
                       if min(math.dist(p, pts[0]), math.dist(p, pts[-1])) < EPS]
            if ic and outside and rectilinear and len(pts) > 2 and not matches:
                raise ValueError(f"{path.stem} {ref} — ломаная не совпадает с выводом {pts}")
            if ic and outside and rectilinear and matches:
                kind, label = "bend", matches[0]
                bent.add(label)
            else:
                kind, label = "mark", ref
            for a, b in zip(pts, pts[1:]):
                if a[0] == b[0] or a[1] == b[1]:
                    add(kind, label, a, b)
    return segments, devices, bent


def intervals(segments):
    for axis in (0,1):
        pool = sorted((s for s in segments if s.axis == axis), key=lambda s:s.pos)
        for i, s in enumerate(pool):
            for t in pool[i+1:]:
                if "mark" in (s.kind, t.kind) and s.label.split(":")[0] == t.label.split(":")[0]:
                    continue
                if s.kind == t.kind == "box" and s.label == t.label:
                    continue
                if min(s.high, t.high)-max(s.low, t.low) <= EPS:
                    continue
                yield t.pos-s.pos, s, t


def audit(root, threshold):
    count = Counter()
    min_seen = {}
    failures = 0
    paths = [root]
    if root.is_dir():
        paths = sorted(list(root.glob("*.kicad_sch")) + list(root.glob("*/*.kicad_sch")))
    if not paths:
        raise ValueError(root)
    for file in paths:
        seg, ics, bent = scan(file)
        count.update({"sheets":1, "IC":len(ics), "bends":len(bent)})
        count.update(s.kind for s in seg)
        minimum = math.inf
        per_ic = defaultdict(lambda: math.inf)
        incident = []
        for gap, s, t in intervals(seg):
            minimum = min(gap, minimum)
            for lead in (s, t):
                if lead.kind == "bend":
                    ref = lead.label.split(":")[0]
                    per_ic[ref] = min(per_ic[ref], gap)
            key = "-".join(sorted([s.kind, t.kind]))
            if key not in min_seen or gap < min_seen[key][0]:
                min_seen[key] = (gap, file.stem, s, t)
            if gap < threshold-EPS:
                incident.append((gap, s, t))
        print(f"{file.stem}   min {minimum:.3f} mm,   < {threshold:g} mm: {len(incident)}")
        if per_ic:
            order = sorted(per_ic, key=lambda x:(len(x), x))
            print("  Min. for bent leads (mm)  " + "   ".join(f"{r}={per_ic[r]:.4f}" for r in order))
        for gap, s, t in sorted(incident, key=lambda a:a[0]):
            print(f"  {gap:.4f}    {s.name()}   /   {t.name()}")
        failures += len(incident)
    print(" ".join(f"{key}={value}" for key, value in count.items()))
    for key,(gap, name, s, t) in sorted(min_seen.items()):
        print(f"{key:12s} {gap:.4f} mm    {name}   {s.name()} / {t.name()}")
    print(f"Total < {threshold:g} mm: {failures}")
    return failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=Path("KiCad"))
    parser.add_argument("--min", type=float, default=3.0, help="Порог по осевым линиям, мм")
    args = parser.parse_args()
    if not math.isfinite(args.min) or args.min <= 0:
        parser.error("Порог должен быть положительным числом")
    raise SystemExit(int(audit(args.root, args.min) > 0))
