"""A4 forms, unclipped operational steps and independent checks of the printed copies."""
from math import hypot

import pymupdf as fitz
from fontTools.ttLib import TTFont
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas

from drawing_print import check_print, print_settings
from instruction_content import TITLE
from instruction_model import ref
from pdfcheck import MM, check_frame, inspect, read_version
from pe3pdf import Lettering, Sheet
from shopdata import require
from textdocs_layout import _paragraph, _prepare
import visualaudit


class Page(Sheet):
    def __init__(self,canvas,font,index,total,manual=None):
        super().__init__(canvas,font)
        self.index,self.total,self.manual=index,total,manual
        self.labels=[]
        self.edges=[]
        self.blank=[]
        self.c.scale(mm,mm)
        self.rect(20,5,185,287,.6)

    def label(self,x,y,width,text,heights=(3.5,2.5),*,left=False,vertical=False,**options):
        if not str(text):
            return
        super().label(x,y,width,text,heights,left=left,vertical=vertical,**options)
        self.labels.append((x,y,str(text),left))

    def line(self,x,y,x2,y2,weight=.6):
        super().line(x,y,x2,y2,weight)
        self.edges.append((x,y,x2,y2))

    def rect(self,x,y,w,h,weight=.3):
        self.line(x,y,x+w,y,weight)
        self.line(x,y+h,x+w,y+h,weight)
        self.line(x,y,x,y+h,weight)
        self.line(x+w,y,x+w,y+h,weight)

    def grid(self,y,widths,rows,step,*,blank=()):
        """All grids share the same 175 mm body width. Nothing auto-shrinks the leading."""
        require(sum(widths)==175 and all(len(r)==len(widths) for r in rows),"Ширина таблицы")
        self.rect(25,y,175,len(rows)*step,.5)
        x=25
        for w in widths[:-1]:
            x+=w
            self.line(x,y,x,y+len(rows)*step,.3)
        for i,row in enumerate(rows):
            top=y+i*step
            if i:
                self.line(25,top,200,top,.5 if i==1 else .25)
            x=25
            for j,(width,text) in enumerate(zip(widths,row)):
                if i and j in blank:
                    require(text=="","У формы уже есть ответ")
                    self.blank.append((x+1,top+1,x+width-1,top+step-1))
                elif text:
                    self.label(x+width/2,top+step/2,width-2.6,text)
                x+=width
        return y+len(rows)*step

    def verify(self,page):
        """Check final locations, visible lettering, full rule coverage and empty answer cells."""
        n=self.index
        require(page.number+1==n and len(page.parent)==self.total,"Перепутаны листы")
        _,_,notes=inspect(page,"A4")
        if self.manual:
            notes.extend(check_frame(page,"IM",first=n==1,electronic=True))
            require(read_version(page,"IM",n==1,visible_only=True)==self.manual["revision"],
                    "Проверь версию в основной надписи")
        require(not notes,f"Лист {n}. Разметка. "+str(notes[:2]))
        stats,issues=visualaudit.inspect(page,layers=True)
        require(not issues,f"Лист {n}. Графика. "+str(issues[:2]))
        normalize=lambda s:"".join(s.split())
        words=[(v.rect.x0*MM,(v.rect.x0+v.rect.x1)*MM/2,(v.rect.y0+v.rect.y1)*MM/2,normalize(v.text))
               for v in visualaudit.visible_labels(page)]
        for x,y,s,left in self.labels:
            local=[(hypot((a if left else b)-x,c-y),k) for k,(a,b,c,t) in enumerate(words)
                   if t==normalize(s) and abs((a if left else b)-x)<2 and abs(c-y)<1.5]
            require(local,f"Лист {n}. Нет надписи {s!r} у {x:g}, {y:g} мм")
            words.pop(min(local)[1])
        require(not words,f"Лист {n}. Лишние надписи "+str(words[:2]))
        scale=10
        raster=page.get_pixmap(matrix=fitz.Matrix(scale*MM,scale*MM),colorspace=fitz.csGRAY)
        pixels=raster.samples_mv
        for x,y,a,b in self.edges:
            samples=max(1,round(hypot(a-x,b-y)*4))
            for i in range(samples):
                t=(i+.5)/samples
                cx,cy=int((x+t*(a-x))*scale),int((y+t*(b-y))*scale)
                require(pixels[cy*raster.stride+cx]<195,
                        f"Лист {n}. Разрыв линии у {cx/scale:g}, {cy/scale:g} мм")
        for x,y,a,b in self.blank:
            left,right=int(x*scale),int(a*scale)
            for cy in range(int(y*scale),int(b*scale)):
                j=cy*raster.stride
                require(min(pixels[j+left:j+right])>230,
                        f"Лист {n}. Заполнена графа у {x:g}, {y:g} мм")
        return dict(page=n,labels=len(self.labels),edges=len(self.edges),empty=len(self.blank),visual=stats)


def frame(sheet,d,m):
    top=252 if sheet.index==1 else 277
    sheet.line(20,top,205,top)
    sheet.stamp(sheet.index,sheet.total,d["product"],m["designation"],"Учебный пример",m["revision"],"")
    if sheet.index==1:
        require(len(sheet.font.wrap(d["product"],66))==1,"Нужно согласовать сокращённое название в основной надписи")
        for y,s in zip((280.5,287),("Инструкция по монтажу, пуску,","регулированию и обкатке изделия")):
            sheet.label(120,y,66,s,(2.5,))


def flow(sheet,title,items,aid):
    n=sheet.index
    sheet.label(25,11,101,"УЧЕБНЫЙ ПРИМЕР   /   Для производства не применять",(2.5,),left=True)
    sheet.label(165,11,70,title,(2.5,))
    sheet.line(25,15,200,15,.3)
    y=17
    composed=[]
    for i,b in enumerate(items):
        big=b.role in ("heading","title")
        warning=b.role=="warning"
        width=168 if warning else 174
        if b.role=="heading":
            target="im"+b.clause
            sheet.c.bookmarkPage(target,fit="XYZ",left=0,top=(297-y+2)*mm,zoom=0)
            sheet.c.addOutlineEntry(b.text,target)
        if big:
            lines=[(s,0) for s in sheet.font.wrap(b.text,width,5)]
        else:
            lines=_paragraph(_prepare(b.text),sheet.font,width,3.5)
        top=y
        if warning:
            y+=1.6
        step=9 if big else 7
        cy=step/2
        for s,space in lines:
            composed.append(s)
            sheet.label(29 if warning else 25,y+cy,width,s,(5 if big else 3.5,),
                        left=True,room=8.5 if big else 6.5,word_space=space)
            y+=step
        if warning:
            y+=1.6
            sheet.rect(25,top,175,y-top,.5)
        y+=2 if big else 1.5
    require(" ".join(composed).split()==" ".join(b.text for b in items).split(),
            "При переносе потеряна часть текста")
    if aid:
        y+=3
        sheet.label(25,y+3,175,aid.caption,(3.5,),left=True)
        y+=9
        step=min(10,(272-y)/len(aid.rows))
        require(step>=7.4,f"Лист {n}. Таблица не помещается, сверь разбиение")
        y=sheet.grid(y,aid.widths,aid.rows,step)
    require(y<=(249 if n==1 else 273),f"Лист {n}. Недостаточно места для текста")


def manual_pages(canvas,font,data,m,pages,tables):
    out=[]
    for n,(title,items) in enumerate(pages,1):
        sheet=Page(canvas,font,n,len(pages),m)
        flow(sheet,title,items,tables.get(n))
        frame(sheet,data[2],m)
        canvas.showPage()
        out.append(sheet)
    return out


TIPS={
    "P":("Не начинайте монтаж до сверки отчёта о разметке и всех исходных условий.",
         "Для недоступных точек экрана приложите запись изготовителя кабеля."),
    "K":("Кабель отключите от прибора и от датчика. Корпуса измеряйте отдельно от сигнальных жил.",
         "Результат по каждой паре запишите числом в указанной единице."),
    "L":("Продолжение 28 пар. Не снимайте оболочку и не проверяйте щупом свободное место 4.",
         "Одного показания OL недостаточно. Подтвердите нижнюю границу по методике."),
    "D":("Датчик отсоедините от кабеля. Удерживайте указанное состояние до конца измерения.",
         "При двух нажатых кнопках ток между каналами проходит через два контакта."),
    "M":("Вид спереди. Сохраняйте номера мест при доступе сзади. Выход шпильки измеряйте за гайкой.",
         "Запишите момент именно при затяжке. Не подменяйте его моментом страгивания."),
    "T":("Глубину оси отсчитайте от лицевой плоскости щита. Радиус измерьте по оси кабеля.",
         "Разрешение на пуск получите отдельно до перехода к листу F."),
    "F":("В графе факта укажите, какие каналы видны. Применяйте записи «нет», «А», «Б», «А и Б».",
         "При неверной индикации остановите опробование по п. 6.3 ИМ."),
    "A":("Сохраните первичные записи. При несоответствии укажите код строки и порядок действий.",
         "Заполненный бланк сам по себе не подтверждает приёмку и не разрешает включение.")
}


def protocol_page(sheet,m,group,identity):
    prefix,title,points=group
    sheet.c.bookmarkPage(prefix)
    sheet.c.addOutlineEntry(prefix+"   "+title,prefix)
    sheet.label(25,11,118,"УЧЕБНЫЙ ПРИМЕР   /   Протокол монтажа и проверки",(2.5,),left=True)
    sheet.label(170,11,60,f"Лист {sheet.index} из {sheet.total}   /   Состав {identity[:12]}",(2.5,))
    sheet.line(25,15,200,15,.3)
    sheet.label(25,22,175,f"{prefix}   {title}",(5,),left=True,room=9)
    sheet.label(25,31,175,ref(m["designation"],m["revision"])+"   /   Кабель "+m["assembly"]+
                "   /   "+m["site"],(3.5,),left=True)
    for x,a,b,s in ((25,42,76,"Узел №"),(80,105,143,"Кабель №"),(147,162,200,"Дата")):
        sheet.label(x,40,a-x-1,s,left=True)
        sheet.line(a,42,b,42,.25)
    sheet.label(25,49,49,"Средства и запись",left=True)
    sheet.line(70,51,200,51,.25)
    rows=[("Код","П. ИМ","Что проверить","Критерий","± доп.","Факт","±")]
    for j,item in enumerate(points,1):
        target=item.target+(" "+item.unit if item.unit else "")
        rows.append((f"{prefix}{j:02}",item.clause,item.where,target,item.bound,"",""))
    step=min(12,179/len(rows))
    require(step>=8.5,"Протокол. Не помещаются строки")
    y=sheet.grid(56,(14,12,60,35,13,26,15),rows,step,blank=(5,6))
    if prefix=="A":
        for name in ("Замечания и приложения","Повторные проверки","Передано по документу"):
            y+=12
            sheet.label(25,y,61,name,left=True)
            sheet.line(86,y+2,200,y+2,.25)
            y+=11
            sheet.line(25,y+2,200,y+2,.25)
    else:
        sheet.label(25,y+8,45,"Замечания",left=True)
        sheet.line(53,y+10,200,y+10,.25)
    for cy,s in zip((253,260,267),(*TIPS[prefix],"± доп. — предел погрешности. Внесите факт и его абсолютную погрешность в единице критерия.")):
        sheet.label(25,cy,175,s,(2.5,),left=True)
    sheet.line(25,273,200,273,.3)
    for x,a,b,s in ((25,58,108,"Исполнитель"),(112,147,200,"Проверяющий")):
        sheet.label(x,281,a-x-1,s,left=True)
        sheet.line(a,283,b,283,.25)


def protocol_pages(canvas,font,m,groups,key):
    out=[]
    for i,group in enumerate(groups,1):
        sheet=Page(canvas,font,i,len(groups))
        protocol_page(sheet,m,group,key)
        canvas.showPage()
        out.append(sheet)
    return out


def draw(path,title,font,path_font,settings,builder,*args):
    canvas=Canvas(str(path),pagesize=(210*mm,297*mm),initialFontName=font.key,invariant=1)
    canvas.setTitle(title)
    canvas.setAuthor("Учебный пример")
    pages=builder(canvas,font,*args)
    canvas.save()
    with fitz.open(path) as doc:
        require(len(doc)==len(pages),"Число страниц после экспорта")
        check_print(doc,path_font,settings)
        return [s.verify(p) for s,p in zip(pages,doc)]


def issue(folder,data,m,pages,tables,groups,key,font_path=None,draft_osifont=False):
    from instruction_word import editable
    path,settings=print_settings(font_path,draft_osifont)
    font=Lettering(path)
    with TTFont(path) as face:
        family=face["name"].getDebugName(1)
        italic=bool(face["head"].macStyle&2)
    require(family,"Укажи шрифт с именем семейства для DOCX")
    manual=draw(folder/"IM.pdf",TITLE,font,path,settings,manual_pages,data,m,pages,tables)
    form=draw(folder/"protocol.pdf","Учебный протокол монтажа и проверки",font,path,settings,
              protocol_pages,m,groups,key)
    editable(folder/"IM.docx",m,pages,tables,family,italic,font.em/font.cap)
    return dict(**settings,office_family=family,pages=manual,form=form)
