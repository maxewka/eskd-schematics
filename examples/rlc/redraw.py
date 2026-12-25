"""Draw the seven-section passive filter used only for documentation tests."""
import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
from circuit import Circuit


def draw(double=False):
    d = Circuit("A3")
    d.frame("ПРИМЕР Э3", "Плата RLC", 1, 1, "1")
    d.label(390, 284.5, "Учебный пример", 3.5)

    def port(n, shown, x, y, labels, title, left=False):
        contacts = [(str(i), text) for i, text in enumerate(labels, 1)]
        return d.terminal("J"+str(n), contacts, x, y, left=left, shown=shown,
                          title=title, double=double)

    def element(ref, a, b, artwork, value=None, shown=None):
        d.part(ref, {"1":a, "2":b}, "".join(d.data[artwork:]), shown, value)
        del d.data[artwork:-1]

    def coil(n, x):
        start = len(d.data)
        ref = f"L{n}"
        value = ("15" if n <= 3 else "33" if n <= 5 else "47")+" мкГн"
        d.data.append(f'<path d="M{x-8} 85'+4*' a2 2 0 0 1 4 0'+'"/>')
        d.label(x, 70, ref)
        d.label(x, 77, value, 3.5, upright=True)
        element(ref, (x-8,85), (x+8,85), start, value)

    def shunt(x, y, n, value, termination=None):
        """Draw a shunt capacitor, optionally with a series resistor or strap."""
        d.wire((x,85), (x,y-.75))
        d.dot(x,85)
        d.dot(x,180)
        start = len(d.data)
        for t in (y-.75,y+.75):
            d.line(x-4,t,x+4,t)
        ref = f"C{n}"
        dx = 2 if n >= 15 else 3
        d.label(x+dx,y-6,ref,2.5,0,"start")
        d.label(x+dx,y+6,value,2.5,0,"start",True)
        element(ref, (x,y-.75), (x,y+.75), start, value)
        if termination is None:
            d.wire((x,y+.75), (x,180))
            return
        d.wire((x,y+.75), (x,145))
        start = len(d.data)
        if termination == "JP1":
            for y0 in (145,155):
                d.data.append(f'<circle cx="{x}" cy="{y0}" r=".92" fill="black" stroke="none"/>')
            d.line(x,145,x,155)
            d.label(x+4,150,"X1",3.5,0,"start")
            element("JP1", (x,145), (x,155), start, shown="X1")
        else:
            d.box(x-2,145,4,10)
            d.label(x+4,147,termination,2.5,0,"start")
            d.label(x+4,153,"68 Ом",2.5,0,"start",True)
            element(termination, (x,145), (x,155), start, "68 Ом")
        d.wire((x,155), (x,180))

    a = port(1,"XT1",55,85,["IN","COM"],"Вход")
    b = port(3,"XT2",383,85,["OUT","COM"],"Выход",True)
    p = port(2,"XP1",148,31,["TAP_NODE4","TAP_NODE3"],"Контроль")
    d.wire(a["2"], (61,93), (61,180), (376,180), (376,93), b["2"])
    d.wire(a["1"], (97,85))
    for n in range(1,8):
        x = 105+38*(n-1)
        coil(n,x)
        d.wire((x+8,85), (x+30,85) if n < 7 else b["1"])
        shunt(x+11,129,n,"47 нФ")
        if n <= 5:
            shunt(x+27,109,n+7,"10 нФ",f"R{n}")
        elif n == 6:
            shunt(x+27,109,13,"22 нФ","JP1")
        else:
            shunt(x+27,109,14,"1 нФ")
    for n in range(3):
        shunt(66+14.5*n,107+23*n,15+n,"33 нФ")
    for pin,x,y,net in [("1",238,31,"TAP_NODE4"),("2",200,39,"TAP_NODE3")]:
        d.wire(p[pin], (x,y), (x,85))
        d.dot(x,85)
        d.label(173,y-4,net,2.5)
    d.label(62,80,"IN",2.5)
    d.label(370,80,"OUT",2.5)
    d.label(102,175,"COM",2.5)
    d.label(32,208,"Указания к схеме",5,0,"start")
    notes = [
        "1. Входной сигнал подают на XT1. Выход снимают с XT2 относительно цепи COM.",
        "2. Контакты XP1 выведены с двух сторон катушки L4.",
        "3. Перемычка X1 показана замкнутой. При размыкании X1 отключается C13.",
        "4. Обозначения изделий DEMO в перечне условные. Пример служит для проверки документации.",
    ]
    for i, text in enumerate(notes):
        d.label(32,220+11*i,text,3.5,0,"start")
    return d


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    cli.add_argument("--double-head", action="store_true", help="Двойная черта под головкой таблиц контактов")
    cli.add_argument("--reference", type=Path, default=HERE/"pins.csv")
    args = cli.parse_args()
    draw(args.double_head).checked_write(args.out,args.reference)
