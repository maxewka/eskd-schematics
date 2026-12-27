"""Separate connection table ТЭ4, flat single-level wire/harness/cable schedule."""
import argparse
import csv
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from connectivity import read_pins, verify
from pe3pdf import Lettering, Sheet
from drawing_print import check_print, print_arguments, print_settings
import pymupdf as fitz

HEADER = ["Вид", "Группа", "Номер", "Обозначение провода", "Откуда идет",
          "Куда поступает", "Данные провода", "Примечание"]
KINDS = ("Провод", "Жгут", "Кабель")
COLUMNS = (20, 46, 79, 112, 165, 205)


@dataclass(frozen=True)
class Wire:
    kind: str
    group: str
    order: int
    values: tuple

    @property
    def title(self):
        return f"{self.kind} {self.group}" if self.group else ""


def natural(s):
    return [int(t) if i % 2 else t for i,t in enumerate(re.split(r"([0-9]+)", s))]


def endpoint(address):
    if not re.fullmatch(r"[A-Z]+[1-9][0-9]*:[A-Za-z0-9_.+-]+", address):
        raise ValueError(f"Ожидается плоский адрес вида XP1:2, получен {address!r}")
    return tuple(address.split(":"))


def read_schedule(path, pins=None):
    rows, order, routes, linked = [], set(), set(), {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream)
        if next(reader, None) != HEADER:
            raise ValueError(f"Ожидаются графы {HEADER}")
        for line in reader:
            if not any(t.strip() for t in line):
                continue
            n = reader.line_num
            if len(line) != len(HEADER):
                raise ValueError(f"Проверь число граф в строке {n}")
            kind, group, seq, mark, start, stop, data, note = (s.strip() for s in line)
            if (kind not in KINDS or bool(group) != (kind != "Провод")
                    or not re.fullmatch("[1-9][0-9]*",seq) or not data):
                raise ValueError(f"Строка {n}. Проверь вид, группу, номер и данные провода")
            key = kind, group, int(seq)
            if key in order:
                raise ValueError(f"Повтор номера {key}")
            order.add(key)
            a, b = endpoint(start), endpoint(stop)
            edge = frozenset((a,b))
            if a == b or edge in routes:
                raise ValueError(f"Повтор маршрута или соединение с собой {start} — {stop}")
            routes.add(edge)
            if pins is not None:
                if a not in pins or b not in pins or pins[a] != pins[b]:
                    raise ValueError(f"Сверь контакты и цепи {start} — {stop}")
                if mark and mark != pins[a]:
                    raise ValueError(f"Маркировка {mark} отличается от {pins[a]} у {start}")
            linked.setdefault(a,set()).add(b)
            linked.setdefault(b,set()).add(a)
            rows.append(Wire(*key,(mark or seq,start,stop,data,note)))
    if not rows:
        raise ValueError("Нет соединений")
    if pins is not None:
        clusters = {}
        for point in linked:
            stack = [point]
            while stack:
                v = stack.pop()
                if v not in clusters:
                    clusters[v] = point
                    stack.extend(linked[v])
        verify(pins, clusters)
    return sorted(rows, key=lambda w:(KINDS.index(w.kind),natural(w.group),w.group,w.order))


def paginate(rows, font):
    pages, occupied, limit, current = [[]], 0, 29, None
    for wire in rows:
        cells = [font.wrap(value, b-a-4) for a,b,value in
                 zip(COLUMNS, COLUMNS[1:], wire.values)]
        height = max(map(len,cells))
        title = wire.title
        head = bool(title and title != current)
        if occupied + head + height > limit and pages[-1]:
            pages.append([])
            occupied, limit, head = 0, 32, bool(title)
        if head:
            pages[-1].append((title,1))
            occupied += 1
        if occupied + height > limit:
            raise ValueError(f"Запись {wire.values[0]} не помещается на странице")
        pages[-1].append((cells,height))
        occupied += height
        current = title
    return pages


def body(sheet, blocks, first):
    bottom, limit = (252,29) if first else (277,32)
    step = (bottom-20)/limit
    sheet.c.setLineWidth(.6)
    sheet.c.rect(20,5,185,287)
    sheet.line(20,20,205,20)
    sheet.line(20,bottom,205,bottom)
    for x in COLUMNS[1:-1]:
        sheet.line(x,5,x,20)
    for a,b,name in zip(COLUMNS,COLUMNS[1:],HEADER[3:]):
        if name == HEADER[3]:
            sheet.label((a+b)/2,9.5,b-a-2,"Обозначение",(2.5,))
            sheet.label((a+b)/2,15,b-a-2,"провода",(2.5,))
        else:
            sheet.label((a+b)/2,12.5,b-a-2,name)
    row = 0
    blank = [([],1)] * (limit-sum(n for _,n in blocks))
    for cells,n in blocks+blank:
        top = 20+row*step
        row += n
        y = 20+row*step
        if isinstance(cells,str):
            sheet.label(22,top+step/2,181,cells,left=True)
        else:
            for x in COLUMNS[1:-1]:
                sheet.line(x,top,x,y)
            for a,b,lines in zip(COLUMNS,COLUMNS[1:],cells):
                for i,text in enumerate(lines):
                    sheet.label(a+2,top+(i+.5)*step,b-a-4,text,left=True)
        if row < limit:
            sheet.line(20,y,205,y,.25)


def check_table(page, blocks):
    """Сверить строки и переносы ТЭ4 после печати выбранным шрифтом."""
    from visualaudit import visible_labels
    from pdfcheck import MM
    first = page.number == 0
    bottom, limit = (252, 29) if first else (277, 32)
    step = (bottom-20)/limit
    expected = []
    for cells, count in blocks:
        if isinstance(cells, str):
            expected.append([cells])
        else:
            for i in range(count):
                expected.append([values[i] if i < len(values) else "" for values in cells])
    if len(expected) > limit:
        raise ValueError(f"ТЭ4, лист {page.number+1}. Выход строк за границу таблицы")
    expected.extend([[""]*(len(COLUMNS)-1) for _ in range(limit-len(expected))])
    headers = [[] for _ in HEADER[3:]]
    actual = [[[] for _ in row] for row in expected]
    for label in visible_labels(page):
        rect = label.rect * MM
        x, y = (rect.x0+rect.x1)/2, (rect.y0+rect.y1)/2
        if not (COLUMNS[0] <= x < COLUMNS[-1] and 5 <= y < bottom):
            continue
        if y < 20:
            col = next(i for i, end in enumerate(COLUMNS[1:]) if x < end)
            headers[col].append((y,label.text))
            continue
        row = int((y-20)/step)
        edges = COLUMNS if len(expected[row]) > 1 else (COLUMNS[0], COLUMNS[-1])
        col = next(i for i, end in enumerate(edges[1:]) if x < end)
        actual[row][col].append((rect.x0, label.text))
    for j, name in enumerate(HEADER[3:]):
        if " ".join(text for _,text in sorted(headers[j])) != name:
            raise ValueError(f"ТЭ4, лист {page.number+1}. Проверь заголовок «{name}»")
    for i, row in enumerate(expected):
        for j, text in enumerate(row):
            shown = "".join(t for _, t in sorted(actual[i][j]))
            if shown != text:
                raise ValueError(f"ТЭ4, лист {page.number+1}, строка {i+1}, графа {j+1}. "
                                 f"На печати {shown!r}, ожидалось {text!r}")


def generate(source,destination,name,code,*,reference=None,version="",organization="",font_path=None,draft_osifont=False):
    if not name.strip() or not code.endswith("ТЭ4") or not code[:-3].strip():
        raise ValueError("Нужны имя изделия и обозначение с кириллическим кодом ТЭ4")
    rows = read_schedule(source,read_pins(reference) if reference else None)
    font_path, settings = print_settings(font_path, draft_osifont)
    font = Lettering(font_path)
    pages = paginate(rows,font)
    output = BytesIO()
    canvas = Canvas(output,pagesize=(210*mm,297*mm),initialFontName=font.key,invariant=1)
    canvas.setTitle(f"{name}. Таблица соединений. {code}")
    canvas.setAuthor(organization)
    sheet = Sheet(canvas,font)
    for i,blocks in enumerate(pages,1):
        canvas.scale(mm,mm)
        body(sheet,blocks,i==1)
        sheet.stamp(i,len(pages),name,code,organization,version,"Таблица соединений")
        canvas.showPage()
    canvas.save()
    with fitz.open(stream=output.getvalue(), filetype="pdf") as doc:
        check_print(doc, font_path, settings)
        if len(doc) != len(pages):
            raise ValueError("Изменилось число листов ТЭ4")
        for page, blocks in zip(doc, pages):
            check_table(page, blocks)
    with destination.open("xb") as stream:
        stream.write(output.getvalue())
    return len(rows),len(pages)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("destination",type=Path)
    cli.add_argument("--name",required=True)
    cli.add_argument("--code",required=True)
    cli.add_argument("--reference",type=Path,help="Только контакты, относящиеся к монтажу")
    cli.add_argument("--version",default="")
    cli.add_argument("--organization",default="")
    print_arguments(cli, svg=False)
    args = vars(cli.parse_args())
    try:
        count,pages = generate(**args)
    except (ValueError,OSError,KeyError,ET.ParseError) as err:
        sys.exit(f"Проверь данные ТЭ4. {err}")
    print(f"Соединений {count}, листов {pages}.",
          "Сверено с эталоном." if args["reference"] else "Без независимой сверки цепей.",
          "Черновик OSIFont." if args["draft_osifont"] else "")
