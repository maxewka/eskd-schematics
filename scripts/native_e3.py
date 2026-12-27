"""Generate a separate KiCad documentation project from simple flat Circuit SVGs."""
import argparse
import csv
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET

from bundle import audit
from connectorcheck import contact_names
from connectivity import read_pins, layout, trace, verify
import stamp

ROOT = Path(__file__).resolve().parents[1]
LIB = "ESKD_Local"
SCHEME = "scheme"
NUM = r"[-+]?(?:[0-9]+(?:[.][0-9]*)?|[.][0-9]+)"
GRID = .635  # 25 mil
TYPES = {"passive", "input", "output", "bidirectional", "tri_state", "open_collector",
         "open_emitter", "power_in", "power_out"}


def quoted(value):
    if not isinstance(value, str) or any(ord(c)<32 for c in value) or "${" in value:
        raise ValueError(f"Недопустимый текст {value!r}")
    return json.dumps(value, ensure_ascii=False)


def uid(key):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "eskd-electronics/native/"+key))


def fmt(x):
    if not math.isfinite(x):
        raise ValueError("Неконечное число")
    return f"{round(x,5):.5f}".rstrip("0").rstrip(".") if abs(x) > .000005 else "0"


def xy(x,y):
    return f"{fmt(x)} {fmt(y)}"


def snap(p):
    return tuple(round(round(v/GRID)*GRID,5) for v in p)


def effects(size, align="middle", hide=False, width=None):
    pos={"start":"(justify left)","end":"(justify right)","middle":""}[align]
    return (f'(effects (font (size {xy(size,width or size)})(thickness {fmt(size/10)}))'
            + pos + ('(hide yes)' if hide else '') + ')')


def prop(name, text, p, size=2.5, align="middle", hide=False):
    return f'(property {quoted(name)} {quoted(text)} (at {xy(*p)} 0){effects(size,align,hide)})'


def text_info(obj):
    m=re.fullmatch(fr"rotate\(0 ({NUM}) ({NUM})\)",obj.get("transform",""))
    if not m or len(obj) or not obj.text:
        raise ValueError("Поддержан однострочный горизонтальный Circuit.label")
    x,y=map(float,m.groups())
    h=float(obj.get("font-size"))*1511/2048
    if abs(x-float(obj.get("x")))>.01 or abs(y+h*.49-float(obj.get("y")))>.01:
        raise ValueError("Расхождение координат подписи и её якоря")
    # KiCad uses stroke-font cap height. Keep small values legible and fit
    # long technical notes above the title block in the supplied A3 example.
    size=2.5 if len(obj.text)>55 else min((2.5,3.5,5,7,10,14,20),key=lambda v:abs(v-h*.79))
    return obj.text,(x,y),size,obj.get("text-anchor","middle")


def render_primitive(obj, origin=None, *, compact=False):
    """Subset written by Circuit, in a sheet or in a symbol with positive Y upwards."""
    def local(x,y):
        return (x,y) if origin is None else (x-origin[0],origin[1]-y)

    def point(x,y):
        return xy(*local(x,y))

    a=obj.attrib
    tag=obj.tag.split("}")[-1]
    if tag=="text":
        value,p,size,align=text_info(obj)
        return f'(text {quoted(value)}(at {point(*p)} 0){effects(size,align,width=1.8 if compact else None)})'
    if obj.get("transform") or tag not in ("rect","path","circle","line"):
        raise ValueError(f"Неподдерживаемая графика {tag}. Нужны абсолютные координаты")
    if a.get("fill","none") not in ("none","black"):
        raise ValueError("Неподдерживаемая заливка")
    weight=float(a.get("stroke-width",".35"))
    if a.get("stroke")=="none":
        if a.get("fill")!="black":
            raise ValueError("Пустая графика")
        weight=.01
    stroke=f'(stroke(width {fmt(weight)})(type default))'
    fill='(fill(type '+('outline' if a.get("fill")=="black" else 'none')+'))'
    if tag=="rect":
        x,y,w,h=(float(a[k]) for k in ("x","y","width","height"))
        return f'(rectangle(start {point(x,y)})(end {point(x+w,y+h)}){stroke}{fill})'
    if tag=="circle":
        x,y,r=(float(a[k]) for k in ("cx","cy","r"))
        return f'(circle(center {point(x,y)})(radius {fmt(r)}){stroke}{fill})'
    if tag=="line":
        x,y,b,c=(float(a[k]) for k in ("x1","y1","x2","y2"))
    else:
        path=" ".join(a["d"].split())
        m=re.fullmatch(fr"M *({NUM}) ({NUM}) L *({NUM}) ({NUM})",path)
        if not m:
            coil=re.fullmatch(fr"M *({NUM}) ({NUM})((?: a2 2 0 0 1 4 0)+)",path)
            if not coil or origin is None:
                raise ValueError(f"Неподдерживаемый контур {path[:65]}")
            x,y=map(float,coil.groups()[:2])
            return "".join(f'(arc(start {point(u,y)})(mid {point(u+2,y-2)})(end {point(u+4,y)}){stroke}{fill})'
                           for u in (x+4*i for i in range(path.count(" a2"))))
        x,y,b,c=map(float,m.groups())
    return f'(polyline(pts(xy {point(x,y)})(xy {point(b,c)})){stroke}{fill})'


def segments(wires, junctions):
    """Split only at declared junctions. Leave ordinary crossings unsplit."""
    for u,v in wires:
        u,v=sorted((u,v))
        inside=[p for p in junctions if u<p<v and
                ((u[0]==v[0]==p[0]) or (u[1]==v[1]==p[1]))]
        seq=[u]+sorted(inside)+[v]
        yield from zip(seq,seq[1:])


def validate_art(obj, anchors, shown):
    """Confirm pin anchors touch artwork, independently of data-pins."""
    lines=[]
    points=set()
    for part in obj:
        tag=part.tag.split("}")[-1]
        a=part.attrib
        if tag=="text":
            continue
        if tag=="rect":
            x,y,w,h=(float(a[k]) for k in ("x","y","width","height"))
            corners=[(x,y),(x+w,y),(x+w,y+h),(x,y+h),(x,y)]
            lines.extend(zip(corners,corners[1:]))
        if tag=="circle" and a.get("fill")=="black":
            points.add((float(a["cx"]),float(a["cy"])))
        if tag=="line":
            x,y,b,c=(float(a[k]) for k in ("x1","y1","x2","y2"))
            lines.append(((x,y),(b,c)))
        if tag=="path":
            d=" ".join(a["d"].split())
            m=re.fullmatch(fr"M *({NUM}) ({NUM}) L *({NUM}) ({NUM})",d)
            if m:
                x,y,b,c=map(float,m.groups())
                lines.append(((x,y),(b,c)))
            m=re.fullmatch(fr"M *({NUM}) ({NUM})((?: a2 2 0 0 1 4 0)+)",d)
            if m:
                x,y=map(float,m.groups()[:2])
                points.update(((x,y),(x+4*d.count(" a2"),y)))
    for n,p in anchors.items():
        if p not in points and not any(abs(math.dist(u,p)+math.dist(p,v)-math.dist(u,v))<1e-8
                                       for u,v in lines):
            raise ValueError(f"{shown}:{n}. Точка вывода не касается графики УГО")


def validate_labels(root, wires, nodes, contacts, pins, labels):
    """Read annotations over a horizontal wire and check the actual net underneath."""
    by_pin,groups=trace(wires,nodes,contacts,with_points=True)
    names={group:pins[key] for key,group in by_pin.items()}
    for el in root:
        if not el.tag.endswith("}text") or not el.text:
            continue
        name="/"+el.text
        if name not in labels and name not in pins.values():
            continue
        _,(x,y),_,_=text_info(el)
        below=[(u[1]-y,u) for u,v in wires if
               u[1]==v[1] and min(u[0],v[0])<=x<=max(u[0],v[0]) and 0<u[1]-y<=10]
        if not below or names[groups[min(below)[1]]]!=name:
            raise ValueError(f"Подпись {name} не соответствует цепи под текстом {x}, {y}")


def generated_part(obj, shown, meta, anchors, wires, baseline):
    validate_art(obj,anchors,shown)
    original=obj.attrib["data-ref"]
    prefix=re.match("[A-Z]+",shown)[0]
    types=meta.get("types")
    if types is None and prefix in ("R","C","L","XP","XS","XT","X"):
        types={n:"passive" for n in anchors}
    if not types or set(types)!=set(anchors) or set(types.values())-TYPES:
        raise ValueError(f"{shown}. Задай электрические типы всех контактов в native.json")
    if any(not re.fullmatch(r"[a-zA-Z0-9_+-]+",n) for n in anchors):
        raise ValueError(f"{shown}. Неподдерживаемый номер вывода")
    if type(meta.get("in_bom",True)) is not bool:
        raise ValueError("in_bom ожидается логическим значением")
    origin=snap(next(iter(anchors.values())))
    # Move the artwork rigidly to centre it on the snapped pins. Preserve
    # standardized graphic dimensions. Bridge any residual offset locally.
    shift=tuple(sum(snap(p)[k]-p[k] for p in anchors.values())/len(anchors) for k in (0,1))
    art_origin=(origin[0]-shift[0],origin[1]-shift[1])
    draw,ports,ids=[],[],[]
    fields=[prop("SourceRef",original,origin,hide=True)]
    rating=obj.get("data-value",meta.get("value"))
    if not rating or (obj.get("data-value") and meta.get("value",rating)!=rating):
        raise ValueError(f"{shown}. Нужно однозначное значение")
    got_ref=got_value=False
    labels=[]
    for part in obj:
        if part.tag.endswith("}text"):
            label,p,h,align=text_info(part)
            labels.append((label,p))
            if label.split()[:1]==[shown]:
                if got_ref:
                    raise ValueError(f"{shown}. Две позиции")
                fields.append(prop("Reference",shown,p,h,align))
                got_ref=True
                tail=label[len(shown):].strip()
                if tail:
                    if tail!=rating or align!="start":
                        raise ValueError(f"{shown}. Неоднозначное название")
                    fields.append(prop("Value",rating,(p[0]+(len(shown)+1)*h,p[1]),h,"start"))
                    got_value=True
                continue
            if label==rating:
                if got_value:
                    raise ValueError(f"{shown}. Два номинала")
                dx,dy=meta.get("value_offset",[0,0])
                fields.append(prop("Value",rating,(p[0]+dx,p[1]+dy),h,align))
                got_value=True
                continue
        # KiCad's stroke font is wider than OSIFont. Preserve 2.5 mm cap height
        # while adapting glyph width for the 10 mm contact column.
        draw.append(render_primitive(part,art_origin,compact=obj.get("data-connector")=="compact"))
    if not got_ref or not draw or (obj.get("data-value") and not got_value):
        raise ValueError(f"{shown}. Нужны УГО, позиция и номинал внутри группы")
    if not got_value:
        fields.append(prop("Value",rating,origin,hide=True))
    heads={t:x for t,(x,y) in labels if t in ("Конт.","Цепь")}
    is_port=meta.get("port") or bool(heads)
    if is_port and set(heads)!={"Конт.","Цепь"}:
        raise ValueError(f"{shown}. Нужны заголовки таблицы контактов")
    if "contact_aliases" in meta and not is_port:
        raise ValueError(f"{shown}. contact_aliases допустимы только в таблице контактов")
    if is_port:
        printed=contact_names(meta,original,shown,anchors,baseline)
    for n,raw in anchors.items():
        p=snap(raw)
        related=[a if b==raw else b for a,b in wires if raw in (a,b)]
        if len(related)!=1:
            raise ValueError(f"{shown}:{n}. Ожидается провод от контакта")
        other=related[0]
        angle=(0 if other[0]<raw[0] else 180) if other[1]==raw[1] else (270 if other[1]<raw[1] else 90)
        if is_port:
            row=[(txt,x) for txt,(x,y) in labels if abs(y-raw[1])<.001]
            expected=[(n,heads["Конт."]),(printed[n],heads["Цепь"])]
            if sorted(row)!=sorted(expected):
                raise ValueError(f"{shown}:{n}. Проверь видимые Конт. и Цепь")
        pinpos=xy(p[0]-origin[0],origin[1]-p[1])
        art_pos=xy(raw[0]-art_origin[0],art_origin[1]-raw[1])
        if art_pos!=pinpos and not is_port:
            draw.append(f'(polyline(pts(xy {pinpos})(xy {art_pos}))'
                        '(stroke(width 0.35)(type default))(fill(type none)))')
        ports.append(f'(pin {types[n]} line(at {pinpos} {angle})(length 0)'
                     f'(name "~"{effects(1.27)})(number {quoted(n)}{effects(1.27)}))')
        ids.append(f'(pin {quoted(n)}(uuid "{uid(shown+"/"+n)}"))')
    for key in ("Footprint","Datasheet","Description"):
        fields.append(prop(key,"",origin,hide=True))
    if meta.get("mpn"):
        fields.append(prop("MPN",meta["mpn"],origin,hide=True))
    key="Part_"+shown
    flags="(exclude_from_sim no)(in_bom "+("yes" if meta.get("in_bom",True) else "no")+")(on_board yes)"
    body=('(pin_numbers(hide yes))(pin_names(offset 0)(hide yes))'+flags+
          prop("Reference",prefix,(0,9))+prop("Value",key,(0,-9))+
          "".join(prop(k,"",(0,0),hide=True) for k in ("Footprint","Datasheet","Description"))+
          f'(symbol "{key}_0_1" {"".join(draw)})(symbol "{key}_1_1" {"".join(ports)})(embedded_fonts no)')
    instance=(f'(symbol(lib_id "{LIB}:{key}")(at {xy(*origin)} 0)(unit 1){flags}(dnp no)'
              f'(uuid "{uid(shown)}"){"".join(fields)}{"".join(ids)}'
              f'(instances(project "{SCHEME}"(path "/{uid("sheet")}" (reference "{shown}")(unit 1)))))')
    return key,body,instance,rating


def title_fields(cfg, root):
    """Keep title fields editable. The sheet template contains only variable references."""
    org=stamp.clean_organization(cfg.get("organization",""))
    fields=stamp.validate(cfg.get("stamp"))
    group=fields.get("group","")
    title=[]
    additions=[]
    # KiCad drawing-sheet coordinates are measured from the lower right.
    # Comment 1 is the document code and Comment 7 is the revision.
    def place(key, variable, x, y, h, width):
        additions.append(f'  (tbtext "{variable}" (name "eskd_{key}") (option page1only) '
                         f'(pos {x} {y} rbcorner) (justify center) '
                         f'(font (size {h} {h}) (linewidth 0.22)) (maxlen {width}))')

    for number,(key,y) in enumerate(zip(stamp.ROLE_KEYS,(32.5,27.5,22.5,12.5,7.5)),2):
        if key in fields:
            title.append(f'(comment {number} {quoted(fields[key])})')
            place(key, f"%C{number-1}", 161.5, y, 2.5, 21)
    if org:
        title.append(f'(company {quoted(org)})')
        place("organization","%Y",30,16.25 if group else 12.5,2.5,46)
    if group:
        title.append(f'(comment 8 {quoted(group)})')
        place("group","%C7",30,8.75 if org else 12.5,2.5,46)

    # Earlier Circuit projects put the organization outside the frame group.
    # Remove that one label in memory only, retaining the original SVG on disk.
    _,_,w,h=map(float,root.get("viewBox").split())
    for el in root.findall("{*}text"):
        x,y=float(el.get("x")),float(el.get("y"))
        if (org or group) and w-55<x<w-5 and h-20<y<h-5:
            if len(el) or " ".join((el.text or "").split()) not in (org,group):
                raise ValueError("Проверь имеющуюся запись в графе 9 Э3 и поле organization")
            root.remove(el)
        if fields and w-173<x<w-150 and h-35<y<h-5:
            raise ValueError("Графа 11 Э3 уже заполнена, проверь исходный SVG")
    return "".join(title), additions


def generate(project, folder, reference=None):
    cfg=json.loads((project/"project.json").read_text(encoding="utf-8-sig"))
    native=json.loads((project/"native.json").read_text(encoding="utf-8-sig"))
    svg=project/"E3.svg"
    refs,pins=audit(svg,project/"PE3.csv",reference or project/"pins.csv")
    if set(native)-{"labels","parts","edition_note"}:
        raise ValueError("Неизвестный параметр в native.json")
    if set(native.get("parts",{}))-refs.keys():
        raise ValueError("Неизвестные позиции в native.json")
    with (project/"PE3.csv").open(encoding="utf-8-sig",newline="") as stream:
        names={r["Поз. обозначение"].strip():r["Наименование"] for r in csv.DictReader(stream)}
    catalog={}
    excluded=set()
    for ref,meta in native.get("parts",{}).items():
        if set(meta)-{"types","in_bom","port","value","mpn","value_offset","contact_aliases"}:
            raise ValueError(f"{ref}. Неизвестное поле в native.json")
        if "port" in meta and type(meta["port"]) is not bool:
            raise ValueError(f"{ref}. port ожидается логическим значением")
        if not meta.get("in_bom",True):
            excluded.add(refs[ref])
        if "value_offset" in meta:
            if not isinstance(meta["value_offset"],list) or len(meta["value_offset"])!=2:
                raise ValueError(f"{ref}. Нужна пара смещений в мм")
            if not all(type(v) in (float,int) and math.isfinite(v) for v in meta["value_offset"]) or math.hypot(*meta["value_offset"])>2.5:
                raise ValueError(f"{ref}. Допустима только локальная поправка номинала до 2,5 мм")
        if "mpn" in meta:
            mpn=meta["mpn"]
            if not mpn or not re.search(r"(?<![\w.-])"+re.escape(mpn)+r"(?![\w.-])",names[refs[ref]]):
                raise ValueError(f"{ref}. Сверь артикул с ПЭ3")
            if meta.get("port") and not re.search(re.escape(mpn)+r"(?:,|$)",names[refs[ref]]):
                raise ValueError(f"{ref}. Нужен полный артикул соединителя до запятой")
            catalog[refs[ref]]=mpn
    if not cfg["code"].endswith("Э3") or cfg["code"].endswith("ПЭ3"):
        raise ValueError("Нужно обозначение Э3")
    root=ET.parse(svg).getroot()
    paper={"0 0 210 297":'"A4" portrait',"0 0 420 297":'"A3"',"0 0 594 420":'"A2"'}[root.get("viewBox")]
    wires,nodes,contacts=layout(svg)
    edges=list(segments(wires,nodes))
    allpoints=set(contacts.values())|nodes|{v for edge in edges for v in edge}
    if len(set(map(snap,allpoints)))!=len(allpoints):
        raise ValueError("После привязки к сетке совпадают разные точки")
    verify(pins,trace([(snap(p),snap(q)) for p,q in edges],set(map(snap,nodes)),
                      {k:snap(p) for k,p in contacts.items()}))
    labels=native.get("labels",{})
    validate_labels(root,wires,nodes,contacts,pins,labels)
    for el in root.iter():
        if any(k in el.attrib for k in ("style","opacity","clip-path","visibility","display","mask")):
            raise ValueError("Нужен SVG без скрытых элементов, масок и CSS")
        if el.get("stroke")=="none" and el.get("fill")!="black":
            raise ValueError("Обнаружена невидимая графика")
    title,additions=title_fields(cfg,root)
    library,cache,objects,values=[],[],[],{}
    for i,element in enumerate(root):
        if element.get("id")=="frame":
            continue
        role=element.get("data-eskd")
        if role=="part":
            ref=element.attrib["data-ref"]
            shown=refs[ref]
            anchors={n:p for (r,n),p in contacts.items() if r==ref}
            key,body,item,values[shown]=generated_part(element,shown,native.get("parts",{}).get(ref,{}),
                                                       anchors,wires,pins)
            library.append(f'(symbol "{key}" {body})')
            cache.append(f'(symbol "{LIB}:{key}" {body})')
            objects.append(item)
        elif role in ("wire","junction"):
            continue
        elif role is not None:
            raise ValueError(f"Неизвестный тип графики {role}")
        else:
            if element.tag.endswith("}text") and "/"+str(element.text) in labels:
                continue
            part=render_primitive(element)
            objects.append(part[:-1]+f'(uuid "{uid("art"+str(i))}"))')
    for i,(u,v) in enumerate(edges):
        objects.append(f'(wire(pts(xy {xy(*snap(u))})(xy {xy(*snap(v))}))'
                       f'(stroke(width 0.35)(type default))(uuid "{uid("wire"+str(i))}"))')
    for p in sorted(nodes):
        objects.append(f'(junction(at {xy(*snap(p))})(diameter 1.84)(color 0 0 0 0)(uuid "{uid(str(p))}"))')
    for name,p in labels.items():
        if name not in pins.values() or not re.fullmatch(r"/[A-Za-z0-9_+-]+",name):
            raise ValueError(f"Проверь имя локальной метки {name}")
        x,y=snap(p)
        if sum(u[1]==v[1]==y and u[0]<x<v[0] for u,v in ((snap(u),snap(v)) for u,v in edges))!=1:
            raise ValueError(f"Для {name} нужна точка внутри горизонтальной линии")
        if any(snap(u)[0]==snap(v)[0]==x and snap(u)[1]<=y<=snap(v)[1] for u,v in edges):
            raise ValueError(f"Метка {name} на пересечении")
        objects.append(f'(label {quoted(name[1:])}(at {xy(x,y)} 0)'
                       f'(effects(font(size 2.5 2.5)(thickness .25))(justify left bottom))(uuid "{uid(name)}"))')
    version=cfg.get("version","")
    form="eskd-e3-electronic.kicad_wks" if version else "eskd-e3.kicad_wks"
    project_cfg=dict(meta=dict(filename=SCHEME+".kicad_pro",version=3),
                     net_settings=dict(meta=dict(version=5),classes=[dict(name="Default",wire_width=14)]),
                     schematic=dict(meta=dict(version=1),connection_grid_size=25.0,
                                    drawing=dict(default_line_thickness=6),page_layout_descr_file=form))
    schematic=(f'(kicad_sch(version 20250114)(generator "eeschema")(generator_version "9.0")'
               f'(uuid "{uid("sheet")}")(paper {paper})\n(title_block(title {quoted(cfg["name"])})'
               f'{title}(comment 1 {quoted(cfg["code"])})(comment 7 {quoted(version)}))\n(lib_symbols '+
               "\n".join(cache)+")\n"+"\n".join(objects)+'\n(sheet_instances(path "/"(page "1")))(embedded_fonts no))\n')
    files={SCHEME+".kicad_sch":schematic, SCHEME+".kicad_pro":json.dumps(project_cfg,indent=2)+"\n",
           LIB+".kicad_sym":'(kicad_symbol_lib(version 20241209)(generator "kicad_symbol_editor")\n'+"\n".join(library)+')\n',
           # KiCad 10 detects the table type from its opening line before
           # parsing the S-expression. A compact token stream can be skipped.
           'sym-lib-table':(f'(sym_lib_table\n  (version 7)\n  (lib (name "{LIB}") (type "KiCad") '
                            f'(uri "${{KIPRJMOD}}/{LIB}.kicad_sym") (options "") (descr "ЕСКД"))\n)\n')}
    worksheet=(ROOT/"assets"/form).read_text(encoding="utf-8")
    if additions:
        body,closing,tail=worksheet.rpartition(")")
        if not closing or tail.strip():
            raise ValueError("Проверь окончание шаблона основной надписи")
        worksheet=body+"\n".join(additions)+"\n)\n"
    files[form]=worksheet
    folder.mkdir()
    for name,content in files.items():
        (folder/name).write_text(content,encoding="utf-8")
    return refs,pins,values,labels,catalog,excluded


def check_netlist(path,refs,pins,values,labels,catalog,excluded):
    tree=ET.parse(path)
    actual={el.attrib["ref"]:el.findtext("value") for el in tree.findall("./components/comp")}
    if actual!=values or len(actual)!=len(tree.findall("./components/comp")):
        raise ValueError("Изменились позиции или значения в экспорте KiCad")
    names={v:k for k,v in refs.items()}
    for el in tree.findall("./components/comp"):
        pos=el.attrib["ref"]
        if any(el.find(f"property[@name='{name}']") is not None for name in ("dnp","exclude_from_board")):
            raise ValueError(f"{pos}. Изменился статус установки")
        flag=el.find("property[@name='exclude_from_bom']") is not None
        if flag!=(pos in excluded):
            raise ValueError(f"{pos}. Изменился признак исключения из BOM")
        if (el.findtext("fields/field[@name='SourceRef']")!=names[pos] or
                el.findtext("fields/field[@name='MPN']")!=catalog.get(pos)):
            raise ValueError(f"{pos}. Расхождение в SourceRef или MPN после экспорта")
    expected={(refs[ref],n):v for (ref,n),v in pins.items()}
    exported=read_pins(path)
    verify(expected,exported)
    for pin,name in expected.items():
        if name in labels and name!=exported[pin]:
            raise ValueError(f"{pin}. Ожидается {name}, получено {exported[pin]}")
    return exported


def build(project, out, reference=None, cli="kicad-cli", font=None):
    if out.exists():
        raise FileExistsError(out)
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        folder=Path(tmp)/"project"
        refs,pins,values,labels,catalog,excluded=generate(project,folder,reference)
        def run(*cmd):
            res=subprocess.run([cli,*cmd],cwd=folder,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                               timeout=120,text=True,errors="replace")
            if res.returncode:
                raise ValueError("KiCad. "+res.stdout[-800:])
            return res.stdout.strip()
        version=run("version")
        sch=SCHEME+".kicad_sch"
        run("sch","export","netlist","--format","kicadxml","-o","connections.xml",sch)
        exported=check_netlist(folder/"connections.xml",refs,pins,values,labels,catalog,excluded)
        run("sch","erc","--format","json","-o","erc.json",sch)
        checks=json.loads((folder/"erc.json").read_text(encoding="utf-8"))
        issues=[i for sheet in checks["sheets"] for i in sheet["violations"]]
        if issues:
            raise ValueError("ERC. Проверь "+", ".join(sorted(set(i["type"] for i in issues))))
        # Remove the transient absolute build directory from the portable export.
        xml=folder/"connections.xml"
        source=ET.parse(xml)
        source.find("./design/source").text=sch
        for uri in source.findall("./libraries/library/uri"):
            uri.text=Path(uri.text).name
        source.write(xml,encoding="utf-8",xml_declaration=True)
        import kicadprint
        lettering = kicadprint.export(folder/sch, folder/"native.pdf", font, cli)
        import pymupdf as fitz
        from connectorcheck import inspect as inspect_tables
        import nativeink
        with fitz.open(folder/"native.pdf") as doc:
            if len(doc) != 1:
                raise ValueError("Ожидался один лист экспорта KiCad")
            tables=inspect_tables(project/"E3.svg",doc[0],native=True)
            wires,nodes,_=layout(project/"E3.svg")
            edges = [(snap(a),snap(b)) for a,b in segments(wires,nodes)]
            ink = nativeink.inspect(doc[0], edges)
        with (folder/"mapping.csv").open("w",encoding="utf-8-sig",newline="") as stream:
            writer=csv.writer(stream)
            writer.writerow(["Reference","ESKD","Pin","SourceNet","KiCadNet"])
            for (ref,n),name in sorted(pins.items()):
                writer.writerow([ref,refs[ref],n,name,exported[(refs[ref],n)]])
        result=dict(kicad=version,lettering=lettering,parts=len(refs),pins=len(pins),nets=len(set(pins.values())),
                    labels=len(labels),connectors=tables,wire_ink=ink,values=len(values),mpn=len(catalog),excluded=sorted(excluded),topology="verified",erc_issues=len(issues))
        (folder/"checks.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        # KiCad 10 writes session state even for some headless exports.
        # Remove it only from this newly generated temporary project.
        (folder/(SCHEME+".kicad_prl")).unlink(missing_ok=True)
        if out.exists() or out.is_symlink():
            raise FileExistsError(out)
        folder.rename(out)
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--reference",type=Path)
    parser.add_argument("--cli",default="kicad-cli")
    parser.add_argument("--font",type=Path)
    args=parser.parse_args()
    try:
        print(json.dumps(build(**vars(args)),ensure_ascii=False))
    except (ValueError,TypeError,KeyError,OSError,ImportError,ET.ParseError,subprocess.SubprocessError) as err:
        sys.exit(f"Проверь проект Э3. {err}")
