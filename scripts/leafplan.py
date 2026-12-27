"""Find a small leaf whose external nets already meet on another page.

These are trial placements for the drafter, not instructions to join devices
electrically. A two-terminal chain is a pattern on paper, not an impedance.
"""
from collections import defaultdict
import math


PAPER = {'A0': (841, 1189), 'A1': (594, 841), 'A2': (420, 594),
         'A3': (297, 420), 'A4': (210, 297), 'A5': (148, 210)}


def _fit(pages, pdf, fit_mm):
    if fit_mm is not None and (len(fit_mm) != 2 or not all(math.isfinite(v) and v > 0 for v in fit_mm)):
        raise ValueError('Нужны два положительных размера печатного поля')
    actual = {}
    if pdf is not None:
        import pymupdf as fitz
        with fitz.open(pdf) as doc:
            if len(doc) != len(pages):
                raise ValueError('Нужен отдельный PDF Э3 с тем же числом листов')
            for p in doc:
                actual[p.number+1] = tuple(sorted(round(s * 25.4 / 72, 2)
                                                  for s in (p.rect.width, p.rect.height)))
    review = []
    for i, row in pages.items():
        nominal = PAPER.get(row['paper'])
        if i in actual:
            row['visible_mm'] = actual[i]
            if not nominal or any(abs(u-v) > .3 for u, v in zip(nominal, actual[i])):
                review.append(i)
        size = actual.get(i, nominal)
        if fit_mm is not None:
            if not size or min(size) <= 0:
                if i not in review:
                    review.append(i)
                continue
            ratio = min(1., *(m/s for m, s in zip(sorted(fit_mm), size)))
            row['fit'] = dict(scale=round(ratio, 5), sample_2_5_mm=round(2.5*ratio, 3),
                              sample_0_35_mm=round(.35*ratio, 3))
    return review


def _spans(terminals, shared):
    """External net pairs joined by a single 2-pin part or a series pair.

    Cross no common net or extra branch. Never pass a third pin, even if it
    is unconnected or is another section of a package on a distant page.
    """
    seen = defaultdict(list)
    paths = defaultdict(list)
    for ref, pins in terminals.items():
        if len(pins) != 2:
            continue
        (i, a), (j, b) = pins
        if i != j or a == b:
            continue
        if a in shared[i] and b in shared[i]:
            paths[i, tuple(sorted((a, b)))].append([ref])
        elif (a in shared[i]) != (b in shared[i]):
            end, middle = (a, b) if a in shared[i] else (b, a)
            seen[i, middle].append((end, ref))
    return seen, paths


def page_plan(pages, locations, groups, common=(), pdf=None, fit_mm=None):
    sizes = _fit(pages, pdf, fit_mm)
    shared, terminals, degree = defaultdict(set), defaultdict(list), {}
    for pins, name in groups.items():
        degree[name] = len(pins)
        membership = {locations[k] for k in pins}
        for pin in pins:
            i = locations[pin]
            terminals[pin[0]].append((i, name))
            if len(membership) > 1 and name not in common:
                shared[i].add(name)
    middle, paths = _spans(terminals, shared)
    for (i, name), steps in middle.items():
        if len(steps) != 2 or degree[name] != 2 or name in common:
            continue
        (a, r), (b, t) = steps
        if a != b:
            paths[i, tuple(sorted((a, b)))].append(sorted((r, t)))
    stops = defaultdict(dict)
    for (i, ends), path in paths.items():
        stops[i][ends] = sorted(path)
    options = []
    for i, row in pages.items():
        row['external_nets'] = len(shared[i])
        if len(shared[i]) < 2 or not row['positions']:
            continue
        neighbours = []
        for j in pages:
            if i == j or pages[j]['positions'] < row['positions'] or not shared[i] <= shared[j]:
                continue
            match = [dict(nets=pair, source=stops[i][pair], target=stops[j][pair])
                     for pair in sorted(stops[i].keys() & stops[j].keys())]
            neighbours.append(dict(sheet=j, related_branches=match))
        if neighbours:
            options.append(dict(sheet=i, external=sorted(shared[i]),
                                try_on=sorted(neighbours, key=lambda x: (-len(x['related_branches']), x['sheet']))))
    return options, sizes
