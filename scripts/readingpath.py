"""Read-only comparison of selected paths through *wires* in native KiCad Э3.

XML identifies a circuit, not whether the reader sees an uninterrupted line.
Only straight, explicitly joined wire sections count. No traversal through a
component, a label, a bus or an undotted crossing. Use before and after a move.
"""
import argparse
from bisect import bisect_right
from collections import defaultdict, Counter
import heapq
import json
import math
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

from inventory import children, field, parse
from sheetlinks import source_pins


def point(row):
    x, y = map(float, row[1:3])
    if not all(math.isfinite(v) for v in (x, y)):
        raise ValueError('Некорректная точка схемы')
    return round(x, 6), round(y, 6)


def placement(symbol, pin):
    """Project a library pin onto its sheet. An unknown transform is not an identity."""
    for node in (symbol, pin):
        if 'hide' in node or children(node, 'hide') not in ([], [['hide', 'no']]):
            return None
    mirrors = children(symbol, 'mirror')
    if ('mirror' in symbol or mirrors not in ([], [['mirror', 'x']], [['mirror', 'y']])
            or children(pin, 'mirror')):
        return None
    try:
        (origin,) = children(symbol, 'at')
        (at,) = children(pin, 'at')
        if len(origin) not in (3, 4) or len(at) not in (3, 4):
            return None
        x, y = point(origin)
        u, v = point(at)
        angle = float(origin[3]) % 360 if len(origin) == 4 else 0
    except (ValueError, TypeError, OverflowError):
        return None
    if angle % 90:
        return None
    # Library Y points up. Rotate first, then reflect the displacement
    # about the requested SHEET axis through the component's anchor.
    dx, dy = [(u, -v), (-v, -u), (-u, v), (v, u)][int(angle // 90)]
    if mirrors:
        if mirrors[0][1] == 'x':
            dy = -dy
        else:
            dx = -dx
    return round(x + dx, 6), round(y + dy, 6)


def pin_points(doc, instances):
    (library,) = children(doc, 'lib_symbols')
    symbols = children(library, 'symbol')
    index = {x[1]: x for x in symbols}
    if len(index) != len(symbols):
        raise ValueError('Повтор символа во встроенной библиотеке')
    found = defaultdict(list)
    for sym in children(doc, 'symbol'):
        key = field(sym, 'uuid')
        if key not in instances:
            continue
        ref, unit = instances[key]
        lib = index.get(field(sym, 'lib_id'))
        if not lib or children(lib, 'extends'):
            continue
        styles = children(sym, 'body_style') + children(sym, 'convert')
        if len(styles) > 1 or (styles and len(styles[0]) != 2):
            continue
        style = styles[0][1] if styles else '1'
        for section in children(lib, 'symbol'):
            m = re.search(r'_(\d+)_(\d+)$', section[1])
            if not m or m[1] not in ('0', unit) or m[2] not in ('0', style):
                continue
            for pin in children(section, 'pin'):
                numbers = children(pin, 'number')
                for number in numbers:
                    if len(number) > 1 and isinstance(number[1], str):
                        found[ref, number[1]].append(placement(sym, pin) if len(numbers) == 1 else None)
    return {key: v[0] for key, v in found.items() if len(v) == 1 and v[0] is not None}


def _segments(doc):
    for wire in children(doc, 'wire'):
        (pts,) = children(wire, 'pts')
        path = [point(x) for x in children(pts, 'xy')]
        if len(path) < 2:
            raise ValueError('У линии нет второго конца')
        for a, b in zip(path, path[1:]):
            if a == b:
                raise ValueError('Нулевая длина провода')
            yield tuple(sorted((a, b)))


class Linework:
    def __init__(self, doc):
        self.adj = defaultdict(set)
        self.cross = defaultdict(set)
        self.uncertain = set()
        self.caution = Counter()
        joints = {point(j) for node in children(doc, 'junction') for j in children(node, 'at')}
        axes = [[], []]
        for a, b in _segments(doc):
            if a[0] != b[0] and a[1] != b[1]:
                self.caution['diagonal'] += 1
                continue
            axis = int(a[0] == b[0])
            mids = sorted(q for q in joints if q[1-axis] == a[1-axis] and a < q < b)
            for x, y in zip([a] + mids, mids + [b]):
                if y in self.adj[x]:
                    self.caution['duplicate_wire'] += 1
                self.adj[x].add(y)
                self.adj[y].add(x)
                axes[axis].append((x, y))
        for p, neighbours in self.adj.items():
            if len(neighbours) > 2 and p not in joints:
                self.uncertain.add(p)
                self.caution['junction_unconfirmed'] += 1
        # Distinguish an undotted X from a wire ending on an unsplit
        # segment. The latter is not evidence that the branch is joined.
        for axis in (0, 1):
            by_line = defaultdict(list)
            for p in self.adj:
                by_line[p[1-axis]].append(p[axis])
            for values in by_line.values():
                values.sort()
            for a, b in axes[axis]:
                values = by_line[a[1-axis]]
                nxt = bisect_right(values, a[axis])
                if values[nxt] < b[axis]:
                    self.caution['unsplit_terminal_or_overlap'] += 1
        vertical = sorted(axes[1])
        xs = [a[0] for a, b in vertical]
        for (x1, y), (x2, _) in axes[0]:
            for k in range(bisect_right(xs, x1), len(vertical)):
                (x, y1), (_, y2) = vertical[k]
                if x >= x2:
                    break
                if y1 < y < y2 and (x, y) not in joints:
                    self.cross[(x1, y), (x2, y)].add((x, y))
                    self.cross[(x, y1), (x, y2)].add((x, y))
        for key in ('bus', 'bus_entry'):
            if children(doc, key):
                self.caution[key] += len(children(doc, key))
        self.island = {}
        for start in self.adj:
            if start in self.island:
                continue
            stack = [start]
            while stack:
                p = stack.pop()
                if p not in self.island:
                    self.island[p] = start
                    stack.extend(self.adj[p])

    def region(self, point):
        return self.island.get(point, point)

    def trace(self, a, b):
        if self.region(a) != self.region(b):
            return dict(status='break')
        if a == b:
            return dict(status='same_point')
        # Shortest drawn length, then fewest bends. Keep the entering
        # direction in the state so a tie at a junction is reproducible.
        pending = [(0., 0, a, -1, 0, 0)]
        seen = set()
        while pending:
            length, turns, p, prev, cross, joints = heapq.heappop(pending)
            if (p, prev) in seen or p in self.uncertain:
                continue
            if p == b:
                return dict(status='line', length_mm=round(length, 6), bends=turns,
                            crossings=cross, branches=joints)
            seen.add((p, prev))
            for q in sorted(self.adj[p]):
                axis = int(p[0] == q[0])
                n = len(self.cross.get(tuple(sorted((p, q))), ()))
                heapq.heappush(pending, (round(length + math.dist(p, q), 6),
                               turns + int(prev not in (-1, axis)), q, axis, cross + n,
                               joints + int(p != a and len(self.adj[p]) > 2)))
        return dict(status='uncertain_junction')


def split_pin(value):
    ref, sep, pin = value.partition('.')
    if not ref or not sep or not pin:
        raise ValueError(f'Нужна физическая позиция и вывод через точку. Получено {value!r}')
    return ref, pin


def contact(key):
    return '.'.join(key)


def _draught(root, xml, pairs, common, pdf, fit_mm, comparing):
    common = set(common)
    sheets, parts, locations, groups = source_pins(root, xml)
    names = {p: name for pins, name in groups.items() for p in pins}
    if set(common) - set(names.values()):
        raise ValueError(f'Нет цепей {sorted(set(common) - set(names.values()))}')
    if not pairs and not comparing and not any(len(pins) > 1 and n not in common for pins, n in groups.items()):
        raise ValueError('Нет не исключённых цепей с двумя и более контактами')
    units = defaultdict(dict)
    for ref, part in parts.items():
        for number, unit in part['units'].items():
            page, identity = int(unit['page']), unit['path'].rsplit('/', 1)[-1]
            if identity in units[page]:
                raise ValueError('Повтор идентификатора символа на листе')
            units[page][identity] = (ref, number)

    lines, points, pages = {}, {}, {}
    for item in sorted(sheets, key=lambda x: int(x['page'])):
        i = int(item['page'])
        doc = parse(root.resolve().parent / item['file'])
        lines[i] = Linework(doc)
        for key, pt in pin_points(doc, units[i]).items():
            if locations.get(key) == i:
                points[key] = pt
        pages[i] = dict(sheet=i, paper=field(doc, 'paper'), positions=len(item['parts']),
                        geometry_limits=dict(lines[i].caution))
    unknown = sorted(set(locations) - set(points))
    # If two distinct XML nets occupy the same drawn island, do not report
    # a successful trace there. This can also indicate a stale export.
    networks = defaultdict(set)
    per_net = defaultdict(lambda: defaultdict(list))
    for k, pt in points.items():
        i = locations[k]
        island = lines[i].region(pt)
        networks[i, island].add(names[k])
        per_net[i, names[k]][island].append(contact(k))
    faults = [dict(sheet=i, mm=pt, nets=sorted(v))
              for (i, pt), v in sorted(networks.items()) if len(v) > 1]
    limits = [p for p in pages if pages[p]['geometry_limits']]
    gaps = [dict(sheet=i, net=net, islands=sorted(sorted(v) for v in drawing.values()))
            for (i, net), drawing in sorted(per_net.items())
            if net not in common and len(drawing) > 1]
    rows = []
    for first, last in pairs:
        a, b = split_pin(first), split_pin(last)
        if a == b or a not in names or b not in names:
            raise ValueError(f'Проверь два разных физических вывода {first!r}, {last!r}')
        i, j = locations[a], locations[b]
        row = dict(start=first, end=last, sheets=[i, j], net=names[a])
        if names[a] != names[b]:
            row.update(status='different_nets', other=names[b])
        elif i != j:
            row.update(status='other_sheet')
        elif a not in points or b not in points:
            row.update(status='unsupported_pin')
        elif any(len(networks[i, lines[i].region(points[k])]) > 1 for k in (a, b)):
            row.update(status='conflicting_nets')
        else:
            row.update(lines[i].trace(points[a], points[b]))
        rows.append(row)

    from leafplan import page_plan
    options, size_issues = page_plan(pages, locations, groups, common, pdf, fit_mm)
    # A justified break remains a human decision. Without --pair, the
    # candidate list is the scope. With --pair, unrelated labels are context.
    reduced = [i for i in pages if pages[i].get('fit', {}).get('scale', 1.) < .999]
    attention = bool(unknown or limits or faults or size_issues or reduced or
                     (any(r['status'] != 'line' for r in rows) if pairs else gaps))
    report = dict(pages=list(pages.values()), terminals=len(locations), localized=len(points),
                unplaced=list(map(contact, unknown)), collisions=faults, sizes_to_review=size_issues,
                reduced_at_fit=reduced,
                pairs=rows, counts=dict(Counter(r['status'] for r in rows)), common=sorted(set(common)),
                separated=gaps, try_together=options, review=attention)
    # A missing pin, two nets on one line, or ambiguous wires invalidate
    # comparisons even on a net excluded from layout suggestions.
    if unknown or limits or faults:
        return report, None
    joined, at = {}, defaultdict(set)
    for pin, pt in points.items():
        page = locations[pin]
        joined[pin] = page, lines[page].region(pt)
        at[page, pt].add(pin)
    stacked = {frozenset(v) for v in at.values() if len(v) > 1}
    return report, (names, joined, stacked)


def _partitions(mapping):
    groups = defaultdict(list)
    for pin, key in mapping.items():
        groups[key].append(pin)
    return groups


def _pairs(parts):
    return sum(len(g) * (len(g) - 1) // 2 for g in parts)


def _splits(names, together, apart):
    # Count pairs using partitions, without enumerating every possible
    # path through a large power net. Include sheet changes explicitly.
    result = []
    for (page, _), group in sorted(_partitions(together).items()):
        split = _partitions({pin: apart[pin] for pin in group})
        if len(split) > 1:
            result.append(dict(net=names[group[0]], together_on=page,
                               pairs=_pairs([group]) - _pairs(split.values()),
                               apart=[dict(sheet=i, pins=sorted(map(contact, v)))
                                      for (i, _), v in sorted(split.items())]))
    return result


def compare_routes(before, after):
    """Compare visible wire groups including supplies, returns and moved pages."""
    if before is None or after is None:
        return dict(comparable=False, reason='incomplete_geometry')
    old_names, old, stacked = before
    names, new, stacks = after
    if old_names != names:
        return dict(comparable=False, reason='pin_or_net_change')
    if stacked != stacks:
        return dict(comparable=False, reason='stack_change')
    lost = _splits(names, old, new)
    gained = _splits(names, new, old)
    shared = _pairs(stacks)
    return dict(comparable=True, stacked_pairs=shared,
                line_before=_pairs(_partitions(old).values()) - shared,
                line_after=_pairs(_partitions(new).values()) - shared,
                lost_pairs=sum(x['pairs'] for x in lost), gained_pairs=sum(x['pairs'] for x in gained),
                lost=lost, gained=gained)


def evaluate(root, xml, pairs=(), *, common=(), pdf=None, fit_mm=None, before=None):
    report, now = _draught(root, xml, pairs, common, pdf, fit_mm, before is not None)
    if before is not None:
        _, previous = _draught(*before, (), (), None, None, True)
        delta = compare_routes(previous, now)
        report['comparison'] = delta
        if not delta['comparable'] or delta['lost_pairs']:
            report['review'] = True
    return report


def main():
    ap = argparse.ArgumentParser(description='Где один сигнал приходится искать по меткам. Только чтение.')
    ap.add_argument('root', type=Path)
    ap.add_argument('xml', type=Path)
    ap.add_argument('--pair', nargs=2, action='append', default=[], metavar=('X1.1', 'U1.2'),
                    help='Одна цепь, два физических вывода из XML. Можно повторять')
    ap.add_argument('--common', action='append', default=[], help='Исключить из подсказок, сохранив проверку пар')
    ap.add_argument('--before', nargs=2, type=Path, metavar=('ROOT', 'XML'),
                    help='Прежняя схема и её XML. Сверить все локальные связи, включая общие цепи')
    ap.add_argument('--pdf', type=Path, help='Э3 по порядку листов для сравнения номинальных форматов')
    ap.add_argument('--fit-mm', nargs=2, type=float, metavar=('W', 'H'),
                    help='Ширина и высота доступной области печати в мм, с поворотом листа')
    args = ap.parse_args()
    try:
        report = evaluate(args.root, args.xml, args.pair, common=args.common, pdf=args.pdf,
                          fit_mm=args.fit_mm, before=args.before)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if report['review'] else 0
    except (OSError, ValueError, RuntimeError, IndexError, KeyError, TypeError, ET.ParseError, ImportError) as err:
        print(f'Не удалось проверить пути. {err}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
