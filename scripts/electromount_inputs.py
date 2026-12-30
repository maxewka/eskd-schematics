"""One prepared panel, spring clamps and individual wires. Independent source checks."""
from collections import Counter
from dataclasses import dataclass
from math import isclose

from cable_checks import set_id
from electromount import TYPE
from shopdata import (array, fields, integer, interval, require, scalar, text,
                      token, tolerance)
import specmodel

FILES = ("job.json", "mechanical.json", "e3.json", "e4.json", "spec.json", "catalog.json")
DOCS = {"СБ": "Сборочный чертеж", "МЭ": TYPE,
        "Э3": "Схема электрическая принципиальная", "Э4": "Схема электрическая соединений"}
NOTE = "Устанавливают при электромонтаже"
DIRECT = "гибкая медная жила без наконечника"
SIDE = "со стороны монтажа"
PINS = 5
N_WIRES = 4


@dataclass
class Panel:
    job: dict
    base: dict
    spec: dict
    entries: list
    blocks: list
    pins: dict
    terminal: dict
    parts: dict
    slots: dict
    links: dict
    spares: list
    matrix_source: dict


def check_control(data, control, audit):
    """Control identity does not depend on whitespace, field order or the host's line endings."""
    fields(data, FILES, "Исходный комплект")
    fields(control, "designation basis versions approved", "Контрольная копия")
    text(control["basis"], "Основание фиксации")
    code = token(control["designation"], r"[А-ЯЁA-Z0-9.]+-[0-9]{2}", "Обозначение исполнения")
    fields(control["versions"], FILES, "Версии источников")
    fields(control["approved"], FILES, "Отпечатки источников")
    for filename, obj in data.items():
        require(isinstance(obj, dict), filename+". Ожидается объект JSON")
        revision = token(control["versions"][filename], r"[1-9][0-9]{0,2}", filename)
        token(obj.get("revision"), r"[1-9][0-9]{0,2}", filename+". Версия")
        digest = token(control["approved"][filename], r"[0-9a-f]{64}", filename)
        audit.match("VERSION", filename, obj["revision"], revision)
        audit.match("CONTROL", filename, set_id(obj), digest)
    for f, suffix in (("job.json", ""), ("spec.json", ""), ("mechanical.json", "СБ"),
                      ("e3.json", "Э3"), ("e4.json", "Э4")):
        require(data[f].get("designation")==code+suffix, f+". Другое изделие, исполнение или вид КД")
    for f in ("mechanical.json", "spec.json"):
        require(data[f].get("name")==data["job.json"].get("name"), f+". Другое наименование")


def work_order(d):
    fields(d, "designation name organization revision option view mass_g cut strip bend_axis "
              "offset forming_dev spacing_min edge_min tool wires", "МЭ")
    text(d["name"], "Изделие", 40)
    require(d["organization"]=="Учебный пример", "Профиль учебного комплекта")
    require(d["option"]=="В" and d["view"]==SIDE, "Проверь вариант В и сторону монтажа")
    integer(d["mass_g"], "Масса изделия, г", 1, 9999)
    for k, lo, hi in (("cut", 10, 1000), ("strip", 2, 20), ("bend_axis", 2, 20),
                      ("offset", 10, 50)):
        tolerance(d[k], k, lo, hi)
    scalar(d["forming_dev"], "Привязка осей проводов", 0, 3)
    for k in ("spacing_min", "edge_min"):
        scalar(d[k], k, 0.1, 30)
    tool = fields(d["tool"], "key diameter free_height", "Инструмент")
    text(tool["key"], "Инструмент", 20)
    scalar(tool["diameter"], "Диаметр рабочей части", 1, 80)
    scalar(tool["free_height"], "Высота доступа", 1, 1000)
    array(d["wires"], "Одиночные провода", N_WIRES)


def catalog(c):
    fields(c, "designation revision terminal wires", "Каталог")
    text(c["designation"], "Основание поставки")
    t = fields(c["terminal"], "name code width pitch pins mouth_right_at_deg button_depth "
               "button_diameter tool_key method section od_max depth strip seat straight_min", "Колодка")
    for k in ("name", "code", "tool_key"):
        text(t[k], k)
    require(t["method"]==DIRECT, "Зажимы должны допускать прямое присоединение гибкой жилы")
    integer(t["mouth_right_at_deg"], "Ввод вправо в виде изготовителя", 0, 0)
    scalar(t["width"], "Ширина колодки", 21, 25)
    scalar(t["pitch"], "Шаг зажимов", 12, 16)
    scalar(t["button_depth"], "Ось кнопки", 9, 11)
    scalar(t["button_diameter"], "Диаметр кнопки", 3, 6)
    scalar(t["od_max"], "Предельный диаметр", 0.5, 6)
    scalar(t["straight_min"], "Выход из зажима", 1, 60)
    for k in ("section", "strip", "seat"):
        interval(t[k], k, 0.01, 20)
    tolerance(t["depth"], "Глубина до упора", 1, t["width"])
    for p in array(t["pins"], "Номера выводов", PINS):
        integer(p, "Контакт", 1, 99)
    require(len(set(t["pins"]))==PINS, "Дублирование контактов в каталоге")
    wires = {}
    for part in array(c["wires"], "Марки проводов", 1, N_WIRES):
        fields(part, "code name section conductor od core_od axis_radius_min", "Провод")
        name = text(part["code"], "Марка", 20)
        text(part["name"], name)
        require(name not in wires, "Повтор марки "+name)
        require(part["conductor"]==t["method"], name+". Другой способ присоединения")
        scalar(part["section"], name+". Сечение", 0.01, 10)
        scalar(part["axis_radius_min"], name+". Минимальный радиус по оси", 0.01, 100)
        lo, _ = tolerance(part["od"], name+". Наружный диаметр", 0.1, 8)
        scalar(part["core_od"], name+". Диаметр пучка проволок", 0.01, lo)
        require(part["core_od"]<lo, name+". Нет места для изоляции")
        wires[name] = part
    return t, wires


def mechanical(m, term):
    fields(m, "designation revision name view scale plate block_dev blocks guide", "СБ")
    require(m["view"]==SIDE and m["scale"]=="1:1", "СБ. Проверь сторону и масштаб")
    p = fields(m["plate"], "pos code name size edge_dev boss boss_dev free_height", "Основание")
    text(p["code"], "Обозначение основания")
    require(p["name"]=="Основание", "Проверь наименование основания")
    integer(p["pos"], "Позиция основания")
    w, h = array(p["size"], "Габариты основания", 2)
    scalar(w, "Ширина основания", 270, 350)
    scalar(h, "Высота основания", 110, 142)
    scalar(p["edge_dev"], "Отклонение кромок", 0, 5)
    scalar(p["free_height"], "Свободный ход над кнопками", 0, 500)
    scalar(p["boss_dev"], "Отклонение граней упора", 0, 10)
    x, y, a, b = array(p["boss"], "Упор основания", 4)
    for value, lower, upper in ((x, 0, w), (y, 0, h), (a, 38, w), (b, 14, h)):
        scalar(value, "Упор основания", lower, upper)
    scalar(m["block_dev"], "Привязка вводов", 0, 5)
    blocks = {}
    pins = {}
    for obj in array(m["blocks"], "Колодки", 2):
        fields(obj, "ref pos code mouth rotation pins", "Колодка")
        ref = token(obj["ref"], r"XT[1-9][0-9]?", "СБ")
        integer(obj["pos"], ref+". Позиция")
        require(ref not in blocks and obj["code"]==term["code"], ref+". Повтор или другой тип")
        angle = integer(obj["rotation"], ref+". Поворот", 0, 180)
        require(angle in (0, 180), ref+". Поддержаны повороты 0° и 180°")
        x, y = array(obj["mouth"], ref+". Середина вводов", 2)
        scalar(x, ref+". X", 0, w)
        scalar(y, ref+". Y", 0, h)
        for pin in array(obj["pins"], ref+". Контакты", PINS):
            integer(pin, ref+". Контакт", 1, 99)
        expected = term["pins"] if not angle else term["pins"][::-1]
        require(obj["pins"]==expected, ref+". Ориентация или нумерация не подтверждена каталогом")
        for i, pin in enumerate(expected):
            pins[f"{ref}:{pin}"] = (x, y+(i-PINS//2)*term["pitch"])
        blocks[ref] = obj
    ordered = sorted(blocks.values(), key=lambda o:o["mouth"][0])
    require([o["rotation"] for o in ordered]==[0, 180], "Вводы двух колодок должны смотреть друг на друга")
    g = fields(m["guide"], "saddle_width length opening axis_dev accepted_od slots", "Направляющие")
    scalar(g["saddle_width"], "Ширина направляющей", 6, 20)
    scalar(g["length"], "Длина направляющей", 2, 14)
    scalar(g["axis_dev"], "Привязка направляющей", 0, 5)
    tolerance(g["opening"], "Просвет направляющей", 1.5, g["saddle_width"]-2)
    interval(g["accepted_od"], "Допуск защёлки по диаметру", 0.1, 8)
    slots = {}
    for row in array(g["slots"], "Пары направляющих", N_WIRES):
        fields(row, "id x y turn", "Направляющая")
        code = token(row["id"], r"[АБВГ]", "Направляющая")
        require(code not in slots, "Повтор пары направляющих "+code)
        interval(row["x"], code+". Оси направляющих", 0, w)
        scalar(row["y"], code+". Y", 0, h)
        require(row["turn"] in ("вверх", "вниз"), code+". Задай сторону обхода")
        slots[code] = row
    return ordered, pins, slots


def electrical(e3, e4, blocks, job, slots):
    """Keep spare contacts distinct in the disconnected panel continuity matrix."""
    fields(e3, "designation revision connectors", "Э3")
    fields(e4, "designation revision connections", "Э4")
    names = [obj["ref"] for obj in blocks]
    fields(e3["connectors"], names, "Состав Э3")
    nets, spares, groups = {}, [], {}
    for b in blocks:
        ref = b["ref"]
        obj = fields(e3["connectors"][ref], "code nets", ref+". Э3")
        require(obj["code"]==b["code"], ref+". Тип отличается от СБ")
        fields(obj["nets"], [str(k) for k in b["pins"]], ref+". Набор выводов Э3")
        groups[ref] = {"pins": {}}
        for pin, net in obj["nets"].items():
            key = ref+":"+pin
            if net is None:
                spares.append(key)
                groups[ref]["pins"][pin] = ("резерв", key)
            else:
                token(net, r"[1-9][0-9]{0,4}", key+". Цепь")
                nets[key] = net
                groups[ref]["pins"][pin] = net
    require(len(spares)==2 and len(set(nets.values()))==N_WIRES and
            set(Counter(nets.values()).values())=={2}, "Э3. Нужны четыре отдельные пары и два резерва")
    links = {}
    used = set()
    for item in array(e4["connections"], "Связи Э4", N_WIRES):
        fields(item, "mark a b part", "Э4")
        mark = token(item["mark"], r"[1-9][0-9]{0,2}", "Номер провода")
        require(mark not in links, "Повтор провода "+mark)
        text(item["part"], "Э4. Марка провода")
        for name, key in zip(names, ("a", "b")):
            addr = text(item[key], "Э4. Адрес")
            require(addr.startswith(name+":") and addr in nets and addr not in used,
                    f"Э4. Повтор, резерв, сторона или неизвестный контакт {addr}")
            used.add(addr)
        require(nets[item["a"]]==nets[item["b"]], "Э4 и Э3. Нет такой пары у провода "+mark)
        links[mark] = {**item, "net": nets[item["a"]]}
    require(used==set(nets), "Э4. Пропущен вывод Э3")
    routed, guides = set(), set()
    for w in job["wires"]:
        fields(w, "mark pos a b slot", "Провод на МЭ")
        mark = text(w["mark"], "МЭ. Номер")
        integer(w["pos"], "МЭ. Поз.")
        slot = text(w["slot"], "МЭ. Пара направляющих")
        require(mark in links and mark not in routed, "МЭ. Нет в Э4 или повтор "+mark)
        require(slot in slots and slot not in guides, "МЭ. Неизвестная или повторная пара "+slot)
        require(all(w[k]==links[mark][k] for k in ("a", "b")), "МЭ и Э4. Другие адреса у "+mark)
        routed.add(mark)
        guides.add(slot)
    return links, spares, {"plugs": groups, "shield": None}


def specification(spec, d, m, c, links, stock):
    """Only material wires installed at this stage. No additional sections under 2.413 §3.5."""
    entries = specmodel.validate(spec)
    require(spec["organization"]==d["organization"], "Проверь организацию в СП")
    docs = {e["item"]["designation"]: e["item"] for e in entries if e["section"]==specmodel.DOC}
    require(set(docs)=={d["designation"]+k for k in DOCS}, "СП. Неверный состав документации")
    for suffix, name in DOCS.items():
        doc = docs[d["designation"]+suffix]
        require(doc["name"]==name and doc["media"]=="ДЭ" and doc["note"]=="",
                "СП. Проверь запись "+suffix)
    index = {e["item"]["pos"]:e for e in entries if "pos" in e["item"]}
    p, blocks, t = m["plate"], m["blocks"], c["terminal"]
    board = index.get(p["pos"])
    require(board and board["section"]=="Детали" and board["item"]["designation"]==p["code"]
            and board["item"]["name"]==p["name"] and board["item"]["media"]=="ДЭ"
            and board["item"]["count"]==1 and not board["item"]["refs"], "СП. Другое основание")
    pos = blocks[0]["pos"]
    match = index.get(pos)
    require(blocks[1]["pos"]==pos and match and match["section"]==specmodel.OTHER,
            "СП. Должны быть две одинаковые покупные колодки")
    block = match["item"]
    require(block["code"]==t["code"] and block["name"]==t["name"] and block["document"]==c["designation"]
            and block["count"]==2 and set(block["refs"])=={b["ref"] for b in blocks},
            "СП. Уточни тип, количество, основания поставки и позиции XT")
    counts = Counter(w["pos"] for w in d["wires"])
    parts = {}
    for w in d["wires"]:
        pos = w["pos"]
        row = index.get(pos)
        where = f"СП. Поз. {pos}"
        require(row and row["section"]==specmodel.MAT, where+". Не найден материал")
        item = row["item"]
        code = item["code"]
        require(code==links[w["mark"]]["part"] and code in stock, where+". Другая марка по Э4 или каталогу")
        require(item["name"]==stock[code]["name"] and item["document"]==c["designation"],
                where+". Проверь наименование и основание поставки")
        require(item["unit"]=="мм" and isclose(item["count"], counts[pos]*d["cut"][0], abs_tol=1e-8),
                where+". Проверь единицу и суммарный номинальный расход")
        require(item["note"]==NOTE, where+". Требуется «"+NOTE+"»")
        parts[pos] = stock[code]
    require(len(entries)==len(DOCS)+2+len(parts), "СП. Есть позиции вне принятого состава")
    require(len({(v["od"][0],v["core_od"]) for v in parts.values()})==1,
            "Нужны отдельные виды разделки для разных диаметров")
    return entries, parts


def read_panel(data, control, audit):
    check_control(data, control, audit)
    d, m, e3, e4, spec, c = (data[key] for key in FILES)
    work_order(d)
    terminal, stock = catalog(c)
    blocks, pins, slots = mechanical(m, terminal)
    links, spares, groups = electrical(e3, e4, blocks, d, slots)
    entries, parts = specification(spec, d, m, c, links, stock)
    return Panel(d, m, spec, entries, blocks, pins, terminal, parts, slots, links, spares, groups)
