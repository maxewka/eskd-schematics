"""Generate a KiCad drawing sheet using the geometry of sheet.py."""
import argparse
from pathlib import Path
from sheet import Drawing


class Worksheet(Drawing):
    def __init__(self):
        super().__init__("A4")
        self.items = []
        self.on_left = True
        self.option = ""

    def coord(self, x, y):
        left = self.on_left or y <= 19
        top = y <= 19
        dx = x if left else self.w-x
        dy = y if top else self.h-y
        return f"{dx:g} {dy:g} {'l' if left else 'r'}{'t' if top else 'b'}corner"

    def add(self, kind, props):
        self.items.append(f'  ({kind} (name "e{len(self.items)}") (option {self.option}) {props})')

    def line(self, x, y, a, b, weight=.35):
        self.add("line", f"(start {self.coord(x,y)}) (end {self.coord(a,b)}) (linewidth {weight})")

    def box(self, x, y, w, h, weight=.35):
        if w == 185 and h == 287:
            self.items.append(f'  (rect (name "border{self.option}") (option {self.option}) (start 20 5 ltcorner) (end 5 5 rbcorner) (linewidth .7))')
            return
        if w == 185:
            self.on_left = False
        self.add("rect", f"(start {self.coord(x,y)}) (end {self.coord(x+w,y+h)}) (linewidth {weight})")

    def label(self, x, y, s, size=3.5, rotate=0):
        s = {"Лист 1":"Лист %S","Листов 2":"Листов %N","2":"%S","Формат A4":"Формат %Z"}.get(str(s),str(s))
        s = s.replace("№", "N°")  # KiCad stroke font lacks the numero sign.
        if s=="Копировал":
            self.on_left=True
        if s=="Формат %Z":
            self.on_left=False
        if not s:
            return
        maxlen = 66 if s=="%T" or y<20 else 105 if s=="%C0" else 0
        # KiCad drawing-sheet heights are in mm. Its hidden SVG em is 4/3 of the cap.
        # Multiplying by the legacy OSIFont ratio here a second time shrinks the print.
        height = min((2.5, 3.5, 5, 7, 10), key=lambda h:abs(size-h))
        props = f"(pos {self.coord(x,y)}) (rotate {-rotate}) (justify center) (font (size {height} {height}) (linewidth 0.25))"
        if maxlen:
            props += f" (maxlen {maxlen})"
        self.add(f'tbtext "{s}"',props)

    def generate(self, electronic=False):
        for page,option in [(1,"page1only"),(2,"notonpage1")]:
            self.option = option
            self.on_left = True
            self.frame("%C0","%T",page,2,"%C6" if electronic else None)
        return ("(page_layout\n  (setup (textsize 2.5 2.5) (linewidth 0.35) (textlinewidth 0.25)"
                " (left_margin 0) (right_margin 0) (top_margin 0) (bottom_margin 0))\n"+
                "\n".join(self.items)+"\n)\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    cli.add_argument("--electronic", action="store_true", help="Графа 35, комментарий 7")
    args = cli.parse_args()
    with args.out.open("x", encoding="utf-8") as f:
        f.write(Worksheet().generate(args.electronic))
