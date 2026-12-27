"""Tie visible KiCad fields and a supported connector table to actual sheet instances."""
from collections import defaultdict
import csv
import math
import re

from inventory import parse, children, field, props, property_pair
from projectaudit import instance

MM=25.4/72


def at(node):
    points=children(node,'at')
    if len(points)!=1 or len(points[0])<3:
        return None
    xyz=list(map(float,points[0][1:4]))
    if not all(map(math.isfinite,xyz)):
        raise ValueError("Недопустимая координата объекта")
    return (xyz+[0.0])[:3]


def anchor(sym, key):
    values=[v for v in children(sym,"property") if property_pair(v)[0].casefold()==key.casefold()]
    if len(values)!=1 or not at(values[0]):
        return None
    prop=values[0]
    effects=children(prop,'effects')
    hidden=any(field(raw,'hide')=='yes' or 'hide' in raw for raw in [prop,*effects])
    x,y,a=at(prop)
    return dict(x=x,y=y,angle=a,hidden=hidden)


def _ink_positions(pdf, count, table_ink):
    """Visible text operators only. A matching label still needs visual review."""
    import pymupdf as fitz
    from visualaudit import visible_labels
    data = {}
    with fitz.open(str(pdf)) as doc:
        if doc.needs_pass or not doc.is_pdf or len(doc) != count:
            raise ValueError(f"Для проверки подписей нужен доступный PDF из {count} листов Э3")
        for p in doc:
            labels, painted = [], set()
            if p.rotation:
                raise ValueError(f"Лист {p.number + 1}. Проверь поворот страницы отдельно")
            runs = visible_labels(p)
            if table_ink is not None:
                table_ink[str(p.number + 1)] = runs
            for run in runs:
                text = run.text
                if not re.fullmatch(r"[A-Z]+[0-9]+(?:[A-Z]|[.][0-9]+)?[*]?", text):
                    continue
                # A repeated paint at the very same glyph coordinates is
                # one location. Never merge by text or approximate distance.
                signature = (text, run.mode, tuple(map(tuple, run.glyphs)))
                if signature in painted:
                    continue
                painted.add(signature)
                labels.append((text, *(v * MM for v in run.rect)))
            data[str(p.number + 1)] = labels
    return data


def _stroke_anchors(path):
    """Centres from a fresh unmodified KiCad SVG in mm. Never use as proof of ink."""
    import xml.etree.ElementTree as ET
    root = ET.parse(path).getroot()
    view = root.get("viewBox", "").split()
    if (not root.tag.endswith("}svg") or len(view) != 4 or list(map(float, view[:2])) != [0, 0]
            or not all(root.get(k, "").endswith("mm") and
                       abs(float(root.get(k)[:-2]) - float(q)) < .01
                       for k, q in zip(("width", "height"), view[2:]))):
        raise ValueError(f"{path}. Нужен свежий SVG KiCad без масштаба и смещения")
    boxes = defaultdict(set)
    stack = [root]
    while stack:
        node = stack.pop()
        if node.get("transform"):
            continue
        previous = None
        for child in node:
            if (previous is not None and previous.tag.endswith("}text") and
                    previous.get("text-anchor") == "middle" and not previous.get("transform")
                    and child.get("class") == "stroked-text" and not child.get("transform")
                    and child.findtext("{*}desc") == previous.text and child.find("{*}path") is not None
                    and re.fullmatch(r"[A-Z]+[0-9]+(?:[A-Z]|[.][0-9]+)?[*]?", previous.text or "")):
                x, y, w, em = [float(previous.get(k, "nan"))
                               for k in ("x", "y", "textLength", "font-size")]
                if all(math.isfinite(v) for v in (x,y,w,em)) and min(w,em) > 0:
                    boxes[previous.text].add((x, y - .375 * em, w))
            previous = child
            if len(child) and child.get("class") != "stroked-text":
                stack.append(child)
    return boxes


def _stroke_match(boxes, x, y, ink, suffix, literal):
    # For horizontal stroke fields, the CAD anchor is at the left, right
    # or centre. Changing the face may move the edge while keeping the centre.
    # All tolerances describe a file comparison. They are not drawing norms.
    expected = [(s, a, b) for s, spans in boxes.items() if s.removesuffix("*") in suffix
                and (literal is None or s == literal) for a, b, w in spans
                if min(abs(a - x + side*w) for side in (-.5, 0, .5)) <= .05 and abs(y-b) <= .05]
    if len(expected) != 1:
        return []
    label, cx, cy = expected[0]
    return [i for i, (s, a, b, c, d) in enumerate(ink) if s == label
            and abs((a+c)/2 - cx) <= .5 and abs((b+d)/2 - cy) <= .5]


def printed_aliases(root, names, key="Reference", pdf=None, *, table_ink=None, svgs=(),
                    via_svg=None, bound=None):
    """Compare the independently supplied position map to every sheet occurrence."""
    from projectaudit import hierarchy
    sheets, parts = hierarchy(root) if bound is None else bound
    if set(parts) != set(names):
        raise ValueError("Разные множества позиций в корневой схеме и XML")
    ink = _ink_positions(pdf, len(sheets), table_ink) if pdf is not None else None
    if ink is not None and sorted(s["page"] for s in sheets) != sorted(ink):
        raise ValueError("Для проверки PDF нужна сквозная нумерация листов Э3 от 1 до N")
    if svgs and (ink is None or len(svgs) != len(sheets)):
        raise ValueError("Для --svg укажи PDF и один SVG на каждый лист в порядке нумерации")
    strokes = {str(n): _stroke_anchors(path) for n, path in enumerate(svgs, 1)}
    issues, cache, used = [], {}, set()
    by_label = defaultdict(list)
    for page, data in (ink or {}).items():
        for text, a, b, c, d in data:
            by_label[text.removesuffix("*")].append((page, text, a, b, c, d))
    count = 0
    for sheet in sheets:
        file = root.parent / sheet["file"]
        if file not in cache:
            cache[file] = parse(file)
        page = sheet["page"]
        for sym in children(cache[file], "symbol"):
            branch = instance(sym, root.stem, sheet["path"])
            ref = field(branch, "reference", props(sym).get("reference", ""))
            if ref.startswith("#"):
                continue
            count += 1
            unit = field(branch, "unit", field(sym, "unit", "1"))
            expected = names[ref]
            suffix = {expected, f"{expected}.{unit}"}
            if unit.isascii() and unit.isdigit() and len(unit) <= 2 and 1 <= int(unit) <= 26:
                suffix.add(expected + chr(64 + int(unit)))
            loc = dict(ref=ref, printed=expected, sheet=page, unit=unit)
            point = anchor(sym, key)
            if not point or point["hidden"]:
                issues.append(dict(loc, code="field_hidden", message=f"Проверь видимость и привязку «{key}»"))
                continue
            # Reference is resolved per instance. Arbitrary user fields are
            # literal strings; unresolved text variables require manual review.
            raw = ref if key.casefold() == "reference" else props(sym)[key.lower()].strip()
            if raw.removesuffix("*") not in suffix:
                issues.append(dict(loc, code="field_mismatch", actual=raw))
            if ink is None:
                continue
            x, y = point["x"], point["y"]
            near = [(i, s) for i, (s, a, b, c, d) in enumerate(ink[page])
                    if a - 2 <= x <= c + 2 and b - 2 <= y <= d + 2]
            hits = [i for i, s in near if s.removesuffix("*") in suffix and
                    (key.casefold() == "reference" or s == raw)]
            if not near and page in strokes and point["angle"] % 360 == 0:
                literal = None if key.casefold() == "reference" else raw
                hits = _stroke_match(strokes[page], x, y, ink[page], suffix, literal)
                if len(hits) == 1 and (page, hits[0]) not in used and via_svg is not None:
                    via_svg.append(dict(loc))
            if len(hits) != 1 or (page, hits[0]) in used:
                other = {p for label in suffix for p, s, a, b, c, d in by_label[label]
                         if p != page and (key.casefold() == "reference" or s == raw)
                         and a - 2 <= x <= c + 2 and b - 2 <= y <= d + 2}
                issues.append(dict(loc, code="print_anchor", mm=[x,y],
                                   nearby=[s for _,s in near], other_pages=sorted(other, key=int)))
            else:
                used.add((page, hits[0]))
    return count, issues


def cross_marks(pdf, page):
    """Pairs of opposite stroked diagonals. Candidates, not proof of DNP or visibility."""
    import pymupdf as fitz
    marks = defaultdict(set)
    with fitz.open(str(pdf)) as doc:
        for path in doc[int(page)-1].get_drawings():
            if path.get("color") is None or (path.get("stroke_opacity") or 0) <= .01:
                continue
            for item in path["items"]:
                if item[0] != "l":
                    continue
                a,b = item[1:3]
                if abs(a.x-b.x)*MM < .04 or abs(a.y-b.y)*MM < 2.5:
                    continue
                bounds = (min(a.x,b.x),min(a.y,b.y),max(a.x,b.x),max(a.y,b.y))
                marks[tuple(round(v*MM,2) for v in bounds)].add((a.x-b.x)*(a.y-b.y)>0)
    return [box for box,signs in marks.items() if len(signs)==2]


def table_obstructions(tbl, boxes):
    """A narrow KiCad cross may straddle the line between several terminal ends."""
    if not tbl or tbl.get("error"):
        return
    for a,b,c,d in boxes:
        hits = [p for p in tbl["pins"] if b <= p["y"] <= d]
        if len(hits) >= 2 and all(a <= p["x"] <= c for p in hits) and c-a < 1.5:
            yield ("dnp_edge", "Две диагонали вдоль края таблицы у нескольких выводов. "
                   "Увеличь печать, проверь отметку DNP, одиночный знак свободного контакта и границу.")
        elif hits and any(x is not None and a <= x <= c for x in (tbl["x"],tbl.get("name_x"))):
            yield ("dnp_table", "Проверь читаемость контактной таблицы под диагоналями DNP.")


def _sheet_table(doc, pins):
    """Recognise a separate two-column grid with pins at its outer edge.

    Require complete lines, centred header texts and an exact row match.
    An orphan table floating near a moved connector does not qualify.
    """
    if len({round(p["x"], 4) for p in pins}) != 1 or len({p["number"] for p in pins}) != len(pins):
        return None
    headers = defaultdict(list)
    for txt in children(doc, "text"):
        if txt[1].strip() not in ("Конт.", "Контакт", "Конт", "Цепь"):
            continue
        pos = at(txt)
        if pos and pos[2] % 360 == 0:
            headers[tuple(round(x, 4) for x in pos[:2])].append(txt[1].strip())
    if not headers:
        return None
    # Compare coordinates in mm, retaining KiCad's common SVG precision.
    lines = defaultdict(list)
    for poly in children(doc, "polyline"):
        for pts in children(poly, "pts"):
            xy = [(round(float(z[1]), 4), round(float(z[2]), 4)) for z in children(pts, "xy")]
            for (x, y), (a, b) in zip(xy, xy[1:]):
                if x == a and y != b:
                    lines["v", min(y, b), max(y, b)].append(x)
                elif y == b and x != a:
                    lines["h", min(x, a), max(x, a)].append(y)
    edge = round(pins[0]["x"], 4)
    centres = sorted(round(p["y"], 4) for p in pins)
    matches = []
    extents = [(a, b, xs) for (d, a, b), xs in lines.items()
               if d == "v" and edge in xs and a < centres[0] <= centres[-1] < b]
    horizontal = [(a, b, ys) for (d, a, b), ys in lines.items()
                  if d == "h" and edge in (a, b)]
    for top, bottom, verticals in extents:
        for left, right, horizontals in horizontal:
            xs = sorted(x for x in verticals if left <= x <= right)
            if (len(xs) != 3 or xs[0] != left or xs[-1] != right or not left < xs[1] < right):
                continue
            mid = xs[1]
            ys = sorted(y for y in horizontals if top <= y <= bottom)
            if (len(ys) != len(pins)+2 or len(set(ys)) != len(ys)
                    or ys[0] != top or ys[-1] != bottom
                    or any(abs((a+b)*.5-y) > .0002 for a,b,y in zip(ys[1:],ys[2:],centres))):
                continue
            x1, x2 = round((left+mid)*.5, 4), round((mid+right)*.5, 4)
            head = round((top+ys[1])*.5, 4)
            for cx,nx in ((x1,x2),(x2,x1)):
                names = headers.get((cx,head), [])
                if (len(names) == 1 and names[0] in ("Конт.", "Контакт", "Конт")
                        and headers.get((nx,head)) == ["Цепь"]):
                    matches.append(dict(x=cx, y=head, name_x=nx, pins=pins, detached=True))
    return matches[0] if len(matches) == 1 else None


def table(sym,lib,unit,doc=None):
    if not lib:
        return None
    sections=[]
    style=field(sym,'body_style',field(sym,'convert','1'))
    for group in children(lib,'symbol'):
        m=re.search(r'_([0-9]+)_([0-9]+)$',group[1])
        if m and m[1] in ('0',unit) and m[2] in ('0',style):
            sections.append(group)
    headers=[at(t) for g in sections for t in children(g,'text') if t[1].strip() in ('Конт.','Контакт','Конт')]
    if not headers and doc is None:
        return None
    def unsupported():
        if not headers:
            return None
        return dict(error='Проверь вручную ориентацию и нумерацию таблицы контактов')
    pos=at(sym)
    if (not pos or pos[2]%360 or children(sym,"mirror") or len(headers)>1
            or headers and (not headers[0] or headers[0][2]%360)):
        return unsupported()
    x,y=pos[:2]
    pins=[]
    for group in sections:
        for pin in children(group,"pin"):
            number=field(pin,"number")
            location=at(pin)
            if not number or not location or location[2]%180:
                return unsupported()
            pins.append(dict(number=number,y=y-location[1],x=x+location[0]))
    if not pins or len({v["y"] for v in pins})!=len(pins):
        return unsupported()
    if not headers:
        return _sheet_table(doc, pins)
    names=[at(t) for g in sections for t in children(g,'text') if t[1].strip()=="Цепь"]
    nx=x+names[0][0] if len(names)==1 and names[0] and names[0][1:]==headers[0][1:] else None
    return dict(x=x+headers[0][0],y=y-headers[0][1],name_x=nx,pins=pins)


def collect(root,sheets,*,names=None):
    """Reuse the resolved UUID path for each occurrence of a repeated child."""
    out={}
    files={}
    for sheet in sheets:
        file=root.parent/sheet["file"]
        if file not in files:
            doc=parse(file)
            libs={s[1]:s for block in children(doc,'lib_symbols') for s in children(block,'symbol')}
            files[file]=(doc,libs)
        doc,libs=files[file]
        rows=[]
        for sym in children(doc,'symbol'):
            branch=instance(sym,root.stem,sheet['path'])
            ref=field(branch,'reference',props(sym).get("reference",""))
            if ref.startswith('#'):
                continue
            unit=field(branch,'unit',field(sym,'unit','1'))
            lib=libs.get(field(sym,'lib_id'))
            printed = names[ref] if names is not None else ref
            rows.append(dict(ref=ref,unit=unit,reference=anchor(sym,'reference'),value=anchor(sym,'value'),
                             table=table(sym,lib,unit,doc) if printed.startswith(("X","J")) else None))
        out[sheet['page']]=rows
    return out


class LocalLabels:
    """Small spatial index, in mm. Tolerances only locate candidates for review."""
    def __init__(self,labels):
        self.by_cell=defaultdict(list)
        for label in labels:
            a,b,c,d=[v*MM for v in label.rect]
            text=" ".join(label.text.split())
            for ix in range(int(a//10),int(c//10)+1):
                for iy in range(int(b//10),int(d//10)+1):
                    self.by_cell[ix,iy].append((a,b,c,d,text))

    def near(self,x,y,tolerance=1.5,*,centered=False):
        result=set()
        for i in range(int((x-tolerance)//10),int((x+tolerance)//10)+1):
            for j in range(int((y-tolerance)//10),int((y+tolerance)//10)+1):
                for a,b,c,d,text in self.by_cell[i,j]:
                    if centered:
                        ok=abs(x-(a+c)/2)<=tolerance and abs(y-(b+d)/2)<=tolerance
                    else:
                        ok=a-tolerance<=x<=c+tolerance and b-tolerance<=y<=d+tolerance
                    if ok:
                        result.add((a,b,c,d,text))
        return [r[-1] for r in sorted(result)]


def pin_profile(path, contacts):
    """Match only explicitly approved printed circuit names, never guess from a net label."""
    if not path:
        return []
    data=[]
    seen=set()
    with path.open(encoding="utf-8-sig",newline="") as src:
        reader=csv.reader(src,strict=True)
        headers=next(reader,[])
        if headers not in (["Reference","Pin","Circuit"],["Reference","Pin","Circuit","Net"]):
            raise ValueError("Для --contacts нужны графы Reference,Pin,Circuit и при необходимости Net")
        for values in reader:
            if not values:
                continue
            if len(values)!=len(headers) or any(not v.strip() or not v.isprintable() for v in values):
                raise ValueError(f"--contacts, строка {reader.line_num}. Нужны непустые значения всех граф")
            r,n,label,*net=map(str.strip,values)
            key=r,n
            if key in seen or key not in contacts or not r.startswith('X'):
                raise ValueError(f"--contacts. Дубль или неизвестный вывод соединителя {r}.{n}")
            seen.add(key)
            data.append(dict(reference=r,pin=n,circuit=" ".join(label.split()),net=net[0] if net else ""))
    if not data:
        raise ValueError("--contacts. Нет записей для контроля")
    return data


def uncovered(circuits, contacts, drawings):
    """Still compare explicit Net expectations for rows we could not locate on paper."""
    if not circuits:
        return
    seen={(r["reference"],p["pin"]) for sheet in drawings
          for r in sheet.get("evidence",[]) for p in r["pins"]}
    for item in circuits:
        key=item["reference"],item["pin"]
        if key in seen:
            continue
        where=".".join(key)
        expected=item["net"]
        if expected and expected!=contacts.get(key):
            actual=contacts.get(key) or "нет контакта"
            yield "conflict","pin_net",where,f"Ожидалась сеть «{expected}», XML «{actual}»"
        yield "review","circuit_missing",where,"В профиле задана «Цепь», строка таблицы не распознана"


def check_table(tbl, ref, index, contacts, expected_names, flag):
    """Match printed cells to their own pin anchors, independently of Reference."""
    printed=[]
    if tbl and tbl.get("error"):
        flag("table_layout",tbl["error"])
    elif tbl:
        head=index.near(tbl["x"],tbl["y"],centered=True)
        if len(head)!=1 or head[0] not in ("Конт.","Контакт","Конт"):
            flag("table_header","Заголовок столбца контактов не подтверждён")
        nx=tbl.get("name_x")
        if nx is not None and index.near(nx,tbl["y"],centered=True)!=["Цепь"]:
            flag("circuit_header","Заголовок столбца «Цепь» не подтверждён")
        for pin in tbl["pins"]:
            number=pin["number"]
            got=index.near(tbl["x"],pin["y"],centered=True)
            contact=contacts.get((ref,number))
            names=index.near(nx,pin["y"],centered=True) if nx is not None else []
            expect=expected_names.get((ref,number))
            printed.append(dict(pin=number,printed=got,net=contact,x_mm=tbl["x"],y_mm=pin["y"],
                                circuit=names,expected=expect))
            if expect:
                if expect["net"] and expect["net"]!=contact:
                    flag("pin_net",f"Контакт {number} · ожидалась сеть «{expect['net']}», XML «{contact}»","conflict")
                if names!=[expect["circuit"]]:
                    seen=" / ".join(names) or "нет привязки"
                    flag("circuit_ink",f"Вывод {number} · графа «Цепь», ожидалось «{expect['circuit']}», прочитано «{seen}»",
                         "conflict" if len(names)==1 else "review")
            elif expected_names:
                flag("circuit_scope",f"Вывод {number} не охвачен перечнем ожидаемых надписей «Цепь»")
            if not contact:
                flag("pin_xml",f"Контакт {number} не найден в XML")
            if got!=[number]:
                flag("pin_ink",f"Вывод {number} · строка у Y={pin['y']:.2f} мм · прочитано «{' / '.join(got) or '—'}»",
                     "conflict" if len(got)==1 else "review")
    return printed


def inspect(anchors, labels, trace, contacts, circuits=()):
    index=LocalLabels(labels)
    expected_names={(item["reference"],item["pin"]):item for item in circuits}
    rows=[]
    for obj in anchors:
        ref=obj["ref"]
        item=trace[ref]
        notes=[]
        def flag(key,text,level="review"):
            notes.append(dict(code=key,message=text,level=level))
        pos=obj["reference"]
        known=index.near(pos["x"],pos["y"]) if pos else []
        ids=[t for t in known if re.fullmatch(re.escape(ref)+r"(?:[A-Z]|[.][0-9]+)?[*]?",t)]
        if len(ids)!=1 or pos and pos["hidden"]:
            flag("reference_anchor","Сверь видимость позиции в месте привязки поля Reference")
        if item['adjustable']!=any(v.endswith('*') for v in ids):
            flag("adjustable","Сверь звёздочку подбора у позиции, пределы в перечне и пояснение на схеме")
        point=obj["value"]
        values=index.near(point["x"],point["y"]) if point else []
        expected=" ".join(item["value"].split())
        if re.fullmatch(r"[RCL][0-9]+",ref):
            if not point or point["hidden"]:
                flag("rating_hidden","Поле Value скрыто или нет привязки. Сверь способ указания номинала")
            if expected not in values:
                got=" / ".join(values) or "не прочитано"
                flag("rating_ink",f"На схеме ожидалось «{expected}», в месте Value «{got}»",
                     "conflict" if values else "review")
            elif len(values)!=1:
                flag("rating_ambiguous","В месте Value несколько надписей. Сверь номинал")
        elif point and not point["hidden"] and expected and expected not in values:
            flag("value_ink",f"Ожидалось «{expected}». Сверь подпись Value и переменные схемы")
        printed=check_table(obj["table"],ref,index,contacts,expected_names,flag)
        rows.append(dict(reference=ref,unit=obj["unit"],reference_ink=ids,value_ink=values,pins=printed,issues=notes))
    return rows
