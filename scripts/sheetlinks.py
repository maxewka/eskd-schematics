"""Read back inter-sheet references in an E3 PDF against KiCad.

Inputs: one root schematic, its fresh KiCad XML and the separate PDF in
physical sheet order. No CAD commands, writes, opened links or external I/O.
Exit 0 = covered routes agree, 1 = review, 2 = invalid / unsupported input.
"""

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
import json
import math
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

import compare_xml
import projectaudit
from inventory import parse, children, field


def _unit_pages(ref, component, units, numbers):
    """KiCad may repeat all physical pins in each section in the source."""
    pages = {int(u['page']) for u in units.values()}
    if len(pages) == 1:
        return {pin: next(iter(pages)) for pin in numbers}
    # For split packages use the export's section-specific lists, never
    # assign every pin of an IC to the page of the first gate.
    placed = {}
    seen = set()
    for unit in component.findall('units/unit'):
        name = unit.get('name', '')
        key = str(ord(name) - 64) if re.fullmatch('[A-Z]', name) else ''
        if key not in units or key in seen:
            raise ValueError(f'{ref}. Неоднозначная секция {name!r}. Сверь размещение выводов')
        seen.add(key)
        page = int(units[key]['page'])
        for node in unit.findall('pins/pin'):
            pin = compare_xml.required(node, 'num')
            if pin in placed and placed[pin] != page:
                raise ValueError(f'{ref}.{pin}. Контакт изображён на нескольких листах')
            placed[pin] = page
    if seen != set(units) or placed.keys() != numbers:
        raise ValueError(f'{ref}. Не подтверждены все выводы разнесённых секций')
    return placed


@dataclass(frozen=True)
class Mark:
    text: str
    x: float
    y: float
    align: str
    angle: float
    local: bool
    face: str = ''
    width: float = 0
    height: float = 0
    vertical: str = 'center'
    kind: str = 'text'
    paper: tuple = ()
    scale: float = 1
    unsupported: bool = False
    registered: bool = True


def _placement(node, paper=()):
    (at,) = children(node, 'at')
    x, y = map(float, at[1:3])
    angle = float(at[3]) if len(at) > 3 else 0
    if not all(map(math.isfinite, (x, y, angle))):
        raise ValueError('Некорректные координаты межлистовой надписи')
    sides = {j for e in children(node, 'effects') for a in children(e, 'justify') for j in a[1:]}
    if {'left', 'right'} <= sides or {'top', 'bottom'} <= sides:
        raise ValueError('Неоднозначная привязка межлистовой надписи')
    align = next(iter(sides & {'left', 'right'}), 'center')
    vertical = next(iter(sides & {'top', 'bottom'}), 'center')
    fonts = [f for e in children(node, 'effects') for f in children(e, 'font')]
    font = fonts[0] if len(fonts) == 1 else ['font']
    sizes = children(font, 'size')
    w, h = map(float, sizes[0][1:3]) if len(sizes) == 1 else (0., 0.)
    if not all(map(math.isfinite, (w, h))):
        raise ValueError('Некорректный размер надписи')
    face = field(font, 'face')
    unsupported = ('mirror' in sides or 'bold' in font or field(font, 'bold') == 'yes'
                   or '\n' in node[1] or (node[0] == 'text' and angle != 0)
                   or len(children(font, 'face')) > 1)
    return Mark(' '.join(node[1].split()), x, y, align, angle, node[0] == 'label',
                face, w, h, vertical, node[0], paper, unsupported=unsupported)


def _paper(doc):
    rows = children(doc, 'paper')
    if len(rows) != 1:
        return ()
    row = rows[0]
    sizes = {'A0': (1189, 841), 'A1': (841, 594), 'A2': (594, 420),
             'A3': (420, 297), 'A4': (297, 210), 'A5': (210, 148)}
    if row[1] == 'User' and len(row) >= 4:
        w, h = map(float, row[2:4])
        if 0 < min(w, h) <= max(w, h) < 10000:
            return w, h
    pair = sizes.get(row[1], ())
    return pair[::-1] if 'portrait' in row else pair


def _on_page(mark, page):
    """Translate the CAD anchor and scale to the *visible* PDF page in mm."""
    scale = 1.
    if mark.paper:
        sx, sy = [side * MM / size for side, size in
                  zip((page.mediabox.width, page.mediabox.height), mark.paper)]
        if not (0 < sx and math.isclose(sx, sy, rel_tol=.002)):
            # Do not silently use the unscaled CAD coordinates in a distorted PDF.
            return replace(mark, unsupported=True, registered=False)
        scale = (sx + sy) / 2
    shift = page.cropbox_position
    unit = page.rect.width / page.cropbox.width
    # PyMuPDF expresses crop Y relative to the MediaBox top but crop X
    # is still absolute. A translated MediaBox is not a crop.
    return replace(mark, x=(mark.x*scale-(shift.x-page.mediabox.x0)*MM)*unit,
                   y=(mark.y*scale-shift.y*MM)*unit,
                   width=mark.width*scale*unit, height=mark.height*scale*unit, scale=scale*unit)


def _annotations(base, sheets, names=()):
    """Keep authored addresses independent of the paint order and link layer."""
    data = {}
    for sheet in sheets:
        doc = parse(base / sheet['file'])
        paper = _paper(doc)
        labels = [
            _placement(t, paper)
            for kind in ('global_label', 'label', 'hierarchical_label')
            for t in children(doc, kind)
        ]
        marks = []
        for node in children(doc, 'text'):
            value = ' '.join(node[1].split())
            if value in names:
                labels.append(_placement(node, paper))
            elif NUMBERS.search(value) or _malformed(value, names):
                mark = _placement(node, paper)
                if _inline(mark, names) is not None or _malformed(value, names):
                    marks.append(mark)
        if not paper:
            marks = [replace(m, registered=False) for m in marks]
            labels = [replace(lab, registered=False) for lab in labels]
        data[int(sheet['page'])] = marks, labels
    return data


def source_pins(root, xml, *, multisheet=False, check_source=False):
    """Identify the physical instance of each pin before using page geometry."""
    sheets, parts = projectaudit.hierarchy(root.resolve())
    exported, pins, groups = compare_xml.load(xml)
    tree = ET.parse(xml)
    if check_source:
        compare_xml.check_source(root.resolve(), tree, sheets)
    if parts.keys() != exported.keys():
        raise ValueError('Разные позиции в проекте и XML. Повтори экспорт')
    n = len(sheets)
    nums = {str(i) for i in range(1, n + 1)}
    if (multisheet and n < 2) or {s['page'] for s in sheets} != nums or not sheets[0]['path'].strip('/'):
        raise ValueError('Нужны уникальные номера 1…N и UUID корня' + (' для нескольких листов' if multisheet else ''))
    design = tree.findall('design/sheet')
    ids = {s['page']: s['path'][len(sheets[0]['path']) :] + '/' for s in sheets}
    if len(design) != n or {s.get('number'): s.get('tstamps') for s in design} != ids:
        raise ValueError('Номера или пути экземпляров листов не совпадают с XML')
    numbers = defaultdict(set)
    for ref, pin in pins:
        numbers[ref].add(pin)
    locations = {}
    for c in tree.findall('components/comp'):
        ref = compare_xml.required(c, 'ref')
        units = parts[ref]['units']
        if numbers[ref] != set(parts[ref]['pins']):
            raise ValueError(f'{ref}. Не совпадают выводы в исходнике и XML')
        stamps = [u['path'].rsplit('/', 1)[-1] for u in units.values()]
        path = c.find('sheetpath')
        if (
            len(c.findall('sheetpath')) != 1
            or len(c.findall('tstamps')) != 1
            or not all(stamps)
            or sorted(stamps) != sorted((c.findtext('tstamps') or '').split())
            or path is None
            or path.get('tstamps') not in {ids[u['page']] for u in units.values()}
        ):
            raise ValueError(f'{ref}. Экземпляр символа в XML не соответствует схеме')
        for pin, page in _unit_pages(ref, c, units, numbers[ref]).items():
            locations[ref, pin] = page
    return sheets, parts, locations, groups


def endpoints(root, xml, *, check_source=False):
    sheets, _, locations, groups = source_pins(root, xml, multisheet=True, check_source=check_source)
    by_net = {}
    for contacts, name in groups.items():
        anchors = {}
        for pin in contacts:
            anchors.setdefault(locations[pin], pin)
        by_net[name] = anchors
    return len(sheets), by_net, _annotations(root.resolve().parent, sheets, _names(by_net))


# Either a list of decimal sheets, or *one* sheet with a zone. Never
# turn a zone's column into another destination. The geometric gates
# below are an association heuristic, not drafting dimensions.
ZONE = re.compile(r'\(\s*([1-9][0-9]*)\s*,\s*([1-9][0-9]*[A-Z])\s*\)')
NUMBERS = re.compile(r'\(\s*[0-9]+(?:\s*,\s*[0-9]+)*\s*\)|' + ZONE.pattern)
UNSUPPORTED = re.compile(r'\(\s*[0-9]+\s*,\s*[^()]*[^0-9,\s()][^()]*\)')
MM = 25.4 / 72


def _malformed(value, names):
    """Recognize a damaged address next to a known net without guessing it."""
    if value in names or '(' not in value:
        return False
    if UNSUPPORTED.search(value):
        return True
    # The caller first accepts valid inline addresses and literal net names.
    m = re.search(r'\(\s*[0-9]', value)
    if not m:
        return False
    head = value[:m.start()].strip()
    if head:
        return head in names
    tail = value.rsplit(')', 1)[-1].strip()
    return not tail or tail in names or ')' not in value


def _names(nets):
    """An XML token may identify several instances. Do not select one by page."""
    names = defaultdict(list)
    for net in sorted(nets):
        for label in {net, net.rsplit('/', 1)[-1]}:
            if label:
                names[label].append(net)
    return names


def _inline(label, names):
    """Only take a combined label when its signal name is independently known."""
    value = label.text
    if value in names:
        return None  # e.g. a literal net named SENSOR(1)
    if NUMBERS.fullmatch(value):
        return '', value
    for match in NUMBERS.finditer(value):
        if not match.start() or match.end() == len(value):
            net = (value[: match.start()] + value[match.end() :]).strip()
            if net in names:
                return net, match[0]
    return None


def _nearby(box, candidates, segments):
    """Return all plausible labels. The digits never select a signal."""
    peers = []
    for text, r in candidates:
        size = max(box.height, r.height)
        dx = max(0, r.x0 - box.x1, box.x0 - r.x1)
        dy = abs((r.y0 + r.y1 - box.y0 - box.y1) / 2)
        if dx * MM <= 8 and dy <= size * 0.53 and min(r.x1, box.x1) - max(r.x0, box.x0) < size * 0.15:
            peers.append((text, 'row'))
            continue
        # A printed address on the wire axis may follow a raised net name.
        # Require a matching wire end on the OTHER side of that name.
        if (
            0 < dx * MM <= 8
            and size * 0.53 < dy <= size * 1.6
            and r.y1 < box.y0
            and any(
                abs(a.y - b.y) * MM < 0.08
                and box.y0 <= a.y <= box.y1
                and (abs(max(a.x, b.x) - r.x0) if r.x1 < box.x0 else abs(min(a.x, b.x) - r.x1)) * MM < 0.85
                for a, b, _ in segments
            )
        ):
            peers.append((text, 'end'))
            continue
        if not (size * 0.53 < dy <= size * 2.35 and dx * MM < 1 and r.y1 < box.y0):
            continue
        # A local label can sit above its wire with the reference below it.
        # Avoid jumping to a nearby rail across a blank strip of paper.
        lo, hi = max(r.x0, box.x0), min(r.x1, box.x1)
        if hi > lo and any(
            abs(a.y - b.y) * MM < 0.08
            and r.y1 < a.y < box.y0
            and min(a.x, b.x) <= (lo + hi) / 2 <= max(a.x, b.x)
            for a, b, _ in segments
        ):
            peers.append((text, 'wire'))
    return peers


def _link_status(label, text, page, links, signal=''):
    """Every digit of a multi-digit page number must hit the same annotation."""
    from linkview import destination

    normalized = ''.join(label.text.split())
    body = ''.join(text.split())
    # A legitimate net may itself end in "(1)". Associate the digits of
    # "(1) SENSOR(1)" and "SENSOR(1) (1)" with the address, not the net.
    name = ''.join(signal.split())
    prefix = normalized == body + name if name else normalized.startswith(body)
    start = 0 if prefix else len(normalized)-len(body)
    digits = body.split(',', 1)[0] if ZONE.fullmatch(body) else body
    if len(normalized) != len(label.glyphs):
        return [(int(m[0]), 'glyphs', None) for m in re.finditer('[0-9]+', digits)]
    data = []
    for m in re.finditer('[0-9]+', digits):
        target = int(m[0])
        boxes = label.glyphs[start + m.start() : start + m.end()]
        hits = [[i for i, link in enumerate(links) if (b.tl + b.br) / 2 in link['from']] for b in boxes]
        if not any(hits):
            status, index = 'none', None
        elif any(len(row) != 1 for row in hits) or any(row != hits[0] for row in hits):
            status, index = 'ambiguous', None
        else:
            index = hits[0][0]
            link = links[index]
            if destination(page.parent, link, target) is None:
                status = 'wrong'
            elif not page.rect.contains(link['from']) or target < 1 or target > len(page.parent):
                status = 'outside'
            else:
                status = 'matched'
        data.append((target, status, index))
    return data


def _zone_links(label, text, signal, links):
    """Include optional click areas over the separately printed zone code."""
    whole = ''.join(label.text.split())
    body = ''.join(text.split())
    if len(whole) != len(label.glyphs):
        return []
    start = 0 if whole == body + ''.join(signal.split()) else len(whole)-len(body)
    zone = label.glyphs[start+body.index(',')+1 : start+len(body)-1]
    return [[i for i, link in enumerate(links) if (b.tl+b.br)/2 in link['from']] for b in zone]


def _cad_position(box, marks):
    """Compare by position before reading the digits. Work in printed mm."""
    x = {'left': box.x0, 'right': box.x1, 'center': (box.x0 + box.x1) / 2}
    return [
        k
        for k, m in enumerate(marks)
        if m.registered and m.angle == 0 and abs(m.x - x[m.align] * MM) < max(m.scale, .25*m.width)
        and abs(m.y + {'bottom': -.8, 'top': .3, 'center': -.29}[m.vertical] * m.height
                - (box.y0 + box.y1) * MM / 2) < max(1.25*m.scale, .5*m.height)
    ]


def _tag_frames(page):
    """Recognize horizontal, closed KiCad tags with six connected segments.

    A centred font may leave several mm between the last ink and the
    electrical anchor.  Do not simply enlarge the tolerance for all rows.
    """
    for path in page.get_drawings():
        items = path['items']
        if (path.get('color') is None or (path.get('stroke_opacity') or 0) <= .01
                or len(items) != 6 or not all(i[0] == 'l' for i in items)):
            continue
        if any(abs(a[2] - b[1]) > .05 for a, b in zip(items, items[1:] + items[:1])):
            continue
        a, b, c, d, e, f = [i[1] for i in items]
        if (abs(a.y - d.y) > .05 or abs(b.y - c.y) > .05 or abs(e.y - f.y) > .05
                or abs(b.x - f.x) > .05 or abs(c.x - e.x) > .05
                or abs((b.y + f.y) / 2 - a.y) > .05 or abs(f.y - b.y) < 1
                or not (a.x <= b.x < c.x <= d.x or d.x <= c.x < b.x <= a.x)):
            continue
        yield path['rect'], a


def _cad_adjacent(box, mark, cad_labels, connectors, tags=()):
    """Corroborate a crowded row by both KiCad anchors. Never use targets."""
    if mark.align not in ('left', 'right'):
        return []
    out = []
    for name, r in connectors:
        # A left-anchored address follows the name. A right anchor precedes it.
        dist = box.x0 - r.x1 if mark.align == 'left' else r.x0 - box.x1
        if not (
            0 <= dist * MM <= 8 and abs(r.y0 + r.y1 - box.y0 - box.y1) <= max(box.height, r.height) * 0.5
        ):
            continue
        containers = [(rect, tip) for rect, tip in tags
                      if (rect + (-.5, -.5, .5, .5)).contains(r)]
        for lab in cad_labels:
            if not lab.registered or lab.angle not in (0, 180):
                continue
            if containers and not lab.local:
                if len(containers) != 1:
                    continue
                rect, tip = containers[0]
                side = rect.x0 if lab.angle == 0 else rect.x1
                if (abs(tip.x - side) > .05 or abs(lab.x - tip.x * MM) > .2
                        or abs(lab.y - tip.y * MM) > .2):
                    continue
            elif not r.x0 * MM - 2 < lab.x < r.x1 * MM + 2:
                continue
            # A local net name can be raised over a line. Global labels
            # in boxes must share the source y coordinate with the address.
            if abs(lab.y - mark.y) < 0.2 or (lab.local and 0 < lab.y - mark.y < r.height * MM * 1.25):
                out.append((name, lab.text))
    return out


def _caption_box(label, signal, text, caption, connectors, segments, match):
    """Anchor a link at the signal itself, not just at a nearby page number."""
    import pymupdf as fitz

    if signal:
        printed = ''.join(label.text.split())
        number = ''.join(text.split())
        caption_text = ''.join(signal.split())
        start = len(number) if printed == number + caption_text else 0
        count = len(caption_text)
        if len(printed) == len(label.glyphs) and count:
            glyphs = label.glyphs[start:start + count]
            box = fitz.Rect(glyphs[0])
            for rect in glyphs[1:]:
                box |= rect
            return box
        return None
    kind = 'row' if match == 'cad_row' else match
    hits = [r for t, r in connectors if t == caption and
            _nearby(label.rect, [(t, r)], segments) == [(t, kind)]]
    return hits[0] if len(hits) == 1 else None


def _read_contours(page, names, marks, cad_labels, printed, report):
    """Supplement ordinary PDF text only at independently authored sites."""
    from outlineproof import Reader

    reader = None
    has_hints = None
    failures = set()
    targets = list(enumerate(marks))
    # A separate number needs its independently located signal too. Do
    # not turn ordinary KiCad labels elsewhere into inter-sheet addresses.
    numeric = [m for m in marks if NUMBERS.fullmatch(m.text)]
    for lab in cad_labels:
        if lab.text in names and lab.face and any(
                abs(lab.y-m.y) <= max(6*m.scale, m.height*2.35)
                and abs(lab.x-m.x) <= 8*m.scale+lab.width*(len(lab.text)+2) for m in numeric):
            targets.append((None, lab))
    for k, mark in targets:
        address = k is not None
        if any((bool(_inline(label, names)) if address else label.text in names)
               and _cad_position(label.rect, [mark]) for label in printed if label.mode != -1):
            continue
        if not mark.face:
            if has_hints is None:
                has_hints = any(s['type'] == 3 for s in page.get_texttrace())
            if not has_hints:
                continue  # preserve source_unread for missing ordinary text
        if reader is None:
            reader = Reader(page)
        label, issue = reader.read(mark)
        if issue:
            reason = issue['reason']
            code = reason if reason.startswith('search_') else 'visibility_unconfirmed'
            report['review'].append(dict(code=code, sheet=page.number+1,
                                         mm=[round(mark.x, 3), round(mark.y, 3)],
                                         text=mark.text, **issue))
        if label:
            printed.append(label)
            report['outline_labels'] += int(address)
        elif address:
            failures.add(k)
    return failures


@dataclass(frozen=True)
class Transition:
    sheet: int
    net: str
    xy: list
    box: object
    target: int
    view: object
    zone: str = ''
    target_zone: str = ''


def _read_page(page, names, required, require_links, report, annotations, focus, grid):
    from visualaudit import visible_labels, _paths
    from outlineproof import search_issue

    index = page.number + 1
    if page.rotation:
        raise ValueError(f'Лист {index}. Для повёрнутой страницы нужна отдельная проверка')
    printed, seen = [], set()
    for label in visible_labels(page):
        sig = label.text, tuple(map(tuple, label.glyphs))
        if sig not in seen:
            printed.append(label)
            seen.add(sig)
    marks, cad_labels = ([_on_page(m, page) for m in group] for group in annotations)
    if report['require_source'] and any(not m.registered for m in marks + cad_labels):
        raise ValueError(f'Лист {index}. Проверь формат KiCad и равномерность масштаба PDF')
    report['source_labels'] += len(marks)
    failures = _read_contours(page, names, marks, cad_labels, printed, report)
    connectors = [(label.text, label.rect) for label in printed if label.text in names]
    links = page.get_links()
    used = set()
    found = Counter()
    segments = None
    tags = None
    trace = None
    for label in printed:
        inline = _inline(label, names)
        if inline is None:
            # Do not silently interpret a zone as a second sheet number.
            if _malformed(label.text, names):
                report['review'].append(
                    dict(
                        code='address_format',
                        sheet=index,
                        mm=[round(v * MM, 2) for v in label.rect.tl],
                        text=label.text,
                    )
                )
            continue
        signal, text = inline
        xy = [round(v * MM, 2) for v in label.rect.tl]

        def review(code, **values):
            report['review'].append(dict(code=code, sheet=index, mm=xy, text=text, **values))

        zone_match = ZONE.fullmatch(text)
        if zone_match and grid is None:
            review('address_format', reason='zone_grid_required')
            continue
        if grid is not None and not zone_match:
            review('zone_required')
        target_zone = zone_match[2] if zone_match else ''
        if label.mode in (0, 1):
            if trace is None:
                trace = [s for s in page.get_texttrace() if s['type'] == 3]
            issue = search_issue(label, trace)
            if issue:
                review(issue['reason'], printed=label.text, **issue)
        report['labels'] += 1
        data = _link_status(label, text, page, links, signal)
        targets = [target for target, _, _ in data]
        if len(set(targets)) != len(targets):
            review('duplicate_destination')
        for dest, status, i in data:
            report['numbers'] += 1
            if i is not None:
                used.add(i)
            if status == 'matched':
                report['matched_links'] += 1
            elif require_links or status != 'none':
                review('link_' + status, expected=dest)
        if zone_match:
            hits = _zone_links(label, text, signal, links)
            indices = {k for group in hits for k in group}
            used.update(indices)
            if any(len(group) > 1 for group in hits):
                review('zone_link_ambiguous')
            elif indices:
                # The zone isn't a second address. If it has an independent
                # action, the page and the view must agree with the number.
                from linkview import checked_view
                dest, status, i = data[0]
                if status != 'matched':
                    review('zone_link_unconfirmed')
                else:
                    try:
                        expected = checked_view(page.parent, links[i])
                        if any(checked_view(page.parent, links[k]) != expected for k in indices):
                            review('zone_link_changed', expected=dest)
                    except ValueError:
                        review('zone_link_unconfirmed')
        # Match by CAD location and kind before comparing name or number.
        matches = [k for k in _cad_position(label.rect, marks)
                   if bool(signal) != bool(NUMBERS.fullmatch(marks[k].text))]
        mark = None
        source_ok = False
        if len(matches) == 1:
            (k,) = matches
            mark = marks[k]
            found[k] += 1
            authored = _inline(mark, names)
            if found[k] > 1:
                review('duplicate_print')
            elif (not authored or authored[0] != signal or
                  ''.join(mark.text.split()) != ''.join(label.text.split())):
                review('source_changed', source=mark.text, printed=label.text)
            else:
                source_ok = True
        elif matches:
            review('source_uncertain')
        elif report['require_source']:
            review('source_missing', printed=label.text)
        confirmed = []
        if signal:
            near = [(signal, 'inline')]
        else:
            if segments is None:
                segments, _ = _paths(page)
            near = _nearby(label.rect, connectors, segments)
            if mark is not None:
                if tags is None:
                    tags = list(_tag_frames(page))
                confirmed = _cad_adjacent(label.rect, mark, cad_labels, connectors, tags)
                if len(confirmed) == 1 and (confirmed[0][0], 'row') in near:
                    painted, authored = confirmed[0]
                    if painted != authored:
                        review('caption_changed', source=authored, printed=painted)
                        source_ok = False
                    elif len(near) > 1:
                        near = [(painted, 'cad_row')]
        if len(near) != 1 or len(names[near[0][0]]) != 1:
            review('label_uncertain', candidates=sorted({n for t, _ in near for n in names[t]}))
            continue
        caption, match = near[0]
        box = _caption_box(label, signal, text, caption, connectors, segments, match)
        if source_ok and report['require_source'] and not signal:
            # A bare number is not evidence that the adjacent signal name
            # actually belongs to the source. Never choose by the destination.
            if not confirmed and box is not None:
                confirmed = [(caption, cad_labels[k].text) for k in _cad_position(box, cad_labels)]
            if box is None or len(confirmed) != 1 or confirmed[0] != (caption, caption):
                review('source_caption_unconfirmed', printed=caption,
                       candidates=sorted({value for _, value in confirmed}))
                source_ok = False
        report['source_matched'] += int(source_ok)
        net = names[caption][0]
        if net not in required:
            if net not in report['common']:
                review('single_sheet', net=net)
            else:
                report['common_labels'] += 1
            continue
        from linkview import destination
        address = dict(sheet=index, net=net, targets=targets, mm=xy, association=match)
        zone = ''
        if grid is not None:
            zone = grid.caption(box)
            address.update(zone=zone, target_zone=target_zone)
            if not zone:
                review('zone_uncertain', net=net)
        report['addresses'].append(address)
        for dest, status, i in data:
            view = destination(page.parent, links[i], dest) if status == 'matched' else None
            focus.append(Transition(index, net, xy, box, dest, view, zone, target_zone))
    report['other_links'] += len(links) - len(used)
    for k, m in enumerate(marks):
        if not found[k] and k not in failures:
            report['review'].append(dict(code='source_unread', sheet=index, mm=[m.x, m.y], text=m.text))


def _verify_views(report, focus):
    """A working return address on the same net is more than a page match."""
    anchors = defaultdict(list)
    for route in focus:
        if route.box is not None:
            anchors[route.sheet, route.net, route.target].append(route)
    counts = Counter()
    for route in focus:
        sheet, net, xy, target, view = route.sheet, route.net, route.xy, route.target, route.view
        peers = anchors[target, net, sheet]
        if report['zoned']:
            # A correct link to a different occurrence of the very same net
            # must not validate the return path in the printed address.
            pair = [p for p in peers if route.target_zone and route.zone
                    and p.zone == route.target_zone and p.target_zone == route.zone]
            if len(pair) == 1:
                report['matched_zones'] += 1
            else:
                report['review'].append(dict(
                    code=('zone_ambiguous' if pair else
                          'zone_mismatch' if peers else 'zone_no_return'),
                    sheet=sheet, net=net, mm=xy, target=target,
                    zone=route.zone, target_zone=route.target_zone,
                    returns=[dict(zone=p.zone, target_zone=p.target_zone) for p in peers],
                ))
            peers = pair
        if view is None:
            counts['missing_or_wrong'] += 1
            continue
        hits = [p.box for p in peers]
        status = view.covers(hits)
        counts[status] += 1
        if status == 'matched':
            continue
        if status in ('page', 'uncertain', 'no_anchor') and not report['require_focus']:
            continue
        report['review'].append(dict(
            code='view_' + status, sheet=sheet, net=net, mm=xy, target=target,
            target_anchors=len(hits), mode=view.mode,
            view_mm=[round(v * MM, 2) for v in view.box],
            anchors_mm=[[round(v * MM, 2) for v in b] for b in hits[:3]],
        ))
    report['views_by_status'] = dict(sorted(counts.items()))
    report['focused_links'] = counts['matched']
    report['unassigned_numbers'] = report['numbers'] - len(focus)


def _routes(report, required):
    """Accept an explicit chain of reciprocal transitions, not only a clique."""
    edges = defaultdict(set)
    for addr in report['addresses']:
        net, page = addr['net'], addr['sheet']
        for target in addr['targets']:
            if target == page or target not in required[net] or page not in required[net]:
                report['review'].append(
                    dict(code='off_route', target=target, endpoints=sorted(required[net]), **addr)
                )
            else:
                edges[net, page].add(target)
    covered = 0
    for net, anchors in sorted(required.items()):
        members = set(anchors)
        missing = sorted(i for i in members if not edges[net, i])
        if missing:
            report['review'].append(
                dict(
                    code='missing_address',
                    net=net,
                    examples=[dict(sheet=i, pin=anchors[i]) for i in missing],
                )
            )
        seen, pending = set(), [min(members)]
        while pending:
            page = pending.pop()
            if page in seen:
                continue
            seen.add(page)
            pending.extend(edges[net, page] - seen)
        if members != seen and not missing:
            report['review'].append(
                dict(code='disconnected', net=net, reachable=sorted(seen), separate=sorted(members - seen))
            )
        one_way = [(i, j) for i in sorted(members) for j in sorted(edges[net, i]) if i not in edges[net, j]]
        if one_way:
            report['review'].append(dict(code='check_return', net=net, directions=one_way))
        if not one_way and members == seen and not missing:
            covered += 1
    report['connected_signals'] = covered


def inspect(pdf, pages, endpoints_by_name, annotations=None, *, common=(), require_links=False,
            require_focus=False, trailing_pages=0, zones=None, require_source=False):
    import pymupdf as fitz
    import sheetzones

    if type(trailing_pages) is not int or trailing_pages < 0:
        raise ValueError('Укажи целое число страниц после Э3 от нуля')
    require_links = bool(require_links or require_focus)
    if any(not 1 <= i <= pages for group in endpoints_by_name.values() for i in group):
        raise ValueError('Контакт находится за пределами Э3')
    required = {net: data for net, data in endpoints_by_name.items() if len(data) > 1}
    common = set(common)
    if common - set(required):
        raise ValueError(f'Нет таких межлистовых цепей в XML {sorted(common - set(required))}')
    for name in common:
        del required[name]
    if not required:
        raise ValueError('Не осталось межлистовых цепей для проверки адресов')
    names = _names(endpoints_by_name)
    result = dict(
        pages=pages,
        common=sorted(common),
        common_labels=0,
        expected_signals=len(required),
        terminal_pages=sum(map(len, required.values())),
        source_labels=0,
        source_matched=0,
        outline_labels=0,
        anchors={net: dict(sorted(data.items())) for net, data in sorted(required.items())},
        require_links=require_links,
        require_focus=require_focus,
        require_source=bool(require_source or zones is not None),
        zoned=zones is not None,
        matched_zones=0,
        trailing_pages=trailing_pages,
        labels=0,
        numbers=0,
        matched_links=0,
        other_links=0,
        addresses=[],
        review=[],
    )
    focus = []
    with fitz.open(str(pdf)) as doc:
        if doc.needs_pass or not doc.is_pdf or len(doc) != pages + trailing_pages:
            raise ValueError(f'Нужен доступный PDF из {pages} листов Э3 и {trailing_pages} следующих страниц')
        grids = sheetzones.load(zones, doc, pages) if zones is not None else {}
        for i in range(pages):
            page = doc[i]
            _read_page(
                page,
                names,
                required,
                require_links,
                result,
                annotations[page.number + 1] if annotations is not None else ([], []),
                focus,
                grids.get(i+1),
            )
    _routes(result, required)
    _verify_views(result, focus)
    result['reviews_by_code'] = dict(sorted(Counter(item['code'] for item in result['review']).items()))
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('root', type=Path, help='Корень проекта KiCad')
    cli.add_argument('xml', type=Path, help='Новый экспорт kicadxml этого проекта')
    cli.add_argument('pdf', type=Path, help='PDF начинается с листов Э3 1…N')
    cli.add_argument('--zones', type=Path, help='Карта границ зон PDF в мм. Формат адреса (2, 3A)')
    cli.add_argument('--require-source', action='store_true',
                     help='Потребовать исходную надпись KiCad для каждого адреса. Включено с --zones')
    cli.add_argument('--common', action='append', default=[], help='Отдельно проверенная общая цепь')
    cli.add_argument(
        '--require-links', action='store_true', help='Потребовать ссылку на каждой цифре адреса'
    )
    cli.add_argument('--require-focus', action='store_true',
                     help='Проверить приближение к видимой ответной метке в каждом переходе /FitR')
    cli.add_argument('--trailing-pages', type=int, default=0,
                     help='Точное число дополнительных страниц после Э3. Их содержимое не проверяется')
    cli.add_argument('--brief', action='store_true', help='Опустить таблицы контактов и считанных адресов')
    args = cli.parse_args()
    try:
        pages, nets, annotations = endpoints(
            args.root, args.xml, check_source=args.require_source or args.zones is not None
        )
        report = inspect(
            args.pdf, pages, nets, annotations, common=args.common, require_links=args.require_links,
            require_focus=args.require_focus, trailing_pages=args.trailing_pages,
            zones=args.zones, require_source=args.require_source,
        )
    except (
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        OSError,
        ET.ParseError,
        ImportError,
        RuntimeError,
    ) as err:
        cli.error(str(err))
    if args.brief:
        report.pop('addresses')
        report.pop('anchors')
    print(json.dumps(report, indent=None if args.brief else 2, ensure_ascii=False))
    return int(bool(report['review']))


if __name__ == '__main__':
    sys.exit(main())
