"""Два чертежа одного панельного индикатора. Параметры в мм, учебная модель."""
import argparse
import csv
from io import StringIO
from hashlib import sha256
import json
from math import hypot, isfinite, sqrt
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from drawing_print import (PrintCircuit, check_print,
                           print_arguments, print_settings, render_sheet)
from fontpaths import drawing_font

from pe3pdf import Lettering

KINDS = {"MC": ("МЧ", "Монтажный чертеж"), "SB": ("СБ", "Сборочный чертеж")}
# Layout envelopes of this particular A3 template, not standard sizes.
LIMITS = {
    "flange_mm": ((112,124), (74,84), (4,6)),
    "case_mm": ((78,86), (42,48), (30,44)),
    "plug_mm": ((16,26), (10,16), (10,16)),
    "panel_mm": ((146,154), (104,108), (1.5,4)),
    "window_mm": ((80,92), (44,54)),
    "stud_pitch_mm": ((98,108), (60,68)),
    "hole_mm": (4,6),
    "panel_tolerance_mm": (.01,.3),
    "stud_length_mm": (7,13),
    "washer_mm": ((8,11), (4.1,5), (.5,1.5)),
    "nut_mm": ((6.8,7.2), (3,4)),
    "min_stud_end_mm": (.5,4),
    "screw_pitch_mm": ((68,72), (32,36)),
    "blind_thread_mm": (5,10),
    "min_engagement_mm": (2,6),
}


def fmt(x):
    return f"{x:.4f}".rstrip("0").rstrip(".").replace(".", ",")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    data = {}
    for key, value in pairs:
        require(key not in data, f"Повтор поля {key}")
        data[key] = value
    return data


def keys(obj, fields):
    require(isinstance(obj, dict), "Ожидается объект JSON")
    require(set(obj)==fields, f"Проверь поля {sorted(set(obj) ^ fields)}")


def number(value, limits, key):
    a,b = limits
    require(type(value) in (float,int) and a <= value <= b and isfinite(value)
            and round(value,2)==value, f"Проверь {key}. Пределы шаблона {a}…{b} мм, шаг 0,01 мм")


def clean(s, length):
    require(isinstance(s, str) and 0 < len(s) <= length and s == s.strip()
            and s.isprintable() and s[0] not in "=+-@" and "  " not in s,
            f"Проверь надпись {s!r}")


def corners(point, pitch):
    x,y = point
    a,b = pitch
    return [(round(x+i*a/2,4),round(y+j*b/2,4)) for j in (-1,1) for i in (-1,1)]


def validate(d,*,chain=True):
    keys(d, set(LIMITS) | {"product","designation","organization","version","parts","fixings_included"})
    for key,n in [("product",24), ("designation",22), ("organization",19), ("version",3)]:
        clean(d[key], n)
    require(not d["designation"].endswith(("МЧ","СБ")), "Укажи обозначение изделия без кода документа")
    for key,ranges in LIMITS.items():
        value = d[key]
        if isinstance(ranges[0],tuple):
            require(isinstance(value,list) and len(value)==len(ranges), f"Проверь число размеров {key}")
            for item,limits in zip(value,ranges):
                number(item,limits,key)
        else:
            number(value,ranges,key)
    require(type(d["fixings_included"]) is bool, "Укажи состав комплекта поставки")
    parts = d["parts"]
    require(isinstance(parts,list) and len(parts)==3, "Ожидаются три позиции изделия")
    roles, positions = {}, set()
    for part in parts:
        keys(part,{"role","position","type","quantity"})
        role,pos,qty = part["role"],part["position"],part["quantity"]
        require(isinstance(role,str) and role in ("case","module","screw") and role not in roles,
                f"Проверь роль {role}")
        require(type(pos) is int and 1 <= pos <= 99 and pos not in positions, f"Проверь позицию {pos}")
        require(type(qty) is int and qty==(4 if role=="screw" else 1), f"Проверь количество {role}")
        clean(part["type"],80)
        token = {"case":"XP1", "module":"М4", "screw":"М3×10"}[role]
        require(re.search(r"(?<!\w)"+re.escape(token)+r"(?!\w)",part["type"]), f"В составе нужен {token}")
        roles[role] = pos
        positions.add(pos)
    fw,fh,ft = d["flange_mm"]
    bw,bh,depth = d["case_mm"]
    pw,ph,pt = d["panel_mm"]
    px,py = d["stud_pitch_mm"]
    cw,ch = d["window_mm"]
    sx,sy = d["screw_pitch_mm"]
    wd,wi,wt = d["washer_mm"]
    nf,nt = d["nut_mm"]
    dia,tol = d["hole_mm"],d["panel_tolerance_mm"]
    require(min(bw-sx,bh-sy)>=8, "Отверстие М3 близко к краю корпуса")
    engagement = 10-ft
    require(d["min_engagement_mm"] <= engagement < d["blind_thread_mm"],
            "Проверь зацепление винта М3×10 и запас до дна отверстия")
    require(min(fw-px,fh-py)>=12, "Шпилька М4 близко к краю фланца")
    require(min(cw-bw,ch-bh)>(5*tol if chain else 0), "Вырез не вмещает корпус с учётом разметки")
    # Conservative nominal check, worst panel-only combination within this model.
    # From the lower-left datum, a far hole accumulates offset and pitch errors.
    radial = (dia-tol-4)/2 - (2 if chain else 1)*sqrt(2)*tol
    require(not chain or radial>0, "Недостаточный зазор шпильки М4 с учётом отклонений шага")
    require(wd>max(dia+tol,2*nf/sqrt(3)) and wi<nf, "Проверь опору шайбы под гайкой")
    bearing = (min(px-cw,py-ch)-wd)/2-2*tol
    require(not chain or bearing>0, "Шайба выходит на вырез")
    over = d["stud_length_mm"]-pt-wt-nt
    require(over>=d["min_stud_end_mm"]-1e-8, "Недостаточный выход шпильки из гайки")
    grip = pt+wt+nt
    require(max(grip, d["stud_length_mm"])<depth, "Проверь вылет крепежа")
    return dict(positions=roles, hole_centres_mm=corners((pw/2,ph/2),(px,py)),
                origin="левый нижний угол панели, вид спереди, X вправо, Y вверх",
                window_lower_left_mm=[round((pw-cw)/2,4),round((ph-ch)/2,4)],
                behind_panel_mm=round(depth+d["plug_mm"][2]-pt,4),
                overall_depth_mm=round(ft+depth+d["plug_mm"][2],4),
                grip_mm=round(grip,4),stud_end_mm=round(over,4), engagement_mm=round(engagement,4),
                stud_radial_margin_mm=round(radial,4),washer_to_opening_margin_mm=round(bearing,4))


class Sheet(PrintCircuit):
    def __init__(self, data, kind, font=None):
        super().__init__("A3", font or Lettering(drawing_font()))
        self.d = data
        code, title = KINDS[kind]
        self.code = data["designation"]+code
        self.frame(self.code,data["product"],1,1,data["version"],kind=title,scale="1:1",
                   organization=data["organization"])

    def start(self, group):
        self.data.append(f'<g id="{group}">')

    def end(self):
        self.data.append('</g>')

    def circle(self,x,y,r,w=.7,fill="none",dash="none"):
        self.data.append(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{fill}" '
                         f'stroke-width="{w}" stroke-dasharray="{dash}"/>')

    def path(self,points,w=.35,fill="none",dash="none"):
        coords = " ".join(f"{x},{y}" for x,y in points)
        self.data.append(f'<polyline points="{coords}" fill="{fill}" '
                         f'stroke-width="{w}" stroke-dasharray="{dash}"/>')

    def axis(self,x,y,u,v):
        self.path([(x,y),(u,v)],.28,dash="10 2 0.4 2" if hypot(x-u,y-v)>16 else "none")

    def arrow(self,x,y,u,v):
        length = hypot(u-x,v-y)
        a,b = (u-x)/length,(v-y)/length
        self.path([(x,y),(x+a*3-b*.5,y+b*3+a*.5),(x+a*3+b*.5,y+b*3-a*.5),(x,y)],.25,"black")

    def dim(self,start,end,origin,offset,text,vertical=False,other=None):
        """One dimension in sheet coordinates. Reverse arrows for short spans."""
        def pt(x,y):
            return (y,x) if vertical else (x,y)
        sign = 1 if offset > origin else -1
        reverse = end-start < 14
        for a,b in ((start,end),(end,start)):
            self.line(*pt(a,origin if a==start or other is None else other),*pt(a,offset+2*sign),.28)
            self.arrow(*pt(a,offset),*pt(a+(a-b if reverse else b-a),offset))
        extra = 6 if reverse else 0
        self.line(*pt(start-extra,offset),*pt(end+extra,offset),.28)
        self.label(*pt((start+end)/2,offset-3.3),text,3.5,-90 if vertical else 0)

    def leader(self,mark,x,y,end,txt,style="dot",size=3.5):
        a,b = mark
        self.path([mark,(x,y),(end,y)],.3)
        if style=="dot":
            self.circle(a,b,.65,.25,"black")
        elif style=="arrow":
            self.arrow(a,b,x,y)
        self.label((x+end)/2,y-size*.5-1.4,txt,size)

    def notes(self, lines):
        self.start("requirements")
        y = 224 - 7.5*(len(lines)-1)
        for i,line in enumerate(lines,1):
            t = f"{i}. {line}"
            require(self.font.bounds(t,3.5)[2] < 174, f"Укороти требование {t}")
            self.label(236, y, t,3.5,0,"start")
            y += 7.5
        self.end()

    def front(self,x,y,assembly):
        fw,fh,_ = self.d["flange_mm"]
        self.start("front")
        self.box(x-fw/2,y-fh/2,fw,fh,.7)
        if assembly:
            bw,bh,_ = self.d["case_mm"]
            u,v=x-bw/2,y-bh/2
            self.path([(u,v),(u+bw,v),(u+bw,v+bh),(u,v+bh),(u,v)],dash="3 1.5")
            for a,b in corners((x,y),self.d["stud_pitch_mm"]):
                self.circle(a,b,2,.35,dash="1.7 1.44")
                self.line(a-4,b,a+4,b,.28)
                self.line(a,b-4,a,b+4,.28)
        for a,b in corners((x,y),self.d["screw_pitch_mm"]):
            self.circle(a,b,3,.5)
            self.line(a-1.35,b-1.35,a+1.35,b+1.35)
            self.line(a-1.35,b+1.35,a+1.35,b-1.35)
        self.box(x-30,y-16,60,20,.5)
        self.box(x-28,y-14,56,16)
        # Flush display and keypad. Digits represent the physical segment pattern.
        for cx in (x-18,x-7,x+7):
            for cy in (y-12,y-6,y):
                self.line(cx-2.6,cy,cx+2.6,cy,.65)
            for dx in (-3.25,3.25):
                for cy in (y-12,y-6):
                    self.line(cx+dx,cy+.7,cx+dx,cy+5.3,.65)
        self.circle(x, y-.7,.45,.28,"black")
        self.label(x+20,y-6,"V",5,0,"middle",True)
        for dx in (-17,0,17):
            cx=x+dx
            self.box(cx-6,y+9,12,8,.5)
            if dx:
                sy = 1 if dx>0 else -1
                self.path([(cx-3,y+13+sy*1.6),(cx,y+13-sy*1.6),(cx+3,y+13+sy*1.6)])
            else:
                self.label(cx,y+13,"SET",2.5,0,"middle",True)
        self.end()

    def stud(self,x,y,k=1,axis=True):
        length = self.d["stud_length_mm"]*k
        self.path([(x,y-2*k),(x-length+.45*k,y-2*k),(x-length,y-1.55*k),
                   (x-length,y+1.55*k),(x-length+.45*k,y+2*k),(x,y+2*k)],.7)
        for side in (-1,1):
            self.line(x-length+.1*k,y+side*1.6*k,x,y+side*1.6*k,.28)
        if axis:
            self.axis(x-length-3,y,x+2,y)

    def hardware(self,x,y,k):
        wd,_,wt=self.d["washer_mm"]
        nf,nt=self.d["nut_mm"]
        u = x-self.d["panel_mm"][2]*k
        a = u-wt*k
        b = a-nt*k
        self.data.append(f'<rect x="{a}" y="{y-wd*k/2}" width="{u-a}" height="{wd*k}" '
                         'fill="white" stroke-width=".7"/>')
        half=nf*k/sqrt(3)
        self.path([(a,y-half+.35*k),(a-.3*k,y-half),(b+.3*k,y-half),(b,y-half+.35*k),
                   (b,y+half-.35*k),(b+.3*k,y+half),(a-.3*k,y+half),(a,y+half-.35*k),
                   (a,y-half+.35*k)],.7,"white")
        for factor in (-.5,.5):
            self.line(a,y+factor*half,b,y+factor*half,.5)

    def side(self,x,y,mounted):
        self.start("left-view")
        _,fh,ft = self.d["flange_mm"]
        _,bh,depth = self.d["case_mm"]
        _,sh,tail = self.d["plug_mm"]
        _,ph,pt = self.d["panel_mm"]
        self.box(x,y-fh/2,ft,fh,.7)
        self.box(x-depth,y-bh/2,depth,bh,.7)
        self.box(x-depth-tail,y-sh/2,tail,sh,.7)
        self.line(x-depth-3,y-sh/2,x-depth-3,y+sh/2,.7)
        self.axis(x-depth-tail-3,y,x-depth+4,y)
        for sign in (-1,1):
            cy = y+sign*self.d["stud_pitch_mm"][1]/2
            self.stud(x,cy,axis=not mounted)
            if mounted:
                self.hardware(x,cy,1)
                self.axis(x-self.d["stud_length_mm"]-3,cy,x+2,cy)
        if mounted:
            self.data.append(f'<rect x="{x-pt}" y="{y-ph/2}" width="{pt}" height="{ph}" '
                             'fill="white" stroke-width=".35"/>')
            self.line(x,y-fh/2,x,y+fh/2,.7)
        self.end()

    def detail(self):
        self.start("detail-A")
        x,y,k = 371,78,5
        t = self.d["panel_mm"][2]*k
        f = self.d["flange_mm"][2]*k
        washer = self.d["washer_mm"][2]*k
        nt = self.d["nut_mm"][1]*k
        h = (self.d["flange_mm"][1]-self.d["stud_pitch_mm"][1])*k/2
        self.label(353,19,"А (5:1)",7)
        self.stud(x,y,k,axis=False)
        # Local enlargement of the top fixing. The panel and bezel are interrupted
        # at the lower end where the surrounding parts continue outside the view.
        self.line(x,y-h,x+f,y-h,.7)
        self.line(x+f,y-h,x+f,y+33,.7)
        self.data.append(f'<rect x="{x-t}" y="{y-32}" width="{t}" height="60" '
                         'fill="white" stroke="none"/>')
        self.line(x-t,y-36,x-t,y+33,.35)
        self.line(x,y-36,x,y+33,.35)
        for cy,width in ((y-36,t),(y+33,t+f)):
            self.data.append(f'<path d="M {x-t} {cy} q {width*.25} -3 {width*.5} 0 '
                             f't {width*.5} 0" stroke-width=".3"/>')
        self.line(x,y-h,x,y+33,.7)
        self.hardware(x,y,k)
        self.axis(x-self.d["stud_length_mm"]*k-5,y,x+12,y)
        self.leader((x-t-washer-nt/2, y-5),323,37,300,"Гайка М4")
        self.leader((x-t-washer/2,y+17),323,118,300,"Шайба")
        self.leader((x+f/2, y+5),392,126,412,"Фланец")
        self.dim(x-t,x,y+33,130,fmt(t/k)+"*")
        self.end()

    def panel(self):
        self.start("panel-marking")
        x,y = 121,211
        w,h,_ = self.d["panel_mm"]
        a,b = self.d["window_mm"]
        px,py = self.d["stud_pitch_mm"]
        dia = self.d["hole_mm"]
        left,top = x-w/2,y-h/2
        u,v = x-px/2,y-py/2
        self.label(x,145,"Разметка панели со стороны установки")
        self.box(left,top,w,h,.7)
        self.box(x-a/2,y-b/2,a,b,.7)
        self.axis(x-a/2-3,y,x+a/2+3,y)
        self.axis(x,y-b/2-3,x,y+b/2+3)
        for cx,cy in corners((x,y),(px,py)):
            self.circle(cx,cy,dia/2)
            self.line(cx-4.5,cy,cx+4.5,cy,.28)
            self.line(cx,cy-4.5,cx,cy+4.5,.28)
        self.dim(x-a/2,x+a/2,y-b/2,172,fmt(a))
        self.dim(y-b/2,y+b/2,x+a/2,209,fmt(b),True)
        self.dim(u,u+px,y+py/2,278,fmt(px))
        self.dim(left,u,y+h/2,278,fmt(u-left),other=y+py/2)
        self.dim(v,v+py,u,33,fmt(py),True)
        self.dim(v+py,top+h,u,33,fmt(v-top),True,other=left)
        self.label(x-18,y-8,"Вырез")
        m,n = u+px,v+py
        length = hypot(199-m,258-n)
        self.leader((m+dia*(199-m)/2/length,n+dia*(258-n)/2/length),
                    199,258,226,f"4 отв. ⌀{fmt(dia)}","arrow")
        self.end()


def mounting(d, check, font=None):
    s = Sheet(d, "MC", font)
    x,y,u = 121,78,286
    w,h,t = d["panel_mm"]
    depth = d["case_mm"][2]
    tail = d["plug_mm"][2]
    s.box(x-w/2,y-h/2,w,h,.35)
    s.front(x,y,False)
    s.side(u,y,True)
    s.leader((x+w/2-6,y-12),206,54,228,"Панель")
    s.leader((u-depth-tail*.6,y-2.7),222,68,206,"XP1")
    cy = y-d["stud_pitch_mm"][1]/2
    s.circle(u-4,cy,12,.3)
    s.leader((u-4-12/sqrt(2),cy-12/sqrt(2)),263,22,247,"А","none",7)
    s.dim(u-depth-tail,u-t,y+d["plug_mm"][1]/2,147,fmt(check["behind_panel_mm"])+"*",
          other=y+h/2)
    s.detail()
    s.panel()
    wd,wi,wt = d["washer_mm"]
    scope = "входит" if d["fixings_included"] else "не входит"
    s.notes([f"В панели {fmt(w)}×{fmt(h)} выполнить вырез и четыре отверстия по разметке.",
             "Центр выреза совместить с центром прямоугольника отверстий.",
             f"Предельные отклонения размеров разметки ±{fmt(d['panel_tolerance_mm'])} мм.",
             "Монтировать спереди. Клавиши расположить внизу лицевой панели.",
             f"На каждую шпильку установить шайбу ⌀{fmt(wd)}×⌀{fmt(wi)}×{fmt(wt)} и гайку М4.",
             f"Выход шпильки за гайку не менее {fmt(d['min_stud_end_mm'])} мм.",
             f"Крепёж для установки в комплект поставки {scope}.",
             "* Размеры для справок."])
    return s


def assembly(d, check, font=None):
    s = Sheet(d, "SB", font)
    x,y,u,v = 130,91,314,189
    fw,fh,ft = d["flange_mm"]
    bw,bh,depth = d["case_mm"]
    sw,sh,tail = d["plug_mm"]
    px,py = d["stud_pitch_mm"]
    sx,sy = d["screw_pitch_mm"]
    length = d["stud_length_mm"]
    pos = check["positions"]
    s.front(x,y,True)
    s.side(u,y,False)
    s.dim(y-fh/2,y+fh/2,x-fw/2,36,fmt(fh),True)
    s.dim(y-py/2,y+py/2,x-px/2,51,fmt(py),True)
    s.dim(x-px/2,x+px/2,y+py/2,144,fmt(px))
    s.dim(x-fw/2,x+fw/2,y+fh/2,156,fmt(fw))
    # Position numbers correspond to the explicit composition, not circuit refs.
    s.leader((x+sx/2+1.65,y-sy/2),196,26,212,pos["screw"],size=5)
    s.leader((u-depth+7,y-bh/2+6),260,26,244,pos["case"],size=5)
    s.leader((u+ft/2,y-fh/2+5),344,26,360,pos["module"],size=5)
    s.dim(u-length,u,y+py/2,145,fmt(length))
    # Local view of a keyed plug, arrow length 12 mm, 6 mm head at 17°.
    s.start("connector-view")
    a,b = u-depth-tail-8,y
    s.line(a-12,b,a,b,.6)
    s.path([(a,b),(a-6,b-.9),(a-6,b+.9),(a,b)],.25,"black")
    s.label(a-6,b-7,"А",7)
    cx,cy = 369,y
    s.label(cx,cy-32,"А (2:1)",7)
    s.box(cx-sw,cy-sh,2*sw,2*sh,.7)
    s.path([(cx-4,cy-sh+3),(cx-4,cy-sh+6),(cx+4,cy-sh+6),(cx+4,cy-sh+3),
            (cx+sw-3,cy-sh+3),(cx+sw-3,cy+sh-3),(cx-sw+3,cy+sh-3),
            (cx-sw+3,cy-sh+3),(cx-4,cy-sh+3)],.7)
    for dx in (-9,-3,3,9):
        s.box(cx+dx-1,cy,2,2,.5)
    s.leader((cx,cy-sh+4),395,cy-22,410,"Ключ")
    s.leader((cx+8,cy+sh-1.5),391,cy+25,407,"XP1")
    s.end()
    s.start("top-view")
    s.box(x-fw/2,v-ft,fw,ft,.7)
    s.box(x-bw/2,v,bw,depth,.7)
    s.box(x-sw/2,v+depth,sw,tail,.7)
    s.line(x-sw/2,v+depth+3,x+sw/2,v+depth+3,.7)
    s.axis(x,v+depth-4,x,v+depth+tail+3)
    for cx in (x-px/2,x+px/2):
        s.data.append(f'<g transform="translate({cx} {v}) rotate(-90)">')
        s.stud(0,0)
        s.end()
    s.dim(v-ft,v+depth+tail,x+fw/2,209,fmt(check["overall_depth_mm"]),True,other=x+sw/2)
    s.leader((x-px/2-2,v+length*.7),64,220,28,"4 шпильки М4","arrow")
    s.end()
    s.notes(["Размеры для справок.",
             f"Модуль поз. {pos['module']} установить на корпус поз. {pos['case']} до прилегания фланца.",
             "Ключ разъёма XP1 расположить сверху, клавиши модуля снизу.",
             f"Затянуть четыре винта поз. {pos['screw']} равномерно, в перекрёстном порядке.",
             f"Длина зацепления резьбы не менее {fmt(d['min_engagement_mm'])} мм.",
             "Выступание головок винтов за лицевую поверхность не допускается.",
             "Проверить свободный ход клавиш и отсутствие перекоса модуля."])
    return s


def verify_pdf(path,code,data,kind):
    import pymupdf as fitz
    from pdfcheck import inspect, check_frame, read_version
    with fitz.open(path) as doc:
        require(len(doc)==1, "Нужен один лист А3")
        p = doc[0]
        problems = inspect(p,"A3")[2] + check_frame(p,"E3",electronic=True)
        require(not problems,", ".join(problems))
        require(read_version(p,"E3")==data["version"],"Сверь графу версии")
        text = " ".join(p.get_text().split())
        for token in (code,KINDS[kind][1],data["product"],"XP1","1:1"):
            require(token in text, f"В PDF нет надписи {token}")
        # Independently recover the mounting template from vector geometry in PDF.
        def exists(rect):
            return any(all(abs(a-b)<.04 for a,b in zip(found,rect)) for found in shapes)
        shapes = [[v*25.4/72 for v in drawing["rect"]] for drawing in p.get_drawings()]
        fw,fh,_ = data["flange_mm"]
        x,y = (121,78) if kind=="MC" else (130,91)
        require(exists((x-fw/2,y-fh/2,x+fw/2,y+fh/2)),"В PDF нарушен масштаб фланца")
        if kind=="MC":
            a,b = data["window_mm"]
            require(exists((121-a/2,211-b/2,121+a/2,211+b/2)),"Проверь вырез в PDF")
            r = data["hole_mm"]/2
            for x,y in corners((121,211),data["stud_pitch_mm"]):
                require(exists((x-r,y-r,x+r,y+r)),"В PDF не найдено крепёжное отверстие")


PANEL_FIELDS = ["Номер","X_mm","Y_mm","D_mm"]


def check_panel(raw, data, report):
    """Compare four measured positions against the actual datum chain on МЧ."""
    table = csv.reader(StringIO(raw.decode("utf-8-sig"), newline=""),strict=True)
    require(next(table,None)==PANEL_FIELDS,"Проверь заголовок таблицы разметки")
    rows = {}
    for row in table:
        require(len(row)==4 and row[0] in ("1","2","3","4"), "Проверь номер отверстия")
        index = int(row[0])
        require(index not in rows,"Повтор отверстия")
        xyz = tuple(float(value.replace(",",".")) for value in row[1:])
        require(all(isfinite(v) and v>0 for v in xyz),"Проверь размеры отверстия")
        rows[index] = xyz
    require(len(rows)==4,"Ожидаются четыре отверстия")
    tol = data["panel_tolerance_mm"]
    min_margin = float("inf")
    for n,(x,y) in enumerate(report["hole_centres_mm"],1):
        a,b,d = rows[n]
        dx = a-x if n in (1,3) else a-rows[n-1][0]-data["stud_pitch_mm"][0]
        dy = b-y if n in (1,2) else b-rows[n-2][1]-data["stud_pitch_mm"][1]
        require(max(abs(dx),abs(dy),abs(d-data["hole_mm"]))<=tol+1e-8,
                f"Отверстие {n}. Сверь привязку, шаг и диаметр")
        margin = (d-4)/2 - hypot(a-x,b-y)
        require(margin>0,f"Отверстие {n}. Шпилька М4 не проходит")
        min_margin = min(min_margin,margin)
    return dict(sha256=sha256(raw).hexdigest(), checked=len(rows),
                min_nominal_radial_margin_mm=round(min_margin,4))


def build(source, destination, check_only=False, panel=None, *, font_path=None, draft_osifont=False, print_svg=False):
    if not check_only and (destination.exists() or destination.is_symlink()):
        raise FileExistsError(f"Используй новый каталог. Уже есть {destination}")
    raw = source.read_bytes()
    data = json.loads(raw.decode("utf-8-sig"),object_pairs_hook=unique)
    report = validate(data)
    report["input_sha256"] = sha256(raw).hexdigest()
    if panel:
        report["panel_check"] = check_panel(panel.read_bytes(),data,report)
    report["limitations"] = ["Размеры и состав относятся к учебной модели.",
        "Проверена только геометрия шаблона и отклонения разметки панели.",
        "Перед выпуском требуются сверка допусков, прочности и комплектности крепежа, "
        "проверка доступа к XP1, спецификация и нормоконтроль."]
    if check_only:
        return report
    import pymupdf as fitz
    font_path, settings = print_settings(font_path, draft_osifont)
    font = Lettering(font_path)
    report.update(settings)
    drawings = {"MC":mounting(data,report,font),"SB":assembly(data,report,font)}
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        folder = Path(tmp)/"drawings"
        folder.mkdir()
        (folder/"controller.json").write_bytes(raw)
        for name,sheet in drawings.items():
            svg,pdf = folder/(name+".svg"),folder/(name+".pdf")
            sheet.write(svg)
            render_sheet(svg, pdf, font_path, print_svg)
            verify_pdf(pdf,sheet.code,data,name)
            with fitz.open(pdf) as doc:
                check_print(doc, font_path, settings)
        with (folder/"parts.csv").open("x",encoding="utf-8-sig",newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["Чертёж","Поз.","Составная часть","Кол."])
            for p in sorted(data["parts"],key=lambda p:p["position"]):
                writer.writerow([drawings["SB"].code,p["position"],p["type"],p["quantity"]])
        with (folder/"fixings.csv").open("x",encoding="utf-8-sig",newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["Чертёж","Крепёж","Кол.","В поставке"])
            wd,wi,wt = data["washer_mm"]
            nf,nt = data["nut_mm"]
            supply = "Да" if data["fixings_included"] else "Нет"
            writer.writerow([drawings["MC"].code,f"Гайка М4, S={fmt(nf)}, m={fmt(nt)}",4,supply])
            writer.writerow([drawings["MC"].code,f"Шайба ⌀{fmt(wd)}×⌀{fmt(wi)}×{fmt(wt)}",4,supply])
        with (folder/"panel.csv").open("x",encoding="utf-8-sig",newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(PANEL_FIELDS)
            for n,(x,y) in enumerate(report["hole_centres_mm"],1):
                writer.writerow([n,x,y,data["hole_mm"]])
        report["sha256"] = {p.name:sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir())}
        (folder/"checks.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        folder.rename(destination)
    return report


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("out",nargs="?",type=Path,help="Новый каталог результатов")
    cli.add_argument("--check-only", action="store_true",help="Проверить модель без экспорта")
    cli.add_argument("--panel",type=Path,help="Сверить координаты четырёх отверстий с CSV")
    print_arguments(cli)
    args = cli.parse_args()
    if args.check_only==bool(args.out):
        cli.error("Укажи новый каталог или --check-only")
    try:
        result = build(args.source,args.out,args.check_only,args.panel, font_path=args.font_path,
                       draft_osifont=args.draft_osifont, print_svg=args.print_svg)
    except (OSError,ValueError,TypeError,OverflowError,csv.Error,subprocess.SubprocessError) as err:
        cli.error(str(err))
    print("Координаты центров от левого нижнего угла панели, мм",result["hole_centres_mm"])
    print("Выход шпильки за гайку, мм",fmt(result["stud_end_mm"]))
    if args.panel:
        print("Сверены четыре отверстия по CSV",args.panel)
    if args.out:
        print("Учебные чертежи МЧ и СБ сохранены в",args.out)
