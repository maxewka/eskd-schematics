"""Three aligned assembly views for a small rectangular KiCad training board."""
import argparse
import csv
from hashlib import sha256
from itertools import combinations
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile

from drawing_print import (PrintCircuit, centred_span, check_print,
                           print_arguments, print_settings, render_sheet)
from fontpaths import drawing_font

from inventory import parse, children, field, props
from padnets import PadNetError, net_name, net_table

SCALE = 2.5
CENTRES = {"F": 116, "B": 322}
MID_Y = 102
PROFILE = 208
METHOD = {"SMD":"SMT", "THR":"THR", "THT":"THT"}
LIMITS = [
    "Учебный СБ. Сверить номера с утверждённой спецификацией, обозначения с Э3, корпуса и полярность с КД изготовителя.",
    "Упрощённые прямоугольные контуры корпуса по Fab. Высоты и вылеты заданы сценарием. Скрытые линии и проводники не показаны.",
    "Нужны производственные требования, проверка посадки, зазоров, выводов, режимов пайки, применимости стандартов и реквизитов.",
]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def one(node, key):
    values = children(node, key)
    require(len(values)==1, f"Нужна одна запись {key} в {node[0]}")
    return values[0][1:]


def number(v):
    require(type(v) in (str,int,float) and math.isfinite(float(v)), f"Некорректное число {v}")
    return float(v)


def pair(p):
    require(len(p)==2, "Ожидается пара координат")
    return tuple(map(number,p))


def position(node):
    data = one(node, "at")
    require(len(data) in (2,3), "Проверь координаты и угол")
    x,y = pair(data[:2])
    angle = number(data[2]) if len(data)==3 else 0
    require(angle % 90==0, "Поддержаны углы, кратные 90 градусам")
    return x,y,int(angle)%360


def absolute(at, p):
    # KiCad pad centres and Fab are already expressed on the physical mounting side.
    x,y,angle = at
    u,v = p
    for _ in range(angle//90):
        u,v = v,-u
    return round(x+u,6),round(y+v,6)


def bounds(node, at=(0,0,0)):
    x,y = absolute(at,pair(one(node,"start")))
    a,b = absolute(at,pair(one(node,"end")))
    require(a!=x and b!=y, "Вырожденный прямоугольник")
    return min(x,a),min(y,b),max(x,a),max(y,b)


def inside(p, box):
    return box[0]<=p[0]<=box[2] and box[1]<=p[1]<=box[3]


def overlap(a,b):
    return a[0]<=b[2] and a[1]<=b[3] and b[0]<=a[2] and b[1]<=a[3]


def centre_box(x,y,w,h):
    return x-w/2,y-h/2,x+w/2,y+h/2


def projected(board,side,p):
    """Physical absolutes in mm to sheet coordinates. Reverse X only on the rear view."""
    x,y,a,b = board["edges"]
    return (CENTRES[side]+(1 if side=="F" else -1)*SCALE*(p[0]-(x+a)/2),
            MID_Y+SCALE*(p[1]-(y+b)/2))


def projected_rect(board,side,rect):
    x,y = projected(board,side,rect[:2])
    a,b = projected(board,side,rect[2:])
    return min(x,a),y,max(x,a),b


def geometry(board, config):
    root = parse(board, "kicad_pcb", net_codes=True)
    names = net_table(root)
    rev = field(one_node(root,"title_block"),"rev")
    require(rev and config["board_revision"]==rev, "Проверь ревизию платы")
    thick = number(field(one_node(root,"general"),"thickness"))
    require(0<thick<=3, "Проверь толщину платы для листа А3")
    edges = [o for o in root[1:] if isinstance(o,list) and field(o,"layer")=="Edge.Cuts"]
    require(len(edges)==1 and edges[0][0]=="gr_rect", "Поддержан один gr_rect на Edge.Cuts")
    rect = bounds(edges[0])
    width,height = rect[2]-rect[0],rect[3]-rect[1]
    require(25<=width<=60 and 20<=height<=40, "Проверь габариты для листа А3")
    data = dict(revision=rev, edges=rect, width=width, height=height, thickness=thick,
                holes=[], parts={}, scenario=config["scenario"])
    ids = set()
    for fp in children(root,"footprint"):
        props_ = props(fp)
        require(len(props_)==len(children(fp,"property")), "Повтор поля в посадочном месте")
        ref = props_["reference"]
        require(re.fullmatch(r"[A-Z]+[1-9]\d*",ref) and ref not in ids, f"Проверь позицию {ref}")
        ids.add(ref)
        require(not any(field(v,"layer")=="Edge.Cuts" for v in fp if isinstance(v,list)),
                f"{ref}. Вырез в посадочном месте не поддержан")
        at = position(fp)
        pads = children(fp,"pad")
        require(bool(pads), f"{ref}. Нет контактов")
        flags = set(one(fp,"attr"))
        if "board_only" in flags:
            require(len(pads)==1 and pads[0][2:4]==["np_thru_hole","circle"] and len(one(pads[0],"drill"))==1,
                    f"{ref}. Ожидается одно круглое крепёжное отверстие")
            x,y = absolute(at,position(pads[0])[:2])
            d = number(field(pads[0],"drill"))
            require(d>0 and inside((x-d/2,y-d/2),rect) and inside((x+d/2,y+d/2),rect),f"{ref}. Отверстие вне платы")
            data["holes"].append((x,y,d))
            continue
        layer = field(fp,"layer")
        require(layer in {"F.Cu","B.Cu"}, f"{ref}. Проверь сторону")
        side = layer[0]
        fab = [v for v in fp if isinstance(v,list) and field(v,"layer")==side+".Fab" and v[0].startswith("fp_")
               and not v[0].startswith("fp_text")]
        require(len(fab)==1 and fab[0][0]=="fp_rect",f"{ref}. Нужен один контур fp_rect на {side}.Fab")
        body = bounds(fab[0],at)
        require(inside(body[:2],rect) and inside(body[2:],rect),f"{ref}. Корпус вне платы")
        process = METHOD.get(props_.get("assembly"))
        require(process and ("smd" if process=="SMT" else "through_hole") in flags,
                f"{ref}. Сверь способ установки в Assembly и attr")
        contacts = {}
        for p in pads:
            num = p[1]
            require(num and num not in contacts,f"{ref}. Повтор или пропуск номера вывода")
            require((process=="SMT" and p[2:4]==["smd","rect"]) or
                    (process!="SMT" and p[2:4]==["thru_hole","circle"] and len(one(p,"drill"))==1),
                    f"{ref}. Проверь тип площадок")
            layers = one(p,"layers")
            require(("*" if process!="SMT" else side)+".Cu" in layers, f"{ref}. Сторона площадки")
            if process=="THR":
                require(side+".Paste" in layers, f"{ref}. В этом примере THR требует проверки пасты на площадке")
            x,y,angle = position(p)
            a,b = absolute(at,(x,y))
            w,h = pair(one(p,"size"))
            if process!="SMT":
                require(w==h and 0<number(field(p,"drill"))<w, f"{ref}. Проверь сверление и диаметр площадки")
            if angle%180:
                w,h = h,w
            box = centre_box(a,b,w,h)
            require(w>0 and h>0 and inside(box[:2],rect) and inside(box[2:],rect),f"{ref}. Площадка вне платы")
            try:
                net = net_name(p, names)
            except PadNetError as exc:
                raise PadNetError(f"{ref}.{num}. {exc}") from exc
            contacts[num] = dict(x=a,y=b,box=box,net=net)
        data["parts"][ref] = dict(at=at, side=side, package=fp[1].split(":")[-1], value=props_["value"], body=body, pads=contacts,
                                  process=process, dnp="dnp" in flags)
    return data


def one_node(node,key):
    return [key,*one(node,key)]


def validate(board, config):
    for k in ("name","code","organization","version","board_revision","board_name","specification","scenario"):
        value = config[k]
        require(isinstance(value,str) and value.strip() and not any(ord(c)<32 for c in value), f"Проверь {k}")
    require(config["code"].endswith("СБ"), "Нужен кириллический код СБ")
    require(config["specification"]==config["code"][:-2].strip(), "Сверь базовое обозначение состава и СБ")
    data = geometry(board,config)
    parts = data["parts"]
    refs = [row["ref"] for row in config["parts"]]
    require(len(refs)==len(set(refs)) and set(refs)==set(parts),"Проверь полноту позиций платы и плана")
    labels = [row["position"] for row in config["parts"]]
    require(len(labels)==len(set(labels)) and all(re.fullmatch(r"[A-Z]+[1-9]\d*",t) for t in labels),
            "Проверь позиционные обозначения на СБ")
    items = {config["board_item"]:config["board_name"]}
    require(type(config["board_item"]) is int and 0<config["board_item"]<100, "Нужен номер позиции платы")
    for row in config["parts"]:
        ref = row["ref"]
        part = parts[ref]
        require(row["side"]==part["side"] and row["value"]==part["value"],f"{ref}. Проверь сторону и значение")
        expected = number(row["x"]),number(row["y"]),number(row["rotation"])%360
        require(math.dist(expected,part["at"])<1e-6,f"{ref}. Не совпадают координаты или угол")
        require(row["process"]==("DNP" if part["dnp"] else part["process"]), f"{ref}. Установка или DNP не совпадают")
        for key in ("source","name"):
            require(isinstance(row[key],str) and row[key].strip(),f"{ref}. Проверь {key}")
        item = row["item"]
        part.update(item=item,ref=ref,position=row["position"],name=row["name"],pin=row["pin1"],mark=row["mark"])
        if part["dnp"]:
            require(not (row["pin1"] or row["mark"] or row["pin1_net"] or row.get("pin1_xy")),
                    f"{ref}. Для DNP этого шаблона ориентир не задают")
            require(item is None,f"{ref}. В данном исполнении DNP без номера позиции")
            continue
        require(type(item) is int and 0<item<100 and item!=config["board_item"],f"{ref}. Номер позиции занят или вне диапазона")
        identity = row["name"],row["value"],part["package"]
        require(items.setdefault(item,identity)==identity,f"{ref}. Разный состав под одним номером")
        part["height"] = number(row["height"])
        part["lead"] = 0 if part["process"]=="SMT" else number(row["lead"])
        require(0<part["height"]<=12 and 0<=part["lead"]<=3,f"{ref}. Проверь высоту и вылет")
        pin = part["pin"]
        require(isinstance(pin,str) and isinstance(part["mark"],str), f"{ref}. Номер и метка должны быть строками")
        if pin:
            require(pin=="1" and pin in part["pads"] and part["mark"].strip() and row["pin1_net"], f"{ref}. Нужны номер, метка и цепь")
            point = part["pads"][pin]
            require(point["net"]==row["pin1_net"] and math.dist(pair(row["pin1_xy"]),(point["x"],point["y"]))<1e-6,
                    f"{ref}. Проверь ориентацию и цепь отмеченного вывода")
        else:
            require(not (part["mark"] or row["pin1_net"] or row.get("pin1_xy")),f"{ref}. Пропущен номер ключевого контакта")
            require(len(part["pads"])==2 and re.fullmatch(r"[RCL]\d+",ref),
                    f"{ref}. Явно укажи ключ и проверяемую цепь")
    installed = [p for p in parts.values() if not p["dnp"]]
    require(1<=len(installed)<=8,"В учебной форме от 1 до 8 установленных элементов")
    for p,q in combinations(installed,2):
        if p["side"]==q["side"]:
            require(not overlap(p["body"],q["body"]),f"{p['ref']} и {q['ref']}. Наложение корпусов")
        for a,b in [(p,q),(q,p)]:
            if a["process"]!="SMT":
                require(not any(overlap(c["box"],b["body"]) for c in a["pads"].values()),
                        f"{a['ref']}. Вывод попадает на корпус {b['ref']}")
    for p in installed:
        require(not any(overlap(p["body"], centre_box(x,y,d,d)) for x,y,d in data["holes"]),
                f"{p['ref']}. Корпус перекрывает отверстие")
    data["installed"] = len(installed)
    data["dnp"] = sorted(set(parts)-{p["ref"] for p in installed})
    data["depth"] = {}
    for side in CENTRES:
        depth = max(p["height"] if p["side"]==side else p["lead"] for p in installed)
        require(depth<=12 if side=="F" else depth<=3,"Профиль выходит за поле вида")
        data["depth"][side] = depth
    data["total_height"] = round(data["thickness"]+sum(data["depth"].values()),6)
    return data


def fmt(v):
    return f"{v:.6f}".rstrip("0").rstrip(".").replace(".",",")


def poly(s, points, fill="black", weight=.25):
    coords = " ".join(f"{x},{y}" for x,y in points)
    s.data.append(f'<polygon points="{coords}" fill="{fill}" stroke-width="{weight}"/>')


def circle(s,x,y,r,weight=.35,fill="none"):
    s.data.append(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{fill}" stroke-width="{weight}"/>')


def box(s,rect,weight=.7):
    x,y,a,b = rect
    s.data.append(f'<rect x="{x}" y="{y}" width="{a-x}" height="{b-y}" fill="white" stroke-width="{weight}"/>')


def dimension(s,start,end,offset,value,vertical=False):
    a,b = start
    u,v = end
    sign = 1 if offset > (a if vertical else b) else -1
    if vertical:
        s.line(a,b,offset+2*sign,b)
        s.line(u,v,offset+2*sign,v)
        s.line(offset,b,offset,v)
        for y,t in [(b,1),(v,-1)]:
            poly(s,[(offset,y),(offset-.52,y+t*3.5),(offset+.52,y+t*3.5)])
        s.label(offset-3,(b+v)/2,fmt(value),3.5,-90)
    else:
        s.line(a,b,a,offset+2*sign)
        s.line(u,v,u,offset+2*sign)
        s.line(a,offset,u,offset)
        for x,t in [(a,1),(u,-1)]:
            poly(s,[(x,offset),(x+t*3.5,offset-.52),(x+t*3.5,offset+.52)])
        s.label((a+u)/2,offset-3,fmt(value))


def leader(s,number,x,y,tx,ty):
    side = -1 if tx>x else 1
    s.line(x,y,tx+side*6,ty)
    circle(s,x,y,.6,.2,"black")
    s.line(tx-6,ty,tx+6,ty)
    s.label(tx,ty-4,number,5)


def projection(s,d,side,config):
    x,y,a,b = projected_rect(d,side,d["edges"])
    s.data.append(f'<g id="view-{side}">')
    box(s,(x,y,a,b))
    for ox,oy,diameter in d["holes"]:
        cx,cy = projected(d,side,(ox,oy))
        r = diameter*SCALE/2
        circle(s,cx,cy,r,.7)
        s.line(cx-r-1.6,cy,cx+r+1.6,cy)
        s.line(cx,cy-r-1.6,cx,cy+r+1.6)
    leaders = []
    texts = []
    obstacles = [centre_box(*projected(d,side,(ox,oy)),dia*SCALE+3.2,dia*SCALE+3.2)
                 for ox,oy,dia in d["holes"]]
    for part in d["parts"].values():
        ref = part["ref"]
        here = side==part["side"]
        smd = part["process"]=="SMT"
        if not here and smd:
            continue
        s.data.append(f'<g id="{side}-{ref}">')
        left,top,right,bottom = projected_rect(d,side,part["body"])
        px,py = (left+right)/2,(top+bottom)/2
        extents = [(left,top,right,bottom)]
        for pad in part["pads"].values():
            rect = projected_rect(d,side,pad["box"])
            extents.append(rect)
            if smd:
                box(s,rect,.35)
            elif not here or part["dnp"]:
                cx,cy = projected(d,side,(pad["x"],pad["y"]))
                circle(s,cx,cy,(rect[2]-rect[0])/2)
                if not part["dnp"]:
                    # Solder joint at visible lead end, 1.6 mm at s=0.7 mm.
                    circle(s,cx,cy,.7,.2,"black")
        if here and not part["dnp"]:
            box(s,(left,top,right,bottom))
            if not smd:
                for pad in part["pads"].values():
                    cx,cy = projected(d,side,(pad["x"],pad["y"]))
                    circle(s,cx,cy,1.35,.35)
            if part["pin"] and smd:
                key = part["pads"][part["pin"]]
                cx,cy = projected(d,side,(key["x"],key["y"]))
                if part["mark"]=="Катод":
                    if abs(cx-px)>=abs(cy-py):
                        a1 = left+1.5 if cx<px else right-1.5
                        s.line(a1,top,a1,bottom,.7)
                    else:
                        b1 = top+1.5 if cy<py else bottom-1.5
                        s.line(left,b1,right,b1,.7)
                elif part["mark"]=="Ключ" and min(right-left,bottom-top)>5:
                    circle(s,left+1.7 if cx<px else right-1.7,top+1.7 if cy<py else bottom-1.7,.74)
            leaders.append((px,py,part["item"],py>MID_Y+9))
        # Open triangle locates the designated pad, not a solder joint.
        if part["pin"] and not part["dnp"]:
            key = part["pads"][part["pin"]]
            cx,cy = projected(d,side,(key["x"],key["y"]))
            pad = projected_rect(d,side,key["box"])
            if abs(cx-px)>=abs(cy-py):
                direction = -1 if cx<px else 1
                tx = (min(left,pad[0]) if direction<0 else max(right,pad[2]))+direction*1.1
                poly(s,[(tx,cy),(tx+direction*2.7,cy+1.3),(tx+direction*2.7,cy-1.3)],"white",.35)
                extents.append(centre_box(tx+direction*1.35,cy,2.7,2.6))
            else:
                direction = -1 if cy<py else 1
                ty = (min(top,pad[1]) if direction<0 else max(bottom,pad[3]))+direction*1.1
                poly(s,[(cx,ty),(cx+1.3,ty+direction*2.7),(cx-1.3,ty+direction*2.7)],"white",.35)
                extents.append(centre_box(cx,ty+direction*1.35,2.6,2.7))
        obstacle = (min(r[0] for r in extents),min(r[1] for r in extents),
                    max(r[2] for r in extents),max(r[3] for r in extents))
        obstacles.append(obstacle)
        if here:
            texts.append((part["position"],obstacle))
        s.data.append('</g>')
    if side=="F":
        for offset in (38,27,51,65):
            px = a-offset
            if px>x+4 and not any(overlap((px-1,y+5,px+1,y+9),q) for q in obstacles):
                break
        else:
            raise ValueError("Нет точки выноски платы")
        leaders.append((px,y+7,config["board_item"],False))
        dimension(s,(x,b),(a,b),184,d["width"])
        dimension(s,(x,y),(x,b),29,d["height"],True)
    for lower in (True,False):
        row = sorted(entry for entry in leaders if entry[3]==lower)
        tx0 = x-16
        for anchor,cy,item,_ in row:
            tx = max(tx0+16, anchor+(-12 if anchor<CENTRES[side] else 12))
            require(tx<a+11, "Разнеси выноски позиций вручную")
            leader(s,item,anchor,cy,tx,169 if lower else 34)
            tx0=tx
    for ref,rect in texts:
        u,v,m,n = rect
        width = 3.2*len(ref)+1
        for cx,cy in [(m+2+width/2,(v+n)/2),(u-2-width/2,(v+n)/2),((u+m)/2,v-5),((u+m)/2,n+5)]:
            area = centre_box(cx,cy,width,5)
            if x+1<area[0] and area[2]<a-1 and y+1<area[1] and area[3]<b-1 and not any(overlap(area,q) for q in obstacles):
                s.label(cx,cy,ref)
                obstacles.append(area)
                break
        else:
            raise ValueError(f"{ref}. Нет свободной зоны надписи")
    s.data.append('</g>')


def profile(s,d):
    # Looking from physical left. F side projects to the right of the substrate.
    top = MID_Y-d["height"]*SCALE/2
    bottom = MID_Y+d["height"]*SCALE/2
    right = PROFILE+d["thickness"]*SCALE/2
    left = PROFILE-d["thickness"]*SCALE/2
    s.data.append('<g id="view-profile">')
    box(s,(left,top,right,bottom))
    limits = {"F":(right,bottom),"B":(left,bottom)}
    segments = []
    for p in d["parts"].values():
        if p["dnp"]:
            continue
        x,y,a,b = p["body"]
        _,yt = projected(d,p["side"],(x,y))
        _,yb = projected(d,p["side"],(a,b))
        segments.append((x,p["side"],yt,yb,p["height"]))
        if p["lead"]:
            for pad in p["pads"].values():
                _,cy = projected(d,p["side"],(pad["x"],pad["y"]))
                segments.append((pad["x"],"B" if p["side"]=="F" else "F",cy-.5,cy+.5,p["lead"]))
    for _,side,v,t,z in sorted(segments, reverse=True):
        base,sign = (right,1) if side=="F" else (left,-1)
        extent = base+sign*z*SCALE
        box(s,(min(base,extent),v,max(base,extent),t))
        if sign*(extent-limits[side][0])>0:
            limits[side]=(extent,t)
    # Rear is separated from the principal view by the left view. 2.305, §5.2, fig. 14.
    for y in range(int(top+12),int(bottom-1)):
        if not any(side=="B" and z and v-2<=y<=t+10 for _,side,v,t,z in segments):
            break
    else:
        raise ValueError("Нет места для стрелки вида сзади")
    s.line(193,y,198.5,y,.35)
    poly(s,[(198.25,y-.78),(203.5,y),(198.25,y+.78)],weight=.15)
    s.label(198.25,y-5,"А",5)
    s.label(CENTRES["B"],top-10,"А",5)
    dimension(s,limits["B"],limits["F"],169,d["total_height"])
    s.data.append('</g>')


def notes(s,d,config,font_path=None):
    from pe3pdf import Lettering
    font = getattr(s, "font", None) or Lettering(font_path or drawing_font())
    installed = sorted((p for p in d["parts"].values() if not p["dnp"]),key=lambda p:p["item"])
    columns = [36,51,80,109,138,178,211]
    header = ["Поз.","Элемент","Сторона","Монтаж","Ориентир","Цепь"]
    rows = [header]
    for p in installed:
        net = p["pads"][p["pin"]]["net"] if p["pin"] else "—"
        rows.append([str(p["item"]),p["position"],"Лицевая" if p["side"]=="F" else "Обратная",
                     p["process"],p["mark"] or "—",net])
    y = 206
    s.data.append('<g id="installation">')
    s.label(columns[0],y-6,"Таблица 1 — Установка элементов",3.5,anchor="start")
    s.box(columns[0],y,columns[-1]-columns[0],len(rows)*8+1,.7)
    for x in columns[1:-1]:
        s.line(x,y,x,y+len(rows)*8+1)
    for i,words in enumerate(rows):
        if i==1:
            s.line(columns[0],y+8,columns[-1],y+8)
        if i:
            s.line(columns[0],y+i*8+1,columns[-1],y+i*8+1)
        for x,a,word in zip(columns,columns[1:],words):
            require(centred_span(font,word,3.5)<a-x-1.5, f"Длинная подпись в таблице {word}")
            s.label((x+a)/2, y+i*8+4+(1 if i else 0),word)
    s.data.append('</g>')
    instructions = [
        "Размеры для справок.",
        f'Номера позиций по учебному составу {config["specification"]}.',
        "Элементы установить по таблице 1. Лицевая сторона — F.Cu.",
        "SMT — поверхностный монтаж. THT — монтаж в отверстия.",
        "THR — монтаж в отверстия с оплавлением пасты.",
        "Треугольник указывает вывод 1. Его цепь см. в таблице 1.",
    ]
    if d["dnp"]:
        instructions.append(", ".join(d["parts"][ref]["position"] for ref in d["dnp"])+" не устанавливать.")
    instructions.append("Учебный пример. Высоты и вылеты выводов условные.")
    lines = []
    for i,t in enumerate(instructions,1):
        for j,line in enumerate(font.wrap(f"{i}. {t}",164,3.5)):
            lines.append((238 if j else 243,line))
    require(len(lines)<=9,"Сократи технические требования")
    y = 223-6*(len(lines)-1)
    for x,line in lines:
        s.label(x,y,line,3.5,anchor="start")
        y += 6


def render(data,config,font_path=None):
    from pe3pdf import Lettering
    s = PrintCircuit("A3", Lettering(font_path or drawing_font()))
    s.frame(config["code"],config["name"],1,1,config["version"],kind="Сборочный чертеж",
            scale="2,5:1",organization=config["organization"])
    projection(s,data,"F",config)
    profile(s,data)
    projection(s,data,"B",config)
    notes(s,data,config,font_path)
    return s


def check_pdf(path,data,config):
    """Compare visible PDF vector primitives and printed table to independent board coordinates."""
    import pymupdf as fitz
    from pdfcheck import inspect, check_frame, read_version, MM
    from visualaudit import inspect as layout

    with fitz.open(path) as document:
        require(len(document)==1,"Проверь число листов СБ")
        page = document[0]
        errors = inspect(page,"A3")[2] + check_frame(page,"E3",electronic=True)
        require(not errors,", ".join(errors))
        require(read_version(page,"E3")==config["version"],"Сверь графу версии СБ")
        require(not layout(page,False)[1],"Нужна проверка наложений в СБ через visualaudit.py")
        words = [((a+c)*MM/2,(b+d)*MM/2,t) for a,b,c,d,t,*_ in page.get_text("words")]
        def cell(x,y,w,h,expected):
            value = " ".join(t for cx,cy,t in words if abs(cx-x)<w/2 and abs(cy-y)<h/2)
            require(value==expected,f"В ячейке {x},{y} ожидалось {expected}, прочитано {value}")
        cell(CENTRES["B"],MID_Y-data["height"]*SCALE/2-10,15,12,"А")
        require(any(195<x<201 and 45<y<155 and t=="А" for x,y,t in words),"Проверь направление вида А")
        cell(CENTRES["F"],181,30,8,fmt(data["width"]))
        cell(26,MID_Y,8,30,fmt(data["height"]))
        offset = (data["depth"]["F"]-data["depth"]["B"])*SCALE/2
        cell(PROFILE+offset,166,24,8,fmt(data["total_height"]))
        cell(406,264.5,18,14,"2,5:1")
        cell(350,244.5,108,14,config["code"])
        cell(330,269,68,9,"Сборочный чертеж")
        records = []
        for v in page.get_drawings():
            if v.get("color")== (0.0,0.0,0.0) and v.get("stroke_opacity")==1 and v["items"]:
                records.append((v["items"][0][0],tuple(q*MM for q in v["rect"])))
        def find(kind,coords):
            return any(k==kind and math.dist(actual,coords)<.05 for k,actual in records)
        for side in CENTRES:
            require(find("re",projected_rect(data,side,data["edges"])),f"{side}. Проверь вид и масштаб платы")
            for x,y,dia in data["holes"]:
                size = dia*SCALE
                require(find("c",centre_box(*projected(data,side,(x,y)),size,size)),
                        f"{side}. В PDF нет крепёжного отверстия")
        require(all(find("l",(36,y,211,y)) for y in (214,215)), "Проверь двойную линию головки")
        require(find("re",centre_box(PROFILE,MID_Y,data["thickness"]*SCALE,data["height"]*SCALE)),
                "Проверь профиль основания")
        installed = sorted((p for p in data["parts"].values() if not p["dnp"]),key=lambda p:p["item"])
        for side,centre in CENTRES.items():
            items = [config["board_item"]] if side=="F" else []
            items.extend(p["item"] for p in installed if p["side"]==side)
            labels = [(cx,cy,int(t)) for cx,cy,t in words if abs(cx-centre)<87
                      and min(abs(cy-30),abs(cy-165))<3 and t.isdigit()]
            require(sorted(i for _,_,i in labels)==sorted(items), f"{side}. Проверь номера позиций на виде")
            for x,y,_ in labels:
                py = 34 if y<100 else 169
                require(find("l",(x-6,py,x+6,py)),f"{side}. Проверь полку выноски")
        for i,p in enumerate(installed):
            y = 219+8*i
            cell(43.5,y,15,8,str(p["item"]))
            cell(65.5,y,29,8,p["position"])
            cell(94.5,y,29,8,"Лицевая" if p["side"]=="F" else "Обратная")
            cell(123.5,y,29,8,p["process"])
            cell(158,y,40,8,p["mark"] or "—")
            cell(194.5,y,33,8,p["pads"][p["pin"]]["net"] if p["pin"] else "—")
        for p in data["parts"].values():
            side = p["side"]
            left,top,right,bottom = projected_rect(data,side,p["body"])
            ref = p["position"]
            require(find("re",(left,top,right,bottom))!=p["dnp"],f"{ref}. Сверь корпус и DNP в PDF")
            require(any(t==ref and left-17<x<right+17 and top-10<y<bottom+10 for x,y,t in words),
                    f"{ref}. Нет надписи у корпуса")
            if p["pin"] and not p["dnp"]:
                pk = p["pads"][p["pin"]]
                centre = ((left+right)/2,(top+bottom)/2)
                cx,cy = projected(data,side,(pk["x"],pk["y"]))
                pad = projected_rect(data,side,pk["box"])
                if abs(cx-centre[0])>=abs(cy-centre[1]):
                    edge = max(right,pad[2])+1.1 if cx>=centre[0] else min(left,pad[0])-3.8
                    expected = (edge,cy-1.3,edge+2.7,cy+1.3)
                else:
                    edge = max(bottom,pad[3])+1.1 if cy>=centre[1] else min(top,pad[1])-3.8
                    expected = (cx-1.3,edge,cx+1.3,edge+2.7)
                require(find("l",expected), f"{ref}. Проверь метку первого вывода")
            if p["process"]!="SMT" and not p["dnp"]:
                for pad in p["pads"].values():
                    xy = projected(data,"B" if side=="F" else "F",(pad["x"],pad["y"]))
                    require(find("c",centre_box(*xy,1.4,1.4)), f"{ref}. Проверь вид выводов с обратной стороны")
    return {"pages":1,"scale":"2,5:1","board_views":3,"placement_rows":len(installed),"layout_issues":0}


def write_positions(dest,data,config):
    with dest.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["Состав","Поз.","Наименование","Элемент","KiCad","Сторона","Монтаж",
                         "X платы","Y платы","Угол KiCad","Маркировка","Номер","Цепь","X вывода","Y вывода"])
        writer.writerow([config["specification"],config["board_item"],config["board_name"]]+[""]*12)
        for p in sorted(data["parts"].values(),key=lambda p:(p["dnp"],p["item"],p["ref"])):
            key = p["pads"].get(p["pin"],{})
            writer.writerow([config["specification"],p["item"],p["name"],p["position"],p["ref"],p["side"],
                             "DNP" if p["dnp"] else p["process"],*p["at"],p["mark"],p["pin"],
                             key.get("net"),key.get("x"),key.get("y")])


def verify_kicad_csv(path, data):
    """KiCad 9 POS export in mm, both sides, exclude DNP, no origin or bottom-X adjustment."""
    expected = {key:p for key,p in data["parts"].items() if not p["dnp"]}
    seen = set()
    with path.open(encoding="utf-8-sig",newline="") as stream:
        table = csv.DictReader(stream)
        require(table.fieldnames==["Ref","Val","Package","PosX","PosY","Rot","Side"],"Нужен CSV позиций KiCad 9")
        for r in table:
            ref = r["Ref"]
            require(ref not in seen and ref in expected, f"{ref}. Лишняя позиция либо дубль в CSV KiCad")
            item = expected[ref]
            seen.add(ref)
            require(r["Side"]==("top" if item["side"]=="F" else "bottom"),f"{ref}. Проверь сторону в CSV KiCad")
            require(r["Val"]==item["value"] and r["Package"]==item["package"],
                    f"{ref}. Значение или корпус отличаются от CSV KiCad")
            at = number(r["PosX"]),-number(r["PosY"]),number(r["Rot"])%360
            require(math.dist(at,item["at"])<1e-6,f"{ref}. Проверь координаты и угол в CSV KiCad")
    require(seen==set(expected),f"Пропущены в CSV KiCad {sorted(expected.keys()-seen)}")
    return len(seen)


def build(board,plan,dest,positions=None, *, font_path=None, draft_osifont=False, print_svg=False):
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(f"Нужен новый каталог вместо {dest}")
    def checksum(p):
        return sha256(p.read_bytes()).hexdigest()
    sources = {"pcb":checksum(board),"plan":checksum(plan)}
    config = json.loads(plan.read_text(encoding="utf-8-sig"))
    data = validate(board,config)
    if positions:
        data["kicad_csv"] = dict(sha256=checksum(positions),checked=verify_kicad_csv(positions,data))
    font_path, settings = print_settings(font_path, draft_osifont)
    drawing = render(data,config,font_path)
    dest.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp)/"drawing"
        stage.mkdir()
        svg,pdf = stage/"SB.svg",stage/"SB.pdf"
        drawing.write(svg)
        render_sheet(svg, pdf, font_path, print_svg)
        data["verification"] = check_pdf(pdf,data,config)
        import pymupdf as fitz
        with fitz.open(pdf) as doc:
            check_print(doc, font_path, settings)
        data.update(settings)
        write_positions(stage/"positions.csv",data,config)
        require(sources=={"pcb":checksum(board),"plan":checksum(plan)},"Источники изменены во время сборки")
        if positions:
            require(data["kicad_csv"]["sha256"]==checksum(positions),"CSV KiCad изменён во время сборки")
        data.update(sha256={p.name:checksum(p) for p in stage.iterdir()},sources=sources,
                    code=config["code"],version=config["version"],specification=config["specification"],
                    limitations=LIMITS)
        (stage/"checks.json").write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        stage.rename(dest)
    return data


if __name__=="__main__":
    cli = argparse.ArgumentParser(description="Сборочный чертёж печатного узла, упрощённые виды по KiCad и плану")
    cli.add_argument("board",type=Path,help="Плата KiCad с контурами Fab")
    cli.add_argument("plan",type=Path,help="Исполнение и позиции в JSON")
    cli.add_argument("destination",type=Path,nargs="?",help="Новый каталог для СБ")
    cli.add_argument("--check-only",action="store_true",help="Только сверить исходники без построения листа")
    cli.add_argument("--positions",type=Path,help="Сверить экспорт позиций KiCad 9 CSV в мм без DNP, обе стороны")
    print_arguments(cli)
    args = cli.parse_args()
    try:
        if args.check_only == bool(args.destination):
            cli.error("Укажи новый каталог или --check-only")
        if args.check_only:
            result = validate(args.board,json.loads(args.plan.read_text(encoding="utf-8-sig")))
            if args.positions:
                verify_kicad_csv(args.positions,result)
        else:
            result = build(args.board,args.plan,args.destination,args.positions, font_path=args.font_path,
                           draft_osifont=args.draft_osifont, print_svg=args.print_svg)
    except (ValueError,TypeError,KeyError,IndexError,OSError,RuntimeError,ImportError,subprocess.SubprocessError) as err:
        cli.error(f"Сборка остановлена. {err}")
    if args.positions:
        print("Проверен экспорт позиций KiCad 9 в мм.")
    print(f"Установлено компонентов {result['installed']}, пропущено по DNP {len(result['dnp'])}. "
          f"Справочный габарит {fmt(result['width'])} × {fmt(result['height'])} × {fmt(result['total_height'])} мм.")
    if not args.check_only:
        print(args.destination/"SB.pdf")
