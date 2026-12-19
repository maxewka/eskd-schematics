"""Сверка монтажных данных с KiCad. Технологический процесс задаётся явно."""
import argparse
from collections import Counter, defaultdict
import csv
from hashlib import sha256
from html import escape
import json
from math import cos, sin, radians, isfinite, hypot
from pathlib import Path
import re
import sys
import tempfile

from inventory import parse, children, field, props
from projectaudit import bom_rows, identifiers, natural, value_si


PROCESS = {"SMT": "SMT", "SMD": "SMT", "THT": "THT", "THR": "THR",
           "PIP": "THR", "DNP": "DNP", "FEATURE": "FEATURE"}
LIMITS = [
    "Координаты и угол относятся к началу посадочного места KiCad в системе платы. "
    "Для обратной стороны дополнительное отражение не выполнялось.",
    "Наличие Paste в свойствах площадки не определяет дозу, форму окна или итоговый трафарет. "
    "Окна в графике и отдельные апертуры проверь по данным производства.",
    "Метка и цепь сверяются по плану. Подтверди вывод 1, полярность и ключ по документации изготовителя и виду корпуса.",
    "Заполненность ссылок проверяется без чтения их содержимого. Выдержку при нагреве, профиль, "
    "последовательность операций и качество пайки согласуй с технологом.",
    "Результат не заменяет сборочный чертёж, спецификацию, DRC, контроль меди или проверку фактической установки."
]


def file_info(path):
    return {"file": path.name, "sha256": sha256(path.read_bytes()).hexdigest()}


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)) or not isfinite(float(value)):
        raise ValueError(f"Недопустимая координата, угол или размер {value!r}")
    return float(value)


def at(element):
    cells = children(element, "at")
    if len(cells) != 1 or len(cells[0]) not in (3, 4):
        raise ValueError("Для каждого корпуса и площадки нужна одна запись at")
    return [number(v) for v in cells[0][1:]] + ([0.0] if len(cells[0]) == 3 else [])


def net_name(pad, names):
    nodes = children(pad, "net")
    if not nodes:
        return ""
    if len(nodes) > 1 or len(nodes[0]) not in (2, 3):
        raise ValueError(f"Неоднозначная цепь вывода {pad[1]}")
    values = nodes[0][1:]
    if len(values) == 2:
        if values[0] in names and values[1] != names[values[0]]:
            raise ValueError(f"Расходятся номер и имя цепи {values}")
        return values[1]
    return names.get(values[0], values[0])


def read_board(path):
    doc = parse(path, "kicad_pcb")
    title = next(iter(children(doc, "title_block")), [])
    names = {}
    for net in children(doc, "net"):
        if len(net) >= 3:
            if net[1] in names:
                raise ValueError(f"Повтор номера цепи {net[1]}")
            names[net[1]] = net[2]
    items = {}
    for fp in children(doc, "footprint"):
        metadata = props(fp)
        ref = metadata.get("reference", "").strip()
        layer = field(fp, "layer")
        if not ref or ref in items or layer not in ("F.Cu", "B.Cu"):
            raise ValueError(f"Проверь позицию {ref!r}, её уникальность и сторону {layer!r}")
        x, y, angle = at(fp)
        ca, sa = cos(radians(angle)), sin(radians(angle))
        flags = {v for row in children(fp, "attr") for v in row[1:] if isinstance(v, str)}
        pads = []
        for obj in children(fp, "pad"):
            dx, dy, _ = at(obj)
            layers = children(obj, "layers")
            layers = layers[0][1:] if layers else []
            drill = children(obj, "drill")
            holes = [number(v) for v in drill[0][1:] if isinstance(v, str) and v != "oval"] if drill else []
            # KiCad already stores the footprint's back-side local coordinates mirrored.
            pads.append(dict(pin=obj[1], kind=obj[2], net=net_name(obj, names),
                             x=round(x + ca*dx + sa*dy, 6), y=round(y - sa*dx + ca*dy, 6),
                             drill=holes, layers=layers))
        active = [p for p in pads if p["kind"] in ("smd", "thru_hole") and p["pin"]]
        kinds = {p["kind"] for p in active}
        geometry = {frozenset(["smd"]): "SMD", frozenset(["thru_hole"]): "PTH",
                    frozenset(["smd", "thru_hole"]): "MIXED"}.get(frozenset(kinds), "OTHER")
        if pads and all(p["kind"] == "np_thru_hole" and not p["pin"] for p in pads):
            geometry = "NPTH"
        items[ref] = dict(ref=ref, side=layer[0], x=x, y=y, rotation=angle,
                          geometry=geometry, footprint=fp[1], value=metadata.get("value", ""),
                          mpn=identifiers(metadata, ref)["mpn"], flags=sorted(flags),
                          dnp="dnp" in flags, assembly=metadata.get("assembly", ""),
                          pads=pads, position="", process="", mark="", pin1="", pin1_net="", source="")
    if not items:
        raise ValueError("В плате нет посадочных мест")
    return dict(**file_info(path), revision=field(title, "rev"),
                generator=field(doc, "generator_version")), dict(sorted(items.items(), key=lambda p:natural(p[0])))


def text(row, key):
    value = row.get(key, "")
    if not isinstance(value, str):
        raise ValueError(f"Поле {key} должно быть строкой")
    return value.strip()


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Повтор поля JSON {key}")
        result[key] = value
    return result


def read_plan(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    if not isinstance(data, dict) or not isinstance(data.get("parts"), list) or not data["parts"]:
        raise ValueError("Нужен непустой список parts")
    rows = {}
    seen = set()
    for row in data["parts"]:
        if not isinstance(row, dict):
            raise ValueError("Каждая позиция должна быть объектом JSON")
        ref = text(row, "ref")
        process = PROCESS.get(text(row, "process").upper())
        if not ref or ref in rows or not process or text(row, "side") not in ("F", "B"):
            raise ValueError(f"Проверь уникальную позицию, процесс и сторону {ref!r}")
        position = text(row,"position") or ref
        if position in seen:
            raise ValueError(f"Повтор документного обозначения {position}")
        seen.add(position)
        for key in ("x", "y", "rotation"):
            if key not in row:
                raise ValueError(f"{ref}. Не задано {key}")
            row[key] = number(row[key])
        row["process"] = process
        if "pin1_xy" in row:
            xy = row["pin1_xy"]
            if not isinstance(xy, list) or len(xy) != 2:
                raise ValueError(f"{ref}. Нужна пара координат pin1_xy")
            row["pin1_xy"] = [number(n) for n in xy]
        rows[ref] = row
    return dict(**file_info(path), revision=text(data, "board_revision")), rows


def check_pads(item, add):
    side = item["side"]
    pads = item["pads"]
    geom = item["geometry"]
    proc = item["process"]
    active = [p for p in pads if p["pin"] and p["kind"] in ("smd", "thru_hole")]
    smd_pins = {(p["pin"],p["net"]) for p in active if p["kind"]=="smd"}
    shared = [p for p in active if p["kind"]=="thru_hole" and (p["pin"],p["net"]) in smd_pins]
    if shared:
        add("review", "shared_drill", f"С SMD-площадками совпадают номера выводов и цепи сквозных отверстий "
            f"({len(shared)} шт.). Проверь тепловые переходы. По ним нельзя назначать монтаж в отверстия.")
    elif geom == "MIXED":
        add("review", "mixed", "Есть сквозные и поверхностные площадки. Уточни назначение выводов и лапок.")
    separate = [p for p in pads if p["kind"]=="smd" and not p["pin"] and p["layers"] and
                all(x.endswith(".Paste") for x in p["layers"])]
    if separate:
        add("review","apertures",f"Отдельные окна пасты без номера ({len(separate)} шт.). Сверь рисунок трафарета.")
    item["separate_apertures"] = len(separate)
    item["shared_holes"] = len(shared)
    if any(p["kind"] not in ("smd", "thru_hole", "np_thru_hole") for p in pads):
        add("review", "special_pad", "Есть специальные площадки. Проверь назначение и маршрут отдельно.")
    if any(not p["pin"] and p not in separate and p["kind"] in ("smd","thru_hole") for p in pads):
        add("review", "unnumbered", "Есть ненумерованные площадки. Проверь отдельные апертуры, экраны и фиксаторы.")
    if any(p["kind"]=="np_thru_hole" and (p["pin"] or p["net"]) for p in pads):
        add("review", "npth", "Неметаллизированному отверстию назначен контакт или цепь.")
    if any(p["kind"] in ("thru_hole","np_thru_hole") and
           (not p["drill"] or min(p["drill"]) <= 0) for p in pads):
        add("conflict", "drill", "Не найден положительный размер сверления.")
    for p in active:
        if p["kind"] == "smd" and side+".Cu" not in p["layers"]:
            add("conflict", "copper", f'У площадки {p["pin"]} отсутствует медь на стороне {side}.')
        if p["kind"] == "thru_hole" and not ("*.Cu" in p["layers"] or {"F.Cu","B.Cu"} <= set(p["layers"])):
            add("review", "pth_copper", f'Проверь слои меди у сквозной площадки {p["pin"]}.')
    nets = defaultdict(set)
    for p in active:
        nets[p["pin"]].add(p["net"])
    for pin, names in nets.items():
        if len(names) > 1:
            add("conflict", "pad_nets", f"У повторных площадок вывода {pin} расходятся цепи.")
    if proc == "FEATURE" and not {"exclude_from_bom","exclude_from_pos_files"} <= set(item["flags"]):
        add("review","feature","Особое место включено в состав или координатный файл. Проверь назначение.")
    if not proc and not item["dnp"] and geom in ("SMD","PTH") and "exclude_from_bom" in item["flags"]:
        add("review","no_bom","Электрическое посадочное место исключено из BOM. Проверь назначение в КД.")
    if proc in ("THT","THR","SMT"):
        req = "smd" if proc == "SMT" else "thru_hole"
        if not any(p["kind"] == req for p in active):
            add("conflict", "geometry", f"Для {proc} не найдено нумерованных площадок {req}.")
    paste = [p for p in pads if any(layer.endswith(".Paste") for layer in p["layers"])]
    if (item["dnp"] or proc == "DNP") and paste:
        add("review", "dnp_paste", "Для DNP есть Paste. Проверь фактический трафарет выбранного исполнения.")
    if proc in ("SMT","THR"):
        needed = "smd" if proc == "SMT" else "thru_hole"
        # Multiple lands can share a pin, e.g. a divided thermal pad.
        relevant = [p for p in active if p["kind"] == needed]
        missing = {p["pin"] for p in relevant} - {p["pin"] for p in relevant if side+".Paste" in p["layers"]}
        if missing:
            add("review", "paste", f"Для {proc} не видны собственные окна {side}.Paste у выводов "
                + ", ".join(sorted(missing)) + ". Проверь отдельный трафарет или дозирование.")
    if proc == "THT" and any(p["kind"]=="thru_hole" for p in paste):
        add("review", "tht_paste", "У THT есть окно пасты на сквозной площадке. Уточни операцию.")
    if proc in ("SMT","THR","THT") and "exclude_from_pos_files" in item["flags"]:
        add("review", "no_pos", "Позиция исключена из файла координат. Сверь способ установки.")
    if proc in ("SMT","THR","THT") and "exclude_from_bom" in item["flags"]:
        add("review", "no_bom", "Устанавливаемая позиция исключена из BOM. Проверь источник комплектования.")


def compare(item, row, add):
    proc = row["process"]
    item["process"] = proc
    item["position"] = text(row,"position") or item["ref"]
    item["source"] = text(row, "source")
    if not item["source"]:
        add("review","source","Укажи основание выбора процесса или решения об установке.")
    if text(row,"side") != item["side"]:
        add("conflict","side","Сторона установки отличается от платы.")
    if max(abs(row[k]-item[k]) for k in ("x","y")) > 0.000001:
        add("conflict","location","Проверь базовую точку и координаты корпуса.")
    if abs((row["rotation"] - item["rotation"] + 180) % 360 - 180) > 0.000001:
        add("conflict","angle","Угол в системе KiCad отличается от плана.")
    if (proc == "DNP") != item["dnp"]:
        add("conflict","dnp","Признаки DNP в плане и на плате расходятся. Сверь исполнение.")
    declared = PROCESS.get(item["assembly"].strip().upper())
    if declared and proc != "DNP" and declared != proc:
        add("conflict","assembly","Поле Assembly в KiCad расходится с процессом в плане.")
    if text(row,"value"):
        a = value_si(item["ref"],item["value"])
        b = value_si(item["ref"],text(row,"value"))
        if a is not None and b is not None and a != b:
            add("conflict","rating","Номинал из плана отличается от платы.")
        elif item["value"] != text(row,"value") and (a is None or b is None):
            add("review","value","Записи Value в плане и на плате различаются.")
    for key in ("mpn","footprint"):
        if text(row,key) and text(row,key) != item[key]:
            add("conflict",key,f"Поле {key} в плане отличается от платы.")
    for key in ("mark","pin1","pin1_net"):
        item[key] = text(row,key)
    if item["pin1"]:
        contacts = [p for p in item["pads"] if p["pin"] == item["pin1"] and p["kind"] in ("smd","thru_hole")]
        if not contacts:
            add("conflict","key_missing","Не найден указанный в плане контрольный вывод.")
        if not item["mark"] or not item["pin1_net"]:
            add("review","orientation","Укажи ориентир корпуса и ожидаемую цепь контрольного вывода.")
        if item["pin1_net"] and any(p["net"] != item["pin1_net"] for p in contacts):
            add("conflict","key_net","Цепь контрольного вывода отличается от плана.")
        if "pin1_xy" in row:
            x,y = row["pin1_xy"]
            if not any(max(abs(x-p["x"]),abs(y-p["y"])) <= 0.000001 for p in contacts):
                add("conflict","key_xy","Положение контрольного вывода отличается от плана.")
    elif item["mark"] or item["pin1_net"] or "pin1_xy" in row:
        add("conflict","key_unassigned","Есть ориентир без номера контрольного вывода.")
    elif "pin1" not in row and proc not in ("DNP","FEATURE"):
        add("review","orientation","Не указан контрольный вывод или явное отсутствие полярности.")
    if proc == "THR":
        for key, msg in (("thr_rating_source","теплостойкости корпуса при оплавлении"),
                         ("paste_source","расчёта дозы пасты и апертур"),
                         ("process_source","маршрута и профиля пайки")):
            item[key] = text(row,key)
            if not item[key]:
                add("review", key, "THR. Укажи источник для проверки "+msg+".")


def compare_bom(item, row, fitted, add):
    chosen = item["process"]
    omitted = "exclude_from_bom" in item["flags"] or chosen == "FEATURE"
    expected = not omitted and not (fitted and item["dnp"])
    if not row:
        if expected:
            add("conflict", "bom_missing", "Позиции нет в переданной BOM.")
        return
    if not expected:
        add("conflict","bom_extra","Позиция не ожидается в BOM данного вида. Проверь DNP и исключения.")
    if row.get("dnp", "?") != "?" and (row["dnp"]=="yes") != item["dnp"]:
        add("conflict","bom_dnp","Установка по BOM отличается от признака DNP на плате.")
    if "quantity" in row and row["quantity"]!=row["group_size"] and not (item["dnp"] and row["quantity"]==0):
        add("conflict","bom_quantity","Проверь количество в группе BOM на одну плату.")
    if row.get("value"):
        a = value_si(item["ref"],item["value"])
        b = value_si(item["ref"],row["value"])
        if a is not None and b is not None and a != b:
            add("conflict","bom_rating","Номинал R, C или L из BOM отличается от платы.")
    for key in ("mpn", "footprint"):
        if row.get(key) and row[key]!=item[key]:
            severity = "conflict"
            if not item[key] or (key=="mpn" and re.search(
                    r"вариант закупки|разреш[её]нная замена|допустимая замена", row.get("note",""), re.I)):
                severity = "review"
            add(severity, "bom_"+key, f'Поле {key}. Плата «{item[key]}», BOM «{row[key]}», строка {row["line"]}.')


def check_fit(path, items, revision, issue):
    """Conservative circular envelope from explicit toleranced data in millimetres."""
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    if not isinstance(data, dict) or not isinstance(data.get("checks"), list) or not data["checks"]:
        raise ValueError("Для проверки зазоров нужен список checks")
    expected = text(data,"board_revision")
    if not expected or expected != revision:
        issue("—","conflict","fit_revision","Проверь ревизию для размеров выводов и отверстий.")
    seen = set()
    results = []
    for row in data["checks"]:
        if not isinstance(row, dict):
            raise ValueError("Каждая группа выводов должна быть объектом JSON")
        ref = text(row,"ref")
        pins = row.get("pins")
        lead = row.get("lead_max")
        if not isinstance(pins,list) or not pins or any(not isinstance(n,str) or not n.strip() for n in pins):
            raise ValueError(f"{ref}. Для проверки нужны номера выводов строками")
        if not isinstance(lead,list) or len(lead) not in (1,2):
            raise ValueError(f"{ref}. Укажи диаметр либо две стороны сечения вывода")
        lead = [number(v) for v in lead]
        hole, offset, target = (number(row.get(k)) for k in ("finished_min","offset_max","radial_min"))
        if min(lead)<=0 or hole<=0 or offset<0 or target<0 or not text(row,"source"):
            raise ValueError(f"{ref}. Проверь размеры, смещение, зазор и обоснование")
        # A rectangular lead is contained in the disc of diameter equal to its diagonal.
        diameter = hypot(*lead)
        gap = (hole-diameter)/2 - offset
        if not isfinite(gap):
            raise ValueError(f"{ref}. Проверь порядки величин")
        item = items.get(ref)
        if not item or item["process"] not in ("THT","THR"):
            issue(ref,"conflict","fit_process","В проверке отверстий нужна позиция THT или THR из плана.")
            continue
        for pin in pins:
            if (ref,pin) in seen:
                raise ValueError(f"{ref}.{pin}. Два набора данных для расчёта")
            seen.add((ref,pin))
            pads = [p for p in item["pads"] if p["kind"]=="thru_hole" and p["pin"]==pin]
            if len(pads)!=1 or len(pads[0]["drill"])!=1 or pads[0]["drill"][0]<=0:
                issue(ref,"conflict","fit_pad",f"Вывод {pin}. Ожидается одно круглое металлизированное отверстие.")
                continue
            ok = gap >= target-1e-12
            if not ok:
                issue(ref,"conflict","fit_gap",f"Вывод {pin}. Расчётный зазор ниже заданного. Проверь допуски.")
            if hole > pads[0]["drill"][0]+1e-6:
                issue(ref,"review","fit_diameter",f"Вывод {pin}. Минимум готового отверстия больше drill. Уточни трактовку.")
            results.append(dict(ref=ref, pin=pin, lead_max=lead, envelope=diameter, finished_min=hole,
                                offset_max=offset, radial_min=target, radial=gap, meets_target=ok,
                                source=text(row, "source")))
    return dict(**file_info(path), revision=expected, checks=data["checks"], results=results)


def audit(board, plan=None, revision=None, bom=None, fitted=False, fit=None):
    if fit and not plan:
        raise ValueError("Для --fit нужен --plan")
    if fitted and not bom:
        raise ValueError("Для --fitted нужен --bom")
    board_info, items = read_board(board)
    plan_info, rows = read_plan(plan) if plan else (None, {})
    orders, columns = bom_rows(bom) if bom else ({},[])
    findings = defaultdict(list)

    def issue(ref, level, code, message):
        findings[(level,code,message)].append(ref)

    if not plan:
        issue("—","review","inventory","Нет монтажного плана. Определена геометрия, способ установки не назначен.")
    for required in (revision, plan_info and plan_info["revision"]):
        if required and board_info["revision"]!=required:
            issue("—","conflict","revision",f'Ожидается плата «{required}», в файле «{board_info["revision"]}».')
    if bom and not (set(columns)-{"reference","note"}):
        issue("—","review","bom_coverage","В BOM можно проверить только перечень позиций.")
    if plan and not plan_info["revision"]:
        issue("—","review","plan_revision","В плане не задана ревизия платы board_revision.")
    for ref, item in items.items():
        def add(level, code, message):
            issue(ref, level, code, message)
        row = rows.get(ref)
        mechanical = item["geometry"] == "NPTH" and "board_only" in item["flags"]
        if row:
            compare(item, row, add)
        elif plan and not mechanical:
            add("conflict","not_planned","Позиция платы не включена в план. Укажи процесс, DNP или FEATURE.")
        if bom:
            compare_bom(item, orders.get(ref), fitted, add)
        check_pads(item, add)
    for ref in rows.keys() - items.keys():
        issue(ref,"conflict","plan_extra","Позиции плана нет на плате.")
    for ref in orders.keys() - items.keys():
        issue(ref,"review","external","Позиции BOM нет на плате. Проверь внеплатные части.")
    fit_report = check_fit(fit, items, board_info["revision"], issue) if fit else None
    issues = [dict(level=level, code=code, message=message, refs=sorted(set(refs),key=natural))
              for (level,code,message),refs in sorted(findings.items())]
    summary = dict(footprints=len(items), geometry=dict(Counter(i["geometry"] for i in items.values())),
                   pads=sum(len(i["pads"]) for i in items.values()),
                   processes=dict(Counter(i["process"] for i in items.values() if i["process"])),
                   sides_installed=dict(Counter(i["side"] for i in items.values()
                                                if i["process"] in ("THR","SMT","THT"))),
                   dnp_board=sum(i["dnp"] for i in items.values()),
                   separate_apertures=sum(i["separate_apertures"] for i in items.values()),
                   shared_holes=sum(i["shared_holes"] for i in items.values()),
                   conflicts=sum(i["level"]=="conflict" for i in issues),
                   review=sum(i["level"]=="review" for i in issues))
    return dict(summary=summary, board=board_info, plan=plan_info, plan_rows=rows,
                bom=dict(**file_info(bom), fields=columns, fitted=fitted) if bom else None,
                bom_rows=orders, fit=fit_report, positions=items, issues=issues, limitations=LIMITS)


def md(value):
    raw = escape(str(value)).replace("|", "&#124;").replace("\n", " ").replace("\r"," ")
    return raw.replace("[", "&#91;").replace("]", "&#93;").replace("`", "&#96;")


def listing(counter):
    return ", ".join(f"{key} — {n}" for key,n in sorted(counter.items())) or "нет данных"


def markdown(doc):
    stats = doc["summary"]
    board = doc["board"]
    lines = ["# Сверка монтажа печатного узла", "",
             f'Плата {md(board["file"])}. Ревизия {md(board["revision"]) or "не задана"}. '
             f'Посадочных мест {stats["footprints"]}, площадок {stats["pads"]}.',
             f'Геометрия посадочных мест по площадкам в файле KiCad — {listing(stats["geometry"])}.',
             f'Количество позиций с DNP по данным платы — {stats["dnp_board"]}.', ""]
    if doc["plan"]:
        lines += [f'План {md(doc["plan"]["file"])}. По совпавшим позициям {listing(stats["processes"])}.',
                  f'Установка по плану с разбивкой по сторонам платы — {listing(stats["sides_installed"])}.']
    else:
        lines += ["**Инвентаризация**. Площадка со сквозным отверстием сама по себе не определяет THT или THR."]
        lines += ["Заполни копию plan-template.json по документации на изделие и повтори сверку."]
    if doc["bom"]:
        mode = "к установке" if doc["bom"]["fitted"] else "полная"
        lines += [f'BOM {md(doc["bom"]["file"])}, {mode}. Позиций {len(doc["bom_rows"])}.',
                  "Распознаны графы " + ", ".join(doc["bom"]["fields"]) + "."]
    else:
        lines += ["Закупочная BOM не передана."]
    lines += ["", "## Замечания", "",
              f'Групп расхождений — {stats["conflicts"]}. Требуют проверки — {stats["review"]}.', ""]
    for i in doc["issues"]:
        tag = "Расхождение" if i["level"]=="conflict" else "Проверка"
        names = ", ".join(md(r) for r in i["refs"])
        lines.append(f'- **{tag}** · {names} · {md(i["message"])}')
    lines += ["", "## Установочные данные", "",
              "Начало корпуса и угол даны по плате в KiCad. F — лицевая сторона, B — обратная. "
              "Координаты контрольной площадки проверь в pads.csv. Подпись ориентира взята из плана.",
              "", "| Позиция | Сторона | X, мм | Y, мм | Угол, ° | Геометрия | По плану | Ориентир |",
              "|---|---|---|---|---|---|---|---|"]
    for row in doc["positions"].values():
        key = " · ".join(t for t in (row["mark"], row["pin1"], row["pin1_net"]) if t)
        label = row["ref"]
        if row["position"] and row["position"] != label:
            label += " → "+row["position"]
        cells = [label, row["side"], row["x"], row["y"], row["rotation"], row["geometry"],
                 row["process"] or "—", key or "—"]
        lines.append("| " + " | ".join(md(v) for v in cells) + " |")
    thr = [r for r in doc["positions"].values() if r["process"]=="THR"]
    if thr:
        lines += ["", "## Основания для THR из плана", ""]
        for r in thr:
            lines += [f'**{md(r["ref"])}**', ""]
            for key, title in [("thr_rating_source","Теплостойкость"), ("paste_source","Объём пасты"),
                               ("process_source","Маршрут и профиль")]:
                lines.append(f'- {title} — {md(r[key]) or "нет данных"}')
            lines += [""]
    if doc["fit"]:
        lines += ["", "## Радиальный зазор в готовых отверстиях", "",
                  "Вычислен только для перечисленных выводов. Размеры в мм взяты из отдельного задания. "
                  "Расчёт по описанной окружности даёт консервативную оценку. "
                  "Размер drill не подставляется вместо минимума готового отверстия.",
                  "", "| Вывод | Диаметр огибающей | Мин. отверстие | Макс. смещение | Зазор | Требуется | Итог |",
                  "|---|---|---|---|---|---|---|"]
        for r in doc["fit"]["results"]:
            cells = [f'{r["ref"]}.{r["pin"]}'] + [f"{r[k]:.5f}".replace(".",",") for k in
                    ("envelope","finished_min","offset_max","radial","radial_min")]
            cells.append("достаточен" if r["meets_target"] else "проверить")
            lines.append("| " + " | ".join(md(v) for v in cells) + " |")
        lines.append("")
        for row in doc["fit"]["checks"]:
            lines.append(f'- {md(row["ref"])} · {md(row["source"])}')
    lines += ["", "## Границы проверки", ""] + ["- " + s for s in LIMITS]
    return "\n".join(lines)+"\n"


def safe(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'"+value
    return value


def write_csv(path, header, rows):
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        for row in rows:
            writer.writerow([safe(value) for value in row])


def save(doc, dest):
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(f"Выбери новый каталог. Уже есть {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp)/"stage"
        stage.mkdir()
        (stage/"mount.json").write_text(json.dumps(doc,ensure_ascii=False,indent=2,allow_nan=False)+"\n", encoding="utf-8")
        (stage/"mount.md").write_text(markdown(doc), encoding="utf-8")
        placements = []
        pads = []
        for ref, row in doc["positions"].items():
            codes = sorted({i["code"] for i in doc["issues"] if ref in i["refs"]})
            placements.append([ref, row["position"], row["side"], row["x"], row["y"], row["rotation"], row["geometry"],
                               row["footprint"], row["value"], row["mpn"], row["dnp"], row["assembly"],
                               row["process"], row["pin1"], row["pin1_net"], row["mark"], row["source"],
                               row["separate_apertures"], row["shared_holes"], doc["bom_rows"].get(ref,{}).get("line",""), " ".join(codes)])
            for p in row["pads"]:
                pads.append([ref,p["pin"],p["kind"],p["net"],p["x"],p["y"],
                             "x".join(str(v) for v in p["drill"]), " ".join(p["layers"])])
        write_csv(stage/"placements.csv",
                  ["Reference","Position","Side","X_mm","Y_mm","KiCad_deg","Geometry","Footprint","Value","MPN",
                   "DNP_board","Assembly_board","Process_plan","KeyPin_plan","KeyNet_plan","Mark_plan",
                   "Source_plan","SeparatePaste","SharedHoles","BOMLine","Issues"],placements)
        write_csv(stage/"pads.csv",
                  ["Reference","Pin","Kind","Net","At_X_mm","At_Y_mm","Drill_mm","Layers"],pads)
        if not doc["plan"]:
            draft = dict(board_revision=doc["board"]["revision"], parts=[])
            for row in doc["positions"].values():
                if row["geometry"]=="NPTH" and "board_only" in row["flags"]:
                    continue
                part = {k:row[k] for k in ("ref","side","x","y","rotation","footprint","value","mpn")}
                part.update(process="DNP" if row["dnp"] else "", source="")
                draft["parts"].append(part)
            (stage/"plan-template.json").write_text(json.dumps(draft,ensure_ascii=False,indent=2)+"\n",
                                                   encoding="utf-8")
        stage.rename(dest)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("board", type=Path, help="Плата .kicad_pcb")
    cli.add_argument("out", type=Path, help="Новый каталог результатов")
    cli.add_argument("--plan", type=Path, help="План установки с координатами и процессом, JSON")
    cli.add_argument("--revision", help="Ожидаемая ревизия платы")
    cli.add_argument("--bom", type=Path, help="Полная BOM на одну плату, CSV")
    cli.add_argument("--fitted", action="store_true", help="В BOM только устанавливаемые позиции")
    cli.add_argument("--fit", type=Path, help="Данные допусков для проверки зазоров THT/THR, JSON")
    cli.add_argument("--strict", action="store_true", help="Вернуть код 1 и при ручных проверках")
    args = cli.parse_args(argv)
    try:
        doc = audit(args.board, args.plan, args.revision, args.bom, args.fitted, args.fit)
        save(doc,args.out)
    except (OSError,ValueError,TypeError,KeyError,IndexError,csv.Error,OverflowError) as err:
        cli.error(str(err))
    print(json.dumps(doc["summary"],ensure_ascii=False))
    return int(bool(doc["summary"]["conflicts"] or (args.strict and doc["summary"]["review"])))


if __name__=="__main__":
    sys.exit(main())
