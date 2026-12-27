"""Учебный МЭ. Одиночные провода на панели с паяными контактами, вариант В."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from pe3pdf import Lettering
from fontpaths import drawing_font
from drawing_print import (PrintCircuit, check_print,
                           print_arguments, print_settings, render_sheet)
import printfont
from pdfcheck import MM, check_frame, inspect, read_version
from visualaudit import visible_labels
import pymupdf as fitz

HEADER = ["Проводник", "Поз.", "Откуда идет", "Куда поступает", "Длина", "Примечание"]
TYPE = "Электромонтажный чертеж"
THIN, MAIN, DOT = .25, .7, 1.6
TABLE_X, TABLE_Y = 39, 193
WIDTHS = (28, 15, 33, 35, 18, 38)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def fields(item, keys):
    require(type(item) is dict and set(item) == set(keys.split()), f"Ожидаются поля {keys}")


def number(n, lo, hi):
    require(type(n) in (int, float) and lo <= n <= hi, f"Ожидается {lo}…{hi} мм, получено {n}")
    return n


def fits(a, b, gap=1.5):
    """Minimum drawing clearance for disjoint rectangular envelopes."""
    return a[2]+gap <= b[0] or b[2]+gap <= a[0] or a[3]+gap <= b[1] or b[3]+gap <= a[1]


def plan(data, reference):
    fields(data, "code name panel_mm cover_mm blocks wires")
    require(isinstance(data["code"], str) and re.fullmatch(r"[А-ЯЁA-Z0-9.-]+МЭ", data["code"]),
            "Нужно обозначение изделия с кодом МЭ")
    require(isinstance(data["name"], str) and data["name"].strip(), "Нет наименования")
    require(isinstance(data["panel_mm"], list) and len(data["panel_mm"]) == 2, "Нужны ширина и высота панели")
    w, h = data["panel_mm"]
    number(w, 120, 370)
    number(h, 55, 144)
    require(isinstance(data["wires"], list) and 1 <= len(data["wires"]) <= 10,
            "Один лист рассчитан на 1…10 проводников")
    require(isinstance(data["blocks"], list) and 2 <= len(data["blocks"]) <= 20,
            "Проверь количество колодок")
    obstacles, contacts, occupied = {}, {}, []

    def place(ref, box):
        x1, y1, x2, y2 = box
        require(2 <= x1 < x2 <= w-2 and 2 <= y1 < y2 <= h-2, f"{ref} за границей панели")
        for peer, area in obstacles.items():
            require(fits(box, area), f"Коллизия {ref} и {peer}")
        obstacles[ref] = box

    if data["cover_mm"] is not None:
        require(isinstance(data["cover_mm"], list) and len(data["cover_mm"]) == 4, "Проверь габариты кожуха")
        x, y, a, b = data["cover_mm"]
        place("Кожух", (number(x, 0, w), number(y, 0, h), x+number(a, 32, w), y+number(b, 12, h)))
    for block in data["blocks"]:
        fields(block, "ref side x y pitch pins")
        ref, side, pins = (block[k] for k in ("ref", "side", "pins"))
        require(isinstance(ref, str) and re.fullmatch(r"X[TSP][1-9][0-9]?", ref)
                and ref not in obstacles, f"Повтор или неверное обозначение {ref}")
        require(side in ("left", "right"), f"{ref} требует сторону left или right")
        require(isinstance(pins, list) and 1 <= len(pins) <= 10 and
                all(type(p) is int and 1 <= p <= 99 for p in pins) and len(set(pins)) == len(pins),
                f"{ref} требует уникальные номера контактов")
        x, y, pitch = number(block["x"], 0, w), number(block["y"], 0, h), number(block["pitch"], 9, 20)
        left = x-26 if side == "left" else x-2
        place(ref, (left, y-pitch/2-8, left+28, y+(len(pins)-.5)*pitch))
        for i, pin in enumerate(pins):
            contacts[f"{ref}:{pin}"] = (x, y+i*pitch, side)

    used, routes, rows = set(), {}, {}
    for wire in data["wires"]:
        fields(wire, "mark pos from to bend_x")
        m, pos, a, b, bend = (wire[k] for k in ("mark", "pos", "from", "to", "bend_x"))
        require(isinstance(m, str) and re.fullmatch("[1-9][0-9]{0,2}", m) and m not in rows,
                f"Нужна уникальная числовая маркировка проводника {m!r}")
        require(type(pos) is int and 1 <= pos <= 999, f"Проводник {m}, проверь позицию материала")
        for key, side in ((a, "left"), (b, "right")):
            require(isinstance(key, str) and key in contacts and contacts[key][2] == side,
                    f"Проводник {m}, неверный адрес или сторона {key}")
            require(key not in used, f"Повторное подключение {key}")
            used.add(key)
        x1, y1 = contacts[a][:2]
        x2, y2 = contacts[b][:2]
        require(x2-x1 >= 42, f"Недостаточно места для обозначений {m}")
        points = [(x1, y1)]
        if y1 != y2:
            number(bend, x1+21, x2-21)
            points += [(bend, y1), (bend, y2)]
        else:
            require(bend is None, f"Прямой проводник {m} требует bend_x = null")
        points.append((x2, y2))
        labels = [(x1+12, y1-3.5), (x2-12, y2-3.5)]
        parts = []
        for i, ((x, y), (u, v)) in enumerate(zip(points, points[1:])):
            # Include solder dots in endpoint envelopes.
            box = (min(x,u)-.8, min(y,v)-.8, max(x,u)+.8, max(y,v)+.8)
            own = set()
            if i == 0:
                own.add(a.split(":")[0])
            if i == len(points)-2:
                own.add(b.split(":")[0])
            parts.append((box, own))
        parts.extend(((x-5, y-2, x+5, y+2), set()) for x,y in labels)
        for box, own in parts:
            for ref, area in obstacles.items():
                require(ref in own or fits(box, area), f"Коллизия проводника {m} с объектом {ref}")
            for other, area in occupied:
                require(fits(box, area), f"Коллизия проводников или маркировки {m} и {other}")
        occupied.extend((m, box) for box, _ in parts)
        routes[m] = points, labels
        rows[m] = [m, str(pos), a, b]
    require(set(contacts) == used, f"Неподключенные контакты {sorted(set(contacts)-used)}")
    rows = [rows[k] for k in sorted(rows, key=int)]
    with reference.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream)
        require(next(reader, None) == HEADER[:4], f"Ожидаются графы {HEADER[:4]}")
        require(sorted(reader) == sorted(rows), "Расхождение с контрольной ведомостью проводников")
    return rows, routes


def origin(data):
    w, h = data["panel_mm"]
    return 217.5-w/2, 104-h/2


def draw(data, rows, routes, font=None):
    s = PrintCircuit("A3", font or Lettering(drawing_font()))
    s.frame(data["code"], data["name"], 1, 1, "1", kind=TYPE, scale="1:1",
            organization="Учебный пример")
    ox, oy = origin(data)
    s.label(217.5, 20, "Панель. Вид со стороны монтажа", 5)
    s.data.append(f'<g id="panel" transform="translate({ox} {oy})">')
    s.box(0, 0, *data["panel_mm"], THIN)
    if data["cover_mm"]:
        x, y, w, h = data["cover_mm"]
        s.box(x, y, w, h, THIN)
        s.label(x+w/2, y+h/2, "Кожух")
    for block in data["blocks"]:
        x, y, pitch = (block[k] for k in ("x", "y", "pitch"))
        sign = 1 if block["side"] == "left" else -1
        left = x-26 if sign == 1 else x+5
        s.box(left, y-pitch/2, 21, len(block["pins"])*pitch, THIN)
        s.label(left+10.5, y-pitch/2-4.5, block["ref"])
        for i, pin in enumerate(block["pins"]):
            py = y + i*pitch
            if i:
                s.line(left, py-pitch/2, left+21, py-pitch/2, THIN)
            s.label(x-10*sign, py, pin, 2.5)
            s.box(x-5 if sign == 1 else x-2, py-1.6, 7, 3.2, MAIN)
            s.data.append(f'<circle cx="{x}" cy="{py}" r="{DOT/2}" stroke="none" fill="black"/>')
    for mark, (points, labels) in routes.items():
        path = " ".join(f"{x},{y}" for x,y in points)
        s.data.append(f'<polyline id="wire-{mark}" points="{path}" stroke-width="{MAIN}"/>')
        for x,y in labels:
            s.label(x, y, mark)
    s.data.append('</g>')

    x, y = TABLE_X, TABLE_Y
    s.label(x+sum(WIDTHS)/2, y-7, "Таблица соединений")
    height = 9+8*len(rows)
    s.box(x, y, sum(WIDTHS), height)
    for dy in [8, 9]+[9+8*i for i in range(1, len(rows))]:
        s.line(x, y+dy, x+sum(WIDTHS), y+dy, THIN)
    for i, width in enumerate(WIDTHS):
        if i:
            s.line(x, y, x, y+height, THIN)
        s.label(x+width/2, y+4, HEADER[i], 2.5)
        for j,row in enumerate(rows):
            if i < len(row):
                s.label(x+width/2, y+13+j*8, row[i], 2.5)
        x += width

    for j, text in enumerate((
        "1. Концы проводов припаять к контактным лепесткам.",
        "2. Провода проложить по внутренней стороне панели.",
        "3. Проверить соединения по таблице до подачи питания."
    )):
        s.label(238, 201+j*9, text, anchor="start")
    return s


def check_pdf(path, data, rows, routes, *, postscript=None):
    with fitz.open(path) as doc:
        require(len(doc) == 1, "Ожидается один лист")
        page = doc[0]
        size, _, issues = inspect(page, "A3")
        issues.extend(check_frame(page, "E3", electronic=True))
        require(not issues, str(issues))
        require(read_version(page, "E3") == "1", "Проверь версию ДЭ")
        expected = postscript or print_settings()[1]["print_font"]["postscript"]
        printfont.check_face(doc, expected)
        labels = visible_labels(page)
        text = {item.text for item in labels}
        require(all(t in text for t in (TYPE, "1:1", data["code"], data["name"])), "Проверь основную надпись")
        words = [((s.rect.x0+s.rect.x1)*MM/2, (s.rect.y0+s.rect.y1)*MM/2, s.text) for s in labels]

        def expect(x, y, value):
            require(any(t == value and abs(x-u) < 2 and abs(y-v) < 2 for u,v,t in words),
                    f"В PDF пропущено {value} около ({x}, {y})")

        ox, oy = origin(data)
        for block in data["blocks"]:
            x, y, pitch = (block[k] for k in ("x", "y", "pitch"))
            side = 1 if block["side"] == "left" else -1
            expect(ox+x-15.5*side, oy+y-pitch/2-4.5, block["ref"])
            for i, pin in enumerate(block["pins"]):
                expect(ox+x-10*side, oy+y+i*pitch, str(pin))
        paths = page.get_drawings()
        dots = [d["rect"] for d in paths if d["type"] == "f" and d["fill"] == (0.,0.,0.)
                and len(d["items"]) == 4 and all(it[0] == "c" for it in d["items"])]
        require(len(dots) == 2*len(rows), "Проверь число точек пайки")
        # Match actual exported vector segments at full scale.
        segments = [(*p, *q) for d in paths if abs((d["width"] or 0)*MM-MAIN) < .02
                    for typ,p,q,*_ in d["items"] if typ == "l"]
        for mark, (points, labels) in routes.items():
            for x,y in (points[0], points[-1]):
                target = (ox+x-DOT/2, oy+y-DOT/2, ox+x+DOT/2, oy+y+DOT/2)
                require(any(max(abs(a*MM-b) for a,b in zip(r,target)) < .05 for r in dots),
                        f"Проверь точку пайки {mark}")
            for x,y in labels:
                expect(ox+x, oy+y, mark)
            for (x,y),(u,v) in zip(points, points[1:]):
                target = (ox+x, oy+y, ox+u, oy+v)
                require(any(max(abs(a*MM-b) for a,b in zip(seg,target)) < .05 for seg in segments),
                        f"Потерян отрезок или нарушен масштаб проводника {mark}")
        for i, title in enumerate(HEADER):
            expect(TABLE_X+sum(WIDTHS[:i])+WIDTHS[i]/2, TABLE_Y+4, title)
        for j, row in enumerate(rows):
            for i, value in enumerate(row):
                expect(TABLE_X+sum(WIDTHS[:i])+WIDTHS[i]/2, TABLE_Y+13+j*8, value)
        return size


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def generate(source, destination, reference=None, *, font_path=None, draft_osifont=False, print_svg=False):
    require(not destination.exists() and not destination.is_symlink(), f"Каталог {destination} уже существует")
    reference = reference or source.with_name("links.csv")
    inputs = [digest(source), digest(reference)]
    data = json.loads(source.read_text(encoding="utf-8-sig"))
    rows, routes = plan(data, reference)
    font_path, settings = print_settings(font_path, draft_osifont)
    sheet = draw(data, rows, routes, Lettering(font_path))
    destination.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        base = Path(tmp)/"drawing"
        base.mkdir()
        svg, pdf = base/"ME.svg", base/"ME.pdf"
        sheet.write(svg)
        raw = Path(tmp)/"raw.pdf"
        render_sheet(svg, raw, font_path, print_svg)
        with fitz.open(raw) as document:
            document.set_metadata({"title": f"{TYPE} · {data['code']} · Учебный пример"})
            document.save(pdf, deflate=True, garbage=4)
        size = check_pdf(pdf, data, rows, routes, postscript=settings["print_font"]["postscript"])
        with (base/"wires.csv").open("x", encoding="utf-8-sig", newline="") as stream:
            csv.writer(stream).writerows([HEADER]+[r+["",""] for r in rows])
        require(inputs == [digest(source), digest(reference)], "Исходные файлы изменились при сборке")
        with fitz.open(pdf) as doc:
            check_print(doc, font_path, settings)
        report = {**settings, "document": data["code"], "format": size, "scale": "1:1", "wire_count": len(rows),
                  "source_sha256": inputs[0], "reference_sha256": inputs[1],
                  "sha256": {f.name:digest(f) for f in sorted(base.iterdir())},
                  "pdf_solder_points": 2*len(rows),
                  "checked": [reference.name, "Зазоры на плоскости",
                              "Рамка, отрезки, маркировка, точки пайки, адреса и позиции в PDF"],
                  "status": "Учебный пример. Для выпуска проверить КД, материалы и технологию монтажа."}
        (base/"checks.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf8")
        base.rename(destination)
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("destination", type=Path)
    cli.add_argument("--reference", type=Path, help="Сверочная ведомость, по умолчанию links.csv у JSON")
    print_arguments(cli)
    args = cli.parse_args()
    try:
        print(json.dumps(generate(**vars(args)), ensure_ascii=False))
    except (ValueError, TypeError, OSError, subprocess.SubprocessError, csv.Error) as err:
        cli.error(str(err))
