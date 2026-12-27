"""Look for lost strokes and junctions in a PDF exported from a Circuit SVG."""
import argparse
from itertools import combinations
from math import ceil, hypot
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

from connectivity import layout, trace


def relationships(wires, junctions):
    """Return pairs of nearby parallel segments and unconnected crossings."""
    near, crosses = [], set()
    for pair, other in combinations(wires,2):
        a,b = sorted(pair)
        c,d = sorted(other)
        vertical = a[0] == b[0]
        if vertical == (c[0] == d[0]):
            axis = int(vertical)
            gap = abs(a[1-axis] - c[1-axis])
            if 0 < gap < 3 and max(a[axis],c[axis]) < min(b[axis],d[axis]):
                near.append((pair,other,gap))
            continue
        if vertical:
            a,b,c,d = c,d,a,b
        p = c[0],a[1]
        if a < p < b and c < p < d and p not in junctions:
            crosses.add(p)
    return near, crosses


def examine(svg, page, *, connectors=None):
    """Assumes 1 SVG unit per mm, plain black 0.35 mm lines and ø1.84 mm dots."""
    import pymupdf as fitz
    mm = 25.4/72
    root = ET.parse(svg).getroot()
    width,height = page.rect.width*mm,page.rect.height*mm
    if page.rotation or width > 600 or height > 600:
        raise ValueError("Нужен неповёрнутый лист A4–A2 с началом координат слева сверху")
    area = list(map(float,root.attrib["viewBox"].split()))
    if len(area)!=4 or area[:2]!=[0,0] or abs(area[2]-width)>.05 or abs(area[3]-height)>.05:
        raise ValueError("Проверь масштаб и поля PDF относительно SVG")
    from connectorcheck import inspect as inspect_tables
    notes = []
    try:
        verified = inspect_tables(svg,page,check_text=connectors is not None)
    except ValueError as err:
        if connectors is not None:
            raise
        notes.append(f"Таблица соединителя. {err}")
        verified = []
    if connectors is not None:
        connectors.extend(verified)
    wires,dots,pins = layout(svg)
    trace(wires,dots,pins)
    near,crosses = relationships(wires,dots)
    scale = 12
    pix = page.get_pixmap(matrix=fitz.Matrix(mm*scale,mm*scale),
                          colorspace=fitz.csGRAY,alpha=False,annots=False)
    buf = pix.samples_mv
    def black(x,y):
        a,b = int(x*scale),int(y*scale)
        return 0 <= a < pix.width and 0 <= b < pix.height and buf[b*pix.stride+a] < 145
    for a,b,gap in near:
        notes.append(f"Параллельные связи {a} и {b} находятся на расстоянии {gap:g} мм")
    contacts = set(pins.values())
    for a,b in wires:
        length = hypot(b[0]-a[0],b[1]-a[1])
        n = max(1,ceil(length*scale))
        skip = min(1.25,length*.25)
        missed = solid = 0
        # Probe both sides. A continuous opaque patch can conceal the wire
        # while passing an ordinary centreline test. Ignore isolated junctions.
        dx, dy = ((.75, 0) if a[0] == b[0] else (0, .75))
        for i in range(n):
            pos = (i+.5)/n
            if (a in contacts and pos*length<skip) or (b in contacts and (1-pos)*length<skip):
                continue
            x,y = (a[k]+pos*(b[k]-a[k]) for k in range(2))
            if black(x,y):
                missed = 0
                solid = solid + 1 if black(x+dx,y+dy) and black(x-dx,y-dy) else 0
                if solid >= 3 * scale:
                    notes.append(f"Линия {a} — {b} неразличима на тёмном фоне около ({x:.2f}, {y:.2f})")
                    break
            else:
                solid = 0
                missed += 1
                if missed >= min(4,max(1,n//3)):
                    notes.append(f"Линия {a} — {b} не прослеживается в PDF около ({x:.2f}, {y:.2f})")
                    break
    for x,y in sorted(dots|crosses):
        ink = sum(black(x+i*.46,y+j*.46) for i in (-1,1) for j in (-1,1))
        if (x,y) in dots and ink != 4:
            notes.append(f"Проверь видимость точки соединения ({x}, {y})")
        if (x,y) in crosses and ink:
            notes.append(f"Возможная лишняя точка на пересечении ({x}, {y})")
    return notes


if __name__ == "__main__":
    import pymupdf as fitz
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("svg",type=Path)
    cli.add_argument("pdf",type=Path)
    args = cli.parse_args()
    try:
        with fitz.open(args.pdf) as doc:
            if len(doc) != 1:
                raise ValueError("Дай отдельный однолистовой PDF Э3")
            warnings = examine(args.svg,doc[0])
    except (OSError,ValueError,TypeError,KeyError,ET.ParseError) as err:
        sys.exit(f"Проверка остановлена. {err}")
    for message in warnings:
        print(message)
    print(f"Замечаний по линиям и узлам в PDF {len(warnings)}")
    sys.exit(int(bool(warnings)))
