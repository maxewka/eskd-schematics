"""One-sheet A3 assembly views for the small loom and straight cable profiles."""
from math import hypot, sqrt
from shopdata import dimension, number, require
from shopproof import WorkshopSheet
from wiring import endpoint

TABLE=(33,64,80,113,146,170,215)
TITLE="Сборочный чертеж"


def connections(d,parts):
    """Table on the drawing per 2.414-75, §16. No cut per core or invented wire position."""
    rows=[]
    for wire in sorted(d["wires"],key=lambda w:w["no"]):
        if d["kind"]=="Жгут":
            pos,length=str(wire["pos"]),dimension(wire["blank"])
            note=wire["color"]
        else:
            pos=length=""
            note="Жила "+wire["core"]+", "+wire["color"]
        rows.append((wire["mark"],pos,wire["a"],wire["b"],length,note))
    if d["cable"]:
        colors=parts[d["cable"]["pos"]]["part"]["colors"]
        for core,ends in d["cable"]["spares"].items():
            a,b=["поз. "+str(ends[ref]) for ref in d["layout"]]
            rows.append((core,"",a,b,"","Резерв, "+colors[core]))
    return rows


def requirements(d):
    is_loom=d["kind"]=="Жгут"
    ports=d["ports"]
    lines=[]
    strips={dimension(p["strip"]) for p in ports.values()}
    require(len(strips)==1,"Для разных длин зачистки нужен индивидуальный лист")
    if is_loom:
        if len(ports)==3:
            lines.append("Участки измерять по оси от торцов вводов до развилки.")
        lines.append("В таблице приведены длины заготовок проводов.")
    else:
        cable=d["cable"]
        lines.append(f'Длина заготовки кабеля поз. {cable["pos"]} равна {dimension(cable["blank"])} мм.')
        if len({dimension(j) for j in cable["jackets"].values()})!=1:
            for ref,length in cable["jackets"].items():
                lines.append(f"Снять оболочку у {ref} на {dimension(length)} мм.")
    if is_loom:
        lines.append("Зачистить концы проводов на "+next(iter(strips))+" мм.")
    elif len({dimension(j) for j in d["cable"]["jackets"].values()})!=1:
        lines.append("Зачистить концы рабочих жил на "+next(iter(strips))+" мм.")
    else:
        lines.append("Размеры разделки указаны для обоих концов кабеля.")
    groups={}
    for ref,port in ports.items():
        groups.setdefault(port["contact"],[]).append(ref)
    lines.append("Опрессовать контакты "+", ".join("поз. "+str(pos)+" у "+", ".join(refs)
                  for pos,refs in groups.items())+".")
    for op in d["wrap"]:
        lines.append(f'Лента поз. {op["pos"]}. '+op["where"])
    if not is_loom:
        for ref,action in cable["shield"].items():
            pos=action["pos"]
            if action["action"]=="корпус":
                lines.append(f"Экран у {ref} соединить с корпусом зажимом поз. {pos}.")
            else:
                lines.append(f"Экран у {ref} изолировать деталью поз. {pos}.")
        for core,ends in cable["spares"].items():
            if len(set(ends.values()))==1:
                pos=next(iter(ends.values()))
                lines.append(f"Жилу {core} не зачищать. Оба конца изолировать деталями поз. {pos}.")
            else:
                pairs=", ".join(f"у {r} деталью поз. {v}" for r,v in ends.items())
                lines.append(f"Жилу {core} не зачищать. Изолировать {pairs}.")
    free=[ref+":"+x for ref,p in ports.items() for x in p["spare_pins"]]
    if free:
        lines.append("Места "+", ".join(free)+" оставить свободными.")
    lines.append("Проверить присоединения и отсутствие непредусмотренных связей.")
    return lines


class Assembly(WorkshopSheet):
    def __init__(self,d,parts,font):
        super().__init__(d,font,"СБ",TITLE,"1:2",number(d["mass_g"])+" г")
        self.parts=parts
        self.loom=d["kind"]=="Жгут"
        self.order=d["layout"]
        self.ends={}
        self.main_paths=[]
        self.table_rows=connections(d,parts)
        self.notes_text=requirements(d)
        self.mount()
        self.orientation()
        self.table()
        self.instructions()

    def verify_ink(self,page):
        result=super().verify_ink(page)
        result["paths"]=self.main_paths
        return result

    def body(self,ref,x,y,side):
        port=self.d["ports"][ref]
        length,height=[a/2 for a in self.parts[port["pos"]]["part"]["envelope_mm"]]
        require(10<=length<=28 and 7<=height<=20 and 28<x+side*(length+19)<407,
                ref+". Габариты корпуса и выноска вне полей учебной развёртки")
        self.start("housing-"+ref)
        self.box(min(x,x+side*length),y-height/2,length,height,.7)
        self.cell(x+side*length/2,y,ref,length-3)
        elbow=x+side*(length+6)
        self.leader((x+side*(length-1.6),y-height/2+1.6),elbow,y-17,elbow+side*13,
                    str(port["pos"]),size=5)
        marks=[]
        for wire in self.d["wires"]:
            if ref in (endpoint(wire["a"])[0],endpoint(wire["b"])[0]):
                marks.append(wire["mark"])
        if self.d["cable"]:
            marks.extend(self.d["cable"]["spares"])
        txt=", ".join(marks)
        self.cell(x-side*16,y+6.8,txt,28)
        self.end()
        self.ends[ref]=(x,y)

    def trunk(self,points,length):
        measured=2*sum(hypot(a-x,b-y) for (a,b),(x,y) in zip(points,points[1:]))
        require(abs(measured-length[0])<0.0001,"Длина по оси развёртки не соответствует участку")
        if self.loom:
            self.path(points,.9)
        self.main_paths.append(dict(points=points,mm=round(measured,5)))

    def mount(self):
        self.start("assembly")
        edges={frozenset((e["a"],e["b"])):e["length"] for e in self.d["segments"]}
        if len(self.order)==2:
            a,b=self.order
            length=edges[frozenset((a,b))]
            width=length[0]/2
            require(95<=width<=276,"Участок за пределами масштаба 1:2 на этом листе")
            x=217.5-width/2
            y=58 if not self.loom else 75
            self.body(a,x,y,-1)
            self.body(b,x+width,y,1)
            self.trunk([(x,y),(x+width,y)],length)
            self.dim(x,x+width,y-5,26,dimension(length))
            if not self.loom:
                pos=self.d["cable"]["pos"]
                stock=self.parts[pos]["part"]
                h=stock["diameter"]/2
                require(2.4<=h<=7,"Диаметр не подходит для упрощённого изображения экрана")
                self.line(x,y-h/2,x+width,y-h/2,.7)
                self.line(x,y+h/2,x+width,y+h/2,.7)
                if stock["shielded"]:
                    for edge,sign in ((x,1),(x+width,-1)):
                        for j in range(4):
                            start=edge+sign*j*h
                            for side in (-1,1):
                                self.line(start,y+side*h/2,start+sign*h,y-side*h/2,.32)
                self.leader((200,y-h/2),216,y-15,230,str(pos),"arrow",5)
        else:
            require(self.loom and len(self.order)==3,
                    "Лист поддерживает до трёх разъёмов. Выполни проверку с --check-only")
            junctions={v for key in edges for v in key if v not in self.order}
            require(len(junctions)==1,"На этом листе нужна одна развилка")
            branch=next(iter(junctions))
            a,b,c=self.order
            lengths=[edges[frozenset((branch,ref))] for ref in self.order]
            l1,l2,l3=[d[0]/2 for d in lengths]
            dy=35
            diag=dy*sqrt(2)
            require(l1>=74 and min(l2,l3)>=diag+32,"Короткую ветвь нужно разместить вручную")
            total=l1+max(l2,l3)-diag+dy
            x=217.5-total/2
            y=76
            node=(x+l1,y)
            self.body(a,x,y,-1)
            self.trunk([(x,y),node],lengths[0])
            self.dim(x,node[0],y-5,y-30,dimension(lengths[0]),other=y-1)
            self.cell(node[0]-8,y+6,branch,12)
            for ref,length,k in ((b,lengths[1],-1),(c,lengths[2],1)):
                ey=y+k*dy
                ex=node[0]+dy+length[0]/2-diag
                self.trunk([node,(node[0]+dy,ey),(ex,ey)],length)
                self.body(ref,ex,ey,1)
                self.cell((node[0]+dy+ex)/2,ey-5.5,dimension(length),ex-node[0]-dy-3)
        self.end()

    def orientation(self):
        self.start("orientation")
        y=157 if self.loom else 111
        self.label(217.5,y-28,"Расположение контактов со стороны монтажа",5)
        positions=(123,312) if len(self.order)==2 else (86,217.5,349)
        for x,ref in zip(positions,self.order):
            port=self.d["ports"][ref]
            grid=port["view"]
            nx,ny=len(grid[0]),len(grid)
            require(nx<=5 and ny<=2,"Вид разъёма выходит за сетку 5×2")
            self.start("pins-"+ref)
            width,height=nx*14+4,ny*12+4
            self.cell(x-width/2-20,y,ref,26,(5,3.5))
            # The housing outline includes a key, transformed with the pin grid.
            rect=[(-width/2,-height/2),(width/2,-height/2),(width/2,height/2),(-width/2,height/2)]
            outline=[]
            for j,(a,b) in enumerate(rect):
                u,v=rect[(j+1)%4]
                outline.append((x+a,y+b))
                if ("верх","справа","низ","слева")[j]==port["key"]:
                    dx,dy=(u-a)/hypot(u-a,v-b),(v-b)/hypot(u-a,v-b)
                    for t,z in ((-3,0),(-3,3),(3,3),(3,0)):
                        outline.append((x+(a+u)/2+t*dx+z*dy,y+(b+v)/2+t*dy-z*dx))
            self.path(outline+outline[:1],.7)
            for j,row in enumerate(grid):
                for i,pin in enumerate(row):
                    a=x+14*(i-(nx-1)/2)
                    b=y+12*(j-(ny-1)/2)
                    self.circle(a,b,4.4,.4)
                    self.cell(a,b,pin,6.6)
            self.end()
        self.end()

    def strip_detail(self):
        cable=self.d["cable"]
        cuts={dimension(j) for j in cable["jackets"].values()}
        if len(cuts)>1:
            return
        self.start("strip")
        self.label(124,147,"Разделка рабочей жилы до опрессовки (4:1)",3.5)
        strip=self.d["ports"][self.order[0]]["strip"]
        lead=cable["jackets"][self.order[0]]
        length,tip=lead[0]*4,strip[0]*4
        require(40<=length<=122 and 4<=tip<=length-18,
                "Для этих размеров разделки нужен отдельный выносной элемент")
        stock=self.parts[cable["pos"]]["part"]
        h=stock["core_diameter"]*2
        require(1<=h<=7,"Изоляция жилы не помещается на местном изображении")
        x=126-length/2
        y=185
        self.path([(x-14,y-10),(x,y-10),(x,y+10),(x-14,y+10)],.7)
        self.path([(x-14,y-10),(x-14,y-3),(x-16,y-1),(x-12,y+1),(x-14,y+3),(x-14,y+10)],.32)
        self.path([(x,y-h),(x+length-tip,y-h),(x+length-tip,y+h),(x,y+h)],.7)
        self.line(x+length-tip,y,x+length,y,.9)
        self.dim(x,x+length,y-10,158,next(iter(cuts)),other=y)
        self.dim(x+length-tip,x+length,y-h,171,dimension(strip),other=y)
        self.end()

    def table(self):
        if not self.loom:
            self.strip_detail()
        self.start("connections")
        height=11
        y=278-height*len(self.table_rows)-12
        require(y>=(196 if self.loom else 207),"Таблица не помещается на одном листе")
        x=TABLE
        self.label((x[0]+x[-1])/2,y-8,"Таблица присоединений",5)
        self.box(x[0],y,x[-1]-x[0],278-y,.7)
        self.line(x[0],y+12,x[-1],y+12,.7)
        for k,pos in enumerate(x[1:-1],1):
            self.line(pos,y+(12 if k==3 else 0),pos,278,.35)
        for a,b,t in ((0,1,"Проводник"),(1,2,"Поз."),(2,4,"Присоединения"),(4,5,"Длина"),(5,6,"Примечание")):
            self.cell((x[a]+x[b])/2,y+6,t,x[b]-x[a]-3)
        for i,row in enumerate(self.table_rows):
            top=y+12+i*height
            if i:
                self.line(x[0],top,x[-1],top,.3)
            for a,b,val in zip(x,x[1:],row):
                self.cell((a+b)/2,top+height/2,val,b-a-3)
        self.end()

    def instructions(self):
        self.start("requirements")
        lines=[]
        for i,line in enumerate(self.notes_text,1):
            values=self.font.wrap(line,164,3.5)
            lines.extend((j,f"{i}. {v}" if j==0 else v) for j,v in enumerate(values))
        y=224-(len(lines)-1)*7.2
        require(y>=(180 if self.loom else 143),"Технические требования выходят за поле")
        for j,t in lines:
            self.label(244 if j else 237,y,t,3.5,0,"start")
            y+=7.2
        self.end()
