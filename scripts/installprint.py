"""Mounting and cable routing sheets. A3 print template for the verified panel profile."""
from math import ceil, cos, hypot, pi, sin, sqrt

from shopdata import dimension, number, require
from shopproof import WorkshopSheet, issue_book


def centre(value):
    return sum(value)/2


class Drawing(WorkshopSheet):
    def __init__(self,data,report,font,page):
        _,_,unit,self.f,self.p,self.r,self.c,_,self.parts,_=data
        self.v=report
        self.route=report["routing"]
        info=dict(unit,name=unit["product"],revision=unit["version"])
        super().__init__(info,font,"МЧ","Монтажный чертеж","1:1",page=page,total=2)
        self.profile()

    def profile(self):
        p,r=self.p,self.r
        require([v[0] for v in p["size"][:2]]==[150,108] and p["centre"]==[75,54],
                "Лист МЧ рассчитан на панель 150×108 с установкой по центру")
        require(all(v[1]==self.d["panel_tolerance_mm"] for v in p["window"].values()) and
                all(h[k][1]==self.d["panel_tolerance_mm"] for h in p["holes"] for k in ("x","y","diameter")),
                "Для этой формы задай одинаковые отклонения разметки или выпусти размеры индивидуально")
        require(320<=p["drop"][0]<=352 and 201<=p["rear_wall"][0]<=220 and
                34<=r["radius"][0]<=46 and 170<=self.route["nominal_mm"][0]<=192 and
                90<=p["guides"][0][0]<=120 and 220<=p["guides"][1][0]<=245,
                "Трассу нужно разместить за границами учебного шаблона второго листа")
        require(all(self.route["nominal_mm"][i]>=38 for i in (1,2)) and
                all(38<=self.parts[v["pos"]]["part"]["envelope_mm"][0]<=48 for v in self.c["ports"].values()),
                "Проверь место для выносок у вводов")
        require(self.d["flange_mm"][2]<=5.4 and self.d["panel_mm"][2]<=2.6,
                "Проверь габариты местного вида А")
        require([e["opposite"] for e in r["ends"]]==["XS5","XP4"],"Сверь обозначения концов с текстом чертежа")
        require(self.f["stud_thread"]=="М4×0,7-6g",
                "Изменилось исполнение шпильки")
        require(self.p["sensor_face"][0]<=52 and self.p["sensor_face"][0]>=36,"Место под условное изображение датчика")

    def arc(self,x,y,r,start,end,w=.7):
        """Actual circular arcs in SVG. Ink checks probe the corresponding short chords."""
        def pt(angle):
            return x+r*cos(angle),y+r*sin(angle)
        (a,b),(u,v)=pt(start),pt(end)
        self.data.append(f'<path d="M {a} {b} A {r} {r} 0 0 1 {u} {v}" fill="none" stroke-width="{w}"/>')
        for i in range(32):
            self.edges.append((*pt(start+(end-start)*i/32),*pt(start+(end-start)*(i+1)/32),w))

    def rounded(self,x,y,w,h,r):
        for a,b,c,d in ((x+r,y,x+w-r,y),(x+w,y+r,x+w,y+h-r),(x+w-r,y+h,x+r,y+h),(x,y+h-r,x,y+r)):
            self.line(a,b,c,d,.7)
        for i,(u,v) in enumerate(((x+w-r,y+h-r),(x+r,y+h-r),(x+r,y+r),(x+w-r,y+r))):
            self.arc(u,v,r,i*pi/2,(i+1)*pi/2)

    def grid_table(self,x,y,col,values,row=8):
        xs=[x]
        for width in col:
            xs.append(xs[-1]+width)
        self.box(x,y,sum(col),row*len(values),.6)
        for u in xs[1:-1]:
            self.line(u,y,u,y+row*len(values),.6)
        for i,rec in enumerate(values):
            require(len(rec)==len(col),"Проверь данные таблицы")
            if i:
                self.line(x,y+i*row,x+sum(col),y+i*row,.6 if i==1 else .27)
            for cell,left,right in zip(rec,xs,xs[1:]):
                self.cell((left+right)/2,y+(i+.5)*row,str(cell),right-left-2)

    def note_lines(self,x,y,lines,width=176,spacing=7.5):
        for i,line in enumerate(lines):
            left,_,right,_=self.font.bounds(line,3.5)
            require(right-left<width,"Укороти требование "+line)
            indent=(len(line)-len(line.lstrip()))*1.65
            self.label(x+indent,y+i*spacing,line.lstrip(),3.5,0,"start")


class Mount(Drawing):
    def __init__(self,data,report,font):
        super().__init__(data,report,font,1)
        self.installed()
        self.fastener()
        self.cutout()
        self.schedule()

    def installed(self):
        d,p=self.d,self.p
        x,y,u=116,78,269
        w,h,t=d["panel_mm"]
        fh,ft=d["flange_mm"][1:]
        bh,depth=d["case_mm"][1:]
        sh,tail=d["plug_mm"][1:]
        self.start("installed")
        self.box(x-w/2,y-h/2,w,h,.35)
        self.front(x,y,False)
        self.leader((x+w/2-5,95),195,115,213,p["code"])
        self.leader((x+50,y-35),196,33,212,"1",size=5)
        self.end()
        self.start("left-view")
        # Only the visible part of each contour is drawn outside the panel edge.
        self.box(u-t,y-h/2,t,h,.35)
        self.box(u,y-fh/2,ft,fh,.7)
        self.box(u-depth,y-bh/2,depth-t,bh,.7)
        self.box(u-depth-tail,y-sh/2,tail,sh,.7)
        self.line(u-depth-3,y-sh/2,u-depth-3,y+sh/2,.7)
        self.axis(u-depth-tail-3,y,u-depth+4,y)
        self.leader((u-depth-tail*.6,y-2.7),210,63,196,"XP1")
        for sign in (-1,1):
            cy=y+sign*d["stud_pitch_mm"][1]/2
            self.fixing(u,cy,1,False)
        cy=y-d["stud_pitch_mm"][1]/2
        self.circle(u-6,cy,10,.3)
        self.leader((u-6-10/sqrt(2),cy-10/sqrt(2)),243,27,227,"А","none",7)
        self.dim(u-depth-tail,u,y+sh/2,127,number(depth+tail)+"*",other=y+fh/2)
        self.end()

    def fixing(self,x,y,k,detail):
        d=self.d
        u=x-d["panel_mm"][2]*k
        wd,wi,wt=d["washer_mm"]
        nf,nt=d["nut_mm"]
        a,b=u-wt*k,u-(wt+nt)*k
        tip=x-d["stud_length_mm"]*k
        self.box(a,y-wd*k/2,u-a,wd*k,.7)
        r=nf*k/sqrt(3)
        self.path([(a,y-r+.35*k),(a-.3*k,y-r),(b+.3*k,y-r),(b,y-r+.35*k),
                   (b,y+r-.35*k),(b+.3*k,y+r),(a-.3*k,y+r),(a,y+r-.35*k),(a,y-r+.35*k)],.7)
        for factor in (-.5,.5):
            self.line(a,y+factor*r,b,y+factor*r,.5)
        self.path([(b,y-2*k),(tip+.45*k,y-2*k),(tip,y-1.55*k),(tip,y+1.55*k),
                   (tip+.45*k,y+2*k),(b,y+2*k)],.7)
        for sign in (-1,1):
            self.line(tip+.1*k,y+sign*1.6*k,b,y+sign*1.6*k,.28)
        self.axis(tip-4,y,x+2,y)
        if detail:
            self.leader(((a+b)/2,y-14),319,32,305,"3",size=5)
            self.leader(((a+u)/2,y-17),345,32,331,"2",size=5)
            self.leader((tip+7,y-10),301,48,279,"М4×0,7","arrow")
            self.leader(((x+u)/2,y+22),348,130,319,self.p["code"])
            self.leader((x+10,y+8),392,117,409,"1",size=5)

    def fastener(self):
        self.start("fastener-A")
        x,y,k=366,75,5
        fl=self.d["flange_mm"]
        dh=(fl[1]-self.d["stud_pitch_mm"][1])*k/2
        th=self.d["panel_mm"][2]*k
        self.label(361,17,"А (5:1)",7)
        self.path([(x,y+34),(x,y-dh),(x+fl[2]*k,y-dh),(x+fl[2]*k,y+34)],.7)
        self.line(x-th,y-46,x-th,y+34,.35)
        self.line(x,y-46,x,y-dh,.35)
        for yy,width in ((y-46,th),(y+34,th+fl[2]*k)):
            self.data.append(f'<path d="M {x-th} {yy} q {width*.25} -2.5 {width*.5} 0 t {width*.5} 0" stroke-width=".32"/>')
        self.fixing(x,y,k,True)
        self.end()

    def cutout(self):
        d,p=self.d,self.p
        self.start("panel-marking")
        left,bot=49,261
        w,h,_=d["panel_mm"]
        self.label(124,144,"Подготовка панели. Вид спереди",5)
        self.box(left,bot-h,w,h,.35)
        row=p["window"]
        a,b,c,e,r=[row[k][0] for k in ("left","bottom","width","height","corner")]
        l,t=left+a,bot-b-e
        self.rounded(l,t,c,e,r)
        centres=[]
        for hole in p["holes"]:
            x,y=left+hole["x"][0],bot-hole["y"][0]
            self.circle(x,y,hole["diameter"][0]/2)
            self.line(x-4.1,y,x+4.1,y,.26)
            self.line(x,y-4.1,x,y+4.1,.26)
            centres.append((x,y))
        # Direct ordinate dimensions from two datums, independent of the pitch chain.
        for i,k in ((0,37),(2,27)):
            x,y=centres[i]
            self.dim(y,bot,x,k,number(bot-y),True,other=left)
        for i,k in ((0,272),(1,283)):
            x,y=centres[i]
            self.dim(left,x,bot,k,number(x-left),other=y)
        self.dim(l,l+c,t,165,number(c))
        self.dim(t,t+e,l+c,190,number(e),True)
        self.dim(left,l,t+e,252,number(a),other=t+e)
        self.dim(t+e,bot,l,60,number(b),True,other=left)
        self.leader((l+r-r/sqrt(2),t+r-r/sqrt(2)),103,201,125,"4 R"+number(r),"arrow")
        self.label(126,218,"Вырез")
        x,y=centres[1]
        alpha=d["hole_mm"]/2/hypot(203-x,249-y)
        self.leader((x+alpha*(203-x),y+alpha*(249-y)),203,249,226,
                    "4 отв. ⌀"+number(d["hole_mm"]),"arrow")
        self.end()

    def schedule(self):
        self.start("schedule")
        rows=[("Поз.","Обозначение","Наименование","Кол.","Примечание")]
        for item in self.v["items"]:
            rows.append((item["pos"],item["code"],item["label"],item["count"],
                         "" if item["included"] else "Не поставляется"))
        self.grid_table(225,139,(12,47,72,13,41),rows,8.5)
        d,p=self.d,self.p
        width,height,thick=map(dimension,p["size"])
        rx,ry=[dimension([n,t]) for n,t in zip(p["centre"],self.f["registration"])]
        self.note_lines(231,196,[
            f"1. Размеры панели {width} × {height} мм. Толщина {thick} мм.",
            f"2. Предельные отклонения разметки ±{number(d['panel_tolerance_mm'])} мм.",
            f"3. Центр фланца от левой кромки {rx} мм, от нижней {ry} мм.",
            f"4. Клавиши снизу. Выход шпильки за гайку не менее {number(d['min_stud_end_mm'])} мм.",
            f"5. Кабель проложить по листу 2. Гайки затянуть по {d['designation']}ИМ.",
            "* Размер для справок."],spacing=7)
        self.end()


def bounded(pair):
    return number(-ceil(-pair[0]*10-1e-8)/10)+" … "+number(ceil(pair[1]*10-1e-8)/10)


class Route(Drawing):
    def __init__(self,data,report,font):
        super().__init__(data,report,font,2)
        self.tray()
        self.access()
        self.clearances()

    def tray(self):
        self.start("route")
        d,p,r=self.d,self.p,self.r
        x,y=166,68
        k=.5
        a,b=p["guides"]
        back=x-k*p["rear_wall"][0]
        yu,yl=y,y+k*p["drop"][0]
        z=self.route["nominal_mm"][0]
        xs=x-z*k
        radius=k*r["radius"][0]
        wire=k*sum(self.route["diameter_mm"])/4
        xt=xs+radius
        self.label(146,15,"Прокладка кабеля (1:2)",5)
        for u in (x,back):
            self.line(u,y-30,u,yl+17,.35)
            self.line(u-1,y-30,u-1,yl+17,.35)
            self.line(u-1,y-30,u,y-30)
            self.line(u-1,yl+17,u,yl+17)
        self.label(back-5,yl-20,"Стенка",3.5,-90)
        self.label(x+6,y+58,p["code"],3.5,-90)
        entries=[x-k*centre(v) for v in self.route["exit_planes_mm"]]
        for i,cy in enumerate((yu,yl)):
            end=r["ends"][i]
            ref=end["opposite"]
            length,height=self.parts[self.c["ports"][ref]["pos"]]["part"]["envelope_mm"]
            u=entries[i]
            w,h=k*length,k*height
            if not i:
                depth=k*d["case_mm"][2]
                fh=k*d["flange_mm"][1]
                self.box(x,cy-fh/2,d["flange_mm"][2]*k,fh,.7)
                self.box(x-depth,cy-k*d["case_mm"][1]/2,depth-1,k*d["case_mm"][1],.7)
            else:
                depth=k*(p["sensor_face"][0]-13)
                self.box(x-depth,cy-11,depth-1,22,.35)
            self.box(u,cy-h/2,w,h,.7)
            self.line(u+3,cy-h/2,u+3,cy+h/2,.7)
            self.box(u+w,cy-3,x-depth-u-w,6,.35 if i else .7)
            self.axis(u-2,cy,x+9,cy)
            self.leader((u+w*.6,cy-3),u+w*.38,cy-16,u+w*.38-17,ref)
            if not i:
                self.leader((x-depth+10,cy+6),x-15,cy+25,x-26,"1",size=5)
            else:
                self.leader((x-depth+5,cy-6),x-15,cy-23,x-41,p["sensor"])
        # Parallel outlines at true outside diameter, tangent to two quarter circles.
        for side in (-1,1):
            rr=radius+side*wire
            self.line(xt,y-side*wire,entries[0],y-side*wire,.7)
            self.arc(xt,y+radius,rr,pi,1.5*pi)
            self.arc(xt,yl-radius,rr,pi/2,pi)
            self.line(xt,yl+side*wire,entries[1],yl+side*wire,.7)
        start=y+radius
        for guide in (a,b):
            cy=y+k*guide[0]
            cut=k*r["guide_length"]/2
            for sign in (-1,1):
                self.line(xs+sign*wire,start,xs+sign*wire,cy-cut,.7)
            self.box(xs-k*r["guide_rear"],cy-cut,k*(r["guide_front"]+r["guide_rear"]),2*cut,.7)
            for sign in (-1,1):
                self.line(xs+sign*(wire+.8),cy-cut,xs+sign*(wire+.8),cy+cut,.35)
            start=cy+cut
        for sign in (-1,1):
            self.line(xs+sign*wire,start,xs+sign*wire,yl-radius,.7)
        self.axis(xs,y+radius-3,xs,yl-radius+3)
        self.dim(y,yl,x+5,199,dimension(p["drop"]),True)
        self.dim(y,y+k*a[0],xt,44,dimension(a),True,other=xs)
        self.dim(y,y+k*b[0],xt,30,dimension(b),True,other=xs)
        self.dim(back,x,y-30,29,dimension(p["rear_wall"]))
        self.dim(xs,x,yl-radius+3,270,"Z*",other=yl+17)
        self.leader((xs+wire*.4,150),92,143,105,"4",size=5)
        self.leader((xs+2.9,y+k*a[0]),98,108,109,"5",size=5)
        self.leader((xs+2.9,y+k*b[0]),98,178,109,"5",size=5)
        theta=pi*.75
        self.leader((xt+radius*cos(theta),y+radius-radius*sin(theta)),
                    109,93,136,"2 R"+dimension(r["radius"]),"arrow")
        self.leader((x-29+13/sqrt(2),y-13/sqrt(2)),x-14,41,x-3,"Б","none",5)
        self.circle(x-29,y,13,.3)
        self.end()

    def access(self):
        self.start("plug-release")
        x,y=349,118
        d,r=self.d,self.r
        end=r["ends"][0]
        ref=end["opposite"]
        self.label(313,77,"Б (1:1)",5)
        l,h=self.parts[self.c["ports"][ref]["pos"]]["part"]["envelope_mm"]
        u=x-centre(self.route["exit_planes_mm"][0])
        F=x-d["case_mm"][2]
        stroke=end["withdrawal"]
        self.box(F,y-d["case_mm"][1]/2,x-F-d["panel_mm"][2],d["case_mm"][1],.7)
        self.box(x-d["panel_mm"][2],y-31,d["panel_mm"][2],62,.35)
        self.box(x,y-26,d["flange_mm"][2],52,.7)
        self.box(u+l,y-6,F-u-l,12,.7)
        self.box(u,y-h/2,l,h,.7)
        self.line(u+5,y-h/2,u+5,y+h/2,.7)
        # Withdrawn position of the same housing in thin chain double-dash.
        m=u-stroke
        self.path([(u,y-h/2),(m,y-h/2),(m,y+h/2),(u,y+h/2)],.35,dash="6 1.5 1 1.5 1 1.5")
        self.path([(m+l,y-h/2),(m+l,y+h/2)],.35,dash="6 1.5 1 1.5 1 1.5")
        rad=sum(self.route["diameter_mm"])/4
        for side in (-1,1):
            self.line(u-38,y+side*rad,u,y+side*rad,.7)
        self.axis(u-41,y,F+6,y)
        self.leader((u+10,y-7),u+16,94,u+33,ref)
        self.leader((centre((u+l,F)),y-3),F+6,91,F+24,"XP1")
        self.dim(m,u,y+h/2,146,number(stroke))
        self.line(u-22,y+17,u-36,y+17,.7)
        self.arrow(u-36,y+17,u-22,y+17)
        self.label(u-29,y+12,"Снятие")
        self.leader((x+1,y+15),371,141,394,"1",size=5)
        self.leader((x-1,y-19),371,99,402,self.p["code"])
        self.leader((F+11,y+10),F+1,148,F-22,"Корпус")
        self.end()

    def clearances(self):
        self.start("service-data")
        p,r=self.p,self.r
        rows=[("Положение","Ход, мм","Z*, мм","Глубина, мм, мин.")]
        names=["Установлено"]+["Снятие "+e["opposite"] for e in r["ends"]]
        for i,rec in enumerate(self.route["phases"]):
            rows.append((names[i],number(r["ends"][i-1]["withdrawal"]) if i else "—",
                         bounded(rec["spine_mm"]),number(ceil(rec["min_wall_mm"]*10-1e-8)/10)))
        self.label(317,17,"Пространство для установки и обслуживания",5)
        self.grid_table(225,26,(49,28,51,55),rows,9)
        s=[number(e["min_straight"]) for e in r["ends"]]
        lo,hi=map(number,p["guide_adjustment"])
        tangents=([f"8. От вводов XS5 и XP4 до дуг оставить прямые участки не менее {s[0]} мм.",
                   "    Радиусы заданы по оси кабеля."] if s[0]==s[1] else
                  ["8. От вводов XS5 и XP4 до начала дуг оставить прямые участки не менее",
                   f"    {s[0]} и {s[1]} мм соответственно. Радиусы заданы по оси кабеля."])
        self.note_lines(225,165,[
            f"6. Вилку XP4 соединить с XS1 датчика {p['sensor']}, розетку XS5 с XP1 прибора.",
            "7. Ключи совместить до стыковки. Не передавать на контакты усилие от кабеля.",
            *tangents,
            f"9. Скобы установить на прямом участке. Регулировка от {lo} до {hi} мм",
            "    по глубине. Затянуть после выверки без натяга и пережатия оболочки.",
            f"10. Между осями XP1 и XS1 по ширине щита допускается смещение до",
            f"      {number(p['lateral_offset_max'])} мм. Зазор до посторонних предметов не менее {number(r['min_gap'])} мм.",
            "11. Для разъединения снять обе скобы. Разъёмы снимать по одному вдоль",
            "      оси за корпус. Выходы кабеля и радиусы изгиба сохранить.",
            "12. Глубину и положение оси Z отсчитывать от лицевой плоскости панели.",
            "* Размеры для справок."],width=182,spacing=8.1)
        self.end()


def draw(folder,data,report,font_path,draft_osifont,print_svg):
    def sheets(font):
        return [Mount(data,report,font),Route(data,report,font)]
    return issue_book(folder,"MC",sheets,font_path,draft_osifont,print_svg)
