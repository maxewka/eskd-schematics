"""Small SVG construction API for single-sheet electrical drawings in mm."""
import argparse
import json
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory

from connectivity import layout, trace, verify, read_pins
from sheet import Drawing
from symbols import catalog, connector
from connectors import profile, valid_pin, ROW


class Circuit(Drawing):
    """Wires/pins carry explicit metadata for independent verification after export."""

    def __init__(self, fmt):
        super().__init__(fmt)
        self.refs = set()
        self.annotations = set()

    def label(self, x, y, s, size=3.5, rotate=0, anchor="middle", upright=False):
        if anchor not in ("middle", "start", "end"):
            raise ValueError("Недопустимая привязка текста")
        h = min((2.5, 3.5, 5, 7, 10, 14, 20), key=lambda v: abs(size-v))
        style = "normal" if upright else "italic"
        # OSIFont: measured cap height in font units, with the baseline near mid-box.
        self.data.append(f'<text x="{x}" y="{y+h*.49}" transform="rotate({rotate} {x} {y})" '
                         f'text-anchor="{anchor}" fill="black" stroke="none" font-family="osifont" '
                         f'font-style="{style}" font-size="{h*2048/1511:.5f}">{escape(str(s))}</text>')

    def wire(self, *points):
        if len(points) < 2:
            raise ValueError("Для линии нужны начало и конец")
        for (x, y), (a, b) in zip(points, points[1:]):
            if (x == a) == (y == b):
                raise ValueError("Проверь нулевой или наклонный отрезок")
            self.data.append(f'<line data-eskd="wire" x1="{x}" y1="{y}" x2="{a}" y2="{b}"/>')

    def dot(self, x, y):
        self.data.append(f'<circle data-eskd="junction" cx="{x}" cy="{y}" r=".92" '
                         'fill="black" stroke="none"/>')

    def part(self, ref, pins, artwork, shown=None, value=None, *, side=None):
        """Add one component. Pin keys are physical terminal numbers, not role names."""
        shown = shown or ref
        if not ref or not shown or ref in self.refs or shown in self.annotations:
            raise ValueError(f"Пустая или повторная позиция {ref} / {shown}")
        if not pins or any(not isinstance(n, str) or not n for n in pins):
            raise ValueError(f"{ref}: номера контактов нужны в виде непустых строк")
        self.refs.add(ref)
        self.annotations.add(shown)
        attrs = escape(json.dumps(pins, ensure_ascii=False, separators=(",", ":")))
        extra = f' data-value="{escape(value)}"' if value else ""
        if side:
            extra += f' data-connector="compact" data-side="{side}"'
        self.data.append(f'<g data-eskd="part" data-ref="{escape(ref)}" '
                         f'data-position="{escape(shown)}" data-pins="{attrs}"{extra}>{artwork}</g>')

    def terminal(self, ref, contacts, edge, first, *, left=False, shown=None, title="", double=False):
        """Place a compact table. Anchor by the wire side and the first pin, in mm."""
        table = profile(contacts)
        start = edge if left else edge-table.width
        top = first-ROW*1.5
        if not (21<=start and start+table.width<=self.w-6 and 13<=top and top+table.height<=self.h-6):
            raise ValueError(f"{ref}. Таблица вышла за рабочее поле")
        if not isinstance(title,str) or (title and (not title.isprintable() or title.strip()!=title)):
            raise ValueError(f"{ref}. Нужна однострочная подпись")
        index = len(self.data)
        pins = table.draw(self,edge,first,left,double=double)
        self.label(start,top-5,(shown or ref)+("   "+title if title else ""),3.5,0,"start")
        art = "".join(self.data[index:])
        del self.data[index:]
        self.part(ref,pins,art,shown,side="left" if left else "right")
        return pins

    def place(self, symbol, ref, x, y, numbers, angle=0, shown=None):
        """Map every library role to a distinct physical pin before drawing."""
        placed = symbol.place(shown or ref, x, y, angle)
        if (not isinstance(numbers, dict) or set(numbers) != set(placed.pins)
                or not all(map(valid_pin, numbers.values())) or len(set(numbers.values())) != len(numbers)):
            raise ValueError(f"{ref}: требуется однозначная распиновка {sorted(placed.pins)}")
        if symbol.pin_numbers and numbers != symbol.single_pins():
            raise ValueError(f"{ref}. Номера выводов расходятся с распиновкой УГО {symbol.key}")
        pins = {numbers[role]: xy for role, xy in placed.pins.items()}
        self.part(ref, pins, placed.svg, shown)
        return pins

    def auto_positions(self, refs):
        """Place selected designations above or right after drawing all wires."""
        from autopos import position
        return position(self, refs)

    def checked_write(self, dest, reference):
        """Validate serialized geometry before creating the destination file."""
        with TemporaryDirectory() as tmp:
            file = Path(tmp) / "check.svg"
            self.write(file)
            verify(read_pins(reference), trace(*layout(file)))
            with dest.open("xb") as out:
                out.write(file.read_bytes())


def example():
    s = Circuit("A4")
    s.frame("ПРИМЕР Э3", "RC-фильтр", 1, 1, "1")
    library = catalog()
    s.label(112.5, 49, "Фильтр нижних частот", 5)
    parts = {"A": "1", "B": "2"}
    r = s.place(library["r"], "R1", 90, 112, parts)
    c = s.place(library["c"], "C1", 120, 139, parts, angle=90)
    for x, name, signal, side in [(48, "XS1", "ВХ", False), (177, "XS2", "ВЫХ", True)]:
        block = connector([("1", signal), ("2", "Общ.")], left=side)
        s.label(x, 95, name)
        plug = s.place(block, name, x, 112, {"1": "1", "2": "2"})
        if side:
            s.wire(r["2"], plug["1"])
        else:
            s.wire(plug["1"], r["1"])
        xpin = plug["2"][0]
        s.wire(plug["2"], (xpin, 166), (120, 166))
    s.wire((120, 112), c["1"])
    s.wire(c["2"], (120, 166))
    s.dot(120, 112)
    s.dot(120, 166)
    s.label(90, 99, "R1")
    s.label(90, 105, "1 кОм", upright=True)
    s.label(129, 136, "C1", anchor="start")
    s.label(129, 143, "100 нФ", anchor="start", upright=True)
    s.label(112.5, 207, "Типы разъёмов указаны условно.")
    s.label(180, 284.5, "Учебный пример", 3)
    return s


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    args = cli.parse_args()
    example().checked_write(args.out, Path(__file__).resolve().parents[1] / "examples/rc-pins.csv")
