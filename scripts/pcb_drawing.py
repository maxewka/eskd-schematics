"""Generate a draft A3 bare-board outline and hole drawing from a rectangular KiCad board."""
import argparse
import csv
from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from drawing_print import (PrintCircuit, centred_span, check_print,
                           print_arguments, print_settings, render_sheet)

import pymupdf as fitz
from inventory import parse, children, props, field
from pdfcheck import inspect, check_frame, read_version, MM
from pe3pdf import Lettering


SCALES = {"4:1":4, "2,5:1":2.5, "2:1":2, "1:1":1, "1:2":.5}
NAME = "Плата печатная"


@dataclass(frozen=True)
class Hole:
    x: float
    y: float
    diameter: float
    plated: bool
    pad: str
    source: str
    kind: str

    @property
    def mark(self):
        return (self.diameter, self.plated)

    @property
    def group(self):
        return self.diameter, self.plated, self.pad


def number(value):
    v = float(value)
    if not math.isfinite(v) or abs(v) > 1e5:
        raise ValueError(f"Недопустимое значение {value}")
    return v


def point(item, key):
    rows = children(item,key)
    if len(rows)!=1 or len(rows[0])<3:
        raise ValueError(f"Ожидалась пара координат {key}")
    return tuple(map(number,rows[0][1:3]))


def fmt(value):
    return f"{value:.6f}".rstrip("0").rstrip(".").replace(".",",")


def outline(board):
    """Only one rectangular contour. Never silently flatten arcs, cuts or slots."""
    edges = [x for x in board if isinstance(x,list) and field(x,"layer")=="Edge.Cuts"]
    if any(field(p,"layer")=="Edge.Cuts" for f in children(board,"footprint")
           for p in f if isinstance(p,list)):
        raise ValueError("Элементы контура внутри корпуса не поддерживаются")
    if len(edges)==1 and edges[0][0]=="gr_rect":
        p,q=point(edges[0],"start"),point(edges[0],"end")
        left,top=map(min,zip(p,q))
        right,bottom=map(max,zip(p,q))
    elif len(edges)==4 and all(e[0]=="gr_line" for e in edges):
        lines=[(point(e,"start"),point(e,"end")) for e in edges]
        points=[p for pair in lines for p in pair]
        left,top=map(min,zip(*points))
        right,bottom=map(max,zip(*points))
        corners=[(left,top),(right,top),(right,bottom),(left,bottom),(left,top)]
        expected=set(map(frozenset,zip(corners,corners[1:])))
        if expected!=set(map(frozenset,lines)):
            raise ValueError("Контур отличается от замкнутого прямоугольника")
    else:
        raise ValueError("На Edge.Cuts нужен один gr_rect или четыре стороны gr_line без вырезов")
    if left>=right or top>=bottom:
        raise ValueError("Проверь габариты платы")
    return left,top,right,bottom


def land(pad,diameter):
    if pad[2]=="np_thru_hole":
        return "—"
    w,h=point(pad,"size")
    if min(w,h)<=diameter or children(pad,"padstack") or field(pad,"remove_unused_layers")=="yes":
        raise ValueError("Нужна простая сквозная площадка больше отверстия на обеих сторонах")
    if pad[3]=="circle" and w==h:
        return "⌀"+fmt(w)
    labels={"rect":"Прям.","roundrect":"Скругл.","oval":"Овал"}
    if pad[3] not in labels:
        raise ValueError("Форма площадки требует отдельного чертежа")
    return f"{labels[pad[3]]} {fmt(w)}×{fmt(h)}"


def geometry(path):
    board=parse(path,"kicad_pcb")
    bounds=outline(board)
    left,top,right,bottom=bounds
    layers=children(board,"layers")[0][1:]
    copper=[row[1] for row in layers if row[1].endswith(".Cu")]
    if len(copper)!=2 or set(copper)!={"F.Cu","B.Cu"}:
        raise ValueError("Нужна ДПП с F.Cu и B.Cu. МПП требует отдельного сборочного чертежа")
    thickness=number(field(children(board,"general")[0],"thickness"))
    if thickness<=0:
        raise ValueError("Проверь толщину")
    holes=[]
    def add(x,y,d,plated,pad,source,kind):
        if not (d>0 and left+d/2<x<right-d/2 and top+d/2<y<bottom-d/2):
            raise ValueError(f"{source}. Проверь границы отверстия")
        x,y=round(x-left,6),round(bottom-y,6)
        for h in holes:
            if math.hypot(x-h.x,y-h.y)<=(d+h.diameter)/2:
                raise ValueError(f"{source} и {h.source}. Отверстия совпали или пересекаются")
        holes.append(Hole(x,y,d,plated,pad,source,kind))

    references=set()
    for fp in children(board,"footprint"):
        cx,cy=point(fp,"at")
        origin=children(fp,"at")[0]
        rad=math.radians(number(origin[3]) if len(origin)>3 else 0)
        co,si=math.cos(rad),math.sin(rad)
        ref=props(fp).get("reference","")
        if ref and ref in references:
            raise ValueError(f"{ref}. Повторное обозначение корпуса")
        references.add(ref)
        for pad in children(fp,"pad"):
            drills=children(pad,"drill")
            if not drills and pad[2] in ("smd","connect"):
                continue
            if (pad[2] not in ("thru_hole","np_thru_hole") or len(drills)!=1 or
                len(drills[0])!=2 or drills[0][1]=="oval" or children(pad,"offset")):
                raise ValueError(f"{ref}. Нужна круглая сквозная сверловка без смещения")
            if not re.fullmatch(r"[a-zA-ZА-Яа-я][a-zA-ZА-Яа-я0-9._-]*",ref):
                raise ValueError(f"Неоднозначная позиция {ref}")
            d=number(drills[0][1])
            dx,dy=point(pad,"at")
            # KiCad stores local pad positions in the placed footprint's frame
            # (also on B.Cu). Only the Y-down board rotation remains to apply.
            x,y=cx+co*dx+si*dy,cy-si*dx+co*dy
            plated=pad[2]=="thru_hole"
            source=ref+(":"+pad[1] if pad[1] else "")
            add(x,y,d,plated,land(pad,d),source,"PTH" if plated else "NPTH")
    for n,via in enumerate(children(board,"via"),1):
        if (via[1] in ("blind","micro","buried") or children(via,"padstack") or
            set(children(via,"layers")[0][1:])!={"F.Cu","B.Cu"} or
            field(via,"remove_unused_layers")=="yes"):
            raise ValueError("Нужны простые сквозные переходные отверстия")
        d=number(field(via,"drill"))
        size=number(field(via,"size"))
        if size<=d:
            raise ValueError("Нет кольца переходного отверстия")
        add(*point(via,"at"),d,True,"⌀"+fmt(size),f"VIA{n}","VIA")
    if not holes or len(holes)>750:
        raise ValueError("В шаблоне предусмотрено от 1 до 750 отверстий")
    return bounds,thickness,sorted(holes,key=lambda h:(h.y,h.x))


def parse_drill(path, plated, *, allow_empty=False):
    """Read only KiCad METRIC decimal absolute round drills. Reject other dialects."""
    lines=[line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    # This profile covers through holes in two-layer boards. Never accept a second
    # header, an incompatible layer pair, or coordinates after the program end.
    expected="Plated,1,2,PTH" if plated else "NonPlated,1,2,NPTH"
    roles=[s for s in lines if "TF.FileFunction" in s]
    formats=[s for s in lines if s.startswith("; FORMAT=")]
    if (roles!=["; #@! TF.FileFunction,"+expected] or
        formats!=["; FORMAT={-:-/ absolute / metric / decimal}"] or
        lines[0]!="M48" or lines[-1]!="M30" or lines.count("%")!=1 or
        max(lines.index(roles[0]),lines.index(formats[0]))>=lines.index("%")):
        raise ValueError(f"{path.name}. Проверь единицы, начало координат и металлизацию Excellon")
    commands=[s for s in lines if not s.startswith(";")]
    end=commands.index("%")
    if commands[:3]!=["M48","FMAT,2","METRIC"] or commands[end:end+3]!=["%","G90","G05"]:
        raise ValueError(f"{path.name}. Проверь порядок заголовка и режим сверления Excellon")
    tools={}
    hits=[]
    current=None
    for line in commands[3:end]:
        tool=re.fullmatch(r"T([1-9][0-9]*)C([0-9]+[.][0-9]+)",line)
        if not tool or tool[1] in tools or number(tool[2])<=0:
            raise ValueError(f"{path.name}. Проверь инструмент Excellon {line[:64]}")
        tools[tool[1]]=number(tool[2])
    for line in commands[end+3:-1]:
        switch=re.fullmatch(r"T([0-9]+)",line)
        hit=re.fullmatch(r"X(-?[0-9]+[.][0-9]+)Y(-?[0-9]+[.][0-9]+)",line)
        if switch and switch[1] in tools:
            current=tools[switch[1]]
        elif hit and current is not None:
            hits.append((number(hit[1]),-number(hit[2]),current))
        else:
            raise ValueError(f"{path.name}. Неподдерживаемая строка Excellon {line[:64]}")
    if not hits and not (allow_empty and not tools):
        raise ValueError("Excellon без отверстий")
    return hits


def verify_drills(holes,bounds,pth,npth):
    left,_,_,bottom=bounds
    maximum=0
    for plated,path in [(True,pth),(False,npth)]:
        expected=[h for h in holes if h.plated==plated]
        hits=parse_drill(path,plated,allow_empty=not expected) if path else []
        if len(expected)!=len(hits):
            raise ValueError(f"Не совпало число отверстий Excellon. Металлизация {plated}")
        for h in expected:
            errors=[max(abs(x-left-h.x),abs(bottom-y-h.y),abs(d-h.diameter)) for x,y,d in hits]
            matches=[i for i,err in enumerate(errors) if err<=.00050001]
            if len(matches)!=1:
                raise ValueError(f"{h.source}. Расхождение с Excellon")
            maximum=max(maximum,errors[matches[0]])
            hits.pop(matches[0])
    return round(maximum,7)


def marker(p,x,y,r,index):
    """Use a common circle for close drills and distinct sector fills."""
    if index==15:
        p.data.append(f'<circle cx="{x}" cy="{y}" r="{r}" stroke-width=".28" fill="black"/>')
        return
    p.data.append(f'<circle cx="{x}" cy="{y}" r="{r}" stroke-width=".28"/>')
    rays=((0,-1),(1,0),(0,1),(-1,0),(0,-1))
    for k in range(4):
        if index & (1<<k):
            a,b=rays[k]
            c,d=rays[k+1]
            p.data.append(f'<path d="M{x} {y} l{r*a} {r*b} a{r} {r} 0 0 1 {r*(c-a)} {r*(d-b)} z" '
                          'stroke="none" fill="black"/>')
    if r>=1.1:
        p.line(x-r-.4,y,x+r+.4,y,.22)
        p.line(x,y-r-.4,x,y+r+.4,.22)


def arrow(p,x,y,dx,dy):
    p.data.append(f'<path d="M{x} {y} l{-4*dx+.62*dy} {-4*dy-.62*dx} '
                  f'l{-1.24*dy} {1.24*dx} z" fill="black" stroke="none"/>')


def drill_styles(holes,scale):
    types=sorted(set(h.mark for h in holes))
    keys=(1,3,5,7,9,10,12,6,2,4,8,11,13,14)
    if len(set(h.group for h in holes))>14:
        raise ValueError("Более 14 строк справочника отверстий")
    styles={}
    for i,(d,plated) in enumerate(types):
        if d<=.6 and sum(k[0]<=.6 for k in types)==1:
            icon,r=15,.63
        elif not plated and d>=2 and sum(not k[1] and k[0]>=2 for k in types)==1:
            icon,r=0,min(3.2,max(1.6,d*scale/2))
        else:
            icon,r=keys[i],1.6
        styles[(d,plated)]=(r,icon)
    return styles


def view_layout(bounds,holes,scale_name):
    left,top,right,bottom=bounds
    w,h=round(right-left,6),round(bottom-top,6)
    if scale_name=="auto":
        scale_name=next((key for key,v in SCALES.items() if w*v<=240 and h*v<=160),None)
    if scale_name not in SCALES:
        raise ValueError("Подходящий масштаб А3 не найден")
    scale=SCALES[scale_name]
    a,b=w*scale,h*scale
    if not (48<=a<=240 and 30<=b<=160):
        raise ValueError("Вид не помещается в рабочую область или слишком мал")
    styles=drill_styles(holes,scale)
    obstacles=[]
    for hole in holes:
        x,y=hole.x*scale,hole.y*scale
        r=styles[hole.mark][0]+.5
        if not r<x<a-r or not r<y<b-r or any(math.hypot(x-i,y-j)<=r+k for i,j,k in obstacles):
            raise ValueError(f"{hole.source}. Условные знаки перекрываются или касаются контура")
        obstacles.append((x,y,r))
    # Pick a free anchoring point for the thickness leader.
    for i in range(1,11):
        u=(.75-.05*i)*a
        if all(math.hypot(u-x,6-y)>r+1 and not (u-r-1<=x<=u+5+r and y<=6+r) for x,y,r in obstacles):
            break
    else:
        raise ValueError("Нет места для выноски толщины")
    return dict(width=w,height=h,scale=scale_name,left=163-a/2,top=127-b/2,
                paper_width=a,paper_height=b,leader=u),styles


class Table:
    def __init__(self,page,font,x,y,widths,head,rows):
        self.p,self.font=page,font
        self.x,self.y,self.widths=x,y,widths
        # ГОСТ Р 2.105-2019, п. 6.8.5. Отдельная полоса под двойную
        # черту сохраняет по 8 мм у головки и первой строки.
        height=8*(rows+1)+1
        page.box(x,y,sum(widths),height,.55)
        u=x
        for w in widths[:-1]:
            u+=w
            page.line(u,y,u,y+8,.3)
            page.line(u,y+9,u,y+height,.3)
        page.line(x,y+8,x+sum(widths),y+8,.3)
        for i in range(rows):
            v=y+9+8*i
            page.line(x,v,x+sum(widths),v,.3 if i==0 else .25)
        self.row(0,head)

    def row(self,n,fields):
        y=self.y+8*n+4+int(n>0)
        x=self.x
        for value,width in zip(fields,self.widths):
            if type(value)==tuple:
                marker(self.p,x+width/2,y,1.8,value[1])
            else:
                s=str(value)
                if centred_span(self.font,s,3.5)>width-2:
                    raise ValueError(f"Надпись не помещается в таблицу А3. {s}")
                self.p.label(x+width/2,y,s,3.5)
            x+=width


def coordinates(page,font,x,y,chunk,styles,codes):
    table=Table(page,font,x,y,[10,13,26,24,24,26],
                ["Код","Знак","Источник","X","Y","Отверстие"],len(chunk))
    for n,hole in enumerate(chunk,1):
        table.row(n,[codes[hole.group],styles[hole.mark],hole.source,fmt(hole.x),
                     fmt(hole.y),"⌀"+fmt(hole.diameter)])


def front(page,font,layout,styles,t,holes,pages,source,codes):
    a,b=layout['paper_width'],layout['paper_height']
    x,y=layout['left'],layout['top']
    scale=SCALES[layout['scale']]
    p=page
    p.label(183,22,"Проводники и контактные площадки не показаны",3.5)
    p.data.append('<g id="outline">')
    p.box(x,y,a,b,.7)
    p.data.append('</g>')
    for i,h in enumerate(holes,1):
        cx,cy=round(x+h.x*scale,6),round(y+b-h.y*scale,6)
        p.data.append(f'<g id="drill-{i}" data-x="{h.x}" data-y="{h.y}" data-diameter="{h.diameter}">')
        marker(p,cx,cy,*styles[h.mark])
        p.data.append('</g>')
    for u in (x,x+a):
        p.line(u,y,u,y-14,.25)
    p.line(x,y-12,x+a,y-12,.25)
    arrow(p,x,y-12,-1,0)
    arrow(p,x+a,y-12,1,0)
    p.label(x+a/2,y-15.5,fmt(layout["width"]))
    for v in (y,y+b):
        p.line(x,v,x-14,v,.25)
    p.line(x-12,y,x-12,y+b,.25)
    arrow(p,x-12,y,0,-1)
    arrow(p,x-12,y+b,0,1)
    p.label(x-15.5,y+b/2,fmt(layout["height"]),3.5,-90)
    p.label(x-3.5,y+b+4,"0")
    u=x+layout['leader']
    v=y+b
    p.data.append(f'<circle cx="{u}" cy="{v-6}" r=".65" fill="black"/>')
    p.line(u,v-6,u+10,v+12,.28)
    p.line(u+10,v+12,u+30,v+12,.28)
    p.label(u+20,v+8.5,"s"+fmt(t))
    p.line(39,269,60,269,.35)
    p.line(39,269,39,248,.35)
    arrow(p,60,269,1,0)
    arrow(p,39,248,0,-1)
    for dx,dy,name in ((-4,4,"0"),(25,0,"X"),(0,-25,"Y")):
        p.label(39+dx,269+dy,name)
    for i,s in enumerate(("Вид со стороны F.Cu. Координаты в миллиметрах.",
                          "Начало отсчёта — левый нижний угол платы.",
                          "Условные знаки показывают центры отверстий.",
                          "В таблице 1 указаны номиналы из САПР.")):
        p.label(76,244+10*i,s,3.5,anchor="start")
    groups=Counter(h.group for h in holes)
    p.label(347.5,20,"Таблица 1 — Отверстия",3.5)
    tab=Table(p,font,286,26,[10,13,19,37,30,14],
              ["Код","Знак","Размер","Площадка","Металлизация","Кол."],len(groups))
    for i,((d,plated,pad),qty) in enumerate(sorted(groups.items()),1):
        tab.row(i,[i,styles[(d,plated)],"⌀"+fmt(d),pad,"Да" if plated else "Нет",qty])
    low=26+8*(len(groups)+1)+1
    if pages==1:
        p.label(347.5,low+12,"Таблица 2 — Координаты центров",3.5)
        coordinates(p,font,286,low+18,holes,styles,codes)
    else:
        p.label(347.5,low+12,"Координаты центров см. в таблице 2, лист 2.",3.5)
    rules=["Исходные данные см. в "+source+".",
           "Размеры и центры отверстий см. в таблицах 1 и 2.",
           "Знаки и оси на плату не наносить."]
    if any(h.pad.startswith(("Прям.","Скругл.")) for h in holes):
        rules.append("Прям. — прямоугольная, скругл. — со скруглениями.")
    rules.append("Эскиз для проверки. Не применять для изготовления.")
    for i,rule in enumerate(rules,1):
        text=f"{i}. {rule}"
        if font.bounds(text,3.5)[2]>117:
            raise ValueError(f"Длинная строка над основной надписью. {text}")
        p.label(291,229-(len(rules)-i)*(7.5 if len(rules)>4 else 9),text,3.5,anchor="start")


def check_pdf(path,code,version,layout,total,holes,styles):
    """Measure the exported outline and every drill centre from PDF vector geometry."""
    with fitz.open(path) as doc:
        if len(doc)!=total:
            raise ValueError("Неверное число листов")
        for i,page in enumerate(doc):
            notes=inspect(page,"A3")[2]+check_frame(page,"E3",i==0,bool(version))
            text=" ".join(page.get_text().split())
            if code not in text or i==0 and (NAME not in text or layout["scale"] not in text):
                notes.append("Проверь основную надпись")
            if version and read_version(page,"E3",i==0)!=version:
                notes.append("Проверь графу 35")
            if i==0:
                target=[layout["left"],layout["top"],layout["paper_width"],layout["paper_height"]]
                paths=page.get_drawings()
                if not any(all(abs(a*MM-b)<.03 for a,b in zip([r.x0,r.y0,r.width,r.height],target))
                           for r in (d["rect"] for d in paths)):
                    notes.append("Проверь масштаб и положение контура")
                rings=[]
                for shape in paths:
                    r=shape["rect"]
                    if (shape["type"] in ("s","fs") and abs(r.height-r.width)*MM<.01 and
                        len(shape["items"])>=4 and all(item[0]=="c" for item in shape["items"])):
                        rings.append(((r.x0+r.x1)*MM/2,(r.y0+r.y1)*MM/2,r.width*MM/2))
                scale=SCALES[layout["scale"]]
                for h in holes:
                    expected=(target[0]+h.x*scale,target[1]+target[3]-h.y*scale,styles[h.mark][0])
                    if not any(max(abs(i-j) for i,j in zip(expected,actual))<.03 for actual in rings):
                        notes.append(f"Проверь центр отверстия {h.source}")
            if notes:
                raise ValueError(f"Лист {i+1}. "+", ".join(notes))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(board,out,*,code,version=None,organization=None,material=None,scale="auto",pth=None,npth=None,
          font_path=None, draft_osifont=False, print_svg=False):
    if out.exists() or out.is_symlink():
        raise FileExistsError(out)
    if not code.strip() or code!=" ".join(code.split()):
        raise ValueError("Нужно обозначение чертежа")
    result={"source":board.name,"input_sha256":digest(board)}
    bounds,thickness,holes=geometry(board)
    g,styles=view_layout(bounds,holes,scale)
    if pth or npth:
        result["excellon_delta_mm"]=verify_drills(holes,bounds,pth,npth)
        result["drill_sha256"]={p.name:digest(p) for p in (pth,npth) if p}
    codes={key:i for i,key in enumerate(sorted(set(h.group for h in holes)),1)}
    groups=len(codes)
    pages=1 if 26+8*(groups+1)+1+18+8*(len(holes)+1)+1<=193 else 1+math.ceil(len(holes)/75)
    result.update(layout=g,thickness_mm=thickness,pages=pages,holes=len(holes),
                  hole_counts=dict(Counter(h.kind for h in holes)),groups=groups,
                  origin_kicad_mm=[bounds[0],bounds[3]],axes="X вправо, Y вверх, со стороны F.Cu",
                  limitations="Эскиз контура и сверления. Проверь допуски, технологию, материал, слои, маркировку и комплектность КД.")
    font_path, settings = print_settings(font_path, draft_osifont)
    result.update(settings)
    font=Lettering(font_path)
    out.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage=Path(tmp)/"drawing"
        stage.mkdir()
        with (stage/"holes.csv").open("x",encoding="utf-8-sig",newline="") as stream:
            writer=csv.writer(stream)
            writer.writerow(["Index","Code","Source","Kind","X_mm","Y_mm","Drill_mm","Pad","KiCadX_mm","KiCadY_mm"])
            for i,h in enumerate(holes,1):
                writer.writerow([i,codes[h.group],h.source,h.kind,h.x,h.y,h.diameter,h.pad,round(bounds[0]+h.x,6),round(bounds[3]-h.y,6)])
        with fitz.open() as pdf:
            for i in range(pages):
                p=PrintCircuit("A3",font)
                p.frame(code,NAME,i+1,pages,version,kind="",scale=g["scale"],organization=organization,material=material)
                if not i:
                    front(p,font,g,styles,thickness,holes,pages,board.name,codes)
                else:
                    heading="Таблица 2 — Координаты центров, мм" if i==1 else (
                        "Окончание таблицы 2" if i==pages-1 else "Продолжение таблицы 2")
                    p.label(217.5,24,heading,3.5)
                    chunk=holes[(i-1)*75:i*75]
                    rows=math.ceil(len(chunk)/3)
                    for n in range(3):
                        part=chunk[n*rows:(n+1)*rows]
                        if part:
                            coordinates(p,font,27+129*n,36,part,styles,codes)
                svg=stage/("PCB.svg" if not i else f"PCB-{i+1:02}.svg")
                p.write(svg)
                temp=Path(tmp)/"sheet.pdf"
                render_sheet(svg, temp, font_path, print_svg)
                with fitz.open(temp) as doc:
                    pdf.insert_pdf(doc)
                temp.unlink()
            pdf.set_toc([[1,"Контур и отверстия",1]]+([[1,"Координаты центров",2]] if pages>1 else []))
            pdf.set_metadata({"title":f"{NAME} · {code} · Эскиз"})
            pdf.save(stage/"PCB.pdf",deflate=True,garbage=4)
        with fitz.open(stage/"PCB.pdf") as doc:
            check_print(doc, font_path, settings)
        check_pdf(stage/"PCB.pdf",code,version,g,pages,holes,styles)
        result["pdf_centres_checked"]=len(holes)
        if digest(board)!=result["input_sha256"]:
            raise ValueError("Плата изменилась во время сборки")
        result["sha256"]={f.name:digest(f) for f in sorted(stage.iterdir())}
        (stage/"checks.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        stage.rename(out)
    return result


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("board",type=Path)
    cli.add_argument("out",type=Path,help="Новый каталог для SVG, PDF, CSV и JSON")
    cli.add_argument("--code",required=True)
    cli.add_argument("--version")
    cli.add_argument("--organization")
    cli.add_argument("--material",help="Подтверждённое обозначение материала")
    cli.add_argument("--scale",choices=["auto",*SCALES],default="auto")
    cli.add_argument("--pth",type=Path,help="Металлизированные отверстия Excellon KiCad")
    cli.add_argument("--npth",type=Path,help="Неметаллизированные отверстия Excellon KiCad")
    print_arguments(cli)
    try:
        r=build(**vars(cli.parse_args()))
        print(f"Масштаб {r['layout']['scale']}, отверстий {r['holes']}, листов {r['pages']}.")
    except (ValueError,TypeError,KeyError,IndexError,OSError,RuntimeError,subprocess.SubprocessError) as err:
        sys.exit(f"Проверь исходные данные платы. {err}")
