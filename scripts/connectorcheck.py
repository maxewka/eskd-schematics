"""Проверка пользовательского профиля таблиц на размеченных SVG и отпечатках."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

from connectors import ROW, HEIGHT, column_width, header_lines, HEAD_SHIFT, valid_pin

LINE = re.compile(r"M([-.\d]+) ([-.\d]+) L([-.\d]+) ([-.\d]+)")
MOVE = re.compile(r"translate\(([-.\d]+) ([-.\d]+)\) rotate\(0\)")


def close(x, y):
    return abs(x-y) < .001


def _painted(group, ancestors):
    """The compact profile uses simple, solid SVG paint and no CSS or clipping."""
    hidden = {"opacity", "fill-opacity", "stroke-opacity", "clip-path", "mask", "filter",
              "visibility", "display", "style", "stroke-dasharray", "class"}
    for el in [*ancestors, *group.iter()]:
        if (hidden.intersection(el.attrib) or
                el.tag.rsplit("}", 1)[-1] in ("defs", "symbol", "clipPath", "mask", "pattern")):
            raise ValueError("Проверь видимость таблицы")

    def dark(colour):
        colour = colour.lower().strip()
        if colour in ("black", "rgb(0,0,0)"):
            return True
        if re.fullmatch("#[0-9a-f]{3}", colour):
            colour = "#" + "".join(c*2 for c in colour[1:])
        return bool(re.fullmatch("#[0-9a-f]{6}", colour)) and all(
            int(colour[i:i+2],16) < 158 for i in (1, 3, 5))

    for el in group:
        tag = el.tag.rsplit("}", 1)[-1]
        chain = (el, group, *ancestors)

        def attr(key, default):
            return next((e.get(key) for e in chain if key in e.attrib), default)

        if tag in ("path", "rect"):
            if (not dark(attr("stroke", "none")) or not 0 < float(attr("stroke-width", 1)) <= 1.5
                    or tag == "rect" and attr("fill", "black") != "none"):
                raise ValueError("Проверь обводку и заливку таблицы")
        elif tag == "text":
            if (not dark(attr("fill", "black")) or
                    {"dx", "dy", "rotate", "textLength", "lengthAdjust", "letter-spacing",
                     "word-spacing", "writing-mode", "baseline-shift"}.intersection(el.attrib)):
                raise ValueError("Проверь печать текста в таблице")
        elif tag not in ("title", "desc"):
            raise ValueError(f"Дополнительная графика внутри таблицы — {tag}")


def _font_profile(root, path, page):
    """Resolve only a local operator-selected TTF. SVG data never chooses a file or URL."""
    checksum = root.get("data-width-font-sha256")
    if checksum is None and path is None:
        return None, None
    if checksum is not None and not re.fullmatch("[0-9a-f]{64}", checksum):
        raise ValueError("Некорректный SHA-256 шрифта для расчёта граф")
    from fontTools.ttLib import TTFont, TTLibError
    from pe3pdf import Lettering
    from printfont import check_face
    if path is None:
        import os
        from ensure_gost import ensure
        from fontpaths import drawing_font
        path = drawing_font() if os.environ.get("ESKD_GOST_FONT") else ensure(offline=True)
    path = Path(path)
    if checksum and sha256(path.read_bytes()).hexdigest() != checksum:
        raise ValueError("Не совпадает SHA-256 шрифта для расчёта граф. Укажи тот же TTF через --font")
    try:
        with TTFont(path) as face:
            family = face["name"].getDebugName(16) or face["name"].getDebugName(1)
            name = face["name"].getDebugName(6)
            bits = face["head"].macStyle
            style = "italic" if bits & 2 else "normal"
            weight = "bold" if bits & 1 else "normal"
        font = Lettering(path)
    except (TTLibError, KeyError) as err:
        raise ValueError(f"Непригодный шрифт для расчёта граф. {err}") from err
    if not family or not name or font.cap <= 0:
        raise ValueError("Проверь имена шрифта и высоту прописной Н")
    if page is not None:
        check_face(page.parent, name)
    # A print copy uses the same SVG geometry, but contains rescaled and restyled text.
    first = root.find(".//{*}text")
    printed = first is not None and first.get("font-family") == family and first.get("font-weight") == weight
    appearance = (family, style, weight, font.cap/font.em) if printed else None
    return font if checksum else None, appearance


def read_grid(group, parent, *, print_font=None, appearance=None):
    side = group.get("data-side")
    if side not in ("left","right"):
        raise ValueError("Нужна сторона подключения")
    dx = dy = 0
    if group.get("transform"):
        move = MOVE.fullmatch(group.get("transform"))
        if not move:
            raise ValueError("В таблице недопустимы масштабирование, поворот или отражение")
        dx,dy = map(float,move.groups())
    boxes = group.findall("{*}rect")
    if len(boxes)!=1:
        raise ValueError("Проверь внешний контур")
    x,y,width,height = (float(boxes[0].attrib[k]) for k in ("x","y","width","height"))
    if not all(map(math.isfinite,(x,y,width,height))) or not 1<=width<=594 or not 2*ROW<=height<=420:
        raise ValueError("Проверь габариты")
    n = round(height/ROW)
    if not close(height,n*ROW):
        raise ValueError("Головка и строки должны быть по 8 мм в компактном профиле")
    xx,yy,leads = [x,x+width],[],{}
    for path in group.findall("{*}path"):
        m = LINE.fullmatch(path.attrib["d"])
        if not m:
            raise ValueError("Неизвестный контур в таблице")
        a,b,c,d = map(float,m.groups())
        number = path.get("data-port")
        if number:
            if (not valid_pin(number) or number in leads or not close(b,d)
                    or not close(c,x if side=="left" else x+width)
                    or not close(a-c, -7 if side=="left" else 7)):
                raise ValueError("Проверь номер, сторону и вынос вывода на 7 мм")
            leads[number]=(a,b)
        elif close(a,c) and close(min(b,d),y) and close(max(b,d),y+height):
            xx.append(a)
        elif close(b,d) and close(min(a,c),x) and close(max(a,c),x+width):
            yy.append(b)
        else:
            raise ValueError("Проверь концы линий в таблице")
    double = len(yy)==n
    levels=[*header_lines(y+ROW,double), *[y+i*ROW for i in range(2,n)]]
    if len(yy)!=len(levels) or not all(close(v,u) for v,u in zip(sorted(yy),levels)):
        raise ValueError("Нарушена высота головки или строки 8 мм")
    xx.sort()
    if len(xx) not in (3,4) or xx[0]!=x or xx[-1]!=x+width:
        raise ValueError("Проверь количество граф или их границы")
    grid = [[""]*(len(xx)-1) for _ in range(n)]
    captions = []
    for el in group.findall("{*}text"):
        tx,ty,em = (float(el.attrib[k]) for k in ("x","y","font-size"))
        # A print copy retains the source baseline, even if its em has changed.
        ty -= .49*HEIGHT if el.get("transform") else .335*HEIGHT*2048/1511
        if not all(map(math.isfinite, (tx, ty, em))):
            raise ValueError("Проверь координаты и высоту надписи")
        if ty<y-1:
            captions.append((el.text or "").split())
            continue  # Position and title above the grid.
        if appearance is None:
            valid = (el.get("font-style")=="italic" and el.get("font-family","").startswith("osifont")
                     and close(em*1511/2048, HEIGHT))
        else:
            family, style, weight, ratio = appearance
            valid = (el.get("font-family")==family and el.get("font-style")==style
                     and el.get("font-weight")==weight and close(em*ratio, HEIGHT))
        if el.get("text-anchor")!="middle" or not valid:
            raise ValueError("Проверь высоту 2,5 мм и начертание в ячейках")
        if el.get("transform"):
            m=re.fullmatch(r"rotate\(0 ([-.\d]+) ([-.\d]+)\)",el.get("transform"))
            if not m or not close(float(m[1]),tx) or not close(float(m[2]),ty):
                raise ValueError("Проверь привязку текста")
        i = round((ty-y)/ROW-.5)
        j = next((k for k,(a,b) in enumerate(zip(xx,xx[1:])) if close(tx,(a+b)/2)),None)
        if (not 0<=i<n or j is None or not close(ty,y+(i+.5)*ROW) or
                grid[i][j] or len(el) or not el.text):
            raise ValueError(f"Проверь положение ячейки {el.text!r}")
        grid[i][j]=el.text
    shown = group.get("data-position")
    if shown and (len(captions) != 1 or not captions[0] or captions[0][0].removesuffix("*") != shown):
        raise ValueError("Проверь видимую позицию над таблицей")
    titles = grid[0] if side=="left" else grid[0][::-1]
    if titles[:1]!=["Конт."] or titles[1] not in ("Цепь","Провод") or titles[2:] not in ([],["Примечание"]):
        raise ValueError("Проверь сторону подхода, заголовки Конт. и Цепь")
    widths = {}
    for j,title in enumerate(grid[0]):
        cells=[row[j] for row in grid[1:]]
        if (title!="Примечание" and not all(cells)) or not any(cells):
            raise ValueError(f"Пустые поля графы {title}")
        goal=column_width(title,cells,print_font=print_font)
        if not close(xx[j+1]-xx[j],goal):
            raise ValueError(f"Для графы {title} профиль даёт {goal} мм")
        widths[title]=goal
    pins = {}
    for i,row in enumerate(grid[1:]):
        number = row[0 if side=="left" else -1]
        cy = y+(i+1.5)*ROW
        px,py = leads.get(number,(x if side=="left" else x+width,cy))
        if not valid_pin(number) or number in pins or not close(py,cy) or (leads and number not in leads):
            raise ValueError(f"Проверь номер или выход контакта {number}")
        pins[number]=[px+dx,py+dy]
    if (leads or "data-pins-mm" in group.attrib) and set(leads) != set(pins):
        raise ValueError("Набор нарисованных выводов отличается от списка контактов")
    for el in (group,parent):
        for attr in ("data-pins","data-pins-mm"):
            if el is not None and attr in el.attrib and pins!=json.loads(el.get(attr)):
                raise ValueError("Положение или номер вывода не совпадает с таблицей")
    return dict(width=width,height=height,columns=widths,side=side,pins=pins,
                header="double" if double else "single",
                x=[u+dx for u in xx],y=[y+dy+i*ROW for i in range(n+1)],cells=grid)


def contact_names(meta, original, shown, anchors, baseline):
    """Resolve printed names separately from the electrical pin map."""
    names={n:baseline[original,n].lstrip("/") for n in anchors}
    aliases=meta.get("contact_aliases",{})
    if not isinstance(aliases,dict) or set(aliases)-set(anchors):
        raise ValueError(f"{shown}. Проверь номера контактов в contact_aliases")
    if not aliases:
        return names
    known={net.lstrip("/") for net in baseline.values()}
    used={}
    for n,item in aliases.items():
        net=baseline[original,n]
        if not isinstance(item,dict) or set(item)!={"net","text"} or item["net"]!=net:
            raise ValueError(f"{shown}:{n}. В contact_aliases ожидается цепь {net} и поле text")
        text=item["text"]
        if (not isinstance(text,str) or not text.isprintable() or not text.strip()
                or text!=text.strip() or "  " in text or text in ("Цепь","Конт.")):
            raise ValueError(f"{shown}:{n}. Проверь текст в contact_aliases")
        if (text.lstrip("/") in known and text.lstrip("/")!=names[n]) or used.setdefault(text,net)!=net:
            raise ValueError(f"{shown}:{n}. Подпись {text!r} обозначает разные цепи")
        names[n]=text
    return names


def _check_contacts(grid, original, shown, meta, baseline, seen):
    """Match the visible number and net name on the same row, keyed by source position."""
    headers, *rows = grid["cells"]
    if "Цепь" not in headers:
        raise ValueError(f"{shown}. Для проверки имён нужна графа Цепь")
    expected = {number for ref, number in baseline if ref == original}
    if set(grid["pins"]) != expected:
        raise ValueError(f"{shown}. Набор контактов отличается от эталона {original}")
    names = contact_names(meta, original, shown, grid["pins"], baseline)
    for row in rows:
        number = row[headers.index("Конт.")]
        text = row[headers.index("Цепь")]
        if text != names[number]:
            raise ValueError(f"{shown}:{number}. Проверь видимые Конт. и Цепь, ожидается {names[number]!r}")
        net = baseline[original, number]
        if seen.setdefault(text, net) != net:
            raise ValueError(f"{shown}:{number}. Подпись {text!r} обозначает разные цепи")
    return len(rows)


def check_aliases(svg, native, baseline):
    """Check all declared compact ports, even in a PDF-only release. Count explicit aliases."""
    parts = native.get("parts", {})
    root = ET.parse(svg).getroot()
    nodes = {el.get("data-ref"): el for el in root.iter() if el.get("data-eskd") == "part"}
    count = 0
    seen = {}
    for ref, meta in parts.items():
        explicit = "contact_aliases" in meta
        if not (explicit or meta.get("port") is True):
            continue
        el = nodes.get(ref)
        if el is None or el.get("data-connector") != "compact":
            if explicit:
                raise ValueError(f"{ref}. Для contact_aliases нужна размеченная таблица контактов")
            continue
        shown = el.get("data-position", ref)
        _check_contacts(read_grid(el, None), ref, shown, meta, baseline, seen)
        count += len(meta.get("contact_aliases", {}))
    return count


def _check_text(labels, xs, ys, cells):
    """Compare visible PDF text with each SVG cell, retaining case and Unicode digits."""
    mm = 25.4 / 72
    count = 0
    # Assign once per table. Whole captions above the table are deliberately excluded.
    items = [[[] for _ in row] for row in cells]
    for label in labels:
        box = label.rect * mm
        x, y = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
        if not (xs[0] <= x < xs[-1] and ys[0] <= y < ys[-1]):
            continue
        i = next(i for i, t in enumerate(ys[1:]) if y < t)
        j = next(j for j, r in enumerate(xs[1:]) if x < r)
        items[i][j].append((box.x0, label.text))
    for i, row in enumerate(cells):
        for j, value in enumerate(row):
            actual = "".join(text for _, text in sorted(items[i][j]))
            if actual != value:
                raise ValueError(f"Текст PDF, строка {i+1}, графа {j+1}. Прочитано {actual!r}, ожидалось {value!r}")
            count += 1
    return count


def check_print(page, xs, ys, cells, *, double=False, pins=()):
    """Sample actual ink in each grid cell, including stroked text in KiCad PDFs."""
    import pymupdf as fitz
    unit, scale = 72/25.4, 12
    # A standalone UGO has 7 mm leads outside its table. Terminals drawn
    # directly on a circuit instead have pin centres on the frame itself.
    pins = list(pins)
    x_bounds = [xs[0], xs[-1], *(x for x, _ in pins)]
    clip = fitz.Rect(min(x_bounds)-.5,ys[0]-.5,max(x_bounds)+.5,ys[-1]+.5)
    pix=page.get_pixmap(matrix=fitz.Matrix(scale/unit,scale/unit),clip=clip*unit,
                        colorspace=fitz.csGRAY,alpha=False,annots=False)
    buf=pix.samples_mv
    def black(x,y):
        a,b=int(x*scale)-pix.x,int(y*scale)-pix.y
        return 0<=a<pix.width and 0<=b<pix.height and buf[b*pix.stride+a]<158
    rows=[ys[0],*header_lines(ys[1],double),*ys[2:]]
    for axes,limits,swap in [(xs,ys,False),(rows,xs,True)]:
        for a in axes:
            for i in range(math.ceil((limits[-1]-limits[0])*2)):
                b=limits[0]+i*.5
                if not (black(b,a) if swap else black(a,b)):
                    raise ValueError(f"Разрыв сетки в PDF у отметки {a:.2f} мм")
    if double:
        # Two dark rows alone would also accept one solid black band.
        # Don't sample at the vertical rules, which bridge the white gap.
        for l,r in zip(xs,xs[1:]):
            if any(black(l+1+i*.25,ys[1]) for i in range(math.ceil((r-l-2)*4))):
                raise ValueError("Исчез просвет между двойными линиями головки таблицы в PDF")
    for x,y in pins:
        edge = min((xs[0], xs[-1]), key=lambda v: abs(v-x))
        steps = round(abs(x-edge)*4)
        if any(not black(edge+(x-edge)*i/steps, y) for i in range(1,steps)):
            raise ValueError(f"Разрыв вывода в PDF на высоте {y:.2f} мм")
    for i,(row,t,u) in enumerate(zip(cells,ys,ys[1:])):
        if double and i==0:
            u -= HEAD_SHIFT
        if double and i==1:
            t += HEAD_SHIFT
        for value,l,r in zip(row,xs,xs[1:]):
            # Only inspect inside the stroke. Visible lettering needs room on all sides.
            left,right=math.ceil((l+.45)*scale),math.floor((r-.45)*scale)
            top,bottom=math.ceil((t+.45)*scale),math.floor((u-.45)*scale)
            found=False
            for b in range(top,bottom):
                start=(b-pix.y)*pix.stride+left-pix.x
                scan=buf[start:start+right-left]
                if not scan or min(scan)>=158:
                    continue
                found=True
                if b<top+4 or b>=bottom-4 or min(scan[:4])<158 or min(scan[-4:])<158:
                    raise ValueError(f"Проверь зазор у сетки в PDF, ячейка {value!r}")
            if found!=bool(value):
                raise ValueError(f"Проверь заполнение PDF, ячейка {value!r}")


def check_space(ref, xs, ys, boxes, wires):
    # The 2 mm between grids is a conservative layout choice, not a UGO classification.
    l,r,t,b=xs[0],xs[-1],ys[0],ys[-1]
    for name,x,u,y,v in boxes:
        distance=math.hypot(max(l-u,x-r,0),max(t-v,y-b,0))
        if distance<1.999:
            raise ValueError(f"До таблицы {name} осталось {distance:g} мм, проверь компоновку")
    for x1,y1,x2,y2 in wires:
        if (min(x1,x2)<r-.001 and max(x1,x2)>l+.001
                and min(y1,y2)<b-.001 and max(y1,y2)>t+.001):
            raise ValueError("Линия связи пересекает внутреннее поле таблицы")
    boxes.append((ref,l,r,t,b))


def inspect(svg, page=None, *, native=False, check_text=False, pin_map=None, font_path=None):
    if check_text and (page is None or native):
        raise ValueError("Для сверки надписей нужен PDF с обычным текстом без --native")
    root=ET.parse(svg).getroot()
    if not any(el.get("data-connector")=="compact" for el in root.iter()):
        return []
    if root.find(".//{*}style") is not None:
        raise ValueError("Для компактного профиля нужны явные свойства без таблицы стилей")
    a,b,w,h=map(float,root.attrib["viewBox"].split())
    if (root.get("transform") or not close(float(root.get("width","").removesuffix("mm")),w)
            or not close(float(root.get("height","").removesuffix("mm")),h)
            or not all(root.get(k,"").endswith("mm") for k in ("width","height"))):
        raise ValueError("Нужен SVG в мм без изменения масштаба")
    if page is not None and (page.rotation or abs(w-page.rect.width*25.4/72)>.05
                             or abs(h-page.rect.height*25.4/72)>.05):
        raise ValueError("Не совпадают размер или поворот листа")
    if check_text:
        from visualaudit import visible_labels
        labels = visible_labels(page)
    print_font, appearance = _font_profile(root,font_path,None if native else page)
    parents={el:group for group in root.iter() for el in group}
    seen_names = {}
    checked=[]
    boxes=[]
    wires=[tuple(float(e.attrib[k]) for k in ("x1","y1","x2","y2"))
           for e in root.findall(".//{*}line") if e.get("data-eskd")=="wire"]
    for group in root.iter():
        if group.get("data-connector")!="compact":
            continue
        ref=group.get("data-position",group.get("data-ref",group.get("id","?")))
        try:
            ancestor=parents.get(group)
            ancestors=[]
            while ancestor is not None:
                ancestors.append(ancestor)
                if "transform" in ancestor.attrib:
                    raise ValueError("Преобразование координат у родительского элемента")
                ancestor=parents.get(ancestor)
            _painted(group, ancestors)
            if any(el.get("transform") for el in group if not el.tag.endswith("text")):
                raise ValueError("Смещена часть контура таблицы")
            grid=read_grid(group,parents.get(group),print_font=print_font,appearance=appearance)
            if pin_map is not None:
                source = group.get("data-ref")
                if not source and group in parents:
                    source = parents[group].get("data-ref")
                if not source:
                    raise ValueError("Для проверки по эталону нужна исходная позиция data-ref")
                grid["contacts_checked"] = _check_contacts(grid, source, ref, {}, pin_map, seen_names)
            xs,ys,cells=[grid.pop(k) for k in ("x","y","cells")]
            if (xs[0]<a or xs[-1]>a+w or ys[0]<b or ys[-1]>b+h or
                    not all(a<=x<=a+w and b<=y<=b+h for x,y in grid["pins"].values())):
                raise ValueError("Сетка или выводы вышли за пределы листа")
            check_space(ref,xs,ys,boxes,wires)
            if page is not None:
                dx,dy=-a,-b
                if native:
                    from native_e3 import snap
                    pts=list(grid["pins"].values())
                    dx,dy=[sum(snap(p)[k]-p[k] for p in pts)/len(pts) for k in (0,1)]
                xx, yy = [x+dx for x in xs], [y+dy for y in ys]
                pins = [(x+dx,y+dy) for x,y in grid["pins"].values()]
                check_print(page,xx,yy,cells,double=grid["header"]=="double",pins=pins)
                if check_text:
                    grid["cells_checked"] = _check_text(labels,xx,yy,cells)
            checked.append(dict(ref=ref,**grid))
        except (ValueError,TypeError,KeyError) as err:
            raise ValueError(f"{ref}. {err}") from err
    return checked


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("svg",type=Path)
    cli.add_argument("--pdf",type=Path)
    cli.add_argument("--font",type=Path,help="Локальный TTF печати для проверки ширины граф и печатной копии SVG")
    cli.add_argument("--page",type=int,default=1)
    cli.add_argument("--check-text",action="store_true",help="Сверить текст ячеек в PDF с текстом SVG")
    cli.add_argument("--pin-map",type=Path,help="Эталон контактов без псевдонимов для полных таблиц Э3")
    cli.add_argument("--native",action="store_true",help="PDF, полученный через native_e3.py")
    args=cli.parse_args()
    try:
        pins = None
        if args.pin_map:
            from connectivity import read_pins
            pins = read_pins(args.pin_map)
        if args.pdf:
            import pymupdf as fitz
            with fitz.open(args.pdf) as doc:
                if not 1<=args.page<=len(doc):
                    raise ValueError("Укажи существующий лист PDF")
                result=inspect(args.svg,doc[args.page-1],native=args.native,check_text=args.check_text,pin_map=pins,font_path=args.font)
        elif args.native or args.check_text or args.page!=1:
            raise ValueError("Для указанных параметров нужен --pdf")
        else:
            result=inspect(args.svg,pin_map=pins,font_path=args.font)
        if not result:
            raise ValueError("Отсутствуют размеченные компактные таблицы")
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except (ValueError,OSError,ET.ParseError,TypeError,KeyError) as err:
        cli.error(str(err))
