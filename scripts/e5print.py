"""One external cable. Four mating-face views and one independently traced contact schedule."""
from math import cos,pi,sin

from shopdata import dimension, number, require
from shopproof import WorkshopSheet, issue_sheet


class External(WorkshopSheet):
    def __init__(self,data,v,font):
        _,_,d,_,p,r,c,_,parts,_,e=data
        info=dict(name=d["product"],designation=d["designation"],organization=d["organization"],
                  revision=e["revision"])
        super().__init__(info,font,"Э5","подключения",None)
        require(v["ok"] and self.code==v["designation"],"Проверь назначение схемы и сверку")
        self.start("mating")
        self.label(217,15,"Виды со стороны сочленения",5)
        for i,x in enumerate((69,365)):
            end,term=r["ends"][i],e["terminals"][i]
            ref=end["opposite"]
            part=parts[c["ports"][ref]["pos"]]
            self.equipment(x,term,end,i,part["part"]["key"])
            self.cell(x,31,(d["product"],"Датчик")[i],80,(5,3.5))
            self.cell(x,109,(d["designation"],p["sensor"])[i],80)
            m=(147,287)[i]
            self.cell(m,38,"К "+term["reference"],40)
            self.cell(m,49,ref,33,(5,3.5))
            self.face(m,71,part["part"],i==1,True)
            self.cell(m,94,("Розетка ","Вилка ")[i]+part["code"],50)
        self.end()
        self.start("cable")
        self.cell(217,31,c["name"],148,(5,3.5))
        self.cell(217,42,e["cable"],92)
        stock=e["stock"]
        cross=number(stock["section"])
        self.cell(217,54,f'{stock["code"]} 4×{cross} мм²',86)
        key_left,key_right=[parts[c["ports"][end["opposite"]]["pos"]]["part"]["key"] for end in r["ends"]]
        self.single(len(v["lines"]),key_left,key_right)
        self.cell(217,87,"Три линии в общем экране",82)
        self.cell(217,96,"Между вводами "+dimension(c["segments"][0]["length"])+" мм",82)
        self.cell(217,110,"Выступ указывает ключ. Маркировка изделий дана в кавычках",189)
        self.end()
        self.start("connections")
        self.schedule(v,e)
        self.end()
        self.start("conditions")
        self.instructions(e)
        self.end()

    def equipment(self,x,term,end,i,mate_key):
        # The connector and the device are both simplified external outlines.
        if not i:
            self.box(x-38,41,76,60,.7)
            for dx in (-32,32):
                for dy in (-24,24):
                    self.circle(x+dx,71+dy,1.35,.35)
            self.box(x-28,46,56,50,.35)
        else:
            outline=[(-33,-30),(33,-30),(38,-25),(38,25),(33,30),(-33,30),(-38,25),(-38,-25),(-33,-30)]
            self.path([(x+u,71+v) for u,v in outline],.7)
            for dx in (-31,31):
                self.circle(x+dx,48,1.35,.35)
                self.circle(x+dx,94,1.35,.35)
        self.cell(x,51,term["reference"]+" «"+term["mark"]+"»",49)
        self.face(x,71,end,term["contact"]=="штырь",False)
        self.cell(x,91,term["part"],45)
        # Discrete pin and socket of the mating pair. The two gaps remain visible.
        u,v=(87,129) if not i else (305,347)
        mid=(u+v)/2
        # The symbol is in the clearance between the housings, not over the flange.
        mid+=(10 if not i else -10)
        # Do not draw the connection line through a protruding key on a side.
        if i and mate_key=="справа":
            u+=2.5
        if not i and mate_key=="слева":
            v-=2.5
        if i and end["key"]=="слева":
            v-=2.5
        if not i and end["key"]=="справа":
            u+=2.5
        self.line(u,71,mid-2,71,.5)
        self.path([(mid-4,69),(mid-2,71),(mid-4,73)],.5)
        self.path([(mid,69),(mid+2,71),(mid,73)],.5)
        self.line(mid+2,71,v,71,.5)

    def face(self,x,y,body,male,cable):
        self.box(x-18,y-12,36,24,.5)
        key=body["key"]
        if key in ("верх","низ"):
            s=1 if key=="низ" else -1
            points=[(-3,s*12),(-3,s*14.5),(3,s*14.5),(3,s*12)]
        else:
            s=1 if key=="справа" else -1
            points=[(s*18,-3),(s*20.5,-3),(s*20.5,3),(s*18,3)]
        self.path([(x+dx,y+dy) for dx,dy in points],.7)
        for i,row in enumerate(body["face"]):
            for j,pin in enumerate(row):
                cx,cy=x-11+16*j,y-5.5+11*i
                if pin=="4" and cable:
                    self.line(cx-1.6,cy-1.6,cx+1.6,cy+1.6,.5)
                    self.line(cx-1.6,cy+1.6,cx+1.6,cy-1.6,.5)
                else:
                    self.circle(cx,cy,1.6,.5,"black" if male else "none")
                self.label(cx+6,cy,pin,3.5)

    def single(self,count,left,right):
        self.line(167.5 if left=="справа" else 165,71,266.5 if right=="слева" else 269,71,.5)
        # Eight physical dashes instead of a dashed SVG stroke whose phase can
        # change on PDF conversion. Their midpoints are verified after printing.
        for n in range(8):
            angles=[(n+(i+1)/10)*pi/4 for i in range(8)]
            self.path([(210+5*cos(a),71+5*sin(a)) for a in angles],.5)
        self.line(220,75,225,67,.5)
        self.label(229,66.5,str(count),3.5)

    def schedule(self,v,e):
        x=[31,67,113,162,210,239,308,355,403]
        self.label(217,123,"Подключение жил кабеля",5)
        top=132
        rows=[("Участок","Сигнал","Прибор","Розетка","Жила","Код и цвет изоляции","Вилка","Датчик")]
        for line in v["lines"]:
            rows.append(tuple(line[k] for k in ("number","name","unit","top","core"))+(
                line["color"]+" "+line["insulation"],line["bottom"],line["sensor"]))
        stock=e["stock"]
        code=stock["colors"]["4"]
        rows.append(("","Резерв","","","4",code+" "+stock["legend"][code],"",""))
        step=12
        self.box(x[0],top,x[-1]-x[0],step*len(rows),.7)
        for i,u in enumerate(x[1:-1],1):
            self.line(u,top,u,top+step*len(rows),.5 if i in (2,4,6) else .35)
        for i,rec in enumerate(rows):
            if i:
                self.line(x[0],top+i*step,x[-1],top+i*step,.5 if i==1 else .35)
            for l,h,value in zip(x,x[1:],rec):
                self.cell((l+h)/2,top+(i+.5)*step,value,h-l-5)

    def instructions(self,e):
        top,bot=e["terminals"]
        service=e["service"]
        groups=[
            (31,204,182,[
                "1. Подключать при отключённом источнике индикатора.",
                "2. Внешнее напряжение на контакты не подавать.",
                "3. Датчик имеет два нормально разомкнутых сухих контакта.",
                "    Каналы «А» и «Б» замыкаются на «Общий» независимо.",
                f'    Опрос от индикатора до {number(service["poll_max_V"])} В и до {number(service["poll_max_mA"])} мА на канал.',
                "4. Жилу 4 изолировать с двух концов. Знак × указывает",
                "    место без контакта на кабеле. Места 4 не подключать.",
                f'5. Соединители прибора и датчика см. {top["basis"]}',
                f'    и {bot["basis"]} соответственно.'
            ]),
            (222,204,181,[
                f'6. Экран соединить только с корпусом {bot["mate"]}. У {top["mate"]} изолировать.',
                "    Экран с общим проводом и PE не соединять.",
                f'7. Установка по {e["mount"]}. Проверка по {e["manual"]}.'
            ])]
        for x,y,available,lines in groups:
            for i,t in enumerate(lines):
                offset=7 if t.startswith(" ") else 0
                t=t.strip()
                self.label(x+offset,y+9.3*i,t,self.fit(t,available-offset,3.5),anchor="start")


def draw(folder,data,v,font_path=None,draft_osifont=False,print_svg=False):
    return issue_sheet(folder,"E5",lambda font:External(data,v,font),font_path,draft_osifont,print_svg)
