"""Rank marked Circuit SVG candidates after checking contact partitions."""
import argparse
from itertools import combinations
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET
from connectivity import layout, trace, verify


def distances(wires, widths, nodes):
    notes, crossings = [], []
    for i, width in enumerate(widths):
        if not math.isfinite(width) or width <= 0:
            raise ValueError('Недопустимая толщина')
        if not .2 <= width <= 1:
            notes.append(dict(rule='S-Width', wire=i+1, mm=width))
    for (i,(a,b)), (j,(c,d)) in combinations(enumerate(wires,1),2):
        a,b = sorted((a,b))
        c,d = sorted((c,d))
        axis = int(a[0] == b[0])
        if axis == int(c[0] == d[0]):
            if min(b[axis],d[axis]) <= max(a[axis],c[axis]):
                continue
            gap = abs(a[1-axis]-c[1-axis])
            clear = gap-(widths[i-1]+widths[j-1])/2
            if clear < 3-1e-8:
                notes.append(dict(rule='S-Gap', wires=[i,j], axes_mm=round(gap,5),
                                  clear_mm=round(clear,5), check='по осям и краям' if gap<3 else 'по краям'))
        else:
            if axis:
                a,b,c,d = c,d,a,b
            point = (c[0], a[1])
            if a < point < b and c < point < d and point not in nodes:
                crossings.append(point)
    return notes,crossings


def assess(path):
    wires,nodes,contacts = layout(path)
    nets = trace(wires,nodes,contacts)
    root = ET.parse(path).getroot()
    dims = [root.get(k,'') for k in ('width','height')]
    if (not all(v.endswith('mm') for v in dims) or
            list(map(float,root.get('viewBox','').split())) != [0,0,*[float(v[:-2]) for v in dims]]):
        raise ValueError('Нужен Circuit SVG в мм 1:1')
    if any(n.tag.endswith('}style') for n in root.iter()):
        raise ValueError('CSS не поддерживается')
    parent = {child:n for n in root.iter() for child in n}
    widths = []
    for n in root.iter():
        if n.get('data-eskd') != 'wire':
            continue
        width = None
        while n is not None:
            if any(k in n.attrib for k in ('style','class','vector-effect')):
                raise ValueError('Проверь стили проводников вручную')
            if width is None:
                width = n.get('stroke-width')
            n = parent.get(n)
        widths.append(float(width or 1))
    flags, crosses = distances(wires,widths,nodes)
    return nets,dict(file=str(path), candidates=flags, crossings=crosses,
                     length_mm=round(sum(math.dist(p,q) for p,q in wires),3))


def rank(paths):
    first, variants = None,[]
    for path in paths:
        nets, data = assess(path)
        if first is None:
            first = nets
        verify(first,nets)
        variants.append(data)
    return sorted(variants,key=lambda v:(len(v['candidates']),len(v['crossings']),v['length_mm']))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('svg',type=Path,nargs='+')
    try:
        results = rank(cli.parse_args().svg)
    except (ValueError, KeyError, OSError, ET.ParseError) as e:
        cli.error(str(e))
    print(json.dumps(results,ensure_ascii=False,indent=2))
