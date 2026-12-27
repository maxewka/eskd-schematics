"""Cross-check a measured E3 grid with KiCad placements and a flat PE3 CSV.

Coordinates describe the *visible* PDF in mm from its top left. This is
a restricted checking profile. It does not infer a grid from the paper size,
verify the printed division marks or prescribe how to assign a straddling UGO.
"""

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass, replace
import json
import math
from pathlib import Path
import sys
import xml.etree.ElementTree as ET


MM = 25.4 / 72
# Guard band for rounding when measuring a PDF, not a normative clearance.
EDGE = 0.1


@dataclass(frozen=True)
class Grid:
    offset: int
    x: tuple
    y: tuple

    def zone(self, x, y):
        """Locate a point strictly within a cell, allowing for measurement error."""
        if not (math.isfinite(x) and math.isfinite(y)):
            return None
        i = bisect_right(self.x, x)
        j = bisect_right(self.y, y)
        if not (0 < i < len(self.x) and 0 < j < len(self.y)):
            return None
        if min(x-self.x[i-1], self.x[i]-x, y-self.y[j-1], self.y[j]-y) <= EDGE + 1e-8:
            return None
        # Horizontal numbering starts on the right, continuing across sheets.
        # Row A is at the bottom of *each* sheet.
        return f'{self.offset + len(self.x) - i}{chr(65 + len(self.y) - j - 1)}'

    def caption(self, box):
        """A visible caption covering a boundary cannot prove the address."""
        if box is None or box.is_empty or box.is_infinite:
            return None
        a = self.zone(box.x0 * MM, box.y0 * MM)
        b = self.zone(box.x1 * MM, box.y1 * MM)
        return a if a == b else None


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f'В карте зон два поля {key!r}')
        result[key] = value
    return result


def _values(row, name, n):
    vals = row[name]
    if (not isinstance(vals, list) or len(vals) < 2 or any(
            type(x) not in (int, float) or not 0 <= x < 10000 or not math.isfinite(x)
            for x in vals)):
        raise ValueError(f'Лист {n}. Нужен массив конечных размеров {name} в мм')
    return tuple(vals)


def load(path, doc, pages):
    """Validate all sheet sizes before associating the first address."""
    data = json.loads(Path(path).read_text(encoding='utf-8-sig'), object_pairs_hook=_unique)
    if not isinstance(data, dict) or set(data) != {str(i) for i in range(1, pages + 1)}:
        raise ValueError(f'Карта зон должна описывать каждый лист Э3 от 1 до {pages}')
    grids = {}
    offset = 0
    for n in range(1, pages + 1):
        row = data[str(n)]
        if not isinstance(row, dict) or set(row) != {'size_mm', 'x_mm', 'y_mm'}:
            raise ValueError(f'Лист {n}. Задай size_mm, x_mm и y_mm')
        page = doc[n-1]
        rect = page.rect
        size = _values(row, 'size_mm', n)
        actual = (rect.width * MM, rect.height * MM)
        if (page.rotation or len(size) != 2 or min(size) <= 0
                or any(abs(v-w) > EDGE for v, w in zip(size, actual))):
            raise ValueError(f'Лист {n}. Проверь поворот и размер видимого поля PDF в мм')
        x, y = (_values(row, k, n) for k in ('x_mm', 'y_mm'))
        for axis, side in zip((x, y), actual):
            if axis[-1] > side + EDGE or any(b-a <= 2*EDGE for a, b in zip(axis, axis[1:])):
                raise ValueError(f'Лист {n}. Нужны возрастающие границы в видимой области PDF')
        if len(y) > 27:
            raise ValueError(f'Лист {n}. Профиль рассчитан на ряды от A до Z')
        grids[n] = Grid(offset, x, y)
        offset += len(x) - 1
    return grids


def _geometry(root, sheets, parts, doc):
    """Use sheet instances, not filenames or the first symbol matching a Ref."""
    from inventory import parse, field, children
    from readingpath import pin_points
    from sheetlinks import _placement, _paper, _on_page

    instances = defaultdict(dict)
    for ref, part in parts.items():
        for unit, inst in part['units'].items():
            identity = inst['path'].rsplit('/', 1)[-1]
            page = instances[int(inst['page'])]
            if identity in page:
                raise ValueError(f'{ref}.{unit}. Неоднозначный экземпляр УГО')
            # Use a section-specific key even for two gates on the same page.
            page[identity] = ((ref, unit), unit)
    symbols = {}
    origins, contacts = [], []
    for sheet in sheets:
        file = sheet['file']
        n = int(sheet['page'])
        if file not in symbols:
            cad = parse(root.parent / file)
            paper = _paper(cad)
            if not paper:
                raise ValueError(f'{file}. Неизвестен формат листа KiCad')
            by_id = {}
            for node in children(cad, 'symbol'):
                uid = field(node, 'uuid')
                if not uid or uid in by_id:
                    raise ValueError(f'{file}. Нет уникального UUID символа')
                by_id[uid] = node
            symbols[file] = cad, paper, by_id
        cad, paper, by_id = symbols[file]
        page = doc[n-1]
        anchors = {}
        for uid, ((ref, unit), _) in instances[n].items():
            anchor = _placement(['label', ref, *children(by_id[uid], 'at')], paper)
            anchors[ref, unit] = anchor
            point = _on_page(anchor, page)
            if point.unsupported:
                raise ValueError(f'{ref}.{unit}. Не подтверждён масштаб листа {n}')
            origins.append((ref, unit, n, point.x, point.y))
        if children(cad, 'lib_symbols'):
            for ((ref, unit), pin), (x, y) in pin_points(cad, instances[n]).items():
                point = _on_page(replace(anchors[ref, unit], x=x, y=y), page)
                contacts.append((ref, unit, pin, n, point.x, point.y))
    return sorted(origins), sorted(contacts)


def _check_contacts(report, contacts, locations, grids):
    """A pin outside the anchor cell is evidence for review, not a normative violation."""
    by_section = {(row['ref'], row['unit']): row for row in report['placements']}
    found = set()
    review = report['review']
    for ref, unit, pin, n, x, y in contacts:
        point = dict(ref=ref, unit=unit, pin=pin, sheet=n, mm=[round(x, 3), round(y, 3)])
        if locations.get((ref, pin)) != n:
            review.append(dict(code='unexpected_pin', **point))
            continue
        found.add((ref, pin))
        cell = grids[n].zone(x, y)
        anchor = by_section[ref, unit]['zone']
        if cell is None or cell != anchor:
            review.append(dict(code='pin_boundary' if cell is None else 'pin_across_zone',
                               zone=anchor, pin_zone=cell, **point))
    for ref, pin in sorted(locations.keys() - found):
        review.append(dict(code='unlocated_pin', ref=ref, pin=pin, sheet=locations[ref, pin]))
    confirmed = {r['ref'] for r in report['placements']} - {r['ref'] for r in review}
    report.update(scope='cad_origins_and_pin_endpoints', pins=len(locations), localized_pins=len(found),
                  confirmed_positions=len(confirmed),
                  reviews_by_code=dict(sorted(Counter(r['code'] for r in review).items())))


def compare(placements, items, grids):
    declared = {f'{i.prefix}{i.start}': i.zone for i in items}
    if not declared or not all(declared.values()):
        raise ValueError('Укажи графу «Зона» в развёрнутом ПЭ3 CSV')
    rows, review = [], []
    seen, disputed = set(), set()
    for ref, unit, n, x, y in placements:
        seen.add(ref)
        zone = grids[n].zone(x, y)
        row = dict(ref=ref, unit=unit, sheet=n, mm=[round(x, 3), round(y, 3)],
                   zone=zone, declared=declared.get(ref))
        rows.append(row)
        if ref not in declared:
            code = 'missing_position'
        elif zone is None:
            code = 'uncertain_zone'
        elif zone != declared[ref]:
            code = 'zone_mismatch'
        else:
            continue
        disputed.add(ref)
        review.append(dict(code=code, **row))
    for ref in sorted(declared.keys() - seen):
        review.append(dict(code='extra_position', ref=ref, declared=declared[ref]))
    return dict(positions=len(seen), confirmed_positions=len(seen-disputed),
                sections=len(rows), listed=len(declared), placements=rows,
                reviews_by_code=dict(sorted(Counter(r['code'] for r in review).items())),
                review=review)


def inspect(root, xml, pdf, zones, pe3, *, trailing_pages=0):
    import pymupdf as fitz
    import sheetlinks
    from listdata import read_items

    root = root.resolve()
    sheets, parts, locations, _ = sheetlinks.source_pins(root, xml, check_source=True)
    items = read_items(pe3)
    with fitz.open(str(pdf)) as doc:
        if (doc.needs_pass or not doc.is_pdf or type(trailing_pages) is not int or trailing_pages < 0
                or len(doc) != len(sheets) + trailing_pages):
            raise ValueError('Проверь PDF и число листов Э3 и приложений')
        grids = load(zones, doc, len(sheets))
        origins, contacts = _geometry(root, sheets, parts, doc)
        report = compare(origins, items, grids)
        _check_contacts(report, contacts, locations, grids)
        return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ('root', 'xml', 'pdf', 'zones', 'pe3'):
        cli.add_argument(name, type=Path)
    cli.add_argument('--trailing-pages', type=int, default=0,
                     help='Число страниц после Э3. Их содержимое не проверяется')
    cli.add_argument('--brief', action='store_true', help='Не выводить все координаты')
    args = cli.parse_args()
    try:
        report = inspect(args.root, args.xml, args.pdf, args.zones, args.pe3,
                         trailing_pages=args.trailing_pages)
    except (ValueError, KeyError, TypeError, IndexError, OSError, csv.Error,
            ET.ParseError, ImportError, RuntimeError) as err:
        cli.error(str(err))
    if args.brief:
        report.pop('placements')
    print(json.dumps(report, ensure_ascii=False, indent=None if args.brief else 2))
    return int(bool(report['review']))


if __name__ == '__main__':
    sys.exit(main())
