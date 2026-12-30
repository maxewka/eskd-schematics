"""Editable schematic symbols, with semantic anchors in millimetres. Python 3.9+."""
import argparse
import json
import math
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from html import escape
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from connectors import profile, header_lines, valid_pin, ROW

BLACK = "#111111"
TEAL = "#006c65"
INK = "#143442"
GRAY = "#405963"
RULE = "#9eafb5"
NUMBER = r"[a-zA-Zа-яА-ЯёЁ0-9._+-]+"
# Cap-height correction for the osifont-italic build used for the sample PDF.
SMALL, NORMAL = 2.5*2048/1511, 3.5*2048/1511
STATUS = "Учебный образец. Нормативная геометрия требует сверки."
STYLE = ('fill="none" stroke="black" stroke-width="0.35" '
         'stroke-linecap="round" stroke-linejoin="round"')


# Page/table pointers refer to the printed title of the edition, not the file name.
CHECKS = {
    "r": "табл. 1, поз. 1 и табл. 6, поз. 1",
    "pot": "табл. 1, поз. 4",
    "trim": "табл. 1, поз. 9 и табл. 6, поз. 5",
    "shunt4": "табл. 1, поз. 3",
    "fuse": "табл. 3, поз. 2 и ГОСТ 2.747-68, поз. 12",
    "c": "табл. 4, поз. 1 и табл. 6, поз. 9",
    "c_pol": "табл. 4, поз. 1",
    "c_el": "табл. 4, поз. 2а и табл. 6, поз. 10",
    "c_el_np": "табл. 4, поз. 2б и табл. 6, поз. 10",
    "c_var": "табл. 4, поз. 8 и табл. 6, поз. 12",
    "l": "табл. 2, поз. 1",
    "l_core": "табл. 2, поз. 8",
    "l_powder": "табл. 2, поз. 5",
    "l_tap": "табл. 2, поз. 3",
    "xfmr": "построение по п. 4, табл. 1, поз. 1 и 2а",
    "earth": "табл. 6б, поз. 1",
    "chassis": "табл. 6б, поз. 4",
    "tee": "табл. 6в, поз. 6",
    "cross": "табл. 6в, поз. 5",
    "test": "табл. 6а, поз. 7",
    "diode": "табл. 5, поз. 1",
    "zener": "табл. 5, поз. 4а",
    "schottky": "табл. 5, поз. 9",
    "led": "табл. 5, поз. 10",
    "photo": "табл. 9, поз. 2",
    "npn": "построение по табл. 1 и 7",
    "pnp": "табл. 7, поз. 1а",
    "nmos": "табл. 8, поз. 4",
    "pmos": "построение по табл. 8, поз. 3а и 4",
    "njfet": "табл. 8, поз. 1",
    "no": "п. 1.3, перечисление 1",
    "nc": "п. 1.3, перечисление 2",
    "spdt": "п. 1.3, перечисление 3",
    "pin": "табл. 5, поз. 1, штырь",
    "socket": "табл. 5, поз. 1, гнездо",
    "and2": "табл. 2, поз. 41 и табл. 3",
    "nand2": "табл. 2, поз. 41 и табл. 3, поз. 4",
    "not1": "табл. 6, поз. 1",
    "or2": "табл. 2, поз. 41 и табл. 3",
    "conn": "п. 5.3.25, рис. 9",
    "pe": "табл. 6б, поз. 3",
    "quiet": "табл. 6б, поз. 2",
    "equipotential": "табл. 6б, поз. 5",
    "removable": "табл. 5, поз. 2",
    "permanent": "табл. 5, поз. 3",
    "zener_bi": "табл. 5, поз. 4б",
    "varicap": "табл. 5, поз. 6",
    "pjfet": "табл. 8, поз. 2",
    "nmos_dep": "табл. 8, поз. 3г",
    "pmos_dep": "табл. 8, поз. 3в",
    "nor2": "табл. 2, поз. 41 и табл. 3, поз. 4",
    "xor2": "табл. 2, поз. 41",
    "xnor2": "табл. 2, поз. 41 и табл. 3, поз. 4",
    "nand3": "табл. 6, поз. 2",
    "nor3": "табл. 6, поз. 4",
    "i_source": "табл. 6н, поз. 6",
    "u_source": "табл. 6н, поз. 7",
    "ammeter": "поз. 1а, прим. 2а и ГОСТ 2.747-68, поз. 10",
    "voltmeter": "поз. 1а, прим. 2б и ГОСТ 2.747-68, поз. 10",
    "scope": "поз. 4 и ГОСТ 2.747-68, поз. 10",
    "cell": "табл. 1, поз. 1 и приложение, поз. 1",
    "battery": "табл. 1, поз. 2",
    "thermocouple": "табл. 2, поз. 1 и приложение, поз. 2",
    "coil": "табл. 1 и 2, поз. 1",
    "piezo": "табл. 1, поз. 1а и приложение 2, поз. 1а",
    "lamp": "табл. 2, поз. 1 и п. 4",
    "antenna": "табл. 1, поз. 1а",
    "ptc": "табл. 1, поз. 13а",
    "ntc": "табл. 1, поз. 13а",
    "varistor": "табл. 1, поз. 14",
    "photo_r": "табл. 9, поз. 1а",
    "photo_npn": "табл. 9, поз. 4б",
    "opto_d": "табл. 10, поз. 1",
    "opto_npn": "табл. 10, поз. 5б",
    "opto_r": "табл. 10, поз. 3",
    "opamp": "табл. 4, поз. 1.1",
    "amp_inv": "табл. 4, поз. 1.2",
    "amp_dual": "табл. 4, поз. 1.3",
    "sum": "построение по пп. 1.2–1.4 и табл. 3, поз. 20",
    "multiply": "построение по пп. 1.2–1.4 и табл. 3, поз. 22",
    "ucc27211d": "пп. 1.1–1.4, 1.8–1.9.2, табл. 2. Проектная функция DRV.",
    "ry8310": "пп. 1.1–1.4, 1.8–1.9.2, табл. 2. Проектная функция DC/DC.",
    "sn74lvc125ad": "табл. 2, 3, 4, 5 и п. 2.3.11. Составной пример.",
    "sir570dp": "построение по табл. 5 и 8. Составной пример.",
}


def line(x, y, a, b, weight=.35, color="black"):
    return (f'<path d="M{x} {y} L{a} {b}" stroke-width="{weight}" '
            f'stroke="{color}"/>')


def path(d):
    return f'<path d="{d}"/>'


def box(x, y, w, h):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}"/>'


def dot(x, y, radius=.8, color="black"):
    return f'<circle cx="{x}" cy="{y}" r="{radius}" fill="{color}" stroke="none"/>'


def ring(x, y, radius=1):
    return f'<circle cx="{x}" cy="{y}" r="{radius}"/>'


def arrow(x, y, a, b, size=1.8):
    angle = math.degrees(math.atan2(b-y, a-x))
    head = (f'<path d="M0 0 L{-size} {-size*.35} V{size*.35} Z" '
            f'transform="translate({a} {b}) rotate({angle:g})" fill="black" stroke="none"/>')
    return line(x, y, a, b) + head


def label(x, y, text, em=SMALL, align="middle", color=BLACK, bold=False, technical=True):
    if not isinstance(text, str) or re.search(r"[\x00-\x1f]", text):
        raise ValueError("Ожидалась текстовая строка без управляющих символов")
    family = ("osifont, Liberation Sans, sans-serif" if technical
              else "Liberation Sans, Arial, sans-serif")
    style = "italic" if technical else "normal"
    weight = "bold" if bold else "normal"
    return (f'<text x="{x:g}" y="{y+.335*em:g}" font-family="{family}" '
            f'font-size="{em:g}" font-weight="{weight}" font-style="{style}" '
            f'fill="{color}" stroke="none" text-anchor="{align}">{escape(text)}</text>')


def document(w, h, content, title, centered=False):
    origin = f"{-w/2:g} {-h/2:g}" if centered else "0 0"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:g}mm" height="{h:g}mm" '
            f'viewBox="{origin} {w:g} {h:g}" {STYLE}>\n<title>{escape(title)}</title>\n'
            f'<desc>{STATUS}</desc>\n{content}\n</svg>\n')


@dataclass
class Placement:
    svg: str
    pins: dict


@dataclass
class Symbol:
    key: str
    title: str
    standard: str
    # Each lead starts at a connection point and ends at the drawing of the body.
    leads: dict
    body: str
    joins: tuple = ()
    fixed: bool = False
    size: tuple = (32, 32)
    package: str = ""
    pin_numbers: dict = field(default_factory=dict)
    source: str = ""
    port_side: str = ""

    def __post_init__(self):
        if not re.fullmatch(r"[a-z][a-z0-9_]*", self.key):
            raise ValueError(f"Недопустимый ключ УГО {self.key!r}")
        def finite(value):
            return type(value) in (float, int) and math.isfinite(value)

        if (not isinstance(self.size, (list, tuple)) or len(self.size) != 2 or
                not all(finite(v) and v > 0 for v in self.size)):
            raise ValueError(f"{self.key}. Нужны два положительных размера УГО")
        if self.port_side not in ("", "left", "right") or (self.port_side and not self.fixed):
            raise ValueError("Проверь сторону и запрет поворота таблицы")
        if not isinstance(self.leads, dict) or not self.leads:
            raise ValueError("Проверь наличие выводов")
        anchors = set()
        for role, xy in self.leads.items():
            if (not isinstance(role, str) or not role or not role.isprintable() or role.strip() != role
                    or not isinstance(xy, (tuple, list)) or len(xy) != 4 or not all(map(finite, xy))
                    or xy[:2] == xy[2:] or not all(abs(v) < limit/2 for v, limit in zip(xy, self.size * 2))):
                raise ValueError(f"{self.key}: неверная линия вывода {role}")
            anchor = tuple(xy[:2])
            if anchor in anchors:
                raise ValueError("Совпадение координат выводов")
            anchors.add(anchor)
        if (not isinstance(self.joins, (tuple, list)) or
                any(not isinstance(group, (list, tuple)) or not all(isinstance(n, str) for n in group)
                    or len(group) < 2 or len(set(group)) != len(group) or not set(group) <= self.leads.keys()
                    for group in self.joins)):
            raise ValueError("Проверь внутренние соединения")
        if not isinstance(self.pin_numbers, dict):
            raise ValueError("Нужна таблица номеров выводов")
        if self.pin_numbers:
            if self.leads.keys() != self.pin_numbers.keys() or any(
                    not isinstance(group, (tuple, list)) or not group or not all(map(valid_pin, group))
                    for group in self.pin_numbers.values()):
                raise ValueError("Проверь соответствие ролей и номеров выводов")
            numbers = [n for group in self.pin_numbers.values() for n in group]
            if len(set(numbers)) != len(numbers):
                raise ValueError("Повторный номер физического вывода")

    def single_pins(self):
        """Mapping for Circuit.place only when each role has one physical terminal."""
        if not self.pin_numbers or any(len(group) != 1 for group in self.pin_numbers.values()):
            raise ValueError(f"{self.key}: нет однозначной распиновки")
        return {k: group[0] for k, group in self.pin_numbers.items()}

    def place(self, instance, x=0, y=0, angle=0):
        """Return SVG and matching connection points. Positive angles turn clockwise."""
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9._-]*", instance):
            raise ValueError("Нужен уникальный идентификатор SVG, например VT1 или DD1.2")
        if not all(type(v) in (float, int) and math.isfinite(v) for v in (x, y)):
            raise ValueError("Ожидались конечные координаты")
        if type(angle) is not int or angle not in (0, 90, 180, 270) or (self.fixed and angle):
            raise ValueError(f"{self.key}: недопустимый поворот")
        pins = {}
        content = []
        for name, (u, v, a, b) in self.leads.items():
            dx, dy = {0: (u, v), 90: (-v, u), 180: (-u, -v), 270: (v, -u)}[angle]
            pins[name] = (x+dx, y+dy)
            content.append(f'<path data-port="{escape(name)}" d="M{u} {v} L{a} {b}"/>')
        port_json = escape(json.dumps(pins, separators=(",", ":")))
        port = f' data-connector="compact" data-side="{self.port_side}"' if self.port_side else ""
        header = (f'<g id="{instance}" data-symbol="{self.key}" data-status="draft"{port} '
                  f'data-pins-mm="{port_json}" transform="translate({x} {y}) rotate({angle})" {STYLE}>')
        return Placement("\n".join([header, *content, self.body, "</g>"]), pins)

    def metadata(self):
        return dict(title=self.title, file=f"svg/{self.key}.svg", reference=self.standard,
                    geometry=STATUS, check=CHECKS.get(self.key, ""),
                    pins_mm=self.place(self.key).pins, size_mm=self.size,
                    angles_deg=[0] if self.fixed else [0, 90, 180, 270],
                    direct_connections=self.joins, package=self.package,
                    pin_numbers=self.pin_numbers, pin_source=self.source)

    def svg(self, angle=0):
        w, h = self.size if angle % 180 == 0 else self.size[::-1]
        return document(w, h, self.place(self.key, angle=angle).svg, self.title, centered=True)


def pair(edge, roles=("A", "B")):
    return {roles[0]: (-12, 0, -edge, 0), roles[1]: (12, 0, edge, 0)}


def passives():
    rc = "2.728-74"
    r = box(-5, -2, 10, 4)
    yield Symbol("r", "Резистор", rc, pair(5), r)
    lead = dict(pair(5), W=(0, -12, 0, -6))
    yield Symbol("pot", "Переменный резистор", rc, lead, r + arrow(0, -6, 0, -2))
    yield Symbol("trim", "Подстроечный резистор", rc, dict(pair(5), W=(12, -4, 0, -4)),
                 r + line(0, -6, 0, -2))
    kelvin = dict(pair(5, ("I1", "I2")), V1=(-5, -10, -5, -2), V2=(5, -10, 5, -2))
    yield Symbol("shunt4", "Шунт с отводами", rc, kelvin, r)
    yield Symbol("fuse", "Плавкий предохранитель", "2.727-68", pair(5),
                 box(-5, -2, 10, 4) + line(-5, 0, 5, 0))
    plates = path("M-.75 -4 V4 M.75 -4 V4")
    plus = path("M-6.5 -5.5 H-3.5 M-5 -7 V-4")
    yield Symbol("c", "Конденсатор", rc, pair(.75), plates)
    yield Symbol("c_pol", "Поляризованный", rc, pair(.75, ("P", "N")), plates + plus)
    # Table 4, item 2a has one outlined plate (P). The dimensioned
    # illustration in table 6, item 10 shows the non-polar variant.
    polar = box(-1.5, -4, 1.5, 8) + path("M1.5 -4 V4")
    yield Symbol("c_el", "Электролитический", rc, pair(1.5, ("P", "N")), polar + plus)
    contours = box(-2.25, -4, 1.5, 8) + box(.75, -4, 1.5, 8)
    yield Symbol("c_el_np", "Неполярный электролит", rc, pair(2.25), contours)
    yield Symbol("c_var", "Переменная ёмкость", rc, pair(.75), plates + arrow(-6, 6, 6, -6, 2.5))

    magnetic = "2.723-68"
    winding = path("M-8 0" + " a2 2 0 0 1 4 0"*4)
    yield Symbol("l", "Катушка", magnetic, pair(8), winding)
    yield Symbol("l_core", "Ферромагнитный сердечник", magnetic, pair(8),
                 winding + line(-8, -4, 8, -4))
    yield Symbol("l_powder", "Магнитодиэлектрик", magnetic, pair(8),
                 winding + path("M-7.75 -4 h2.75 m1.5 0 h2.75 m1.5 0 h2.75 m1.5 0 h2.75"))
    yield Symbol("l_tap", "Катушка с отводом", magnetic, dict(pair(8), TAP=(0, 10, 0, 0)),
                 winding)
    transformer = {"P1": (-12, -8, -5, -8), "P2": (-12, 8, -5, 8),
                   "S1": (12, -8, 5, -8), "S2": (12, 8, 5, 8)}
    coils = path("M-5 -8" + " a2 2 0 0 1 0 4"*4 + " M5 -8" + " a2 2 0 0 0 0 4"*4)
    yield Symbol("xfmr", "Трансформатор", magnetic, transformer,
                 coils + line(0, -8, 0, 8) + dot(-7, -6) + dot(7, -6))

    common = "2.721-74"
    yield Symbol("earth", "Заземление", common, {"E": (0, -10, 0, 0)},
                 path("M-6 0 H6 M-4 2 H4 M-2 4 H2"), fixed=True)
    yield Symbol("chassis", "Соединение с корпусом", common, {"CH": (0, -10, 0, 0)},
                 path("M-5 0 H5 M-5 0 l-2 4 M0 0 l-2 4 M5 0 l-2 4"), fixed=True)
    tee = dict(pair(2, ("L", "R")), B=(0, 10, 0, 2))
    yield Symbol("tee", "Ответвление", common, tee, path("M-2 0 H2 M0 0 V2") + dot(0, 0, 1),
                 (("L", "R", "B"),))
    yield Symbol("cross", "Без соединения", common, dict(tee, T=(0, -10, 0, -2)),
                 path("M-2 0 H2 M0 -2 V2"), (("L", "R"), ("T", "B")))
    yield Symbol("test", "Контрольная точка", common, {"TP": (0, 10, 0, 0)}, dot(0, 0, 1.3))


def mosfet(p_channel, depletion=False):
    channel = "M-2 -6 V6" if depletion else "M-2 -6 V-4 M-2 -1 V1 M-2 4 V6"
    body = path("M-4 -1 V5 M-2 -5 H4 M-2 5 H4 " + channel)
    if not depletion:
        body += path("M4 0 V5") + dot(4, 5, .65)
    end = 2 if depletion else 4
    bulk = arrow(-2, 0, end, 0, 2.4) if p_channel else arrow(end, 0, -2, 0, 2.4)
    return body + bulk


def fet_leads(junction=False):
    return {"G": (-12, 5, -6 if junction else -4, 5),
            "D": (4, -12, 4, -5), "S": (4, 12, 4, 5)}


def jfet(p_channel):
    gate = arrow(-2, 5, -6, 5, 2.4) if p_channel else arrow(-6, 5, -2, 5, 2.4)
    return path("M-2 -8 V8 M-2 -5 H4 M-2 5 H4") + gate


DIODE = path("M-3 -3.5 L3 0 L-3 3.5 Z M-3 0 H3")


def semiconductors():
    sem = "2.730-73"
    leads = pair(3, ("A", "K"))
    body = DIODE
    diode = body + line(3, -3.5, 3, 3.5)
    yield Symbol("diode", "Диод", sem, leads, diode)
    yield Symbol("zener", "Стабилитрон", sem, leads,
                 body + path("M3 -3.5 V3.5 H.75"))
    yield Symbol("schottky", "Диод Шоттки", sem, leads,
                 body + path("M4.6 -2.5 V-4.5 H3 V4.5 H1.4 V2.5"))
    yield Symbol("led", "Светодиод", sem, leads,
                 diode + arrow(-2, -5, 2, -9) + arrow(1, -5, 5, -9))
    yield Symbol("photo", "Фотодиод", sem, leads,
                 diode + arrow(-5, -9, -1, -5) + arrow(-2, -9, 2, -5))
    bjt = {"B": (-12, 0, -4.5, 0), "C": (6, -12, 6, -7.5), "E": (6, 12, 6, 7.5)}
    base = line(-4.5, -5.25, -4.5, 5.25) + line(-4.5, -2, 6, -7.5)
    yield Symbol("npn", "Биполярный NPN", sem, bjt, base + arrow(-4.5, 2, 6, 7.5, 3.4))
    yield Symbol("pnp", "Биполярный PNP", sem, bjt, base + arrow(6, 7.5, -4.5, 2, 3.4))
    yield Symbol("nmos", "МОП с n-каналом", sem, fet_leads(), mosfet(False))
    yield Symbol("pmos", "МОП с p-каналом", sem, fet_leads(), mosfet(True))
    yield Symbol("njfet", "Полевой, n-канал, p–n-переход", sem, fet_leads(True), jfet(False))


def connector(contacts, left=True, key="conn", *, double=False):
    """Build a pin table. contacts = [(printed pin number, circuit name), ...]."""
    table = profile(contacts)
    w, h = table.width, table.height
    sign = -1 if left else 1
    edge = sign*w/2
    first = -h/2 + 1.5*ROW
    split = edge-sign*table.pin
    body = box(-w/2,-h/2,w,h) + line(split,-h/2,split,h/2)
    for x,y,text in table.cells(edge,first,left):
        body += label(x,y,text)
    leads, numbers = {}, {}
    for i,(n,(_,y)) in enumerate(table.pins(edge,first).items()):
        v = y-ROW/2
        for line_y in header_lines(v,double) if not i else (v,):
            body += line(-w/2,line_y,w/2,line_y,.35 if i else .5)
        leads[n] = (edge+sign*7,y,edge,y)
        numbers[n] = [n]
    return Symbol(key, "Таблица контактов", "2.702-2011", leads, body,
                  fixed=True, size=(w+20, h+6), pin_numbers=numbers, port_side="left" if left else "right",
                  source="Номера из входной таблицы. Проверь вид разъёма и ключ.")


def switching():
    switch = "2.755-87"
    yield Symbol("no", "Замыкающий контакт", switch, pair(4, ("COM", "NO")),
                 line(-4, 0, 3, -4))
    yield Symbol("nc", "Размыкающий контакт", switch,
                 {"COM": (-12, 0, -4, 0), "NC": (12, 0, 4, 0)},
                 path("M-4 0 L6 -5 M4 0 V-6"), (("COM", "NC"),))
    yield Symbol("spdt", "Переключающий контакт", switch,
                 {"COM": (-12, 0, -4, 0), "NC": (12, -8, 4, -8), "NO": (12, 0, 4, 0)},
                 path("M-4 0 L6 -5 M4 -8 V-2"), (("COM", "NC"),))
    yield Symbol("pin", "Штырь", switch, {"P": (-12, 0, -4, 0)}, box(-4, -1.5, 10, 3))
    yield Symbol("socket", "Гнездо", switch, {"S": (12, 0, 0, 0)},
                 path("M-3 -3 Q3 0 -3 3"))

    yield logic("and2", "И", "&")
    yield logic("nand2", "И-НЕ", "&", inverse=True)
    yield logic("not1", "НЕ", "1", 1, inverse=True)
    yield logic("or2", "ИЛИ", "≥1")
    yield connector([("1", "+V"), ("2", "0V")])


def logic(key, name, fun, count=2, inverse=False):
    if count not in (1, 2, 3):
        raise ValueError("Шаблон поддерживает от одного до трёх входов")
    leads = {}
    for i, role in enumerate("ABC"[:count]):
        y = 6*i-3*(count-1)
        leads[role] = (-12, y, -6, y)
    leads["Y"] = (12, 0, 8 if inverse else 6, 0)
    hh = max(6, 3*count)
    body = box(-6, -hh, 12, 2*hh) + label(0, 4-hh, fun, NORMAL)
    return Symbol(key, name, "2.743-91", leads, body + (ring(7, 0) if inverse else ""), fixed=True)


def additional():
    common = "2.721-74"
    earth = path("M-5 0 H5 M-3 2 H3 M-1 4 H1")
    yield Symbol("pe", "Защитное заземление", common, {"PE": (0, -12, 0, 0)},
                 earth + ring(0, 0, 7.5), fixed=True)
    yield Symbol("quiet", "Бесшумное заземление", common, {"E": (0, -12, 0, 0)},
                 earth + path("M-7.5 0 A7.5 7.5 0 0 1 7.5 0"), fixed=True)
    yield Symbol("equipotential", "Эквипотенциальность", common, {"EQ": (0, -10, 0, 0)},
                 path("M-5 0 H5 L0 8.66 Z"), fixed=True)
    yield Symbol("removable", "Разборное соединение", "2.755-87", pair(1.3), ring(0, 0, 1.3),
                 (("A", "B"),))
    yield Symbol("permanent", "Неразборное соединение", "2.755-87", pair(1.3), dot(0, 0, 1.3),
                 (("A", "B"),))

    sem = "2.730-73"
    yield Symbol("zener_bi", "Двусторонний стабилитрон", sem, pair(6),
                 path("M-6 -3.5 V3.5 L0 0 Z M6 -3.5 V3.5 L0 0 Z M-6 0 H6 M2 -3.5 H0 V3.5 H-2"))
    yield Symbol("varicap", "Варикап", sem, {"A": (-12, 0, -3, 0), "K": (12, 0, 4.5, 0)},
                 DIODE + path("M3 -3.5 V3.5 M4.5 -3.5 V3.5"))
    yield Symbol("pjfet", "Полевой, p-канал, p–n-переход", sem, fet_leads(True), jfet(True))
    yield Symbol("nmos_dep", "МОП обеднённого типа, n", sem, fet_leads(), mosfet(False, True))
    yield Symbol("pmos_dep", "МОП обеднённого типа, p", sem, fet_leads(), mosfet(True, True))

    yield logic("nor2", "ИЛИ-НЕ", "≥1", inverse=True)
    yield logic("xor2", "Исключающее ИЛИ", "=1")
    yield logic("xnor2", "Эквивалентность", "=1", inverse=True)
    yield logic("nand3", "3И-НЕ", "&", 3, inverse=True)
    yield logic("nor3", "3ИЛИ-НЕ", "≥1", 3, inverse=True)

    vertical = {"A": (0, -12, 0, -5), "B": (0, 12, 0, 5)}
    yield Symbol("i_source", "Идеальный источник тока", common, vertical,
                 ring(0, 0, 5) + line(-5, 0, 5, 0))
    yield Symbol("u_source", "Идеальный источник напряжения", common, vertical,
                 ring(0, 0, 5) + line(0, -5, 0, 5))
    for key, name, char in [("ammeter", "Амперметр", "A"), ("voltmeter", "Вольтметр", "V")]:
        yield Symbol(key, name, "2.729-68", pair(5), ring(0, 0, 5) + label(0, 0, char, NORMAL), fixed=True)
    yield Symbol("scope", "Осциллоскоп", "2.729-68", pair(5, ("IN", "REF")),
                 ring(0, 0, 5) + path("M-3.1 1.5 L-0.8 -1.3 L1 1.5 L3.1 -1.5"), fixed=True)


def optocoupler(key, title, receiver, terminals):
    capsule = '<rect x="-12" y="-5" width="24" height="10" rx="5"/>'
    diode = path("M-9.3 -2 H-4.7 L-7 2 Z M-9.3 2 H-4.7 M-7 -2 V2")
    rays = arrow(-3, -1.5, 3, -1.5, 2.2) + arrow(-3, 1.5, 3, 1.5, 2.2)
    leads = {"A": (-7, -12, -7, -2), "K": (-7, 12, -7, 2)}
    top, bottom, extent = terminals
    leads[top] = (7, -12, 7, -extent)
    leads[bottom] = (7, 12, 7, extent)
    return Symbol(key, title, "2.730-73", leads, capsule + diode + rays + receiver)


def sources():
    electro = "2.768-90"
    cell = path("M-1 -2 V2 M1 -4 V4")
    plus = path("M3 -4 H6 M4.5 -5.5 V-2.5")
    yield Symbol("cell", "Гальванический элемент", electro, pair(1, ("N", "P")), cell + plus)
    ends = path("M-7 -2 V2 M-5 -4 V4 M5 -2 V2 M7 -4 V4 M-5 0 H-2.5 M-1 0 H1 M2.5 0 H5")
    yield Symbol("battery", "Батарея элементов", electro, pair(7, ("N", "P")), ends)
    yield Symbol("thermocouple", "Термопара", electro,
                 {"A": (-5, -12, -5, -4), "B": (5, -12, 5, -4)},
                 path("M-5 -4 L0 6 L5 -4"))
    yield Symbol("coil", "Катушка реле", "2.756-76",
                 {"A1": (0, -12, 0, -3), "A2": (0, 12, 0, 3)}, box(-6, -3, 12, 6))
    yield Symbol("piezo", "Пьезоэлемент", "2.736-68", pair(3),
                 box(-1.5, -7.5, 3, 15) + path("M-3 -6 V6 M3 -6 V6"))

    yield Symbol("lamp", "Лампа накаливания", "2.732-68", pair(4),
                 ring(0, 0, 4) + path("M-2.828 -2.828 L2.828 2.828 M-2.828 2.828 L2.828 -2.828"))
    yield Symbol("antenna", "Несимметричная антенна", "2.735-68", {"RF": (0, 12, 0, 0)},
                 path("M-5 -8.66 L0 0 L5 -8.66 M0 0 V-8.66"), fixed=True)
    for key, name, mark in [("ptc", "Терморезистор, ТКС > 0", "t°"),
                            ("ntc", "Терморезистор, ТКС < 0", "−t°"),
                            ("varistor", "Варистор", "U")]:
        body = box(-5, -2, 10, 4) + path("M-9 5 H-5 L5 -5") + label(1, 5, mark)
        yield Symbol(key, name, "2.728-74", pair(5), body, fixed=True)

    rays = arrow(-7, -9, -2, -4) + arrow(-4, -9, 1, -4)
    yield Symbol("photo_r", "Фоторезистор", "2.730-73", pair(5), box(-5, -2, 10, 4) + rays)
    transistor = path("M-1 -5 V5 M-1 2 L6 6") + arrow(-1, -2, 6, -6, 2.8)
    yield Symbol("photo_npn", "Фототранзистор NPN", "2.730-73",
                 {"E": (6, -12, 6, -6), "C": (6, 12, 6, 6)},
                 transistor + arrow(-11, -5, -6, 0) + arrow(-8, -5, -3, 0))
    yield optocoupler("opto_d", "Диодный оптрон",
                      path("M4.7 -2 H9.3 L7 2 Z M4.7 2 H9.3 M7 -2 V2"), ("A2", "K2", 2))
    yield optocoupler("opto_npn", "Транзисторный оптрон",
                      path("M4.5 -2 V2 M4.5 -1 L7 -3") + arrow(4.5, 1, 7, 3, 1.8),
                      ("C", "E", 3))
    yield optocoupler("opto_r", "Резисторный оптрон", box(5.5, -3.5, 3, 7), ("R1", "R2", 3.5))

    analog = "2.759-82"
    block = box(-6, -9, 12, 18)
    amp = block + path("M-4 -7 V-4 L-1 -5.5 Z")
    yield Symbol("opamp", "Операционный усилитель", analog,
                 {"INV": (-15, 0, -8, 0), "IN": (-15, 5, -6, 5), "OUT": (15, 0, 6, 0)},
                 amp + label(1.7, -5.5, "∞", 4) + ring(-7, 0), fixed=True, size=(38, 28))
    yield Symbol("amp_inv", "Усилитель с К = −1", analog,
                 {"IN": (-15, 0, -6, 0), "OUT": (15, 0, 8, 0)},
                 amp + label(1.7, -5.5, "1") + ring(7, 0), fixed=True, size=(38, 28))
    yield Symbol("amp_dual", "Усилитель с двумя выходами", analog,
                 {"IN": (-15, 0, -6, 0), "Y1": (15, 0, 6, 0), "Y2": (15, 5, 8, 5)},
                 amp + line(.5, -9, .5, 9) + label(3.25, 0, "2") + label(3.25, 5, "3") + ring(7, 5),
                 fixed=True, size=(38, 28))
    for key, name, mark in [("sum", "Суммирование", "Σ"), ("multiply", "Умножение", "XY")]:
        yield Symbol(key, name, analog,
                     {"A": (-15, -3, -6, -3), "B": (-15, 3, -6, 3), "Y": (15, 0, 6, 0)},
                     block + label(0, -5.5, mark, 4), fixed=True, size=(38, 28))


def chip(key, title, function, left, right, case, source, standard, inverse=(), cuts=(),
         marks=None, nonlogical=(), tristate=()):
    """Two side fields. Each row is a (role, printed number) pair or None."""
    count = max(len(left), len(right))
    if not count or any(type(cut) is not int or not 0 < cut < count for cut in cuts):
        raise ValueError("Проверь поля и разделители групп")
    marks = marks or {}
    rows = [r for r in (*left, *right) if r is not None]
    if (not rows or not isinstance(function, str) or not function.strip() or
            any(not isinstance(r, (tuple, list)) or len(r) != 2 or not isinstance(r[0], str)
                or not r[0].strip() or type(r[1]) not in (str, int) for r in rows)):
        raise ValueError("Пустая функция или роль")
    if set(nonlogical) & (set(inverse) | set(tristate)):
        raise ValueError("Проверь логические признаки выводов")
    hh = 3.5*count
    center_width = max(16, 2*math.ceil((3.7*len(function)+3)/2))
    side_width = max(12, math.ceil(max(3.7*len(marks.get(role, role))+2 for role, _ in rows)))
    lead_width = max(12, math.ceil(max(3.6*len(str(number))+4 for _, number in rows)))
    hw = center_width/2 + side_width
    body = box(-hw, -hh, 2*hw, 2*hh) + label(0, 3.5-hh, function)
    leads, numbers = {}, {}
    for sign, cells in [(-1, left), (1, right)]:
        edge, split = sign*hw, sign*center_width/2
        body += line(split, -hh, split, hh)
        for cut in cuts:
            body += line(edge, cut*7-hh, split, cut*7-hh)
        for i, cell in enumerate(cells):
            if cell is None:
                continue
            name, number = cell
            if (name in leads or number is None or not re.fullmatch(NUMBER, str(number))
                    or str(number) in {ns[0] for ns in numbers.values()}):
                raise ValueError(f"Проверь роль и номер контакта {cell}")
            cy = 7*i + 3.5 - hh
            inv = name in inverse
            if inv:
                body += ring(edge+sign, cy)
            if name in nonlogical:
                body += path(f"M{edge} {cy-1} l{sign*2} 2 m0 -2 l{-2*sign} 2")
            gap = 2 if inv else (1 if name in nonlogical else 0)
            leads[name] = (edge+sign*lead_width, cy, edge+sign*gap, cy)
            mid = (edge+split)/2
            if name in tristate:
                if sign < 0:
                    raise ValueError("Выходы с тремя состояниями размести справа")
                body += path(f"M{mid-1} {cy-1} h2 l-1 2 Z")
            else:
                body += label(mid, cy, marks.get(name, name))
            body += label(edge+sign*(lead_width+1)/2, cy-1.95, str(number))
            numbers[name] = [str(number)]
    if not set(inverse).union(marks, nonlogical, tristate) <= leads.keys():
        raise ValueError("Среди меток и указателей есть неизвестные выводы")
    return Symbol(key, title, standard, leads, body, fixed=True,
                  size=(2*hw+2*lead_width+6, 2*hh+6), package=case, pin_numbers=numbers, source=source)


def components():
    analog = "2.759-82"
    yield chip("ucc27211d", "UCC27211D", "DRV",
               [("VDD", 1), ("HI", 5), ("LI", 6), ("VSS", 7)],
               [("HB", 2), ("HO", 3), ("HS", 4), ("LO", 8)],
               "SOIC-8 (D)", "Texas Instruments SLUSAT7H, стр. 3–4, табл. 4-1", analog,
               marks={"VDD": "U", "VSS": "0V", "HB": "(HB)", "HS": "(HS)",
                      "HI": "(HI)", "LI": "(LI)", "HO": "(HO)", "LO": "(LO)"},
               nonlogical=("VDD", "VSS", "HB", "HS"))
    yield chip("ry8310", "RY8310", "DC/DC",
               [("IN", 5), ("EN", 4), ("FB", 3), ("GND", 2)],
               [("BS", 1), ("SW", 6)], "SOT23-6",
               "RYCHIP RY8310, стр. 2, Pin Description", analog,
               marks={"IN": "U", "GND": "0V", "FB": "(FB)", "SW": "(SW)", "BS": "(BS)"},
               nonlogical=("IN", "GND", "BS"))
    yield chip("sn74lvc125ad", "SN74LVC125AD", "BUF",
               [("VCC", 14), ("1A", 2), ("1OE", 1), ("2A", 5), ("2OE", 4),
                ("3A", 9), ("3OE", 10), ("4A", 12), ("4OE", 13), ("GND", 7)],
               [None, ("1Y", 3), None, ("2Y", 6), None, ("3Y", 8), None, ("4Y", 11)],
               "SOIC-14 (D)", "Texas Instruments SCAS290T, стр. 3, 9, табл. 4-1 и 7-1",
               "2.743-91", inverse=("1OE", "2OE", "3OE", "4OE"), cuts=(1, 3, 5, 7, 9),
               marks={f"{i}{s}": mark for i in range(1, 5) for s, mark in [("A", "I"), ("OE", "EN")]},
               nonlogical=("VCC", "GND"), tristate=("1Y", "2Y", "3Y", "4Y"))
    # Body diode, A = source and K = drain. Pad groups share a schematic terminal.
    body = mosfet(False) + dot(4, -5, .65)
    body += path("M4 -5 H11 V-2 M9 -2 H13 M9 2 L11 -2 L13 2 Z M11 -2 V5 H4")
    body += label(-11, 2, "4") + label(6.5, -10, "5–8", align="start")
    body += label(6.5, 10, "1–3", align="start")
    yield Symbol("sir570dp", "SiR570DP", "2.730-73",
                 {"D": (4, -14, 4, -5), "G": (-16, 5, -4, 5), "S": (4, 14, 4, 5)},
                 body, fixed=True, size=(42, 34), package="PowerPAK SO-8 Single",
                 pin_numbers={"D": ["5", "6", "7", "8"], "G": ["4"], "S": ["1", "2", "3"]},
                 source="Vishay Siliconix SiR570DP, стр. 1, Bottom View")


POWER_MARKS = {
    "r_050mw": ("0,05", "M-5 -1.25 l3 2.5 M-1.5 -1.25 l3 2.5 M2 -1.25 l3 2.5"),
    "r_125mw": ("0,125", "M-3.25 -1.25 l3 2.5 M.25 -1.25 l3 2.5"),
    "r_250mw": ("0,25", "M-1.5 -1.25 l3 2.5"),
    "r_500mw": ("0,5", "M-3 0 H3"),
    "r_1w": ("1", "M0 -1.25 V1.25"),
    "r_2w": ("2", "M-1.2 -1.25 V1.25 M1.2 -1.25 V1.25"),
    "r_5w": ("5", "M-1.5 -1.25 L0 1.25 L1.5 -1.25"),
}
TAPS = {
    "r_center": ("Центральный отвод", "а", [(0, 1)]),
    "r_offset": ("Смещённый отвод", "б", [(-2.5, 1)]),
    "r_taps": ("Два отвода", "в", [(-3, 1), (3, 1)]),
    "r_opposite": ("Разносторонние отводы", "в", [(-3, 1), (3, -1)]),
}
METERS = {
    "microamp": ("Микроамперметр", "и", "μA"),
    "milliamp": ("Миллиамперметр", "к", "mA"),
    "millivolt": ("Милливольтметр", "л", "mV"),
    "ohmmeter": ("Омметр", "м", "Ω"),
    "megohm": ("Мегаомметр", "н", "MΩ"),
    "frequency": ("Частотомер", "о", "Hz"),
}
RECORDERS = {
    "rec_a": ("Амперметр", "а", "A"),
    "rec_v": ("Вольтметр", "б", "V"),
    "rec_mv": ("Милливольтметр", "л", "mV"),
}
CHECKS.update(dict.fromkeys(POWER_MARKS, "табл. 1, поз. 1, примечание и табл. 6, поз. 1"))
CHECKS.update({k: f"табл. 1, поз. 2{p} и табл. 6, поз. 2" for k, (_, p, _) in TAPS.items()})
for form, meters in (("а", METERS), ("б", RECORDERS)):
    CHECKS.update({k: f"поз. 1{form}, прим. 2{p}" + (" и ГОСТ 2.747-68, поз. 10" if form == "а" else "")
                   for k, (_, p, _) in meters.items()})


def variants():
    for key, (watts, mark) in POWER_MARKS.items():
        yield Symbol(key, f"Резистор {watts} Вт", "2.728-74", pair(7.5),
                     box(-7.5, -3, 15, 6) + f'<path d="{mark}" stroke-width="0.6"/>')
    for key, (title, _, ends) in TAPS.items():
        leads = pair(7.5)
        for i, (x, side) in enumerate(ends, 1):
            leads[f"T{i}"] = (x, 12*side, x, 3*side)
        yield Symbol(key, title, "2.728-74", leads, box(-7.5, -3, 15, 6))
    for key, (title, _, unit) in METERS.items():
        yield Symbol(key, title, "2.729-68", pair(5),
                     ring(0, 0, 5) + label(0, 0, unit, SMALL), fixed=True)
    for key, (title, _, unit) in RECORDERS.items():
        yield Symbol(key, title + " с записью", "2.729-68", pair(5),
                     box(-5, -5, 10, 10) + label(0, 0, unit, SMALL), fixed=True)


CHECKS.update({
    "earphone": "табл. 1, поз. 1, параллельные выводы",
    "headphone": "табл. 1, поз. 2",
    "microphone": "табл. 1, поз. 3, параллельные выводы",
    "loudspeaker": "табл. 1, поз. 8, параллельные выводы",
    "handset": "табл. 1, поз. 5",
    "link_gen": "табл. 1, поз. 2",
    "link_convert": "табл. 1, поз. 3, без указания направления",
    "link_gain": "табл. 1, поз. 4, первый вариант",
    "link_gain_alt": "табл. 1, поз. 4, второй вариант",
    "link_mod": "табл. 1, поз. 7, прямоугольное исполнение",
    "tube_direct": "табл. 2, поз. 1а",
    "tube_diode": "табл. 2, поз. 1б",
    "tube_triode": "табл. 2, поз. 2б",
    "neon": "табл. 3, поз. 6 и табл. 1, поз. 1б",
    "ion_chamber": "табл. 2, поз. 1",
    "stator_star": "табл. 1, поз. 5б, форма I и табл. 3, поз. 2",
    "stator_delta": "табл. 1, поз. 5а, форма I и табл. 3, поз. 2",
    "furnace": "табл. 1, поз. 2 и пп. 1–2. Выводы для примера.",
    "tele_tx": "табл. 1, поз. 1 и табл. 2, поз. 1а",
    "tele_rx": "табл. 1, поз. 1 и табл. 2, поз. 1б",
})


def instruments():
    """Roles are schematic endpoints, not inferred physical pin numbers."""
    acoustic = "2.741-68"
    def parallel(x, y=0, roles=("A", "B")):
        return {name:(-12, v, x, v) for name,v in zip(roles,(y-2,y+2))}
    receiver = box(-3, -3, 6, 6) + path("M3 -5 V5")
    yield Symbol("earphone", "Телефон", acoustic, parallel(-3), receiver)
    yield Symbol("headphone", "Головной телефон", acoustic, parallel(-3),
                 receiver + path("M0 -3 A5 5 0 0 1 10 -3"))
    # The leads meet the circumference at (-4, +/-2) for radius sqrt(20).
    yield Symbol("microphone", "Микрофон", acoustic, parallel(-4),
                 ring(0,0,4.472136) + path("M4.472136 -4.5 V4.5"))
    yield Symbol("loudspeaker", "Громкоговоритель", acoustic, parallel(-5),
                 box(-5,-3,5,6) + path("M0 -3 L6 -8 V8 L0 3"))
    receiver = box(-2.5,-8.5,5,5) + path("M2.5 -10 V-2")
    pickup = ring(0,5,4.472136) + path("M4.472136 0.5 V9.5")
    leads = {**parallel(-2.5,-6,("T1","T2")), **parallel(-4,5,("M1","M2"))}
    yield Symbol("handset", "Микротелефон", acoustic, leads,
                 receiver + pickup + path("M-1 -3.5 V0.641101 M1 -3.5 V0.641101"))

    comm = "2.737-68"
    frame = box(-6,-6,12,12)
    yield Symbol("link_gen", "Электронный генератор", comm, {"OUT":(12,0,6,0)},
                 frame + label(0,0,"G",NORMAL), fixed=True)
    yield Symbol("link_convert", "Преобразователь связи", comm, pair(6),
                 frame + path("M-6 6 L6 -6"), fixed=True)
    yield Symbol("link_gain", "Усилитель связи", comm, pair(6,("IN","OUT")),
                 frame + path("M-3.1 -3.5 L3.2 0 L-3.1 3.5 Z"))
    yield Symbol("link_gain_alt", "Усилитель без рамки", comm, pair(6,("IN","OUT")),
                 path("M-6 -7 L6 0 L-6 7 Z"))
    yield Symbol("link_mod", "Модулятор или демодулятор", comm, dict(pair(9), C=(0,12,0,4.5)),
                 box(-9,-4.5,18,9) + path("M-9 4.5 L0 -4.5 L9 4.5"), fixed=True)

    tubes = "2.731-81"
    envelope = ring(0,0,8) + path("M-3 -3.5 H3")
    direct = {"A":(0,-12,0,-3.5),"F1":(-3,12,-3,7),"F2":(3,12,3,7)}
    yield Symbol("tube_direct", "Диод прямого накала", tubes, direct,
                 envelope + path("M-3 7 A3 3 0 0 1 3 7"))
    indirect = {"A":(0,-12,0,-3.5),"K":(-5,12,-5,6),"H1":(-1.5,12,-1.5,7),"H2":(3,12,3,7)}
    cathode = path("M-5 6 Q-2 -0.5 4 4.5 M-1.5 7 A2.25 2.25 0 0 1 3 7")
    yield Symbol("tube_diode", "Диод косвенного накала", tubes, indirect, envelope+cathode)
    grid = path("M-5 0 H-2.8 M-1.1 0 H1.1 M2.8 0 H5")
    yield Symbol("tube_triode", "Триод косвенного накала", tubes,
                 dict(indirect, G=(-12,0,-5,0)), envelope+cathode+grid)
    bulb = ring(0,0,7) + path("M-2 -4.5 H2 M-2 4.5 H2")
    yield Symbol("neon", "Неоновая лампа", tubes, {"A":(0,-12,0,-4.5),"B":(0,12,0,4.5)},
                 bulb+ring(0,-3.25,1.25)+ring(0,3.25,1.25)+dot(4.5,0,.8))
    # Two distinct undulating rays. Leave a visible gap to the envelope.
    rays = ""
    for x,y in [(-13.5,-10.5),(-10.5,-13.5)]:
        rays += path(f"M{x} {y} c2 -1 0 3 2 2 c2 -1 0 3 2 2")
        rays += arrow(x+4,y+4,x+5.25,y+5.25,1.6)
    yield Symbol("ion_chamber", "Ионизационная камера", "2.733-68", pair(3.2),
                 box(-6,-6,12,12)+path("M-3.2 -3 V3 M3.2 -3 V3")+dot(-1.2,-3.8,.65)+rays)

    electric = "2.722-68"
    phases = {"U":(-3.5,-12,-3.5,-4.873397),"V":(0,-12,0,-6),"W":(3.5,-12,3.5,-4.873397)}
    stator = ring(0,0,6)
    yield Symbol("stator_star", "Статор, звезда", electric, phases,
                 stator + path("M-1.732 -3.5 L0 -2.5 L1.732 -3.5 M0 -2.5 V-0.5"))
    yield Symbol("stator_delta", "Статор, треугольник", electric, phases,
                 stator + path("M0 -4 L1.732 -1 H-1.732 Z"))
    yield Symbol("furnace", "Промышленная электропечь", "2.745-68", pair(6),
                 path("M-6 7 V-4 Q0 -10 6 -4 V7 Z"), fixed=True)
    frame = box(-6,-3,12,12)+path("M-6 0 H6")
    for k,title,y in (("tx","Передача",-9.5),("rx","Приём",-6)):
        base = y + (2 if k=="tx" else -2)
        mark = path(f"M-1.5 {base} L0 {y} L1.5 {base}")
        yield Symbol("tele_"+k,title+" телемеханики","2.752-71",{"SIG":(0,-12,0,-3)},frame+mark,fixed=True)


def catalog():
    library = {}
    for section in (passives, semiconductors, switching, additional, sources, components, variants, instruments):
        for entry in section():
            if entry.key in library:
                raise ValueError(f"Повторный ключ {entry.key}")
            library[entry.key] = entry
    return library


def caption(x, y, text, em=3.6, align="start", color=INK, bold=False):
    return label(x, y, text, em, align, color, bold, technical=False)


def pins(placement, symbol):
    """Overlay for the atlas only. Never include these dots as electrical junctions."""
    marks = []
    for role, (x, y) in placement.pins.items():
        marks.append(dot(x, y, .85, TEAL))
        u, v, a, b = symbol.leads[role]
        dx = 0 if u == a else math.copysign(2.5, u-a)
        dy = 0 if v == b else math.copysign(3.2, v-b)
        align = "middle" if not dx else ("start" if dx > 0 else "end")
        marks.append(caption(x+dx, y+dy, role, 3.3, align, TEAL, bold=True))
    return "".join(marks)


def atlas_page(num, title, description, body):
    header = [
        caption(18, 14, "ЭЛЕКТРОНИКА    /    СПРАВОЧНИК УГО", 3.8, color=TEAL, bold=True),
        caption(18, 26, title, 8.5, bold=True),
        caption(18, 36, description, 4.1, color=GRAY),
        caption(402, 25, f"{num:02d}   /   07", 5, "end", TEAL, bold=True),
        line(18, 44, 402, 44, .6, INK),
    ]
    footer = [
        line(18, 265, 402, 265, .5, INK),
        dot(19, 274, .85, TEAL),
        caption(22, 274, "Бирюзовым показаны точки подключения. В схему переносят чёрную графику.", 3.9),
        caption(18, 282, STATUS, 3.7, color=GRAY),
        caption(370, 278, "При печати 100 %", 3.7, "end", GRAY),
        line(382, 282, 402, 282), line(382, 280.5, 382, 283.5), line(402, 280.5, 402, 283.5),
        caption(392, 276, "20 мм", 3.5, "middle"),
    ]
    return document(420, 297, "\n".join(header + body + footer), title)


def gallery(num, title, description, entries):
    body = []
    for i, symbol in enumerate(entries):
        col, row = i % 5, i // 5
        x, y = 18+76.8*col, 45+55*row
        if row and not col:
            body.append(line(18, y, 402, y, .22, RULE))
        if col:
            body.append(line(x, y+4, x, y+51, .2, RULE))
        center = x+38.4
        item = symbol.place(symbol.key, center, y+27.5)
        body += [caption(center, y+6.6, symbol.title, 3.9, "middle", bold=True),
                 item.svg, pins(item, symbol),
                 caption(x+5, y+48.7, symbol.key, 3.4, color=TEAL, bold=True),
                 caption(x+71.8, y+48.7, f"ГОСТ {symbol.standard}", 3.2, "end", GRAY)]
    return atlas_page(num, title, description, body)


NOTES = {
    "ucc27211d": ("Драйвер полумоста", [
        "HI и LI — команды верхнего и нижнего ключей.",
        "HO и LO соединяют с цепями затворов.",
        "Выход HO отсчитывают от узла HS.",
        "Конденсатор верхнего плеча между HB и HS.",
        "У корпуса DPR другая нумерация.",
    ], "TI SLUSAT7H, табл. 4-1"),
    "ry8310": ("Понижающий преобразователь", [
        "Вход питания IN, коммутируемый узел SW.",
        "Конденсатор между BS и SW.",
        "На FB поступает обратная связь.",
        "Вход EN разрешает работу преобразователя.",
        "Сверь ориентацию корпуса по метке 1.",
    ], "RYCHIP RY8310, с. 2"),
    "sn74lvc125ad": ("Четыре независимых буфера", [
        "Группы 1–4 расположены сверху вниз.",
        "Вход I соответствует A, EN с кружком — OE.",
        "При низком уровне OE выход Y повторяет A.",
        "При высоком уровне OE выход в состоянии Z.",
        "Треугольник отмечает три состояния выхода.",
    ], "TI SCAS290T, табл. 4-1 и 7-1"),
    "sir570dp": ("Силовой МОП-транзистор", [
        "Затвор G соответствует выводу 4.",
        "Выводы 1–3 относятся к истоку S.",
        "Выводы 5–8 относятся к стоку D.",
        "Анод внутреннего диода соединён с S.",
        "Проверь вид снизу и подключение площадки.",
    ], "Vishay SiR570DP, с. 1, Bottom View"),
}


def package_page(entries):
    body = [line(210, 50, 210, 259, .22, RULE), line(18, 154.5, 402, 154.5, .22, RULE)]
    for i, symbol in enumerate(entries):
        x, y = 18+(i % 2)*192, 45+(i // 2)*110
        item = symbol.place(symbol.key, x+55, y+59)
        h, notes, ref = NOTES[symbol.key]
        body += [caption(x+6, y+10, symbol.title, 5.2, bold=True),
                 caption(x+107, y+10, symbol.package, 4, color=TEAL, bold=True),
                 item.svg, pins(item, symbol),
                 caption(x+107, y+28, h, 4.2, bold=True),
                 caption(x+107, y+84, ref, 3.55, color=GRAY),
                 caption(x+107, y+94, symbol.key, 3.6, color=TEAL, bold=True)]
        for j, text in enumerate(notes):
            body.append(caption(x+107, y+40+7.5*j, text, 3.7))
    return atlas_page(5, "Привязка к выводам корпуса",
                      "Номера сверены для указанных корпусов. Подписи DRV и DC/DC выбраны для примера.", body)


def atlas(library):
    entries = list(library.values())
    end = 80 + len(NOTES)
    if not 1 <= len(entries) - end - 20 <= 20 or list(library)[80:end] != list(NOTES):
        raise ValueError("Проверь разбивку страниц атласа и описания корпусов")
    return [
        gallery(1, "Пассивные элементы и цепи",
                "Буквы у точек обозначают роли выводов. Внизу каждой ячейки указаны ключ SVG и стандарт для проверки.",
                entries[:20]),
        gallery(2, "Полупроводники и коммутация",
                "Контакты показаны в исходном положении. Номера выводов и ориентацию корпуса уточняют по документации изготовителя.",
                entries[20:40]),
        gallery(3, "Заземление, логика и измерения",
                "Уточни назначение каждого соединения и опорного потенциала. У идеальных источников полярность и направление задают отдельно.",
                entries[40:60]),
        gallery(4, "Источники, датчики и аналоговые узлы",
                "В нижнем ряду показаны функции. Для реальной микросхемы добавь питание, служебные выводы и номера контактов.",
                entries[60:80]),
        package_page(entries[80:end]),
        gallery(6, "Резисторы и измерительные приборы",
                "Штрихи указывают номинальную мощность рассеяния. Круг обозначает показывающий прибор, квадрат — регистрирующий.",
                entries[end:end+20]),
        gallery(7, "Связь, преобразователи и электрические машины",
                "Роли у выводов условны. Сверь исполнение и распиновку по паспорту. Печь и устройства телемеханики сохраняют ориентацию.",
                entries[end+20:]),
    ]


def _print_source(data):
    """Keep centres and anchors from the editable master, normalise nominal letter heights."""
    import xml.etree.ElementTree as ET
    from io import BytesIO

    root = ET.fromstring(data)
    for el in root.findall(".//{*}text"):
        em = float(el.get("font-size"))
        if el.get("font-family").startswith("osifont"):
            height = 3.5 if math.isclose(em, NORMAL, rel_tol=1e-5) else 2.5
        else:
            # Atlas headings, titles, pin keys and notes used typographic em sizes.
            height = 7 if em >= 8 else 3.5 if em >= 3.9 else 2.5
        center = float(el.get("y")) - .335 * em
        el.set("y", f"{center + height/2:.6f}")
        # printfont accepts Circuit SVG sizes calibrated to the source face.
        el.set("font-family", "osifont")
        el.set("font-size", f"{height * 2048 / 1511:.7f}")
    return BytesIO(ET.tostring(root, encoding="utf-8"))


def _print_svg(data, font):
    if "<text " not in data:
        return data
    from io import BytesIO
    from printfont import _prepare
    result = BytesIO()
    _prepare(_print_source(data), result, font)
    return result.getvalue().decode("utf-8")


def export(dest, pdf=False, *, draft=False, font=None):
    """Publish a complete set. Draft export reproduces the editable library verbatim."""
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(dest)
    if draft and font is not None:
        raise ValueError("Шрифт выпуска задаётся без --draft")
    if pdf and not (shutil.which("inkscape") and shutil.which("pdfunite")):
        raise RuntimeError("Для PDF нужны Inkscape и pdfunite")
    library = catalog()
    pages = atlas(library)
    data = {"unit": "mm", "origin": "center", "x": "right", "y": "down",
            "symbols": {k: symbol.metadata() for k, symbol in library.items()}}
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as work:
        stage = Path(work) / "assets"
        (stage / "svg").mkdir(parents=True)
        if not draft:
            from drawing_print import print_settings
            from printfont import render
            path, settings = print_settings(font)
            local = Path(work) / "drawing.ttf"
            shutil.copyfile(path, local)
            if sha256(local.read_bytes()).hexdigest() != settings["print_font_sha256"]:
                raise ValueError("Шрифт изменился во время сборки")
        (stage / "manifest.json").write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n",
                                              encoding="utf-8")
        for key, symbol in library.items():
            raw = symbol.svg()
            svg = raw if draft else _print_svg(raw, local)
            (stage / "svg" / f"{key}.svg").write_text(svg, encoding="utf-8")
        sources = []
        for i, page in enumerate(pages, start=1):
            svg = stage / f"atlas-{i}.svg"
            target = Path(work) / f"{i}.pdf"
            if pdf and not draft:
                # The shared renderer isolates Fontconfig and checks every printed character.
                prepared = render(_print_source(page), target, local)
                prepared.rename(svg)
            else:
                svg.write_text(page if draft else _print_svg(page, local), encoding="utf-8")
                if pdf:
                    subprocess.run(["inkscape", str(svg), f"--export-filename={target}"],
                                   check=True, timeout=180)
            sources.append(str(target))
        if pdf:
            result = stage / "atlas.pdf"
            subprocess.run(["pdfunite", *sources, str(result)], check=True, timeout=180)
            if not draft:
                import pymupdf as fitz
                from drawing_print import check_print
                with fitz.open(result) as doc:
                    if len(doc) != len(pages):
                        raise ValueError("Проверь число листов атласа")
                    check_print(doc, local, settings)
        stage.rename(dest)


def main():
    library = catalog()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list", help="показать ключи и названия")
    show = commands.add_parser("show", help="выводы, корпус, источник и статус")
    show.add_argument("key", choices=library)
    render = commands.add_parser("render", help="создать одно УГО в новом SVG")
    render.add_argument("key", choices=library)
    render.add_argument("output", type=Path)
    render.add_argument("--angle", type=int, default=0, choices=(0, 90, 180, 270))
    build = commands.add_parser("export", help="подготовить библиотеку и листы образцов")
    build.add_argument("directory", type=Path)
    build.add_argument("--pdf", action="store_true")
    for command in (render, build):
        options = command.add_mutually_exclusive_group()
        options.add_argument("--draft", "--draft-osifont", action="store_true", help="черновые шрифты эталонной библиотеки")
        options.add_argument("--font", type=Path, help="проектный чертёжный TTF вместо GOST")
    args = parser.parse_args()
    try:
        if args.action == "list":
            for key, symbol in library.items():
                print(f"{key:18} {symbol.title}")
        elif args.action == "show":
            print(json.dumps(library[args.key].metadata(), ensure_ascii=False, indent=2))
        elif args.action == "render":
            data = library[args.key].svg(args.angle)
            if not args.draft and ("<text " in data or args.font):
                from drawing_print import print_settings
                path, _ = print_settings(args.font)
                data = _print_svg(data, path)
            with args.output.open("x", encoding="utf-8") as file:
                file.write(data)
        elif args.action == "export":
            export(args.directory, args.pdf, draft=args.draft, font=args.font)
    except ImportError:
        parser.error("Для шрифта выпуска нужны PyMuPDF и fontTools")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
