"""Generate editable, draft sheets, all geometry in millimetres."""
import argparse
from html import escape
from pathlib import Path


class Drawing:
    def __init__(self, fmt):
        self.w, self.h = {"A4": (210, 297), "A3": (420, 297), "A2": (594, 420)}[fmt]
        self.fmt = fmt
        self.data = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}mm" height="{self.h}mm" viewBox="0 0 {self.w} {self.h}" fill="none" stroke="black" stroke-width=".35" stroke-linecap="round" stroke-linejoin="round">']

    def line(self, x, y, a, b, weight=.35):
        self.data.append(f'<path d="M{x} {y} L{a} {b}" stroke-width="{weight}"/>')

    def box(self, x, y, w, h, weight=.35):
        self.data.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" stroke-width="{weight}"/>')

    def label(self, x, y, s, size=3.5, rotate=0):
        self.data.append(f'<text x="{x}" y="{y+size*.34}" transform="rotate({rotate} {x} {y})" text-anchor="middle" fill="black" stroke="none" font-family="Liberation Sans, sans-serif" font-style="italic" font-size="{size}">{escape(str(s))}</text>')

    @staticmethod
    def fit(text, available, normal):
        # Conservative width estimate for Liberation Sans Italic, in em.
        em = sum(.34 if c in " .,:-Iil" else .58 if c in "0123456789" else
                 1.08 if c in "ЖШЩЮМФЫДWwm@%жшщюмфы" else .82 for c in text)
        for size in (normal, 3.5, 2.5):
            if em * size < available:
                return size
        raise ValueError(f"Строка не помещается в графу {available} мм. Разбей на строки.")

    def frame(self, code, name, page, total, version=None, kind="принципиальная",
              *, scale=None, organization=None, mass=None, material=None):
        """Use scale plus a drawing type (empty for a part) to switch from schematic to drawing."""
        if scale is not None:
            import re
            if kind=="принципиальная" or not re.fullmatch(r"[1-9]\d*(?:[.,]\d+)?:[1-9]\d*(?:[.,]\d+)?", str(scale)):
                raise ValueError("Для чертежа явно задай вид и масштаб, например kind='', scale='1:1'")
        elif material or mass:
            raise ValueError("Проверь вид документа для материала и массы")
        for value in (organization,material,mass,kind):
            if value is not None and any(ord(c)<32 for c in str(value)):
                raise ValueError("Проверь реквизиты чертежа")
        if version is not None and (not version.strip() or len(version) > 3 or
                                    any(ord(c) < 32 for c in version)):
            raise ValueError("Укажи краткую версию ДЭ длиной до трёх символов")
        if not 1 <= page <= total <= 999:
            raise ValueError("Проверь нумерацию")
        if any(ord(c) < 32 for c in code+name):
            raise ValueError("Убери управляющие символы")
        b = self.h - 5
        x = self.w - 190
        self.data.append('<g id="frame">')
        self.box(20, 5, self.w-25, self.h-10, .7)
        self.box(20, 5, 70, 14, .7)
        self.label(55, 12, code, self.fit(code, 66, 3.5), 180)
        for start, end, text in [(0,25,"Инв. № подл."),(25,60,"Подп. и дата"),(60,85,"Взам. инв. №"),
                                 (85,110,"Инв. № дубл."),(110,145,"Подп. и дата")]:
            self.box(8, b-end, 12, end-start, .5)
            self.label(10.5, b-(end+start)/2, text, 2.7, -90)
        self.line(13,b,13,b-145)
        self.label(self.w-17, b+2.4, "Формат "+self.fmt, 2.6)
        self.label(108, b+2.4, "Копировал", 2.5)
        height = 55 if page == 1 else 15
        top = b-height
        self.box(x,top,185,height,.7)
        if version is not None:
            v = x + (175 if page == 1 else 165)
            self.line(v,top,v,top+15,.6)
            self.line(v,top+5,v+10,top+5)
            self.label(v+5,top+2.5,"Вер.",2.5)
            self.label(v+5,top+10,version,2.5)
        for dx in [7,17,40,55,65]:
            self.line(x+dx,top,x+dx,b if dx!=7 else top+25 if page==1 else b,.5)
        for i in range(5 if page==1 else 2):
            self.line(x,top+5*(i+1),x+65,top+5*(i+1),.25 if i!=3 else .6)
        for dx, text in zip([3.5,12,28.5,47.5,60],["Изм.","Лист","№ докум.","Подп.","Дата"]):
            self.label(x+dx,top+(22.5 if page==1 else 12.5),text,2.6)
        if page==1:
            for i, text in enumerate(["Разраб.","Пров.","Т. контр.","","Н. контр.","Утв."]):
                self.line(x,top+25+i*5,x+65,top+25+i*5,.6 if not i else .25)
                self.label(x+8.5,top+27.5+i*5,text,2.8)
            self.line(x+65,top+15,x+185,top+15,.7)
            self.line(x+135,top+15,x+135,b,.7)
            self.line(x+65,b-15,x+185,b-15,.6)
            for dx in [150,167]:
                self.line(x+dx,top+15,x+dx,b-20,.6)
            for dx in [140,145]:
                self.line(x+dx,top+20,x+dx,b-20,.25)
            for dy in [20,35]:
                self.line(x+135,top+dy,x+185,top+dy,.5)
            self.line(x+155,b-20,x+155,b-15,.5)
            for dx,text in [(142.5,"Лит."),(158.5,"Масса"),(176,"Масштаб")]:
                self.label(x+dx,top+17.5,text,2.9)
            self.label(x+145,b-17.5,"Лист "+(str(page) if total>1 else ""),3)
            self.label(x+170,b-17.5,"Листов "+str(total),3)
            if scale is None:
                self.label(x+100,top+22,name,self.fit(name,66,4))
                self.label(x+100,top+28,"Схема электрическая",3.7)
                self.label(x+100,top+34,kind,3.7)
            else:
                self.label(x+100,top+(23 if kind else 27.5),name,self.fit(name,66,5))
                if kind:
                    self.label(x+100,top+32,kind,self.fit(kind,66,3.5))
                for dx,dy,value,width in [(176,27.5,scale,16),(158.5,27.5,mass,15),(100,47.5,material,66)]:
                    if value is not None and str(value):
                        self.label(x+dx,top+dy,str(value),self.fit(str(value),width,3.5))
            if organization:
                self.label(x+160,top+47.5,organization,self.fit(organization,46,3.5))
            self.label(x+(120 if version else 125),top+7.5,code,self.fit(code,105,5))
        else:
            self.line(x+175,top,x+175,b,.6)
            self.line(x+175,top+5,x+185,top+5)
            self.label(x+180,top+2.5,"Лист",3)
            self.label(x+180,top+10,page,4)
            self.label(x+(115 if version else 120),top+7.5,code,self.fit(code,95,5))
        self.data.append('</g>')

    def demo(self):
        self.data.append('<g id="rc-example">')
        self.label(112.5,40,"Фильтр нижних частот",5)
        self.label(112.5,51,"Учебный пример   •   1 кОм, 100 нФ",3.7)
        from circuit import Circuit
        for edge,ref,signal in [(62,"XS1","ВХ"),(163,"XS2","ВЫХ")]:
            example=Circuit("A4")
            example.terminal(ref,[("1",signal),("2","Общ.")],edge,115,left=edge>100)
            self.data.extend(example.data[1:])
        self.line(62,115,85,115)
        self.box(85,113,10,4)
        self.label(90,102,"R1",4)
        self.label(90,108,"1 кОм")
        self.line(95,115,163,115)
        for x in (62,163):
            self.line(x,123,x+(8 if x==62 else -8),123)
        for x in (70,155):
            self.line(x,123,x,161)
        self.line(70,161,155,161)
        for y in (115,161):
            self.data.append(f'<circle cx="121" cy="{y}" r="1" fill="black"/>')
        self.line(121,115,121,137.25)
        self.line(121,138.75,121,161)
        for y in (137.25,138.75):
            self.line(117,y,125,y)
        self.label(131,135,"C1",4)
        self.label(135,141,"100 нФ")
        self.label(112.5,196,"ЧЕРНОВИК",4.2)
        self.label(112.5,205,"Обозначение документа и типы разъёмов условные",3.5)
        self.data.append('</g>')

    def write(self, path):
        with path.open("x", encoding="utf-8") as f:
            f.write("\n".join(self.data+["</svg>"])+"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    cli.add_argument("--format", choices=["A4","A3","A2"], default="A4")
    cli.add_argument("--page", type=int, default=1)
    cli.add_argument("--total", type=int, default=1)
    cli.add_argument("--name", default="")
    cli.add_argument("--code", default="")
    cli.add_argument("--version", help="Версия электронного КД для графы 35")
    cli.add_argument("--demo", action="store_true")
    args = cli.parse_args()
    if args.demo and (args.format!="A4" or args.page!=1 or args.total!=1 or args.name or args.code):
        cli.error("--demo создаёт только отдельный учебный лист А4")
    drawing = Drawing(args.format)
    drawing.frame("ПРИМЕР Э3" if args.demo else args.code, "RC-фильтр" if args.demo else args.name, args.page, args.total, args.version)
    if args.demo:
        drawing.demo()
    drawing.write(args.out)
