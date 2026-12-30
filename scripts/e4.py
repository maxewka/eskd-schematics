"""Э4 по монтажному CSV. Плоские двухсторонние соединения с таблицами контактов."""
import argparse
from collections import Counter
from hashlib import sha256
from html import escape
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

import pymupdf as fitz
from fontTools.ttLib import TTLibError
from reportlab.pdfbase.ttfonts import TTFError
from drawing_print import (PrintCircuit, centred_span, text_size, check_print,
                           print_arguments, print_settings, render_sheet)
from connectivity import read_pins
from connectors import ROW, HEIGHT, MARGIN, column_width, header_lines
from pdfcheck import MM, check_frame, inspect, read_version
from pe3pdf import Lettering
from wiring import check_table, endpoint, generate as table_pdf, paginate as table_pages, read_schedule


# Millimetres in A3 landscape, coordinates measured from the top left.
MID, LEFT = 217.5, 117
MAX_ROWS, USABLE = 12, 202
TRUNK = 154


def cable_usage(rows):
    """Recognise only simple «марка N×S» cable notation, across the entire document."""
    counts = Counter(w.group for w in rows if w.kind == "Кабель")
    partial = {}
    for wire in rows:
        if wire.kind != "Кабель":
            continue
        spec = re.fullmatch(r".+\s([1-9][0-9]*)\s*[×хxХX]\s*[0-9]+(?:[.,][0-9]+)?", wire.values[3])
        if spec:
            n, limit = counts[wire.group], int(spec[1])
            if n > limit:
                raise ValueError(f"{wire.title}. Соединений {n}, указано жил {limit}")
            if n < limit:
                partial[wire.group] = n
    return partial


def plan(rows, *, branched=False):
    """Keep terminal pairs together. Split large groups without reusing a pin."""
    groups, routes, cables, used, labels = {}, {}, {}, set(), set()
    for wire in rows:
        mark, start, stop, data, _ = wire.values
        pair = endpoint(start)[0], endpoint(stop)[0]
        if pair[0] == pair[1] or start in used or stop in used:
            raise ValueError(f"Нужна ручная разводка петли или ответвления {start} — {stop}")
        used.update((start, stop))
        key = wire.kind, wire.group
        if key + (mark,) in labels:
            raise ValueError(f"Неоднозначная маркировка {wire.title} {mark}")
        labels.add(key + (mark,))
        if wire.group:
            if not re.fullmatch(r"[1-9][0-9]*", wire.group):
                raise ValueError(f"Для этой графики нужен номер группы, получено {wire.title}")
            previous = routes.setdefault(key, pair)
            if previous != pair and not (branched and wire.kind=="Жгут" and pair[0]==previous[0]):
                raise ValueError(f"{wire.title} требует единой пары позиций и направления")
            if wire.kind == "Кабель" and cables.setdefault(key, data) != data:
                raise ValueError(f"Разные данные жил одного кабеля {wire.group}")
        route_key = key if branched and wire.kind=="Жгут" else key + pair
        groups.setdefault(route_key, []).append(wire)

    pages, free = [[]], USABLE
    for group in groups.values():
        legs = Counter(endpoint(w.values[2])[0] for w in group)
        if len(legs)>1:
            if len(legs)!=2 or len(group)>8 or max(legs.values())>6 or len({w.values[3] for w in group})!=1:
                raise ValueError("Развилка Э4 требует двух ветвей одного жгута, до шести проводов в ветви и восьми всего")
            height = 15 + ROW*(len(group)+2) + 24
            if height > free:
                pages.append([])
                free = USABLE
            pages[-1].append((group,height,1,1))
            free -= height
            continue
        for offset in range(0, len(group), MAX_ROWS):
            block = group[offset:offset+MAX_ROWS]
            height = 15 + ROW*(len(block)+1)
            # A continuation carries the same cable ID and belongs on its own sheet.
            if offset or height > free:
                pages.append([])
                free = USABLE
            pages[-1].append((block, height, offset // MAX_ROWS + 1,
                              (len(group) + MAX_ROWS - 1) // MAX_ROWS))
            free -= height
    return pages


class Sheet(PrintCircuit):
    """Keep independent print probes for marks, pin numbers, leaders and strokes."""

    def __init__(self, font, double_head=False):
        self.double_head = double_head
        super().__init__("A3", font)
        self.labels, self.segments, self.circles = [], [], []
        self.table_lines, self.table_cells = [], []

    def field(self, x, y, text, width, heights=(3.5, 2.5)):
        size = text_size(self.font, text, width, heights)
        self.label(x, y, text, size)
        self.labels.append((x, y, min(width, centred_span(self.font, text, size)+1), text))

    def stroke(self, a, b, weight=.5):
        if a != b:
            self.line(*a, *b, weight)
            self.segments.append((a, b))

    def table_line(self, x, y, a, b, weight=.35):
        self.line(x, y, a, b, weight)
        self.table_lines.append(((x, y), (a, b)))

    def terminals(self, block, pins, y, side, edge):
        """Measure each physical connector from its own pin labels and actual notes."""
        direction = -1 if side == 1 else 1
        ref = endpoint(block[0].values[side])[0]
        columns = [("Конт.", [endpoint(w.values[side])[1] for w in block])]
        if pins:
            columns.append(("Цепь", [pins[endpoint(w.values[side])] for w in block]))
        else:
            columns.append(("Провод", [w.values[0] for w in block]))
        notes = [w.values[4].strip() for w in block]
        if any(notes):
            columns.append(("Примечание", notes))
        fields = [(title, column_width(title, values, print_font=self.font), values) for title, values in columns]
        width = sum(col[1] for col in fields)
        outer = edge + direction * width
        if not 25 <= outer <= 410:
            raise ValueError(f"{ref}. Таблица шириной {width:g} мм не помещается на поле схемы")
        bottom = y + (len(block)+1)*ROW
        approach = "right" if side == 1 else "left"
        self.data.append(f'<g data-ref="{ref}" data-connector="compact" data-side="{approach}">')
        self.box(min(outer, edge), y, width, bottom-y, .5)
        self.table_lines.extend([((edge, y), (outer, y)), ((edge, bottom), (outer, bottom)),
                                 ((edge, y), (edge, bottom)), ((outer, y), (outer, bottom))])
        self.field((edge+outer)/2, y-5, ref, width-2, (3.5, HEIGHT))
        for v in header_lines(y+ROW,self.double_head):
            self.table_line(edge, v, outer, v, .5)
        for i in range(2, len(block)+1):
            v = y + i*ROW
            self.table_line(edge, v, outer, v)
        x = edge
        for title, span, cells in fields:
            if x != edge:
                self.table_line(x, y, x, bottom)
            cx = x + direction*span/2
            for i, value in enumerate([title] + cells):
                if value:
                    cy = y+(i+.5)*ROW
                    self.field(cx, cy, value, span-2*MARGIN, (HEIGHT,))
                    self.table_cells.append((cx, cy, span, value))
            x += direction*span
        self.data.append('</g>')

    def trunk(self, wire, y, length, common, occupied):
        """Draw the trunk only between breakouts. No electrical junctions."""
        last = TRUNK + 3*(length-1)
        centre = last + 9
        if wire.kind == 'Кабель':
            radius = 5
            for x in (centre, 2*MID-centre):
                self.data.append(f'<circle cx="{x}" cy="{y}" r="{radius}" stroke-width=".5"/>')
                self.circles.append((x, y, radius))
                self.field(x, y, wire.group, 7)
            self.stroke((TRUNK, y), (centre-radius, y), .85)
            self.stroke((centre+radius, y), (2*MID-centre-radius, y), .85)
            self.stroke((2*MID-centre+radius, y), (2*MID-TRUNK, y), .85)
            # Centre the designation and optional occupancy box together.
            # Raise wide labels above the number circles on a dense fan-out.
            limit = 2*(MID-last)-5
            extra = 12 if occupied else 0
            h = text_size(self.font, common, limit-extra)
            span = centred_span(self.font, common, h)
            total = span + extra
            level = y - (5.5 if total <= 2*(MID-centre)-14 else 11)
            self.field(MID-extra/2, level, common, span, (h,))
            if occupied:
                right = MID+total/2
                self.box(right-10, level-3.5, 10, 7, .5)
                self.field(right-5, level, str(occupied), 8)
        else:
            self.stroke((TRUNK, y), (2*MID-TRUNK, y), .85)
            for x, sign in ((centre, 1), (2*MID-centre, -1)):
                elbow = x + sign*7
                self.stroke((x, y), (elbow, y-10), .35)
                self.stroke((elbow, y-10), (elbow+sign*14, y-10), .35)
                self.field(elbow+sign*7, y-14, wire.group, 12)
            if common:
                self.field(MID, y+5, common, 2*(MID-last)-5)

    def fork(self, block, pins, y, index):
        """One connector table at the root and two at the branches. No junction dot."""
        first=block[0]
        self.data.append(f'<g id="route-{index}" data-harness="{first.group}" data-layout="fork">')
        self.field(MID,y-5,first.title,68,(3.5,))
        legs={}
        for w in block:
            legs.setdefault(endpoint(w.values[2])[0],[]).append(w)
        root_y=y+(ROW+24)/2
        centre=root_y+ROW*(1+len(block)/2)
        left,right=LEFT,2*MID-LEFT
        self.terminals(block,pins,root_y,1,left)
        tree={}
        self.stroke((TRUNK,centre),(221,centre),.85)
        self.field(195,centre+6,first.values[3],47)
        for k,leg in enumerate(legs.values()):
            self.terminals(leg,pins,y,2,right)
            h=y+ROW*(1+len(leg)/2)
            corner=221+abs(h-centre)
            self.stroke((221,centre),(corner,h),.85)
            self.stroke((corner,h),(2*MID-TRUNK,h),.85)
            y+=ROW*(len(leg)+1)+24
            for i,w in enumerate(leg):
                tree[w.order]=(i,len(leg),h)
            # Place the number at the end of each run, clear of the individual leads.
            shelves=[(corner+4,h,-1,-10 if k==0 else 14)]
            if k==0:
                shelves.append((185,centre,1,-10))
            for x,v,direction,rise in shelves:
                elbow=x+direction*5
                self.stroke((x,v),(elbow,v+rise),.35)
                self.stroke((elbow,v+rise),(elbow+direction*13,v+rise),.35)
                self.field(elbow+direction*6.5,v+rise-4,first.group,11)
        for i,w in enumerate(block):
            mark,a,b,_,_=w.values
            self.data.append(f'<g id="link-{index}-{i+1}" data-from="{a}" data-to="{b}" '
                             f'data-mark="{escape(mark)}" data-order="{w.order}">')
            for (j,n,cy),x,sign in (((i,len(block),centre),left,1),(tree[w.order],right,-1)):
                v=cy+ROW*(j-(n-1)/2)
                self.field(x+sign*9,v-ROW/2,mark,14,(HEIGHT,))
                off=3*(abs(2*j+1-n)-int(j<n//2))
                end=TRUNK+off if sign==1 else 2*MID-TRUNK-off
                if v==cy:
                    self.stroke((x,v),(end,v))
                else:
                    bend=end-4*sign
                    cut=cy+(4 if v>cy else -4)
                    self.stroke((x,v),(bend,v))
                    self.stroke((bend,v),(bend,cut))
                    self.stroke((bend,cut),(end,cy))
            self.data.append("</g>")
        self.data.append("</g>")

    def route(self, block, pins, y, part, total, index, occupied):
        if len({endpoint(w.values[2])[0] for w in block})>1:
            self.fork(block,pins,y,index)
            return
        first = block[0]
        title = first.title or "Отдельные провода"
        if total > 1:
            title += f" ({part}/{total})"
        self.data.append(f'<g id="route-{index}">')
        self.field(MID, y-5, title, 110, (3.5,))
        n = len(block)
        centre = y + ROW*(1+n/2)
        common = first.values[3] if len({w.values[3] for w in block}) == 1 else None

        # A second label below a wire would collide with the next row at 8 mm pitch.
        # Put different harness materials beside the wire IDs and reserve both widths.
        def span(column):
            return math.ceil(max(centred_span(self.font, w.values[column], HEIGHT) for w in block))

        mark_width = max(10, span(0))
        material_width = span(3) if first.group and not common else 0
        reserve = mark_width + (material_width + 4 if material_width else 0)
        left = min(LEFT, TRUNK - 10 - reserve)
        right = 2*MID - left
        self.terminals(block, pins, y, 1, left)
        self.terminals(block, pins, y, 2, right)
        if first.group:
            self.trunk(first, centre, n, common, occupied.get(first.group))
        for i, wire in enumerate(block):
            mark, start, stop, data, _ = wire.values
            v = y + ROW*(1.5+i)
            self.data.append(f'<g id="link-{index}-{i+1}" data-from="{start}" data-to="{stop}" '
                             f'data-mark="{escape(mark)}" data-order="{wire.order}">')
            offset = 3 + mark_width/2
            for x in (left+offset, right-offset):
                self.field(x, v-ROW/2, mark, mark_width, (HEIGHT,))
            if wire.group:
                if material_width:
                    self.field(left + 7 + mark_width + material_width/2, v-ROW/2,
                               data, material_width, (HEIGHT,))
                # Outer conductors turn further out. Offset opposing joins by 3 mm.
                join = TRUNK + 3*(abs(2*i+1-n) - int(i < n//2))
                for x, sign in ((left, 1), (right, -1)):
                    end = join if sign == 1 else 2*MID-join
                    if v == centre:
                        self.stroke((x, v), (end, v))
                    else:
                        bend = end-4*sign
                        cut = centre + (4 if v > centre else -4)
                        self.stroke((x, v), (bend, v))
                        self.stroke((bend, v), (bend, cut))
                        self.stroke((bend, cut), (end, centre))
            else:
                self.stroke((left, v), (right, v))
                self.field(MID, v-ROW/2, data, 126)
            self.data.append('</g>')
        self.data.append('</g>')

    def check_print(self, page):
        from visualaudit import visible_labels
        words = [(MM*(item.rect.x0+item.rect.x1)/2, MM*(item.rect.y0+item.rect.y1)/2,
                  "".join(item.text.split())) for item in visible_labels(page)]
        for x, y, width, label in self.labels:
            local = sorted((a, t) for a, b, t in words
                           if abs(a-x) < width/2+1 and abs(b-y) < 3)
            if not local:
                raise ValueError(f"В PDF не видно текста {label!r} у ({x}, {y}) мм")
            if "".join(t for _, t in local) != "".join(label.split()):
                raise ValueError(f"Проверь текст {label!r} в PDF у ({x}, {y}) мм")
        scale = 8
        pix = page.get_pixmap(matrix=fitz.Matrix(scale*MM, scale*MM), colorspace=fitz.csGRAY)
        pixels = pix.samples_mv
        for x, y, radius in self.circles:
            for angle in range(0, 360, 5):
                h = int(scale*(x + radius*math.cos(math.radians(angle))))
                v = int(scale*(y + radius*math.sin(math.radians(angle))))
                if pixels[v*pix.stride+h] > 170:
                    raise ValueError(f"Проверь окружность номера кабеля у ({x}, {y}) мм")
        for x, y, width, text in self.table_cells:
            # Text extractors still see a label concealed under an opaque white box.
            start, end = int(scale*(x-width/2+1)), int(scale*(x+width/2-1))
            top, bottom = int(scale*(y-ROW/2+1)), int(scale*(y+ROW/2-1))
            if not any(min(pixels[v*pix.stride+start:v*pix.stride+end]) < 170
                       for v in range(top, bottom)):
                raise ValueError(f"В PDF не видно текста {text!r} у ({x}, {y}) мм")
        for (x, y), (a, b) in self.segments + self.table_lines:
            count = round(max(abs(x-a), abs(y-b))*2)
            for i in range(count):
                alpha = (i+.5)/count
                h = int(scale*(x + alpha*(a-x)))
                v = int(scale*(y + alpha*(b-y)))
                if pixels[v*pix.stride+h] > 170:
                    raise ValueError(f"Разрыв линии в PDF около ({h/scale}, {v/scale}) мм")


def draw(font, pins, blocks, page, total, code, name, version, organization, te4, occupied,
         instructions=(), double_head=False):
    sheet = Sheet(font,double_head)
    sheet.frame(code, name, page, total, version or None, kind="соединений")
    if page == 1:
        if organization:
            sheet.field(390, 284.5, organization, 46)
        if len(instructions) > 2:
            raise ValueError("Для трёх и более строк технических указаний скорректируй компоновку")
        for i, line in enumerate(instructions):
            cy = 231.5 - (len(instructions)-1-i)*6.5
            size = text_size(font, line, 180)
            sheet.label(232, cy, line, size, anchor="start")
            sheet.labels.append((322, cy, 180, line))
    spare = USABLE - sum(item[1] for item in blocks)
    gap = spare / (len(blocks) + 1)
    y = 35 + gap
    for j, (block, height, part, count) in enumerate(blocks, 1):
        sheet.route(block, pins, y, part, count, j, occupied)
        y += height + gap
    notes = ["Расположение соединителей условное."]
    if te4:
        notes.append(f"Адреса соединений см. {te4}.")
    if not pins:
        notes.append("Сверка с исходными цепями не выполнена.")
    for i, line in enumerate(notes):
        sheet.label(35, 249+8*i, line, anchor="start")
    return sheet


def check_page(page, form, first, version, code):
    size, _, issues = inspect(page, "A3" if form == "E3" else "A4")
    issues.extend(check_frame(page, form, first, bool(version)))
    if version and read_version(page, form, first) != version:
        issues.append("Не совпала версия в графе 35")
    if "".join(code.split()) not in "".join(page.get_text().split()):
        issues.append(f"Нет обозначения {code}")
    if issues:
        raise ValueError(f"Лист {page.number + 1}, {size}. " + ", ".join(issues))


def generate(source, destination, name, code, *, reference=None, version="", organization="",
             te4=False, instructions=(), double_head=False, font_path=None, draft_osifont=False, print_svg=False,
             assemblies=()):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"Нужен новый каталог {destination}")
    if not code.endswith("Э4") or code.endswith("ТЭ4") or not code[:-2].strip():
        raise ValueError("Укажи обозначение с кириллическим кодом Э4")
    font_path, settings = print_settings(font_path, draft_osifont)
    font = Lettering(font_path)
    text_size(font, name, 66)
    text_size(font, code, 66)
    if version:
        text_size(font, version, 8, (2.5,))
    sources = {"wiring": source}
    if reference:
        sources["reference"] = reference
    if assemblies:
        if reference:
            raise ValueError("Эталон контактов уже задан контрольными документами сборок")
        import e4assembly
        sources.update(e4assembly.sources(assemblies))

    def sources_hash():
        return {key: sha256(path.read_bytes()).hexdigest() for key, path in sources.items()}

    inputs = sources_hash()
    pins = read_pins(reference) if reference else None
    rows = read_schedule(source, pins)
    if assemblies:
        pins,checked_assemblies=e4assembly.validate(assemblies,rows,code,version)
        instructions=[*instructions,*e4assembly.notes(checked_assemblies)]
    pages = plan(rows,branched=bool(assemblies))
    occupied = cable_usage(rows)
    table = code[:-2] + "ТЭ4" if te4 else ""
    report = dict(**settings, code=code, version=version, input_sha256=inputs, contacts=2*len(rows),
                  connections=len(rows), sheets=len(pages), reference_checked=bool(pins),
                  occupied_in_partial_cables=occupied,
                  harnesses=len({r.group for r in rows if r.kind == "Жгут"}),
                  cables=len({r.group for r in rows if r.kind == "Кабель"}))
    if assemblies:
        report["assemblies"]=checked_assemblies
        report["instructions"]=instructions
    destination.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        folder = Path(tmp).resolve()
        with fitz.open() as merged:
            for i, blocks in enumerate(pages, 1):
                sheet = draw(font, pins, blocks, i, len(pages), code, name, version,
                             organization, table, occupied, instructions, double_head)
                svg = folder/f"E4-{i:02d}.svg"
                if not draft_osifont:
                    # Keep a portable, verifiable link to the metrics, never a workstation path.
                    key = settings["print_font_sha256"]
                    sheet.data[0] = sheet.data[0].replace("<svg ", f'<svg data-width-font-sha256="{key}" ', 1)
                sheet.write(svg)
                pdf = svg.with_suffix(".pdf")
                render_sheet(svg, pdf, font_path, print_svg)
                with fitz.open(pdf) as part:
                    if len(part) != 1:
                        raise ValueError("Ожидается один лист на SVG")
                    merged.insert_pdf(part)
                pdf.unlink()
            merged.set_metadata({"title": f"{code} — {name}. Схема электрическая соединений"})
            merged.save(folder/"E4.pdf", garbage=3, deflate=True)
        if table:
            try:
                _, report["table_sheets"] = table_pdf(source, folder/"TE4.pdf", name, table,
                                                      reference=reference, organization=organization,
                                                      version=version, font_path=None if draft_osifont else font_path,
                                                      draft_osifont=draft_osifont)
            except ValueError as exc:
                raise ValueError(f"Отдельная таблица ТЭ4. {exc}") from exc
        # E3 is pdfcheck's key for graphical forms 1 and 2a, also used for Э4.
        from connectorcheck import inspect as inspect_tables
        report["connectors"] = []
        with fitz.open(folder/"E4.pdf") as doc:
            check_print(doc, font_path, settings)
            if len(doc) != len(pages):
                raise ValueError("Проверь число листов Э4")
            for i, page in enumerate(doc):
                check_page(page, "E3", i == 0, version, code)
                sheet = draw(font, pins, pages[i], i+1, len(pages), code, name, version,
                             organization, table, occupied, instructions, double_head)
                sheet.check_print(page)
                svg = folder/f"E4-{i+1:02}.svg"
                tables = inspect_tables(svg, page, check_text=True, font_path=font_path)
                if print_svg:
                    copy = svg.with_name(svg.stem+"-print.svg")
                    if inspect_tables(copy, page, check_text=True, font_path=font_path) != tables:
                        raise ValueError(f"Э4. Изменились таблицы в печатной копии листа {i+1}")
                expected=[]
                for block,_,_,_ in pages[i]:
                    for side in (1,2):
                        refs={}
                        for wire in block:
                            ref,number=endpoint(wire.values[side])
                            refs.setdefault(ref,[]).append(number)
                        expected.extend((ref,"right" if side==1 else "left",numbers)
                                        for ref,numbers in refs.items())
                actual=[(row["ref"],row["side"],list(row["pins"])) for row in tables]
                if actual!=expected:
                    raise ValueError(f"Э4. Проверь состав, стороны и порядок контактов таблиц на листе {i+1}")
                report["connectors"].extend(dict(page=i+1,**row) for row in tables)
        if table:
            blocks = table_pages(rows, font)
            with fitz.open(folder/"TE4.pdf") as doc:
                check_print(doc, font_path, settings)
                if len(doc) != report["table_sheets"] or len(doc) != len(blocks):
                    raise ValueError("Проверь число листов ТЭ4")
                for i, page in enumerate(doc):
                    check_page(page, "TE4", i == 0, version, table)
                    check_table(page, blocks[i])
                report["table_connections_checked"] = len(rows)
        if sources_hash() != inputs:
            raise ValueError("Исходные файлы изменились во время сборки")
        report["sha256"] = {p.name: sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir())}
        (folder/"checks.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n",
                                           encoding="utf-8")
        folder.rename(destination)
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("destination", type=Path, help="Новый каталог комплекта")
    cli.add_argument("--name", required=True)
    cli.add_argument("--code", required=True)
    cli.add_argument("--reference", type=Path, help="Эталон только монтажных контактов")
    cli.add_argument("--assembly",dest="assemblies",action="append",default=[],type=Path,
                     help="Каталог проверяемой сборки. Повтори для каждой группы этой Э4")
    cli.add_argument("--version", default="")
    cli.add_argument("--organization", default="")
    cli.add_argument("--te4", action="store_true", help="Одновременно собрать отдельную ТЭ4")
    cli.add_argument("--double-head", action="store_true", help="Двойная черта под головкой таблиц контактов")
    cli.add_argument("--instruction", dest="instructions", action="append", default=[],
                     help="Строка общего технического указания, до двух строк на первом листе")
    print_arguments(cli)
    args = cli.parse_args()
    try:
        result = generate(**vars(args))
    except (ValueError, KeyError, OSError, ET.ParseError, TTFError, TTLibError, subprocess.SubprocessError) as exc:
        sys.exit(f"Проверь данные и экспорт Э4. {exc}")
    print(f"Соединений {result['connections']}, листов Э4 {result['sheets']}.",
          "Сверено с эталоном." if result["reference_checked"] else "Без независимой сверки цепей.",
          "Черновик OSIFont." if result["draft_osifont"] else result["print_font"]["postscript"])
