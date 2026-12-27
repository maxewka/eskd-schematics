"""Audit selectable text and linear paths in PDF sheets. Save a separate review copy."""
import argparse
import csv
from functools import lru_cache
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile

import pymupdf as fitz


MM = 25.4 / 72
# These are conservative detection thresholds, not dimensional requirements.
MARGIN = .5
GLYPH_OVERLAP = .33
KINDS = {
    "overlap": ("Наложение надписей", "Разнеси надписи и сверь соседние позиции."),
    "overprint": ("Повторная печать подписи", "Проверь, не дублирует ли слой ту же подпись."),
    "crossing": ("Линия пересекает текст", "Проверь проводник, границу таблицы или выноску."),
    "frame": ("Текст за рабочей рамкой", "Проверь поля и назначение дополнительной графы."),
    "outside": ("Текст полностью за обрезом", "Сверь CropBox с исходным форматом и составом листа."),
    "lost_glyphs": ("Часть надписи не видна", "Сверь обрезку, маски и контраст отдельных знаков."),
    "hidden": ("Невидимый текстовый слой", "Сверь печатное изображение с поисковым слоем."),
    "obscured": ("Подписи без видимого следа", "Проверь непрозрачные маски и цвет печати."),
    "edge": ("Текст у края листа", "Проверь обрезку и масштаб печати."),
    "position": ("Повтор позиции", "Сверь секции, повторные изображения и область нумерации."),
    "no_text": ("Нет видимого текста для анализа", "Проверь растровый или контурный лист вручную."),
    "skipped": ("Часть текста вне проверки", "Проверь кодировку и ориентацию надписей."),
}
POSITION = re.compile(r"([A-Z]+)[1-9][0-9]*[*]?")


@lru_cache(maxsize=1)
def _codes():
    source = Path(__file__).resolve().parents[1] / "references" / "codes.csv"
    with source.open(encoding="utf-8-sig", newline="") as stream:
        return {row["Код"] for row in csv.DictReader(stream)}



@dataclass
class Label:
    text: str
    glyphs: list
    rect: fitz.Rect
    order: int
    mode: int


def _union(boxes):
    result = fitz.Rect(boxes[0])
    for r in boxes[1:]:
        result |= r
    return result


def _ink_box(ch, span):
    """Approximate upright body of a glyph instead of using the font's full line height."""
    code, _, (x, y), bbox = ch
    dx, dy = span["dir"]
    size = span["size"]
    letter = chr(code)
    box = fitz.Rect(bbox)
    advance = box.width if abs(dx) > .99 else box.height
    if advance <= .01 or size <= .01:
        return None
    low = -.15 if letter in "gjpqyруфдцщ" else .015
    high = .54 if letter.islower() and letter not in "бфbdfhklt" else .705
    if letter in "-−–—=+":
        low, high = .17, .49
    elif letter in ".,":
        low, high = -.05, .2
    pts = [(x + dx * along + dy * h * size, y + dy * along - dx * h * size)
           for along in (advance * .07, advance * .93) for h in (low, high)]
    xs, ys = zip(*pts)
    return fitz.Rect(min(xs), min(ys), max(xs), max(ys))


def _labels(page, counts):
    """Join font subsets emitted in the same painting operation, with baseline checks."""
    labels = []
    letters, boxes = [], []
    previous = None

    def flush():
        if boxes:
            labels.append(Label(" ".join("".join(letters).split()), boxes.copy(),
                                _union(boxes), previous[0], previous[1]))
        letters.clear()
        boxes.clear()

    for span in page.get_texttrace():
        chars = span["chars"]
        if span["type"] not in (0, 1) or span.get("opacity", 1) <= .01:
            counts["invisible_chars"] += len(chars)
            continue
        dx, dy = span["dir"]
        if span.get("wmode") or min(abs(dx), abs(dy)) > .001:
            counts["unsupported_chars"] += len(chars)
            continue
        key = (span["seqno"], span["type"], round(dx), round(dy))
        for ch in chars:
            code, _, (x, y), bounds = ch
            if not 0 <= code <= 0x10ffff or 0xd800 <= code <= 0xdfff:
                counts["unsupported_chars"] += 1
                continue
            symbol = chr(code)
            along, across = x * dx + y * dy, y * dx - x * dy
            if previous:
                gap = along - previous[4]
                if (previous[:4] != key or abs(previous[5] - across) > .45
                        or gap > span["size"] or gap < -span["size"] * .27):
                    flush()
                elif gap > span["size"] * .22:
                    letters.append(" ")
            previous = key + (along + (fitz.Rect(bounds).width if abs(dx) > .99 else fitz.Rect(bounds).height), across)
            if symbol.isspace():
                letters.append(" ")
                continue
            r = _ink_box(ch, span)
            if r is not None:
                letters.append(symbol)
                boxes.append(r)
    flush()
    return labels


def _paths(page):
    """Ordinary stroked lines, table rectangles, and later opaque rectangular masks."""
    segments, masks = [], []
    for path in page.get_drawings():
        items = path["items"]
        if (len(items) == 1 and items[0][0] == "re" and path.get("fill") is not None
                and (path.get("fill_opacity") or 0) > .98):
            masks.append((path["seqno"], items[0][1]))
        if path.get("color") is None or (path.get("stroke_opacity") or 0) <= .01:
            continue
        if (path.get("width") or 0) * MM > 1.5:
            continue
        for item in items:
            if item[0] == "re":
                r = item[1]
                edges = ((r.tl, r.tr), (r.tr, r.br), (r.br, r.bl), (r.bl, r.tl))
            elif item[0] == "l":
                edges = [(item[1], item[2])]
            else:
                continue
            for a, b in edges:
                if abs(a - b) * MM >= 2.5:
                    segments.append((a, b, path["seqno"]))
    return segments, masks


def _hit(a, b, box):
    """Clip segment against the interior of a character rectangle."""
    first, last = 0., 1.
    for start, delta, lo, hi in ((a.x, b.x-a.x, box.x0, box.x1), (a.y, b.y-a.y, box.y0, box.y1)):
        pad = (hi - lo) * .14
        if abs(delta) < .001:
            if not lo + pad < start < hi - pad:
                return None
        else:
            lhs, rhs = sorted(((lo+pad-start)/delta, (hi-pad-start)/delta))
            first, last = max(first, lhs), min(last, rhs)
            if last <= first:
                return None
    return a + (b - a) * ((first + last) / 2)


class _Proof:
    """Bounded grayscale rendering used to reject fully blank or masked regions."""
    def __init__(self, page):
        self.rotation = page.rotation_matrix
        self.scale = min(3., 3600 / max(page.rect.width, page.rect.height))
        matrix = fitz.Matrix(self.scale, self.scale)
        self.image = page.get_pixmap(matrix=matrix, colorspace=fitz.csGRAY, annots=True)
        self.samples = self.image.samples_mv
        # A comment can obscure a real number or supply all of its apparent
        # ink. Check both the sheet itself and its annotated appearance.
        self.renders = [self.samples]
        if page.annot_xrefs():
            self.base = page.get_pixmap(matrix=matrix, colorspace=fitz.csGRAY, annots=False)
            self.renders.append(self.base.samples_mv)

    def has_contrast(self, box):
        r = (box * self.rotation * self.scale).irect & self.image.irect
        if r.is_empty:
            return False
        for samples in self.renders:
            lo, hi = 255, 0
            for y in range(r.y0, r.y1):
                start = y * self.image.stride + r.x0
                row = samples[start:start+r.width]
                lo, hi = min(lo, min(row)), max(hi, max(row))
                if hi-lo >= 24:
                    break
            else:
                return False
        return True

    def stroke(self, point, unit):
        hits = 0
        for i in range(-5, 6):
            q = (point + unit * (i * .56)) * self.rotation * self.scale
            x, y = int(q.x), int(q.y)
            if 0 <= x < self.image.width and 0 <= y < self.image.height:
                hits += self.samples[y*self.image.stride+x] < 210
        return hits >= 8


def _tables(page, segments):
    """Skip isolated position tokens inside framed, subdivided tables."""
    for drawing in page.get_drawings():
        for item in drawing["items"]:
            if item[0] != "re":
                continue
            r = item[1]
            if not (14 <= r.width*MM <= 200 and 8 <= r.height*MM <= 290):
                continue
            for a, b, _ in segments:
                if ((r.y0+3 < a.y < r.y1-3 and abs(a.y-b.y)<.2 and
                     abs(min(a.x,b.x)-r.x0)<.5 and abs(max(a.x,b.x)-r.x1)<.5)
                        or (r.x0+3 < a.x < r.x1-3 and abs(a.x-b.x)<.2 and
                            abs(min(a.y,b.y)-r.y0)<.5 and abs(max(a.y,b.y)-r.y1)<.5)):
                    yield r
                    break


def _mask(order, point, masks):
    return any(z > order and r.contains(point) for z, r in masks)


def _same(a, b):
    return a.text == b.text and max(abs(x-y) for x, y in zip(a.rect, b.rect)) < .55


def _overlap(a, b):
    intersection = a.rect & b.rect
    if intersection.is_empty:
        return False
    # Ignore whitespace and very small side bearings, not just bounding box overlaps.
    for x in a.glyphs:
        if not x.intersects(intersection):
            continue
        for y in b.glyphs:
            overlap = x & y
            if overlap.get_area() > GLYPH_OVERLAP * min(x.get_area(), y.get_area()):
                return True
    return False


def _visible(page, candidates, counts, masks, proof):
    area = page.rect * page.derotation_matrix
    labels = []
    for label in candidates:
        r = label.rect
        if not r.intersects(area):
            counts["outside_labels"] += 1
            continue
        if (any(z > label.order and mask.contains(r) for z, mask in masks)
                or not proof.has_contrast(r)):
            counts["blank_labels"] += 1
            continue
        if (labels and label.mode == 1 and labels[-1].mode == 0
                and label.order == labels[-1].order+1 and _same(label, labels[-1])):
            # PDF fill + stroke mode can produce two successive operations.
            continue
        labels.append(label)
    return labels


def _lost_glyphs(label, proof, masks):
    """Include polarity, decimal and address delimiters in contrast checks."""
    missing = 0
    nearby = [r for order, r in masks if order > label.order and r.intersects(label.rect)]
    for ch, box in zip("".join(label.text.split()), label.glyphs):
        # A replacement glyph can restore contrast under a partial mask.
        # Use the same substantial overlap threshold as for competing text.
        if any((m & box).get_area() > GLYPH_OVERLAP * box.get_area() for m in nearby):
            missing += 1
        elif ((ch.isalnum() or ch in "(),.+-−")
              and min(box.width, box.height) * proof.scale >= 2 and not proof.has_contrast(box)):
            missing += 1
    return missing


def _conflicting_text(labels):
    """Reject both readings when different painted glyphs share the same space."""
    conflict = set()
    active = []
    for i in sorted(range(len(labels)), key=lambda k: labels[k].rect.y0):
        label = labels[i]
        r = label.rect
        active = [j for j in active if labels[j].rect.y1 > r.y0]
        for j in active:
            other = labels[j]
            # Keep each occurrence of an identical string. The caller needs
            # both placements to distinguish exact redraws from shifted ones.
            if (other.rect.x1 > r.x0 and other.rect.x0 < r.x1
                    and other.text != label.text and _overlap(other, label)):
                conflict.update((i, j))
        active.append(i)
    return conflict


def _crossings(labels, segments, masks, proof):
    """Find visible strokes in glyph interiors, sweeping both lists in Y."""
    ordered = sorted(segments, key=lambda v: min(v[0].y, v[1].y))
    i, nearby = 0, []
    for k in sorted(range(len(labels)), key=lambda j: labels[j].rect.y0):
        label = labels[k]
        r = label.rect
        while i < len(ordered) and min(ordered[i][0].y, ordered[i][1].y) <= r.y1:
            nearby.append(ordered[i])
            i += 1
        nearby = [s for s in nearby if max(s[0].y, s[1].y) >= r.y0]
        for a, b, order in nearby:
            if max(a.x,b.x) < r.x0 or min(a.x,b.x) > r.x1 or min(a.y,b.y) > r.y1:
                continue
            for box in label.glyphs:
                q = _hit(a, b, box)
                if q is None or _mask(order, q, masks):
                    continue
                if proof.stroke(q, (b-a) / abs(b-a)):
                    yield k, q
                    break
            else:
                continue
            break


def visible_labels(page):
    """Only unambiguous printed labels may attest an expected token."""
    counts = Counter()
    candidates = _labels(page, counts)
    if not candidates:
        return []
    segments, masks = _paths(page)
    proof = _Proof(page)
    area = page.rect * page.derotation_matrix
    labels = _visible(page, candidates, counts, masks, proof)
    conflict = _conflicting_text(labels)
    # A wire through a blank white inscription can provide contrast in every
    # glyph. The same geometry is a crossing in the full visual report.
    conflict.update(i for i, _ in _crossings(labels, segments, masks, proof))
    return [label for i, label in enumerate(labels)
            if i not in conflict and area.contains(label.rect) and not _lost_glyphs(label, proof, masks)]


def printed_outlines(display, area, paths, height):
    """Compare final pixels, including annotations, with isolated verified paths.

    Only the inter-sheet checker calls this, after shape and CAD checks.
    No trace (including render mode 3) is promoted to a visible label.
    The reference contains *only* the proposed glyph paths on blank paper.
    """
    boxes = [p['rect'] for p in paths]
    rect = _union(boxes)
    if not area.contains(rect):
        return dict(reason='cropped')
    scale = min(40, 100 / height)
    margin = .045 * height
    clip = (rect + (-margin, -margin, margin, margin)) & area
    if (clip.width * scale > 10000 or clip.height * scale > 320
            or min(box.height * scale for box in boxes) < 3):
        return dict(reason='resolution')
    matrix = fitz.Matrix(scale, scale)
    # Render on the same pixel grid to distinguish extra ink (e.g. another
    # digit, a line or an opaque fill) from antialiasing at a glyph edge.
    with fitz.open() as ref:
        page = ref.new_page(width=area.width, height=area.height)
        shape = page.new_shape()
        for path in paths:
            for _, a, b in path['items']:
                shape.draw_line(a, b)
            shape.finish(color=None, fill=(0, 0, 0), closePath=False,
                         even_odd=path.get('even_odd', False))
        shape.commit()
        ideal = page.get_pixmap(matrix=matrix, clip=clip, colorspace=fitz.csGRAY)
    final = display.get_pixmap(matrix=matrix, clip=clip, colorspace=fitz.csGRAY, alpha=False)
    if final.irect != ideal.irect:
        return dict(reason='crop_grid')
    black, paint = ideal.samples_mv, final.samples_mv
    # Test each character, not the average for the whole line. A missing
    # thin '1' must not disappear in a score for a long caption.
    worst = (0., 0)
    for k, box in enumerate(boxes):
        roi = (box * scale).irect & ideal.irect
        inside = lost = 0
        for y in range(roi.y0, roi.y1):
            pos = (y-ideal.y) * ideal.stride + roi.x0-ideal.x
            for i in range(pos, pos + roi.width):
                if black[i] < 30:
                    inside += 1
                    lost += paint[i] > 170
        if inside < 6:
            return dict(reason='resolution', glyph_index=k+1)
        # Italic bounding boxes can overlap. Report the most affected
        # sign rather than the first neighbouring box touched by a mask.
        worst = max(worst, (lost/inside, k))
    fraction, k = worst
    if fraction > .01:
        return dict(reason='missing_ink', glyph_index=k+1, lost_fraction=round(fraction, 3),
                    glyph_mm=[round(v * MM, 3) for v in boxes[k].tl])
    if any(b > 235 and p < 150 for b, p in zip(black, paint)):
        return dict(reason='extra_ink')
    return None


def _outside_frame(label, page):
    """Approximate print area for ordinary one-sided forms. Allow service inscriptions."""
    r = label.rect * page.rotation_matrix * MM
    w, h = page.rect.width * MM, page.rect.height * MM
    tolerance = .2
    if fitz.Rect(20-tolerance, 5-tolerance, w-5+tolerance, h-5+tolerance).contains(r):
        return False
    # Binding labels are vertical inside the lower strip. Do not ignore a horizontal ref there.
    if r.height > r.width and fitz.Rect(7.5, h-150.5, 20.2, h-4.5).contains(r):
        return False
    if (r.y0 >= h-5.2 and r.x0 >= 20 and r.x1 <= w-5+tolerance and
            re.fullmatch(r"Копировал|Формат\s*[AА][0-4]", label.text)):
        return False
    return True


def inspect(page, positions=False, *, frame=False, layers=False):
    """Return all findings in displayed CropBox coordinates, millimetres from top left."""
    counts = Counter(invisible_chars=0, unsupported_chars=0, blank_labels=0)
    candidates = _labels(page, counts)
    rotation = page.rotation_matrix
    area = page.rect * page.derotation_matrix
    issues = []

    def issue(kind, rect=None, text="", **values):
        entry = dict(kind=kind, title=KINDS[kind][0], action=KINDS[kind][1],
                     sheet=page.number+1, text=text, box_mm=None)
        if rect is not None:
            rb = rect * rotation
            entry["box_mm"] = [round(v*MM, 2) for v in rb]
        issues.append({**entry, **values})

    labels = []
    if candidates:
        segments, masks = _paths(page)
        proof = _Proof(page)
        labels = _visible(page, candidates, counts, masks, proof)
        positions_seen = {}
        tables = list(_tables(page, segments)) if positions else []
        active, unique = [], []
        for label in sorted(labels, key=lambda a: (a.rect.y0, a.rect.x0)):
            r = label.rect
            active = [a for a in active if a.rect.y1 > r.y0]
            repeated = next((a for a in active if _same(label, a)), None)
            if repeated:
                issue("overprint", r, label.text)
                continue
            for other in active:
                if _overlap(other, label):
                    issue("overlap", other.rect | r, f"{other.text} / {label.text}")
            active.append(label)
            unique.append(label)
            margin = min(r.x0-area.x0, r.y0-area.y0, area.x1-r.x1, area.y1-r.y1)*MM
            if margin < MARGIN:
                issue("edge", r, label.text, margin_mm=round(margin, 2))
            elif frame and _outside_frame(label, page):
                issue("frame", r, label.text)
            if margin >= 0:
                lost = _lost_glyphs(label, proof, masks)
                if lost:
                    counts["missing_chars"] += lost
                    issue("lost_glyphs", r, label.text, missing_chars=lost)
            match = POSITION.fullmatch(label.text) if positions else None
            if (match and match[1] in _codes()
                    and not any(t.contains(r) for t in tables)):
                key = label.text.rstrip("*")
                first = positions_seen.setdefault(key, label)
                if first is not label:
                    issue("position", r, label.text,
                          first_box_mm=[round(v*MM, 2) for v in first.rect * rotation])
        for k, contact in _crossings(unique, segments, masks, proof):
            label = unique[k]
            issue("crossing", label.rect, label.text,
                  contact_mm=[round(v*MM, 2) for v in contact * rotation])
    if counts["outside_labels"]:
        # Report the count only. Do not copy unprinted outside text into the index.
        issue("outside", text=f'Фрагментов вне видимого листа — {counts["outside_labels"]}')
    if layers and counts["invisible_chars"]:
        issue("hidden", text=f'Знаков в скрытом слое — {counts["invisible_chars"]}')
    if layers and counts["blank_labels"]:
        issue("obscured", text=f'Фрагментов без контраста — {counts["blank_labels"]}')
    if not labels:
        issue("no_text")
    elif counts["unsupported_chars"]:
        issue("skipped")
    counts["visible_labels"] = len(labels)
    issues.sort(key=lambda i: (i["box_mm"] or [0, -1])[1])
    return dict(sheet=page.number+1, rotation=page.rotation,
                size_mm=[round(v*MM, 2) for v in (page.rect.width, page.rect.height)],
                **counts), issues


def _accent(kind):
    if kind in ("overlap", "crossing", "edge", "lost_glyphs", "outside", "frame"):
        return "#BB342E"
    if kind in ("position", "overprint"):
        return "#A9580A"
    return "#496174"


def _review_font(font):
    """Prefer the selected drawing face. Offline inspection needs no download."""
    import ensure_gost
    from plot import font_path
    if font is not None or os.environ.get("ESKD_GOST_FONT"):
        return font_path(Path(font) if font is not None else None)
    try:
        return ensure_gost.ensure(offline=True)
    except FileNotFoundError:
        # A separate diagnostic index can still be created without a print face.
        return font_path(None, draft=True)


def _summary(source, report, font):
    """Compose clickable index pages with excerpts of the unchanged source."""
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen.canvas import Canvas
    font = _review_font(font)
    face = "Audit-" + sha256(font.read_bytes()).hexdigest()[:16]
    pdfmetrics.registerFont(TTFont(face, str(font)))
    result = BytesIO()
    w, h = A4
    canvas = Canvas(result, pagesize=A4, initialFontName=face, invariant=1)
    navy, gray, teal, pale = "#132E44", "#41596B", "#006A66", "#E1E9EB"

    def box(x, y, width, height, color):
        canvas.setFillColor(HexColor(color))
        canvas.rect(x, h-y-height, width, height, stroke=0, fill=1)

    def label(x, y, text, size, color=navy, limit=500):
        cleaned = "".join(c if ord(c) in pdfmetrics.getFont(face).face.charWidths else "?" for c in text[:256])
        while cleaned and pdfmetrics.stringWidth(cleaned, face, size) > limit:
            cleaned = cleaned[:-1]
        if len(cleaned) < len(text):
            cleaned = cleaned[:-3] + "..."
        canvas.setFont(face, size)
        canvas.setFillColor(HexColor(color))
        canvas.drawString(x, h-y, cleaned)

    findings = report["findings"]
    groups = [findings[i:i+7] for i in range(0,len(findings),7)] or [[]]
    links = []
    for num, group in enumerate(groups):
        box(0,0,w,100,navy)
        label(34,30,"ЕСКД    /    ПРОВЕРКА ПЕЧАТНОГО МАКЕТА",10,"#86E0D3")
        label(34,65,"Замечания к листам" if findings else "Результаты проверки",24,"#FFFFFF")
        label(35,86,report["source"],9,"#CBE3E9")
        label(34,124,f'Листов {len(source)}     •     Замечаний {len(findings)}',12,navy)
        label(440,124,f"Обзор   {num+1} / {len(groups)}",10,teal)
        if not findings:
            label(34,185,"В доступных объектах совпадений с шаблонами дефектов нет.",12,teal)
            label(34,213,"Проверь УГО, связи, размеры и весь текст в кривых вручную.",10,gray)
        for i, issue in enumerate(group):
            y = 144 + 87*i
            color = _accent(issue["kind"])
            page = source[issue["sheet"]-1]
            box(34,y,w-68,.7,pale)
            box(34,y+10,3,65,color)
            label(45,y+22,f'{issue["id"]:02d}   {issue["title"]}',11.6,color,335)
            body = issue["box_mm"]
            where = f'Лист {issue["sheet"]}'
            detail = issue["text"]
            if body is not None:
                cx,cy = (body[0]+body[2])/2,(body[1]+body[3])/2
                where += f"    x {cx:.1f} мм    y {cy:.1f} мм".replace(".",",")
                if "first_box_mm" in issue:
                    a, b, d, e = issue["first_box_mm"]
                    detail += f"    Первая метка    x {(a+d)/2:.1f} мм    y {(b+e)/2:.1f} мм".replace(".", ",")
                # Keep the sheet orientation the user sees, even when /Rotate is set.
                target = fitz.Rect([v/MM for v in body]) & page.rect
                cw = min(page.rect.width, max(39/MM,target.width+10/MM))
                ch = min(page.rect.height, max(cw*.36,target.height+5/MM))
                left = max(0, min(page.rect.width-cw, cx/MM-cw/2))
                top = max(0, min(page.rect.height-ch, cy/MM-ch/2))
                clip = fitz.Rect(left,top,left+cw,top+ch)
                scale = min(7, 640/cw, 330/ch)
                pix = page.get_pixmap(matrix=fitz.Matrix(scale,scale), clip=clip, annots=True)
                aspect = min(154/pix.width,62/pix.height)
                wi, he = aspect*pix.width, aspect*pix.height
                box(392,y+9,169,68,pale)
                box(393,y+10,167,66,"#FFFFFF")
                canvas.drawImage(ImageReader(BytesIO(pix.tobytes("png"))),
                                 476.5-wi/2,h-y-43-he/2,wi,he)
            label(45,y+39,where,9.3,gray,330)
            label(45,y+55,detail,10,navy,330)
            label(45,y+71,issue["action"],8.7,gray,330)
            links.append((num,fitz.Rect(34,y,w-34,y+86),len(groups)+issue["sheet"]-1))
        box(34,765,w-68,.9,teal)
        label(34,785,"Нажми строку для перехода к листу. Центр рамки отсчитывается от левого верхнего угла.",9,teal,530)
        label(34,804,"Подсветка показывает места для сверки. Окончательное решение принимает проверяющий.",9,gray,530)
        label(34,822,"Копия для проверки. Изменения в исходный документ не вносились.",9,gray,530)
        canvas.showPage()
    canvas.save()
    return result.getvalue(), links, face


def _mark(page, issues, face):
    """Draw the review overlays in visible sheet coordinates, on the copied page only."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfgen.canvas import Canvas
    used = []
    inverse = page.derotation_matrix
    area = page.rect
    proof = _Proof(page)
    data = BytesIO()
    overlay = Canvas(data, pagesize=(area.width, area.height), initialFontName=face, invariant=1)
    size = 9
    overlay.setFont(face, size)
    overlay.setFillColorRGB(1,1,1)

    def cost(rect):
        if not area.contains(rect) or any(t.intersects(rect) for t in used):
            return float("inf")
        region = (rect*proof.scale).irect & proof.image.irect
        count = 0
        for y in range(region.y0, region.y1, 2):
            offset = y*proof.image.stride
            count += sum(proof.samples[offset+x] < 215 for x in range(region.x0,region.x1,2))
        return count

    marks = []
    first_boxes = set()
    for issue in issues:
        marks.append(issue)
        if "first_box_mm" in issue:
            first = tuple(issue["first_box_mm"])
            if first not in first_boxes:
                marks.append({**issue, "box_mm": first})
                first_boxes.add(first)
    # PyMuPDF drawing on a rotated non-zero CropBox can offset all objects.
    # Work in the unrotated coordinate system, then restore the review page.
    angle = page.rotation
    if angle:
        page.set_rotation(0)
    for issue in marks:
        if issue["box_mm"] is None:
            continue
        r = fitz.Rect([v/MM for v in issue["box_mm"]]) & area
        r = (r+(-3,-3,3,3)) & (area+(1,1,-1,-1))
        if r.is_empty:
            continue
        color = tuple(int(_accent(issue["kind"])[k:k+2],16)/255 for k in (1,3,5))
        page.draw_rect(r * inverse, color=color, width=1.15, overlay=True)
        number = str(issue["id"])
        width = max(14,6+pdfmetrics.stringWidth(number, face, size))
        points = [(r.x1+2,r.y0), (r.x0-width-2,r.y0), (r.x0,r.y0-15),
                  (r.x1-width,r.y1+2), (r.x0,r.y1+2), (r.x1-width,r.y0-15)]
        candidates = [fitz.Rect(x,y,x+width,y+13) for x,y in points]
        badge = min(candidates,key=cost)
        if math.isinf(cost(badge)):
            continue
        used.append(badge)
        page.draw_rect(badge * inverse, color=color, fill=color, width=.1, overlay=True)
        overlay.drawCentredString(badge.x0+width/2,area.height-badge.y0-9.3,number)
    if used:
        # Embed only a subset for the digits. Keep the annotated original's
        # font resources and coordinate system independent of this overlay.
        overlay.showPage()
        overlay.save()
        with fitz.open(stream=data.getvalue(),filetype="pdf") as layer:
            page.show_pdf_page(page.rect, layer, 0, rotate=angle, overlay=True)
    if angle:
        page.set_rotation(angle)


def audit(source, destination, *, positions=False, font=None, frame=False, layers=False):
    """Build the report atomically, never replacing an existing destination."""
    source, destination = Path(source), Path(destination)
    if destination.exists():
        raise FileExistsError(f"Каталог уже существует. Выбери новое имя для {destination}")
    if not source.is_file():
        raise FileNotFoundError(source)
    raw = source.read_bytes()
    report = dict(source=source.name, sha256=sha256(raw).hexdigest(),
                  coordinates="мм от верхнего левого угла видимого листа, X вправо, Y вниз",
                  options={"positions":positions, "edge_mm":MARGIN, "frame":frame, "layers":layers},
                  sheets=[],findings=[])
    with fitz.open(stream=raw,filetype="pdf") as doc:
        if doc.needs_pass or not doc.is_pdf or not len(doc):
            raise ValueError("Нужен открытый PDF хотя бы с одним листом")
        by_page = defaultdict(list)
        for page in doc:
            counts, issues = inspect(page, positions, frame=frame, layers=layers)
            report["sheets"].append(counts)
            for issue in issues:
                issue["id"] = len(report["findings"]) + 1
                report["findings"].append(issue)
                by_page[page.number].append(issue)
        report["counts"] = dict(Counter(i["kind"] for i in report["findings"]))
        front, links, face = _summary(doc,report,font)
        destination.parent.mkdir(exist_ok=True,parents=True)
        with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
            stage = Path(tmp)/"output"
            stage.mkdir()
            with fitz.open(stream=front,filetype="pdf") as review:
                start = len(review)
                report["index_pages"] = start
                review.insert_pdf(doc, links=False, annots=False)
                for i, issues in by_page.items():
                    _mark(review[start+i],issues,face)
                for num,rect,index in links:
                    review[num].insert_link(dict(kind=fitz.LINK_GOTO,page=index,
                                                 to=fitz.Point(0,0),**{"from":rect}))
                review.set_toc([[1,"Результаты проверки",1]]+
                               [[1,f"Исходный лист {i+1}",start+i+1] for i in range(len(doc))])
                review.set_metadata({"title":f"Проверка макета • {source.name}"})
                review.save(stage/"review.pdf",garbage=4,deflate=True)
            (stage/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",
                                             encoding="utf-8")
            stage.rename(destination)
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="Поиск возможных дефектов печатного макета Э3 и ПЭ3")
    cli.add_argument("source",type=Path,help="Исходный PDF")
    cli.add_argument("destination",type=Path,help="Новый каталог для review.pdf и report.json")
    cli.add_argument("--positions",action="store_true",help="Дополнительно искать повтор позиций на одном листе")
    cli.add_argument("--frame", action="store_true", help="Искать текст за полями 20/5/5/5 мм")
    cli.add_argument("--layers", action="store_true", help="Отмечать скрытый текст и полностью перекрытые подписи")
    cli.add_argument("--font",type=Path,help="Прямой TTF с кириллицей для листов обзора")
    cli.add_argument("--strict",action="store_true",help="Завершить с кодом 1 при наличии замечаний")
    args = cli.parse_args()
    try:
        result = audit(args.source,args.destination,positions=args.positions, font=args.font,
                       frame=args.frame, layers=args.layers)
    except (ValueError,OSError,RuntimeError,ImportError) as exc:
        cli.error(str(exc))
    print("Листов",len(result["sheets"]),"• Замечаний",len(result["findings"]))
    print(args.destination/"review.pdf")
    print(args.destination/"report.json")
    sys.exit(1 if args.strict and result["findings"] else 0)
