"""Размеры специальной таблицы портов в мм. Профиль пользователя для Э3 и Э4."""
from dataclasses import dataclass
from functools import lru_cache
import json
import math
from pathlib import Path
import re

ROW = 8
HEIGHT = 2.5
MIN_PIN = 10
MIN_NET = 15
MARGIN = 1.5
FONT = Path(__file__).resolve().parents[1] / "assets/connector-metrics.json"


@lru_cache(maxsize=1)
def metrics():
    # Only horizontal metrics. No font program or outlines are embedded.
    return json.loads(FONT.read_text(encoding="utf-8"))


def ink(text):
    """Ink span about SVG text-anchor=middle. Include italic overhang."""
    if (not isinstance(text, str) or not text or text.strip()!=text or "  " in text
            or not text.isprintable()):
        raise ValueError(f"Недопустимая ячейка таблицы {text!r}")
    font = metrics()
    x, lo, hi = 0, math.inf, -math.inf
    for ch in text:
        if ch not in font["metrics"]:
            raise ValueError(f"Нет глифа OSIFont для {ch!r}")
        step, left, right = font["metrics"][ch]
        if ch != " ":
            lo, hi = min(lo, x+left), max(hi, x+right)
        x += step
    unit = HEIGHT / font["cap"]
    return (lo-x/2)*unit, (hi-x/2)*unit


def column_width(title, values, *, print_font=None):
    """Reserve the centred ink span of both the editable SVG and the actual print face."""
    minimum = MIN_PIN if title == "Конт." else MIN_NET
    labels = [item for item in (title,*values) if item != ""]
    widest = max(max(map(abs,ink(item))) for item in labels)
    if print_font is not None:
        from drawing_print import centred_span
        widest = max(widest, max(centred_span(print_font,item,HEIGHT)/2 for item in labels))
    return max(minimum, math.ceil(2*(widest+MARGIN)))


HEAD_SHIFT = .75


def header_lines(y, double=False):
    # Special table of GOST 2.702-2011, fig. 9–10. Not a generic text table.
    return (y-HEAD_SHIFT,y+HEAD_SHIFT) if double else (y,)


@dataclass(frozen=True)
class Table:
    contacts: tuple
    pin: int
    net: int

    @property
    def width(self):
        return self.pin+self.net

    @property
    def height(self):
        return (len(self.contacts)+1)*ROW

    def cells(self, edge, first, left):
        """Column centres measured away from the contact side. Never mirror text."""
        sign = 1 if left else -1
        for i,(number,name) in enumerate((("Конт.","Цепь"),*self.contacts)):
            y = first+(i-1)*ROW
            yield edge + sign*self.pin/2, y, number
            yield edge + sign*(self.pin+self.net/2), y, name

    def pins(self, edge, first):
        return {num:(edge,first+i*ROW) for i,(num,_) in enumerate(self.contacts)}

    def draw(self, sheet, edge, first, left, *, double=False):
        """Draw directly in sheet coordinates. Return the physical contact centres."""
        origin = edge if left else edge-self.width
        top = first-ROW*1.5
        split = edge+(self.pin if left else -self.pin)
        sheet.box(origin,top,self.width,self.height,.5)
        sheet.line(split,top,split,top+self.height)
        for i in range(len(self.contacts)):
            y = top + (i+1)*ROW
            for line_y in header_lines(y,double) if not i else (y,):
                sheet.line(origin,line_y,origin+self.width,line_y,.35 if i else .5)
        for x,y,label in self.cells(edge,first,left):
            sheet.label(x,y,label,HEIGHT)
        return self.pins(edge,first)


def valid_pin(number):
    """The same physical contact syntax is used for generation and independent readback."""
    return isinstance(number, str) and bool(re.fullmatch(r"[a-zA-Zа-яА-ЯёЁ0-9._+-]+", number))


def profile(contacts):
    """One physical pin per row. User order, alphanumeric pin identifiers."""
    entries = tuple(contacts)
    if not entries:
        raise ValueError("Пустая таблица контактов")
    seen=set()
    for entry in entries:
        if not isinstance(entry,(tuple,list)) or len(entry)!=2:
            raise ValueError("Нужны пары номер, имя цепи")
        number,text = entry
        if not valid_pin(number) or number in seen:
            raise ValueError(f"Недопустимый или повторный контакт {number!r}")
        if not isinstance(text,str) or not text:
            raise ValueError(f"Проверь имя цепи контакта {number}")
        seen.add(number)
    return Table(tuple((n,t) for n,t in entries),
                 column_width("Конт.",[n for n,_ in entries]),
                 column_width("Цепь",[t for _,t in entries]))
