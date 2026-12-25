"""Generate the test attenuator in a new file, with an independent pin table."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))
from circuit import Circuit, catalog


def draw():
    sheet = Circuit("A4")
    sheet.frame("ПРИМЕР Э3", "Аттенюатор", 1, 1, "1")
    sheet.label(112,60,"Т-образный аттенюатор",5)
    a = sheet.terminal("XS1", [("1","ВХ"),("2","Общ.")],57,110)
    b = sheet.terminal("XS2", [("1","ВЫХ"),("2","Общ.")],167,110,left=True)
    lib = catalog()
    rs = []
    for i,(x,y,angle,value) in enumerate([(83,110,0,"16,5"),(112,137,90,"66,5"),(141,110,0,"16,5")],1):
        ref = f"R{i}"
        placed = lib["r"].place(ref, x, y, angle)
        pins = {"1": placed.pins["A"], "2": placed.pins["B"]}
        rs.append(pins)
        start = len(sheet.data)
        tx,ty = (x+16,y-3) if angle else (x,y-14)
        sheet.label(tx,ty,ref)
        sheet.label(tx,ty+7,value+" Ом",upright=True)
        art = placed.svg + "".join(sheet.data[start:])
        del sheet.data[start:]
        sheet.part(ref, pins, art, value=value+" Ом")
    r,s,t = rs
    sheet.wire(a["1"],r["1"])
    sheet.wire(r["2"],t["1"])
    sheet.wire(t["2"],b["1"])
    sheet.wire((112,110),s["1"])
    sheet.wire(s["2"],(112,164))
    sheet.wire(a["2"],(57,164),(167,164),b["2"])
    sheet.dot(112,110)
    sheet.dot(112,164)
    sheet.label(112,193,"Сопротивления источника и нагрузки по 50 Ом.")
    sheet.label(180,284.5,"Учебный пример",3)
    return sheet


if __name__ == "__main__":
    draw().checked_write(Path(sys.argv[1]), Path(__file__).with_name("pins.csv"))
