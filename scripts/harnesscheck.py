"""Сверить контакты и план соединений двух плат KiCad. Исходники остаются без изменений."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from html import escape
from itertools import combinations
import json
import math
from pathlib import Path
import re
import sys
import tempfile

from mountcheck import read_board
from projectaudit import natural


ROLES = {"power": "питание", "ground": "общий", "open_drain": "открытый сток",
         "signal": "сигнал", "nc": "нет цепи", "unused": "без жилы", "": "не задана"}
LEVELS = {"conflict": "Расхождение", "review": "Проверить", "info": "Справочно"}
ORDERS = {"same": "совпадает", "reversed": "обратный", "permuted": "перестановка",
          "unknown": "недостаточно данных", "angle": "разные направления", "complex": "сложная геометрия"}
LIMITS = [
    "Проверяются только разъёмы из плана. Внешнее назначение, роль и совместимость корпусов задаёт автор плана.",
    "Вид сверху. X вправо, Y вниз. Расстояние между центрами в плане не определяет длину заготовки.",
    "Одинаковый корпус допускает гипотезу перестановки. Реальные ключи, направление вставки и нумерацию проверь по ответным частям.",
    "Проверка не подтверждает напряжения, направления сигналов, допустимые токи, изоляцию и исправность защиты.",
    "Нанеси обозначения разъёмов и метки контакта 1 на оба конца жгута. Прозвони снятый жгут без питания. Не проверяй подмену под напряжением.",
]


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"В плане повтор ключа {key!r}")
        result[key] = value
    return result


def _object(obj, where, fields=None):
    if not isinstance(obj, dict):
        raise ValueError(f"{where}. Ожидается объект JSON")
    if fields is not None and set(obj) - set(fields):
        raise ValueError(f"{where}. Неизвестные поля {sorted(set(obj)-set(fields))}")
    return obj


def _text(obj, key):
    value = obj.get(key, "")
    if not isinstance(value, str) or value.strip() != value or not value.isprintable():
        raise ValueError(f"Проверь строковое поле {key!r} и пробелы по краям")
    return value


def _pose(cfg):
    if "pose" not in cfg:
        return None
    keys = ("x_mm", "y_mm", "rotation_deg", "mirror_x")
    p = _object(cfg["pose"], "pose", keys)
    if (set(p) != set(keys) or type(p["mirror_x"]) is not bool or
            any(type(p[k]) not in (int, float) or not math.isfinite(p[k]) or abs(p[k]) > 1e7
                for k in keys[:3])):
        raise ValueError("Для pose нужны конечные x_mm, y_mm, rotation_deg и логическое mirror_x")
    return p


def _transform(pad, pose):
    if pose is None:
        return None
    x = -pad["x"] if pose["mirror_x"] else pad["x"]
    y = pad["y"]
    angle = math.radians(pose["rotation_deg"])
    c, s = math.cos(angle), math.sin(angle)
    return [round(pose["x_mm"] + x*c + y*s, 6), round(pose["y_mm"] - x*s + y*c, 6)]


def _axis(points):
    """Single-row centreline, in the assembly frame. Use a distant point for stability."""
    base = points[0]
    far = max(points, key=lambda p: math.dist(base, p))
    norm = math.dist(far, base)
    if norm <= 0.01:
        return None
    x, y = ((v-b)/norm for v, b in zip(far, base))
    if any(abs(x*(v-base[1]) - y*(u-base[0])) > 0.01 for u, v in points):
        return None
    return x, y


def _order(group):
    if len(group) < 2:
        return "unknown", []
    point_sets = [[w[key] for w in group] for key in ("a_mm", "b_mm")]
    if any(p is None for points in point_sets for p in points):
        return "unknown", []
    a, b = map(_axis, point_sets)
    if a is None or b is None:
        return "complex", []
    if abs(a[0]*b[0]+a[1]*b[1]) < math.cos(math.radians(1)):
        return "angle", []
    orders = []
    for points in point_sets:
        projections = sorted((x*a[0]+y*a[1], i) for i, (x, y) in enumerate(points))
        if any(q[0]-p[0] <= 0.01 for p, q in zip(projections, projections[1:])):
            return "complex", []
        orders.append([i for _, i in projections])
    u, v = orders
    code = "same" if u == v else "reversed" if u == v[::-1] else "permuted"
    return code, [(i, j) for i, j in zip(u, v) if i != j]


def _ports(side, path, cfg, add):
    _object(cfg, side, ["revision", "pose", "ports"])
    pose = _pose(cfg)
    info, positions = read_board(path)
    expected_rev = _text(cfg, "revision")
    if not expected_rev or not info["revision"]:
        add("review", "revision_missing", side, "Сверь ревизию платы и плана.")
    elif expected_rev != info["revision"]:
        add("conflict", "revision", side, f"План {expected_rev}, плата {info['revision']}.")
    if pose is None:
        add("review", "pose_missing", side, "Не задано положение платы в сборке.")
    ports = _object(cfg.get("ports"), f"{side}.ports")
    if not ports or len(ports) > 128:
        raise ValueError(f"{side}. Требуется от 1 до 128 разъёмов в явном списке")
    result = {}
    functions = {}
    for ref, port in ports.items():
        where = f"{side}.{ref}"
        if not re.fullmatch(r"[A-Za-z_]+[0-9]+", ref):
            raise ValueError(f"Проверь обозначение {where}")
        _object(port, where, ["housing", "pins"])
        pins = _object(port.get("pins", {}), where + ".pins")
        if any(not re.fullmatch(r"[A-Za-z0-9_.+-]+", key) for key in pins):
            raise ValueError(f"{where}. Требуются строковые номера контактов")
        fp = positions.get(ref)
        if not fp:
            add("conflict", "missing_port", where, "На плате нет такого разъёма.")
            continue
        if fp["dnp"]:
            add("conflict", "dnp", where, "На плате разъём отмечен DNP. Уточни исполнение.")
        info_port = {key: fp[key] for key in ("side", "footprint", "mpn", "rotation", "dnp")}
        info_port.update(housing=_text(port, "housing"), pins={})
        result[ref] = info_port
        actual = defaultdict(list)
        for pad in fp["pads"]:
            if pad["pin"] and pad["kind"] in ("smd", "thru_hole", "connect"):
                actual[pad["pin"]].append(pad)
        if not actual:
            add("conflict", "no_pins", where, "Нет нумерованных электрических площадок.")
        for pin in sorted(set(pins) | set(actual), key=lambda k: (natural(k), k)):
            place = f"{where}:{pin}"
            spec = _object(pins.get(pin, {}), place, ["net", "role", "function"])
            role, net, fn = (_text(spec, k) for k in ("role", "net", "function"))
            if role not in ROLES:
                raise ValueError(f"{place}. Неизвестная роль {role!r}")
            if pin not in actual:
                add("conflict", "missing_pin", place, "Нет такого контакта на плате.")
                continue
            pads = actual[pin]
            nets = sorted({p["net"] for p in pads})
            found = nets[0] if len(nets) == 1 else None
            if len(nets) != 1:
                add("conflict", "pad_nets", place, f"У одного номера разные цепи {nets!r}.")
            centres = sorted({(p["x"], p["y"]) for p in pads})
            if len(centres) > 1:
                add("review", "multiple_pads", place, "Несколько центров площадок. Уточни ось контакта.")
            if len(centres) < len(pads):
                add("review", "coincident_pads", place, "Совпадают номер и центр нескольких площадок. Сверь стек контакта и дубли.")
            xy = _transform(pads[0], pose) if len(centres) == 1 else None
            info_port["pins"][pin] = dict(role=role, function=fn, expected=net, net=found, nets=nets, pad_count=len(pads),
                                           local_mm=[list(p) for p in centres], assembly_mm=xy)
            if pin not in pins:
                add("review", "unlisted_pin", place, "Назначение контакта отсутствует в плане.")
                continue
            if "net" in spec and net != found:
                add("conflict", "net", place, f"Цепь по плану {net!r}, на плате {found!r}.")
            if role == "nc":
                if found or net:
                    add("conflict", "nc_net", place, "Для NC требуется площадка без цепи.")
                continue
            if not role or "net" not in spec or (role != "unused" and (not fn or not found)):
                add("review", "incomplete_pin", place, "Уточни роль, функцию и местную цепь.")
            if found and fn and role != "unused":
                prev = functions.setdefault(found, fn)
                if fn != prev:
                    add("conflict", "shared_net", place,
                        f"Одна местная цепь {found!r} получила разные функции {prev!r} и {fn!r}.")
    return dict(**info, expected_revision=expected_rev, pose=pose, ports=result)


def _problem(one, other):
    """Roles and common function labels are declarations, never guesses from KiCad nets."""
    roles = {one["role"], other["role"]}
    if roles & {"nc", "unused"}:
        return "excluded", "На контакт без жилы заведён провод."
    if roles == {"power", "ground"}:
        return "power_ground", "Питание соединяется с общим проводом."
    if roles == {"power", "open_drain"}:
        return "power_drain", "Питание попадает на открытый сток. При низком уровне возможно замыкание."
    if one["function"] and other["function"] and one["function"] != other["function"]:
        return "function", f"Разные функции {one['function']!r} и {other['function']!r}."
    if "" in roles or not one["function"] or not other["function"]:
        return "unknown", "Назначение указано не полностью."
    if len(roles) > 1 and roles != {"signal", "open_drain"}:
        return "role", "Различаются заявленные роли. Проверь схему согласования."
    return None


def _networks(boards, used, add):
    """Trace declared roles across local net names and the resolved wires only."""
    roles = defaultdict(lambda: defaultdict(list))
    links = defaultdict(set)
    direct = set()
    for side, board in boards.items():
        for ref, port in board["ports"].items():
            for pin, spec in port["pins"].items():
                if spec["net"] and spec["role"] not in ("", "nc", "unused"):
                    node = (side, spec["net"])
                    roles[node][spec["role"]].append(f"{side}.{ref}:{pin}")
                    links.setdefault(node, set())
    for wire in used["A"].values():
        if not (wire["A"]["net"] and wire["B"]["net"]):
            continue
        left, right = ("A", wire["A"]["net"]), ("B", wire["B"]["net"])
        links[left].add(right)
        links[right].add(left)
        problem = _problem(wire["A"], wire["B"])
        if problem:
            direct.add((left, problem[0]))

    visited = set()
    for root in sorted(links):
        if root in visited:
            continue
        stack, group = [root], set()
        contacts = defaultdict(list)
        while stack:
            node = stack.pop()
            if node in group:
                continue
            group.add(node)
            stack.extend(links[node] - group)
            for role, pins in roles[node].items():
                contacts[role].extend(pins)
        visited.update(group)
        if "power" not in contacts:
            continue
        for other, code in (("ground", "power_ground"), ("open_drain", "power_drain")):
            if other not in contacts or any((node, code) in direct for node in group):
                continue  # The same conflict may already be reported on an individual wire.
            refs = " ↔ ".join(sorted(contacts["power"]) + sorted(contacts[other]))
            nets = ", ".join(side + "." + net for side, net in sorted(group))
            add("conflict", "network_" + code, refs,
                f"По цепям плат и плану жил соединяются питание и {ROLES[other]}. Узлы группы — {nets}.")


def _plug_match(a, b):
    # Housing means an explicitly interchangeable mating group in the plan.
    if a["housing"] and b["housing"]:
        if a["housing"] == b["housing"]:
            return "plan"
        return "contradiction" if a["mpn"] and a["mpn"] == b["mpn"] else ""
    if a["mpn"] and a["mpn"] == b["mpn"]:
        return "mpn"
    if a["footprint"] and a["footprint"] == b["footprint"]:
        return "footprint"
    return ""


def _swaps(side, ports, wires, far, add):
    """Compare the *opposite* lead end against the unintended local receptacle."""
    results = []
    for a, b in combinations(ports, 2):
        basis = _plug_match(ports[a], ports[b])
        if not basis:
            continue
        place = f"{side}.{a} ↔ {side}.{b}"
        if len(results) >= 500:
            add("review", "swap_limit", side, "Рассмотрены первые 500 пар. Раздели план на группы.")
            break
        reasons, checked = [], 0
        if ports[a]["pins"].keys() != ports[b]["pins"].keys():
            reasons.append(dict(code="pinout", message="Нумерация различается. Уточни механическую привязку."))
        for src, dst in ((a, b), (b, a)):
            for pin in ports[src]["pins"]:
                wire = wires.get((src, pin))
                if not wire or pin not in ports[dst]["pins"]:
                    continue
                checked += 1
                remote = wire[far]
                result = _problem(ports[dst]["pins"][pin], remote)
                if result:
                    code, msg = result
                    reasons.append(dict(code=code, message=f"Жила {wire['mark']} на {side}.{dst}:{pin}. {msg}"))
        if not checked:
            reasons.append(dict(code="no_mapping", message="Нет однозначной жилы для сравнения по номеру."))
        # The same contact number can be physically on the opposite end of the
        # row on a neighbouring connector. Distinguish this visual hazard from
        # plugging a correctly keyed connector into the same pin number.
        if ports[a]["pins"].keys() == ports[b]["pins"].keys() and checked:
            pins = sorted(ports[a]["pins"], key=lambda k: (natural(k), k))
            points = [dict(a_mm=ports[a]["pins"][k]["assembly_mm"],
                           b_mm=ports[b]["pins"][k]["assembly_mm"]) for k in pins]
            _, crossed = _order(points)
            for i, j in crossed:
                for src, dst, start, end in ((a, b, pins[i], pins[j]), (b, a, pins[j], pins[i])):
                    wire = wires.get((src, start))
                    if wire:
                        result = _problem(ports[dst]["pins"][end], wire[far])
                        if result:
                            code, msg = result
                            reasons.append(dict(code="visual_" + code,
                                message=f"По виду сверху жила {wire['mark']} вместо {side}.{src}:{start} "
                                        f"на {side}.{dst}:{end}. {msg}"))
        results.append(dict(refs=[a,b], basis=basis, reasons=reasons))
        proof = {"plan": "Общая группа сопряжения по плану", "mpn": "Совпадает артикул",
                 "contradiction": "В плане разные группы сопряжения при совпадении артикула",
                 "footprint": "Совпадает посадочное место"}[basis]
        if not checked:
            add("review", "swap_unknown", place, f"{proof}. Нет однозначной жилы для сверки по номеру.")
        elif reasons:
            add("review", "swap_risk", place, f"{proof}. Возможна ошибка при перестановке. "
                "Различи ключи и маркировку. " + " ".join(x["message"] for x in reasons))
        elif basis != "plan":
            add("review", "swap_unknown", place, f"{proof}. Проверь фактическую совместимость ответных частей.")
        else:
            add("info", "swap_match", place,
                "В описанных жилах явного конфликта ролей нет. Сверь метки и токовую нагрузку.")
    return results


def audit(a, b, plan):
    """Read two KiCad boards and a JSON plan. Side A and side B have separate pin namespaces."""
    plan = Path(plan)
    raw = plan.read_bytes()
    cfg = _object(json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique), "План", ["A","B","wires"])
    if not isinstance(cfg.get("wires"), list):
        raise ValueError("Нужен список wires")
    issues = []

    def add(level, code, location, message):
        issues.append(dict(level=level, code=code, location=location, message=message))

    boards = {side: _ports(side, Path(path), cfg.get(side), add) for side, path in (("A", a), ("B", b))}
    used = {"A": {}, "B": {}}
    grouped = defaultdict(list)
    marks, wires = set(), []
    if not cfg["wires"]:
        add("review", "no_wires", "wires", "Нет соединений для проверки.")
    for i, row in enumerate(cfg["wires"], 1):
        place = f"Жила {i}"
        _object(row, place, ["mark", "a", "b"])
        mark = _text(row, "mark")
        if not mark or mark in marks:
            raise ValueError(f"{place}. Требуется непустая уникальная метка")
        marks.add(mark)
        place = f"Жила {mark}"
        ends = {}
        for side in ("A", "B"):
            key = side.lower()
            address = _text(row, key)
            if not re.fullmatch(r"[A-Za-z_]+[0-9]+:[A-Za-z0-9_.+-]+", address):
                raise ValueError(f"{place}. Нужен адрес вида J1:2")
            ref, pin = address.split(":")
            entry = boards[side]["ports"].get(ref, {}).get("pins", {}).get(pin)
            if not entry:
                add("conflict", "endpoint", place, f"Проверь адрес {side}.{address} на плате и в плане.")
            elif entry["net"] is None:
                add("conflict", "ambiguous_endpoint", place, f"Нельзя выбрать цепь контакта {side}.{address}.")
            elif (ref, pin) in used[side]:
                add("conflict", "reuse", place, f"Повтор адреса {side}.{address}. Поддерживаются отдельные жилы.")
            else:
                ends[side] = (ref, pin, entry)
        if len(ends) != 2:
            wires.append(dict(**row, a_mm=None, b_mm=None, distance_mm=None, resolved=False))
            continue
        left, right = ends["A"][2], ends["B"][2]
        link = dict(mark=mark, A=left, B=right)
        for side, (ref, pin, _) in ends.items():
            used[side][ref, pin] = link
        error = _problem(left, right)
        if error:
            code, msg = error
            add("review" if code in ("role", "unknown") else "conflict", code, place, msg)
        p, q = left["assembly_mm"], right["assembly_mm"]
        distance = round(math.dist(p,q), 3) if p is not None and q is not None else None
        record = dict(**row, a_mm=p, b_mm=q, distance_mm=distance, resolved=True)
        grouped[ends["A"][0], ends["B"][0]].append(record)
        wires.append(record)

    _networks(boards, used, add)
    swaps = {}
    for side, far in (("A", "B"), ("B", "A")):
        ports = boards[side]["ports"]
        for ref, port in ports.items():
            for pin, spec in port["pins"].items():
                if spec["role"] not in ("nc", "unused") and (ref, pin) not in used[side]:
                    add("review", "unwired", f"{side}.{ref}:{pin}", "Для контакта нет однозначной жилы.")
        swaps[side] = _swaps(side, ports, used[side], far, add)

    orders = []
    for (a_ref, b_ref), group in grouped.items():
        order, crossed = _order(group)
        visual = []
        for i, j in crossed:
            start, end = group[i]["a"], group[j]["b"]
            left = used["A"][tuple(start.split(":"))]["A"]
            right = used["B"][tuple(end.split(":"))]["B"]
            problem = _problem(left, right)
            if problem:
                code, msg = problem
                visual.append(dict(code=code, message=f"A.{start} → B.{end}. {msg}"))
        orders.append(dict(a=a_ref, b=b_ref, order=order, marks=[r["mark"] for r in group],
                           visual_risks=visual))
        if order in ("reversed", "permuted"):
            risk = (" Если соединить по видимому порядку, возможны следующие ошибки. " +
                    " ".join(v["message"] for v in visual)) if visual else ""
            add("review", "wire_order", f"A.{a_ref} ↔ B.{b_ref}",
                "Порядок жил в сборке различается. Отметь оба конца и прозвони по номерам контактов." + risk)
        elif order != "same" and len(group) > 1:
            add("review", "order_unknown", f"A.{a_ref} ↔ B.{b_ref}",
                "Сравнение в одном направлении невозможно. Проверь вид и положение ключа.")
    for side, path in (("A", a), ("B", b)):
        if sha256(Path(path).read_bytes()).hexdigest() != boards[side]["sha256"]:
            raise ValueError(f"{side}. Плата изменилась во время проверки")
    if plan.read_bytes() != raw:
        raise ValueError("План изменился во время проверки")
    counts = Counter(i["level"] for i in issues)
    return dict(plan={"file":plan.name, "sha256":sha256(raw).hexdigest()}, boards=boards, wires=wires,
                orders=orders, swaps=swaps, issues=issues, limitations=LIMITS,
                summary=dict(wires=len(wires), resolved=sum(w["resolved"] for w in wires),
                             **{k:counts[k] for k in LEVELS}))


def _md(value):
    text = escape(str(value)).replace("\n", " ").replace("\r", " ")
    return re.sub(r"([\\|\[\]*`])", r"\\\1", text)


def _line(*cells):
    return "| " + " | ".join(_md(x) for x in cells) + " |"


def _xy(coords):
    return "—" if coords is None else " / ".join(f"{p:g}" for p in coords)


def markdown(doc):
    total = doc["summary"]
    lines = ["# Жгут между двумя платами", "",
             f'Жил по плану {total["wires"]}, с найденными концами {total["resolved"]}. '
             f'Расхождений {total["conflict"]}, требуют проверки {total["review"]}.', "",
             f'План {_md(doc["plan"]["file"])} · SHA-256 `{doc["plan"]["sha256"]}`', "",
             "## Результаты", ""]
    for item in doc["issues"]:
        lines.append(f'- **{LEVELS[item["level"]]}** · {_md(item["location"])}. {_md(item["message"])}')
    if not doc["issues"]:
        lines.append("Явных расхождений в пределах плана не обнаружено.")
    lines.extend(["", "## Метки жил", "", "| Метка | Плата A | Плата B | Функция A → B | Между центрами в плане, мм |",
                  "|---|---|---|---|---:|"])
    for row in doc["wires"]:
        distance = row["distance_mm"] if row["distance_mm"] is not None else "—"
        functions = []
        if row["resolved"]:
            for side in ("A", "B"):
                ref, pin = row[side.lower()].split(":")
                spec = doc["boards"][side]["ports"][ref]["pins"][pin]
                functions.append(spec["function"] or ROLES[spec["role"]])
        lines.append(_line(row["mark"], row["a"], row["b"], " → ".join(functions) or "—", distance))
    lines += ["", "## Взаимный порядок", ""]
    for pair in doc["orders"]:
        lines.append(f'- A.{_md(pair["a"])} ↔ B.{_md(pair["b"])} · {ORDERS[pair["order"]]}.')
    for side, board in doc["boards"].items():
        lines += ["", f'## Плата {side} · {_md(board["file"])} · ревизия {_md(board["revision"] or "не задана")}',
                  "", f'SHA-256 `{board["sha256"]}`', ""]
        if board["pose"]:
            p = board["pose"]
            lines += [f'Смещение ({p["x_mm"]} / {p["y_mm"]}) мм · поворот {p["rotation_deg"]}° · '
                      f'изменение знака X — {"да" if p["mirror_x"] else "нет"}.', ""]
        for ref, port in board["ports"].items():
            lines.extend([f'### {_md(ref)} · {_md(port["side"])}.Cu · {_md(port["footprint"])}', "",
                          f'Группа сопряжения по плану — {_md(port["housing"] or "не задана")}.', "",
                          "| Вывод | Цепь платы | Цепь плана | Роль | Функция | X / Y в сборке, мм |",
                          "|---|---|---|---|---|---:|"])
            for num, p in port["pins"].items():
                lines.append(_line(num, " / ".join(p["nets"]) or "—", p["expected"] or "—",
                                   ROLES[p["role"]], p["function"] or "—", _xy(p["assembly_mm"])))
            lines.append("")
    return "\n".join(lines + ["## Границы проверки", ""] + ["- " + s for s in LIMITS]) + "\n"


def save(doc, dest):
    dest = Path(dest)
    if dest.exists() or dest.is_symlink():
        raise FileExistsError("Для отчёта нужен новый каталог")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / "report"
        stage.mkdir()
        (stage/"harness.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False)
                                          + "\n", encoding="utf-8")
        (stage/"harness.md").write_text(markdown(doc), encoding="utf-8")
        if dest.exists() or dest.is_symlink():
            raise FileExistsError("Для отчёта нужен новый каталог")
        stage.rename(dest)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("a", type=Path, help="Плата A в KiCad")
    cli.add_argument("b", type=Path, help="Плата B в KiCad")
    cli.add_argument("plan", type=Path, help="План жгута в JSON")
    cli.add_argument("out", type=Path, help="Новый каталог результатов")
    cli.add_argument("--strict", action="store_true", help="Код 1 при расхождении или неполной проверке")
    args = cli.parse_args(argv)
    try:
        doc = audit(args.a, args.b, args.plan)
        save(doc, args.out)
    except (OSError, ValueError, OverflowError, TypeError, IndexError, KeyError) as exc:
        print(f"Проверка не завершена. {exc}", file=sys.stderr)
        return 2
    s = doc["summary"]
    print(f'Жил {s["wires"]} · расхождений {s["conflict"]} · проверить {s["review"]} · {args.out}')
    return int(args.strict and bool(s["conflict"] or s["review"]))


if __name__ == "__main__":
    sys.exit(main())
