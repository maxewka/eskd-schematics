"""Recreate the editable teaching SVG files in a new project directory."""
import argparse
import json
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
from circuit import Circuit, catalog, connector
from multisheet import check, port

LIB = catalog()
TWO = {"A": "1", "B": "2"}
DIODE = {"A": "1", "K": "2"}


def base(meta, page):
    s = Circuit("A4")
    s.frame(meta["code"], meta["name"], page, len(meta["sheets"]), meta["version"])
    s.label(112.5, 48, meta["sheets"][page-1]["name"], 5)
    if page == 1:
        s.label(180, 284.5, meta["organization"], 2.5)
    return s


def device(s, symbol, ref, center, numbers, label, value, anchor="middle", angle=0):
    placed = LIB[symbol].place(ref, *center, angle)
    pins = {numbers[role]: point for role, point in placed.pins.items()}
    text = Circuit("A4")
    x, y = label
    text.label(x, y, ref, anchor=anchor)
    text.label(x, y+7, value, anchor=anchor, upright=True)
    s.part(ref, pins, placed.svg+"".join(text.data[1:]), value=value)
    return pins


def entry(meta):
    s = base(meta, 1)
    s.label(47, 82, "XS1")
    inp = connector([("1", "+12 В"), ("2", "Общ.")], left=False)
    plug = s.place(inp, "XS1", 47, 100, {"1": "1", "2": "2"})
    fuse = device(s, "fuse", "FU1", (88, 100), TWO, (88, 85), "0,25 А")
    diode = device(s, "schottky", "VD1", (120, 100), DIODE, (120, 85), "1N5819")
    cap = device(s, "c", "C1", (144, 140), TWO, (153, 136), "1 мкФ", "start", angle=90)
    s.wire(plug["1"], fuse["1"])
    s.wire(fuse["2"], diode["1"])
    s.wire(diode["2"], (194, 100))
    s.wire((144, 100), cap["1"])
    s.wire(cap["2"], (144, 180))
    s.wire(plug["2"], (plug["2"][0], 180), (194, 180))
    for y, key, net in [(100, "supply", "ПИТ"), (180, "common", "ОБЩ")]:
        s.dot(144, y)
        port(s, key, net, 2, 194, y, "right")
    s.label(112.5, 214, "Типы розеток и номера выводов диодов условны.")
    return s


def output(meta):
    s = base(meta, 2)
    s.label(177, 82, "XS2")
    out = connector([("1", "Вых."), ("2", "Общ.")], left=True)
    plug = s.place(out, "XS2", 177, 100, {"1": "1", "2": "2"})
    choke = device(s, "l", "L1", (73, 100), TWO, (73, 81), "47 мкГн")
    cap = device(s, "c", "C2", (96, 140), TWO, (88, 136), "10 мкФ", "end", angle=90)
    resistor = device(s, "r", "R1", (120, 120), TWO, (128, 116), "2,2 кОм", "start", angle=90)
    led = device(s, "led", "HL1", (120, 158), DIODE, (132, 154), "L-53ID", "start", angle=90)
    s.wire((31, 100), choke["1"])
    s.wire(choke["2"], plug["1"])
    s.wire(plug["2"], (plug["2"][0], 180), (31, 180))
    s.wire((96, 100), cap["1"])
    s.wire(cap["2"], (96, 180))
    s.wire((120, 100), resistor["1"])
    s.wire(resistor["2"], led["1"])
    s.wire(led["2"], (120, 180))
    for y, key, net in [(100, "supply", "ПИТ"), (180, "common", "ОБЩ")]:
        s.dot(96, y)
        s.dot(120, y)
        port(s, key, net, 1, 31, y, "left")
    return s


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    folder = cli.parse_args().project
    folder.mkdir(parents=True)
    for name in ("project.json", "pins.csv", "PE3.csv"):
        shutil.copyfile(HERE / name, folder / name)
    meta = json.loads((folder / "project.json").read_text(encoding="utf-8"))
    for draw, spec in zip((entry, output), meta["sheets"]):
        draw(meta).write(folder / spec["svg"])
    print(check(folder)["counts"])
