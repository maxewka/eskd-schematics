"""A3 general and location diagrams of the educational two-station test stand."""
from shopdata import require
from shopproof import WorkshopSheet, issue_sheet


class Sheet(WorkshopSheet):
    def plain(self,x,y,t,width):
        self.label(x,y,t,self.fit(t,width,3.5),anchor="start")

    def grid(self,x,y,top,dy,headers,rows):
        # A heading may contain two to four short lines. Do not abbreviate
        # component designations by trimming the last character.
        height=top+dy*len(rows)
        self.box(x[0],y,x[-1]-x[0],height,.7)
        for u in x[1:-1]:
            self.line(u,y,u,y+height,.35)
        for l,h,title in zip(x,x[1:],headers):
            titles=title.split("/")
            for j,t in enumerate(titles):
                if len(titles)>1:
                    pitch=min(4.5,(top-1)/len(titles))
                    self.cell((l+h)/2,y+top/2+(j-.5*(len(titles)-1))*pitch,t,h-l-1.6,(2.5,))
                else:
                    self.cell((l+h)/2,y+top/2,t,h-l-2)
        for i,row in enumerate(rows):
            require(len(row)==len(headers)==len(x)-1,"Число граф на листе")
            self.line(x[0],y+top+dy*i,x[-1],y+top+dy*i,.5 if not i else .35)
            for l,h,t in zip(x,x[1:],row):
                self.cell((l+h)/2,y+top+dy*(i+.5),t,h-l-2)


class General(Sheet):
    def __init__(self,data,v,font):
        _,_,d,_,_,_,c,_,_,_,e,s=data
        super().__init__(s,font,"Э6","общая",None)
        self.label(217,15,"Соединения постов",5)
        for i,name in enumerate(v["order_back"]):
            post=next(p for p in v["posts"] if p["name"]==name)
            self.start("station-"+post["cable_no"])
            x=78+193*i
            self.label(x,30,name,5)
            self.object(x,37,d["product"],s["unit"],post["indicator"])
            self.object(x,143,s["sensor_name"],s["sensor"],post["sensor"])
            self.line(x,63,x,75,.5)
            self.mate(x,75)
            self.line(x,78,x,99,.5)
            self.circle(x,105,6,.5)
            self.label(x,105,post["cable_no"],5)
            self.line(x,111,x,131,.5)
            self.mate(x,131)
            self.line(x,134,x,145,.5)
            upper,lower=e["terminals"]
            self.cell(x,60,upper["reference"]+" «"+upper["mark"]+"»",67)
            self.cell(x,148,lower["reference"]+" «"+lower["mark"]+"»",67)
            self.label(x+13,82,upper["mate"])
            self.label(x+13,126,lower["mate"])
            self.cell(x+28,105,c["designation"],40)
            self.pin_table(x+55,37,post,v["channels"],upper,True)
            self.pin_table(x+55,126,post,v["channels"],lower,False)
            self.end()
        self.start("schedule")
        self.label(322.5,184,"Перечень проводов, жгутов и кабелей",3.5)
        heads=("Обозначение/провода,/жгута,/кабеля","Обозначение","Данные/провода, жгута,/кабеля","Кол.","Примечание")
        entries=[(t["cable_no"],c["designation"],c["name"],"1",t["supply"]) for t in v["posts"]]
        self.grid([230,250,320,360,370,415],190,15,9,heads,entries)
        self.end()
        self.start("notes")
        notes=[
          "1. Вид со стороны обслуживания. Расположение соединителей",
          "    изменено для наглядности соединений.",
          f'2. Обозначения участков по {s["basis"]} приведены',
          "    в графе «Цепь». Цифры в окружностях обозначают кабели.",
          "3. Оба кабеля одинакового исполнения. Жилу 4 изолировать.",
          "    Экран соединить только с корпусом "+lower["mate"]+".",
          f'4. Подключение каждого поста по {s["connect"]}.',
          f'5. Поставка кабелей по {s["contract"]}.',
          "    Кабель с пометкой «При монтаже» обеспечивает монтажник."
        ]
        for i,t in enumerate(notes):
            offset=7 if t.startswith(" ") else 0
            self.plain(32+offset,195+i*10,t.strip(),184-offset)
        self.end()

    def object(self,x,y,name,doc,ref):
        self.box(x-44,y,88,30,.7)
        self.cell(x-33,y+15,ref,16,(5,3.5))
        self.line(x-23,y,x-23,y+30,.35)
        shift=10 if y<100 else 18
        self.cell(x+10.5,y+shift-3,name,60)
        self.cell(x+10.5,y+shift+4,doc,60)

    def mate(self,x,y):
        self.path([(x-2,y-2),(x,y),(x+2,y-2)],.5)
        self.path([(x-2,y+1),(x,y+3),(x+2,y+1)],.5)

    def pin_table(self,x,y,post,lines,term,upper):
        ref=post["indicator" if upper else "sensor"]
        self.label(x+37,y-7,ref+" "+term["reference"])
        source,plug=("unit","top") if upper else ("sensor","bottom")
        rows=[]
        for rec in sorted(lines,key=lambda t:t[source]):
            rows.append((rec[source].split(":")[1],post["circuits"][rec["name"]],
                         rec[plug],rec["core"]))
        rows.append(("4","","",""))
        self.grid([x,x+16,x+34,x+58,x+74],y,12,8,("Конт.","Цепь","Адрес","Жила"),rows)


class Location(Sheet):
    def __init__(self,data,v,font):
        _,_,d,_,p,r,c,_,_,_,_,s=data
        super().__init__(s,font,"Э7","расположения",None)
        w,h,_=(z[0] for z in s["size"])
        factor=min(184/w,216/h)
        left=124-w*factor/2
        top=146-h*factor/2
        require(factor>=.31 and h*factor>180,"Уточни масштаб изображения шкафа для этого профиля")
        self.start("rear")
        self.label(124,26,"Вид сзади. Верх сохранён",5)
        self.box(left,top,w*factor,h*factor,.7)
        self.box(left+3,top+3,w*factor-6,h*factor-6,.35)
        self.spans={row["name"]:row for row in v["spans"]}
        for post in v["posts"]:
            where=self.spans[post["name"]]
            require((h-where["y"])*factor>=.5*p["size"][1][0]*factor+14,
                    "Название поста не помещается над панелью. Измени компоновку Э7")
            x=left+factor*where["x_rear"]
            y=top+factor*(h-where["y"])
            z=top+factor*(h-where["sensor_y"])
            pw,ph=(f[0]*factor for f in p["size"][:2])
            sw,sh=(f[0]*factor for f in s["sensor_envelope"])
            require(pw>45 and ph>30 and sw>24 and sh>16 and z-y>95,"Проверь видимость позиций на Э7")
            self.label(x,y-ph/2-7,post["name"],5)
            self.box(x-pw/2,y-ph/2,pw,ph,.5)
            bw,bh=[q*factor for q in d["case_mm"][:2]]
            self.box(x-bw/2,y-bh/2,bw,bh,.7)
            for dx in (-.5,.5):
                for dy in (-.5,.5):
                    self.circle(x+factor*dx*d["stud_pitch_mm"][0],y+factor*dy*d["stud_pitch_mm"][1],1.3,.35)
            self.box(x-sw/2,z-sh/2,sw,sh,.7)
            self.label(x,y-4,post["indicator"],5)
            self.label(x,z+5,post["sensor"],5)
            self.box(x-4,y,8,4,.5)
            self.box(x-4,z-4,8,4,.5)
            self.line(x,y+4,x,z-4,.7)
            self.inlet(x,y,z,bw,bh,pw,ph,sw,sh,r)
            for index,dim in enumerate(p["guides"],1):
                g=y+factor*dim[0]
                self.box(x-5,g-2,10,4,.5)
                self.label(x-18,g,"Скоба "+str(index),2.5)
            self.cell(x+18,(y+z)/2,"Кабель "+post["cable_no"],28)
        self.cell(124,267,"Шкаф "+s["frame"],180)
        self.cell(124,278,"Панели обоих постов "+s["panel"],179)
        self.end()
        self.start("composition")
        self.label(319,26,"Оборудование постов",5)
        heads=("Пост","Поз.","Наименование","Документ")
        rows=[]
        for post in v["posts"]:
            rows.extend([(post["name"],post["indicator"],d["product"],s["unit"]),
                         (post["name"],post["sensor"],s["sensor_name"],s["sensor"]),
                         (post["name"],"Каб. "+post["cable_no"],c["name"],s["cable"])])
        self.grid([230,260,282,344,408],38,12,10,heads,rows)
        self.end()
        self.start("front")
        self.label(319,127,"Со стороны лицевой панели",5)
        self.box(235,139,168,41,.7)
        for post in v["posts"]:
            x=235+168*self.spans[post["name"]]["x_front"]/w
            self.cell(x,145,post["name"],56)
            self.box(x-18,151,36,22,.55)
            self.cell(x,158,post["indicator"],29,(5,3.5))
            self.box(x-12,166,9,3,.35)
            self.box(x+3,166,9,3,.35)
        self.end()
        self.start("directions")
        for idx,t in enumerate((
            "1. На лицевой панели показан ряд индикаторов.",
            "2. Номера кабелей по "+s["designation"]+"Э6 ред. "+s["revision"]+".",
            f'3. Разметка и крепление по {s["mount"]}.',
            "4. Обе скобы освобождают до снятия любого конца кабеля.")):
            self.plain(232,193+idx*10,t,173)
        self.end()


    def inlet(self,x,y,z,bw,bh,pw,ph,sw,sh,r):
        top,bot=(end["opposite"] for end in r["ends"])
        # Centre each tag in free paper, not on the bottom edge of the casing.
        height=3.5
        for word,u,v,room_w,room_h in (
                (top,x+10,y+.25*(bh+ph),min(14,bw-20,pw-22),.5*(ph-bh)),
                (bot,x+sw/4,z-sh/4,sw/2-3,sh/2-2)):
            l,t,h,b=self.font.bounds(word,height)
            require(h-l<=room_w and b-t+4<=room_h,"Нет зазора вокруг подписи "+word)
            self.label(u,v,word,height)


def draw(folder,data,v,font_path=None,draft_osifont=False,print_svg=False):
    return {key:issue_sheet(folder,key,lambda f:cls(data,v,f),font_path,draft_osifont,print_svg)
            for key,cls in (("E6",General),("E7",Location))}
