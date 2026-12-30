"""Printed workshop sheets. Render to PDF and compare expected labels and paths with ink."""
from math import cos, hypot, pi, radians, sin
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf as fitz

from device import Sheet as Base
from drawing_print import check_print, PrintCircuit, print_settings, render_sheet, text_size
from pdfcheck import MM, check_frame, inspect, read_version
from pe3pdf import Lettering
from shopdata import require
import visualaudit


class WorkshopSheet(Base):
    """The probes describe what is required before SVG conversion, in paper mm."""

    def __init__(self, data, font, suffix, title, scale, mass=None, page=1, total=1):
        self.labels=[]
        self.edges=[]
        self.circles=[]
        self.tracking=False
        PrintCircuit.__init__(self,"A3",font)
        self.d=data
        self.code=data["designation"]+suffix
        self.scale=scale
        self.title=title
        self.mass=mass
        self.page=page
        self.total=total
        self.frame(self.code,data["name"],page,total,data["revision"],kind=title,scale=scale,
                   organization=data["organization"],mass=mass)
        self.tracking=True

    def label(self,x,y,s,size=3.5,rotate=0,anchor="middle",upright=False):
        super().label(x,y,s,size,rotate,anchor,upright)
        if self.tracking:
            value=str(s)
            h=min((2.5,3.5,5,7,10,14,20),key=lambda v:abs(size-v))
            left,_,right,_=self.font.bounds(value,h)
            width=sum(self.font.glyph[ch][0] for ch in value)*h/self.font.cap
            dx=(left+right)/2-width*{"middle":.5,"start":0,"end":1}[anchor]
            # For an anchored line, compare its anchored edge. Kerning can move
            # the midpoint of a long line while the origin remains unchanged.
            if not rotate and anchor in ("start","end"):
                self.labels.append((x+(left if anchor=="start" else right-width),y,value,anchor))
            else:
                self.labels.append((x+cos(radians(rotate))*dx,y+sin(radians(rotate))*dx,value,"middle"))

    def cell(self,x,y,text,width,heights=(3.5,2.5)):
        if text:
            self.label(x,y,text,text_size(self.font,text,width,heights))

    def line(self,x,y,a,b,weight=.35):
        super().line(x,y,a,b,weight)
        if self.tracking:
            self.edges.append((x,y,a,b,weight))

    def path(self,points,w=.35,fill="none",dash="none"):
        super().path(points,w,fill,dash)
        if self.tracking and dash=="none" and fill=="none":
            self.edges.extend((*a,*b,w) for a,b in zip(points,points[1:]))

    def box(self,x,y,w,h,weight=.35):
        super().box(x,y,w,h,weight)
        if self.tracking:
            self.edges.extend([(x,y,x+w,y,weight),(x,y+h,x+w,y+h,weight),
                               (x,y,x,y+h,weight),(x+w,y,x+w,y+h,weight)])

    def circle(self,x,y,r,w=.7,fill="none",dash="none"):
        super().circle(x,y,r,w,fill,dash)
        if self.tracking and dash=="none":
            self.circles.append((x,y,r,w,fill))

    def verify_ink(self,page):
        """Check visible text one-to-one plus coverage of paths in the final display list."""
        size,_,notes=inspect(page,"A3")
        notes.extend(check_frame(page,"E3",first=self.page==1,electronic=True))
        require(not notes,"Проверь поля, формат и рамку. "+str(notes[:3]))
        require(read_version(page,"E3",self.page==1,visible_only=True)==self.d["revision"],
                "Проверь версию ДЭ в PDF")
        stats,issues=visualaudit.inspect(page,frame=True,layers=True)
        require(not issues,"Визуальная проверка PDF. "+str(issues[:3]))
        visible=visualaudit.visible_labels(page)

        def normalize(value):
            return "".join(value.split())
        texts={normalize(v.text) for v in visible}
        for t in (self.code,self.title,self.scale,self.d["name"],self.d["organization"],self.mass):
            if t and self.page==1:
                require(normalize(t) in texts,f"Проверь основную надпись PDF. Отсутствует {t}")
        if self.page==1 and self.scale is None:
            require(normalize("Схема электрическая") in texts,"В основной надписи нет вида схемы")
        title_y=237 if self.page==1 else 277
        codes=[normalize(v.text) for v in visible if 295<MM*(v.rect.x0+v.rect.x1)/2<395
               and title_y<MM*(v.rect.y0+v.rect.y1)/2<title_y+15]
        require(normalize(self.code) in codes,"В основной надписи отсутствует обозначение документа")
        if self.total>1:
            require(page.number+1==self.page and len(page.parent)==self.total,"Перепутаны листы документа")
            if self.page==1:
                require({"Лист1",f"Листов{self.total}"}<=texts,"Проверь число листов в основной надписи")
            else:
                number=[normalize(v.text) for v in visible if 405<MM*(v.rect.x0+v.rect.x1)/2<415
                        and 282<MM*(v.rect.y0+v.rect.y1)/2<292]
                require(number==[str(self.page)],"Проверь номер последующего листа")
        words=[({"start":MM*v.rect.x0,"end":MM*v.rect.x1,"middle":MM*(v.rect.x0+v.rect.x1)/2},
                MM*(v.rect.y0+v.rect.y1)/2,normalize(v.text)) for v in visible]
        for x,y,value,anchor in self.labels:
            local=[(hypot(a[anchor]-x,b-y),idx) for idx,(a,b,t) in enumerate(words)
                   if t==normalize(value) and abs(a[anchor]-x)<2 and abs(b-y)<2]
            require(local,f"Нет видимой надписи {value!r} у ({x:.2f}, {y:.2f}) мм")
            words.pop(min(local)[1])

        scale=12
        pix=page.get_pixmap(matrix=fitz.Matrix(scale*MM,scale*MM),colorspace=fitz.csGRAY)
        pixels=pix.samples_mv

        def ink(x,y):
            i,j=int(x*scale),int(y*scale)
            require(0<=i<pix.width and 0<=j<pix.height and pixels[j*pix.stride+i]<195,
                    f"В PDF пропала линия или точка около ({x:.2f}, {y:.2f}) мм")

        for x,y,a,b,w in self.edges:
            samples=max(1,round(hypot(a-x,b-y)*5))
            for i in range(samples):
                t=(i+0.5)/samples
                ink(x+t*(a-x),y+t*(b-y))
        for x,y,r,w,fill in self.circles:
            samples=max(36,round(10*pi*r))
            for i in range(samples):
                angle=2*pi*i/samples
                ink(x+r*cos(angle),y+r*sin(angle))
            if fill=="black":
                ink(x,y)
        return dict(format=size,document=self.code,scale=self.scale,labels=len(self.labels),
                    segments=len(self.edges),circles=len(self.circles),visual=stats)


def issue_sheet(folder,stem,build,font_path=None,draft_osifont=False,print_svg=False):
    """Build one A3 drawing in a private staging folder. The caller publishes atomically."""
    font_path,settings=print_settings(font_path,draft_osifont)
    sheet=build(Lettering(font_path))
    svg,pdf=folder/(stem+".svg"),folder/(stem+".pdf")
    sheet.write(svg)
    with TemporaryDirectory(dir=folder) as tmp:
        raw=Path(tmp)/"drawing.pdf"
        render_sheet(svg,raw,font_path,print_svg)
        with fitz.open(raw) as document:
            document.set_metadata({"title":f"{sheet.code} · {sheet.d['name']} · {sheet.title}"})
            document.save(pdf,deflate=True,garbage=4)
    with fitz.open(pdf) as doc:
        require(len(doc)==1,"Ожидался один лист")
        check_print(doc,font_path,settings)
        return dict(**settings,**sheet.verify_ink(doc[0]))


def issue_book(folder,stem,build,font_path=None,draft_osifont=False,print_svg=False):
    """Assemble related A3 sheets, then check every page in the resulting file."""
    font_path,settings=print_settings(font_path,draft_osifont)
    sheets=build(Lettering(font_path))
    require(len(sheets)>=2 and all(s.page==i and s.total==len(sheets) and s.code==sheets[0].code and
            s.d["revision"]==sheets[0].d["revision"] for i,s in enumerate(sheets,1)),
            "Уточни состав и версии многостраничного документа")
    pdf=folder/(stem+".pdf")
    with TemporaryDirectory(dir=folder) as tmp,fitz.open() as merged:
        for i,sheet in enumerate(sheets,1):
            svg=folder/(stem+f"-{i}.svg")
            raw=Path(tmp)/f"{i}.pdf"
            sheet.write(svg)
            render_sheet(svg,raw,font_path,print_svg)
            with fitz.open(raw) as single:
                require(len(single)==1,"Нужен один лист на каждый исходный SVG")
                merged.insert_pdf(single)
        s=sheets[0]
        merged.set_metadata({"title":f"{s.code} · {s.d['name']} · {s.title}"})
        merged.save(pdf,deflate=True,garbage=4)
    with fitz.open(pdf) as doc:
        check_print(doc,font_path,settings)
        require(len(doc)==len(sheets),"Неполный комплект листов")
        return dict(**settings,pages=[s.verify_ink(doc[i]) for i,s in enumerate(sheets)])
