#!/usr/bin/env python3
"""Read-only comparison of selected electrical, mechanical and placement data from KiCad PCBs."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path
import sys

import sexpdata

from projectaudit import identifiers, natural
from trackcheck import items, read_segment


NOTES = [
    "Сравниваются записи плат. Значения BOM взяты из полей посадочных мест. Внешние перечни и фактическую установку сверяй отдельно.",
    "Группа определяется парами «позиция, номер вывода». Отсутствие назначенной цепи учитывается отдельно. Одинаковое имя цепи не доказывает контакт по меди.",
    "Координаты KiCad в мм, Y вниз. Начало посадочного места может отличаться от центра корпуса. Углы в градусах по модулю 360.",
    "Для отрезков сравниваются слой, ширина и концы с учётом повторов. Деление одного отрезка на два меняет результат.",
    "Вне сравнения остаются дуги, полигоны и их заливки, контур, стек, правила, тексты, покрытия и сложная форма площадок. Сверь Gerber и Excellon, повтори ERC и DRC."
]
FIELDS = dict(value="номинал", footprint="посадка", mpn="MPN", lcsc="код поставщика", side="сторона",
              xy="начало", rotation="поворот", dnp="DNP", exclude_from_bom="исключено из BOM",
              exclude_from_pos_files="исключено из размещения", board_only="только на плате")


def _need(condition, reason):
    if not condition:
        raise ValueError(reason)


def _one(row, key, size=1, optional=False):
    found = items(row, key)
    if not found and optional:
        return None
    _need(len(found) == 1 and (size is None or len(found[0]) == size+1),
          f"Неоднозначное, отсутствующее или неверное поле {key}")
    return found[0][1] if size == 1 else found[0][1:]


def _text(x, name, empty=False):
    _need(type(x) is str and (empty or x.strip()), f"Проверь поле {name}")
    return x


def _numbers(values, positive=False):
    _need(all(type(n) in (float, int) and math.isfinite(n) and (not positive or n > 0) for n in values),
          "Проверь координаты и размеры посадок, отверстий и переходов")
    return [float(v) or 0.0 for v in values]


def _at(row):
    pos = _numbers(_one(row, "at", None))
    _need(len(pos) in (2, 3), "Проверь размеры поля at")
    return pos[:2], round((pos[2] if len(pos) == 3 else 0) % 360, 9) % 360


def _uid(row):
    uid = _one(row, "uuid", optional=True)
    return _text(uid, "uuid").casefold() if uid is not None else ""


def _nets(board):
    names, codes = {}, {}
    for row in items(board, "net"):
        _need(len(row) in (2, 3), "Проверь описание цепи")
        name = _text(row[-1], "net", empty=True)
        _need(name not in codes, f"Две цепи с именем {name!r}")
        code = None
        if len(row) == 3:
            code = row[1]
            _need(type(code) is int and code >= 0 and code not in names and bool(code) == bool(name),
                  f"Неоднозначный код цепи {code!r}")
            names[code] = name
        codes[name] = code
    return {0: "", **names}, codes


def _net(row, names):
    values = _one(row, "net", None, True)
    if values is None:
        return ""
    _need(len(values) in (1, 2), "Неверная запись цепи")
    key = values[0]
    if type(key) is int:
        _need(key in names, f"Нет имени для кода цепи {key}")
        _need(len(values) == 1 or names[key] == values[1], f"Имя не соответствует коду цепи {key}")
        return names[key]
    _need(len(values) == 1, "Неожиданная пара вместо имени цепи")
    return _text(key, "net", empty=True)


def _part(fp):
    props = {}
    for p in items(fp, "property"):
        _need(len(p) >= 3, "Неполное свойство посадки")
        k = _text(p[1], "property").strip().casefold()
        _need(k not in props, f"Повтор поля {k}")
        props[k] = _text(p[2], k, empty=True)
    ref = props.get("reference", "").strip()
    _need(ref and "?" not in ref, "Пустая или неаннотированная позиция")
    side = _one(fp, "layer")
    _need(side in ("F.Cu", "B.Cu"), f"{ref}. Неверная сторона платы")
    flags = set(map(str, _one(fp, "attr", None, True) or []))
    pos, angle = _at(fp)
    return ref, dict(footprint=_text(fp[1], "footprint"), value=props.get("value", ""),
                     side=side, xy=pos, rotation=angle, **identifiers(props, ref),
                     **{k: k in flags for k in ("dnp", "exclude_from_bom", "exclude_from_pos_files", "board_only")})


def _drill(row, required):
    spec = _one(row, "drill", None, optional=not required)
    if spec is None:
        return None
    oval = bool(spec and str(spec[0]) == "oval")
    extra = _one(["drill"] + spec, "offset", 2, True)
    dims = _numbers([v for v in spec[int(oval):] if not isinstance(v, list)], positive=True)
    _need(len(dims) == (2 if oval else 1) and len(spec) == len(dims) + int(oval) + int(extra is not None),
          "Проверь форму и размер сверления")
    return dict(shape="oval" if oval else "circle", size=dims, offset=_numbers(extra or [0, 0]))


def _pad_geometry(p):
    _need(len(p) >= 4, "Неполная площадка")
    kind, shape = map(str, p[2:4])
    _need(kind in ("smd", "connect", "thru_hole", "np_thru_hole"), f"Неизвестный тип площадки {kind}")
    xy, rot = _at(p)
    layers = _one(p, "layers", None)
    _need(layers and all(isinstance(layer, str) for layer in layers), "Нет слоёв площадки")
    return dict(kind=kind, shape=shape, local=xy, rotation=rot, layers=sorted(map(str, layers)),
                size=_numbers(_one(p, "size", 2), True), drill=_drill(p, kind.endswith("thru_hole")))


def _center(part, pad):
    theta = math.radians(part["rotation"])
    c, s = math.cos(theta), math.sin(theta)
    x, y = part["xy"]
    a, b = pad["local"]
    # Back-side local coordinates in a board file already include mirroring.
    return [round(x + c*a + s*b, 6) or 0.0, round(y - s*a + c*b, 6) or 0.0]


def _snapshot(path):
    path = Path(path)
    raw = path.read_bytes()
    try:
        roots = sexpdata.parse(raw.decode("utf-8-sig"), nil=None, true=None)
    except Exception as exc:
        raise ValueError(f"{path.name}. Не удалось прочитать плату") from exc
    _need(len(roots) == 1 and isinstance(roots[0], list) and roots[0] and
          roots[0][0] == sexpdata.Symbol("kicad_pcb"), "Ожидается один документ kicad_pcb")
    board = roots[0]
    names, codes = _nets(board)
    parts, pins, pads, holes = {}, {}, [], []
    footprint_ids = {}
    ids = defaultdict(list)
    no_id = Counter()
    seen = set()
    for fp in items(board, "footprint"):
        ref, part = _part(fp)
        _need(ref.casefold() not in seen, f"Повтор позиции {ref}")
        seen.add(ref.casefold())
        parts[ref] = part
        fp_uid = _uid(fp)
        footprint_ids[ref] = fp_uid
        if fp_uid:
            ids[fp_uid].append(("footprint", ref))
        else:
            no_id["footprint"] += 1
        for pad in items(fp, "pad"):
            geo = _pad_geometry(pad)
            pin = _text(pad[1], "pad", empty=True)
            net, uid = _net(pad, names), _uid(pad)
            if uid:
                ids[uid].append(("pad", ref, pin))
            else:
                no_id["pad"] += 1
            if pin and geo["kind"] != "np_thru_hole":
                key = (ref, pin)
                _need(pins.setdefault(key, net) == net, f"У {ref}.{pin} разные цепи на одном номере")
            centre = _center(part, geo)
            pads.append(dict(ref=ref, pin=pin, net=net, uuid=uid, xy=centre, **geo))
            if geo["drill"]:
                holes.append(dict(xy=centre, plated=geo["kind"] != "np_thru_hole",
                                  angle=geo["rotation"] % 180 if geo["drill"]["shape"] == "oval" else 0,
                                  **geo["drill"]))
    _need(parts, "На плате нет посадочных мест")
    tracks = []
    for i, row in enumerate(items(board, "segment"), 1):
        segment = read_segment(row, i)
        a, b = sorted([_numbers(segment[k]) for k in ("start", "end")])
        uid = segment["uuid"].casefold()
        ids[uid].append(("segment",))
        tracks.append(dict(layer=segment["layer"], start=a, end=b, width=float(segment["width"]),
                           net=_net(row, names), uuid=uid))
    vias = []
    for via in items(board, "via"):
        uid = _uid(via)
        if uid:
            ids[uid].append(("via",))
        else:
            no_id["via"] += 1
        pos = _numbers(_one(via, "at", 2))
        drill = _numbers([_one(via, "drill")], True)[0]
        size = _numbers([_one(via, "size")], True)[0]
        layers = sorted(_text(v, "via.layers") for v in _one(via, "layers", 2))
        kind = str(via[1]) if isinstance(via[1], str) else "through"
        vias.append(dict(xy=pos, drill=drill, size=size, kind=kind, layers=layers,
                         net=_net(via, names), uuid=uid))
        holes.append(dict(xy=pos, plated=True, shape="via", size=[drill], layers=layers, kind=kind))
    title = _one(board, "title_block", None, True) or []
    rev = _one(["title_block"] + title, "rev", optional=True)
    meta = dict(file=path.name, sha256=sha256(raw).hexdigest(),
                revision=_text(rev, "rev", True) if rev is not None else "",
                parts=len(parts), pins=len(pins), nets=len({v for v in pins.values() if v}),
                pads=len(pads), holes=len(holes),
                dnp=sum(p["dnp"] for p in parts.values()),
                in_bom=sum(not p["exclude_from_bom"] for p in parts.values()),
                segments=len(tracks), vias=len(vias), arcs=len(items(board, "arc")),
                zones=len(items(board, "zone")), missing_uuid=dict(no_id),
                duplicate_uuids={k: len(v) for k, v in ids.items() if len(v) > 1},
                missing_mpn=sorted((r for r, p in parts.items() if not p["mpn"] and not p["exclude_from_bom"]), key=natural),
                unassigned_pins=[list(k) for k in sorted(pins) if not pins[k]],
                unnamed_net_pads=sum(bool(p["net"] and not p["pin"]) for p in pads))
    return dict(meta=meta, parts=parts, codes=codes, pins=pins, pads=pads, segments=tracks, footprint_ids=footprint_ids,
                vias=vias, holes=holes, ids=ids)


def _groups(pins):
    nets = defaultdict(list)
    for pin, net in pins.items():
        if net:
            nets[net].append(pin)
    return {tuple(sorted(v)): name for name, v in nets.items()}


def _pin_list(group):
    return [list(p) for p in sorted(group)]


def _identity(old, new):
    # A stable UUID suggests a rename. Never use a repeated UUID for automatic mapping.
    a, b = old["ids"], new["ids"]
    refs, pins, groups = [], [], [{}, {}]
    for uid in sorted(a.keys() & b.keys()):
        if len(a[uid]) != 1 or len(b[uid]) != 1:
            continue
        x, y = a[uid][0], b[uid][0]
        if x[0] == y[0] == "footprint" and x != y:
            refs.append(dict(uuid=uid, before=x[1], after=y[1]))
        if x[0] == y[0] == "pad" and x[2] != y[2]:
            pins.append(dict(uuid=uid, before=list(x[1:]), after=list(y[1:])))
    for group, board in zip(groups, (old, new)):
        for pad in board["pads"]:
            if pad["pin"] and pad["kind"] != "np_thru_hole":
                uid = pad["uuid"]
                if not uid or len(board["ids"][uid]) > 1:
                    return refs, pins, None
                group[uid] = pad["net"]
    x, y = groups
    match = None
    if x and x.keys() == y.keys():
        match = (_groups(x).keys() == _groups(y).keys())
    return refs, pins, match


def _key(row):
    return json.dumps(row, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _delta(left, right, key):
    """Multiset subtraction, keeping the original rows for review."""
    counts = Counter(key(row) for row in right)
    diff = []
    for row in left:
        k = key(row)
        if counts[k]:
            counts[k] -= 1
        else:
            diff.append(row)
    return diff


def _compare_objects(a, b, aliases):
    def geometry(row):
        # A footprint's origin, reference or numbering may change while the
        # physical contacts remain exactly where they were in the board frame.
        return _key({k: v for k, v in row.items() if k not in ("uuid", "net", "local", "ref", "pin")})

    def connected(row, side):
        name = row["net"]
        return geometry(row), row.get("ref"), row.get("pin"), aliases[side].get(name, ("literal", name))

    # Compare net attachment and UUIDs independently, including co-located objects.
    x, y = defaultdict(list), defaultdict(list)
    for src, dst, side in ((a, x, 0), (b, y, 1)):
        for row in src:
            dst[connected(row, side)].append(row)

    removed, added, changed = [], [], []
    for k in sorted(x.keys() | y.keys()):
        old, new = sorted(x[k], key=_key), sorted(y[k], key=_key)
        # Match identical UUIDs first. Compare the remaining identifiers as a multiset.
        unmatched_a = _delta(old, new, lambda r: r["uuid"])
        unmatched_b = _delta(new, old, lambda r: r["uuid"])
        same_count = min(len(unmatched_a), len(unmatched_b))
        if same_count:
            changed.append(dict(object=old[0], before=[r["uuid"] for r in unmatched_a[:same_count]],
                                after=[r["uuid"] for r in unmatched_b[:same_count]]))
        removed.extend(unmatched_a[same_count:])
        added.extend(unmatched_b[same_count:])
    return dict(geometry_equal=Counter(map(geometry, a)) == Counter(map(geometry, b)),
                assignment_equal=not (removed or added),
                uuid_inventory_equal=Counter(v["uuid"] for v in a) == Counter(v["uuid"] for v in b),
                uuid_changes=changed, removed=removed, added=added)


def compare(before, after):
    """Return a JSON-compatible report. Reference and pin identities remain explicit."""
    a, b = _snapshot(before), _snapshot(after)
    left, right = a["parts"], b["parts"]
    parts = []
    for ref in sorted(left.keys() | right.keys(), key=natural):
        x, y = left.get(ref), right.get(ref)
        if x != y:
            fields = list(FIELDS) if x is None or y is None else [k for k in FIELDS if x[k] != y[k]]
            parts.append(dict(ref=ref, before=x, after=y, fields=fields))
    uid0, uid1 = a["footprint_ids"], b["footprint_ids"]
    part_uuids = [dict(ref=r, before=uid0[r], after=uid1[r]) for r in sorted(uid0.keys() & uid1.keys(), key=natural)
                  if uid0[r] != uid1[r]]
    g, h = _groups(a["pins"]), _groups(b["pins"])
    old_names, new_names = ({name: pins for pins, name in groups.items()} for groups in (g, h))
    reassigned = [dict(name=name, before=_pin_list(old_names[name]), after=_pin_list(new_names[name]))
                  for name in sorted(old_names.keys() & new_names.keys()) if old_names[name] != new_names[name]]
    both = sorted(g.keys() & h.keys())
    labels = [dict(), dict()]
    renamed, codes = [], []
    for i, pins in enumerate(both):
        x, y = g[pins], h[pins]
        if x != y and (x in new_names or y in old_names):
            # A label already in use moved to another group. Never absorb
            # a supply/return swap into the harmless renaming aliases.
            continue
        labels[0][x] = labels[1][y] = ("common", i)
        if x != y:
            renamed.append(dict(before=x, after=y, pins=_pin_list(pins)))
        m, n = a["codes"].get(x), b["codes"].get(y)
        if m is not None and n is not None and m != n:
            codes.append(dict(net_before=x, net_after=y, before=m, after=n))
    refs, pin_numbers, by_uuid = _identity(a, b)
    old, new = a["pins"], b["pins"]
    removed = [dict(net=g[k], pins=_pin_list(k)) for k in sorted(g.keys() - h.keys())]
    added = [dict(net=h[k], pins=_pin_list(k)) for k in sorted(h.keys() - g.keys())]
    disconnected = [dict(pin=list(pin), before=old[pin], after=new[pin])
                    for pin in sorted(old.keys() & new.keys()) if bool(old[pin]) != bool(new[pin])]
    holes = dict(removed=_delta(a["holes"], b["holes"], _key), added=_delta(b["holes"], a["holes"], _key))
    elements = {k: _compare_objects(a[k], b[k], labels) for k in ("pads", "segments", "vias")}
    same = not removed and not added and old.keys() == new.keys()
    summary = dict(parts=len(parts), footprint_uuid_changes=len(part_uuids),
                   renumbered_refs=len(refs), renumbered_pins=len(pin_numbers),
                   removed_pins=len(old.keys() - new.keys()), added_pins=len(new.keys() - old.keys()),
                   renamed_nets=len(renamed), renumbered_nets=len(codes), reassigned_net_names=len(reassigned),
                   removed_groups=len(removed), added_groups=len(added), unassigned_changes=len(disconnected),
                   holes_removed=len(holes["removed"]), holes_added=len(holes["added"]))
    for k, delta in elements.items():
        summary[k + "_removed"] = len(delta["removed"])
        summary[k + "_added"] = len(delta["added"])
        summary[k + "_uuid_changes"] = len(delta["uuid_changes"])
    notes = NOTES.copy()
    if reassigned:
        notes.append("У сохранившихся имён изменился состав выводов. Проверь назначение питания и сигналов, даже если группы контактов совпали.")
    if not g or not h:
        notes.append("Хотя бы на одной плате нет цепей с нумерованными выводами. Нужна ручная проверка связности.")
    if any(v["meta"]["unnamed_net_pads"] for v in (a, b)):
        notes.append("Есть площадки с цепью без номера. Они не входят в группы выводов. Проверь их в разделе pads.")
    if any(v["meta"]["duplicate_uuids"] for v in (a, b)):
        notes.append("Обнаружены повторяющиеся UUID. Они не использованы для распознавания перенумерации.")
    if any(any(hole.get("offset") not in (None, [0, 0]) for hole in board["holes"]) for board in (a, b)):
        notes.append("Есть смещения drill. В отчёте приведена точка привязки и исходное смещение, положение сверла сверь в Excellon.")
    return dict(format="eskd-boarddiff/1", before=a["meta"], after=b["meta"], summary=summary,
                parts=parts, footprint_uuid_changes=part_uuids,
                topology_changed=not same, topology_equal_by_pad_uuid=by_uuid,
                reassigned_net_names=reassigned,
                renamed_nets=renamed, renumbered_nets=codes, renumbered_refs=refs,
                renumbered_pins=pin_numbers, removed_groups=removed, added_groups=added,
                removed_pins=_pin_list(old.keys() - new.keys()), added_pins=_pin_list(new.keys() - old.keys()),
                unassigned_changes=disconnected, holes=holes, **elements, limitations=notes)


def _label(value):
    if value is None or value == "":
        return "—"
    if isinstance(value, bool):
        return "да" if value else "нет"
    if isinstance(value, list):
        return " / ".join(_label(v) for v in value)
    if isinstance(value, float):
        return f"{value:.9f}".rstrip("0").rstrip(".")
    return " ".join(str(value).split())


def markdown(report):
    """Keep editable strings from a board inside indented literal blocks."""
    a, b = report["before"], report["after"]
    answer = "да" if report["topology_changed"] else "нет"
    same = report["topology_equal_by_pad_uuid"]
    uids = "недостаточно данных" if same is None else _label(same)
    out = ["# Сравнение двух редакций платы", ""]
    for label, src in (("Было", a), ("Стало", b)):
        out.append(f'    {label}   {_label(src["file"])}   ревизия {_label(src["revision"])}   SHA-256 {src["sha256"][:16]}…')
    out += ["", f"Изменились группы по позициям и выводам — **{answer}**. "
            f"Совпали группы по сохранённым UUID площадок — **{uids}**.", "",
            "| Показатель | Было | Стало |", "|---|---:|---:|"]
    for field, title in (("parts", "Посадочные места"), ("in_bom", "Без исключения из BOM"),
                         ("dnp", "DNP"), ("pins", "Нумерованные выводы"), ("nets", "Цепи выводов"),
                         ("pads", "Все площадки"), ("holes", "Сверления с переходами"),
                         ("segments", "Прямые отрезки"), ("vias", "Переходы"),
                         ("arcs", "Дуги, только число"), ("zones", "Зоны платы, только число"),
                         ("missing_mpn", "Без MPN среди включённых в BOM"),
                         ("unassigned_pins", "Выводы без цепи"), ("duplicate_uuids", "Повторяющиеся UUID")):
        x, y = [s[field] if isinstance(s[field], int) else len(s[field]) for s in (a, b)]
        out.append(f"| {title} | {x} | {y} |")
    out.extend(["", "## Состав и связи"])

    def section(title, rows):
        if not rows:
            return
        out.extend(["", f"**{title}** · {len(rows)}", ""])
        for row in rows[:8]:
            text = _label(row)
            out.append("    " + (text if len(text) <= 165 else text[:164] + "…"))
        if len(rows) > 8:
            out.extend(["", f"Ещё {len(rows)-8} в JSON."])

    def pin_name(pair):
        return ".".join(pair)

    def contacts(row):
        return ", ".join(pin_name(x) for x in row["pins"])

    details = []
    for row in report["parts"]:
        x, y = row["before"], row["after"]
        if x is None or y is None:
            action = "добавлено" if x is None else "удалено"
            p = x or y
            desc = f'{action}   {p["footprint"]}   {_label(p["value"])}   {_label(p["mpn"])}'
        else:
            desc = "   ".join(f"{FIELDS[k]} {_label(x[k])} → {_label(y[k])}" for k in row["fields"])
        details.append(row["ref"] + "   " + desc)
    section("Изменения позиций", details)
    section("Возможная смена позиции по UUID корпуса",
            [f'{r["before"]} → {r["after"]}' for r in report["renumbered_refs"]])
    section("Возможная смена номера по UUID площадки",
            [f'{pin_name(r["before"])} → {pin_name(r["after"])}' for r in report["renumbered_pins"]])
    section("Новое имя при тех же выводах",
            [f'{r["before"]} → {r["after"]}   {contacts(r)}' for r in report["renamed_nets"]])
    section("Сохранилось имя цепи, изменились её выводы",
            [f'{r["name"]}   {", ".join(map(pin_name, r["before"]))} → {", ".join(map(pin_name, r["after"]))}'
             for r in report["reassigned_net_names"]])
    section("Изменился внутренний код при тех же выводах",
            [f'{r["net_after"]}   {r["before"]} → {r["after"]}' for r in report["renumbered_nets"]])
    for key, label in (("removed", "Убраны"), ("added", "Добавлены")):
        section(label + " выводы", [pin_name(k) for k in report[key + "_pins"]])
        section(label + " группы", [r["net"] + "   " + contacts(r) for r in report[key + "_groups"]])
    section("Подключён или освобождён вывод", [
        f'{pin_name(r["pin"])}   {_label(r["before"])} → {_label(r["after"])}' for r in report["unassigned_changes"]])
    if out[-1] == "## Состав и связи":
        out.extend(["", "По проверенным полям позиций и группам контактов различий не выявлено."])
    out.extend(["", "## Площадки, трассы и отверстия", "",
                "| Объекты | Геометрия совпала | Убрано | Добавлено | Группы с заменой UUID |",
                "|---|:---:|---:|---:|---:|"])
    for kind, title in (("pads", "Площадки"), ("segments", "Отрезки"), ("vias", "Переходы")):
        row = report[kind]
        out.append(f'| {title} | {_label(row["geometry_equal"])} | {len(row["removed"])} '
                   f'| {len(row["added"])} | {len(row["uuid_changes"])} |')
    out.extend(["", "В графах удаления и добавления учитывается назначение цепи. При смене цепи одна геометрия может попасть в обе графы. "
                "Геометрия площадок сравнивается по координатам платы. Для назначения также важны позиция и номер. "
                f'Замен UUID посадок при сохранении позиции — {len(report["footprint_uuid_changes"])}.'])
    for field, prefix in (("removed", "Убраны"), ("added", "Добавлены")):
        section(prefix + " сверления в координатах платы",
                [f'{_label(h["xy"])} мм   {h["shape"]}   {_label(h["size"])} мм' for h in report["holes"][field]])
        section(prefix + " площадки с учётом цепи", [
            f'{p["ref"]}.{_label(p["pin"])}   {p["kind"]}   {p["shape"]}   {_label(p["size"])} мм   XY {_label(p["xy"])} мм   {_label(p["net"])}'
            for p in report["pads"][field]])
    out.extend(["", "## Границы проверки", "", "Все записи и полные хеши находятся в boarddiff.json.", ""])
    out.extend("- " + s for s in report["limitations"])
    return "\n".join(out) + "\n"


def build(before, after, out):
    out = Path(out)
    if out.exists() or out.is_symlink():
        raise FileExistsError(f"Выбери новый каталог. Уже есть {out}")
    report = compare(before, after)
    text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    human = markdown(report)
    out.mkdir(parents=True, exist_ok=False)
    for name, value in (("boarddiff.json", text + "\n"), ("boarddiff.md", human)):
        with (out / name).open("x", encoding="utf-8") as stream:
            stream.write(value)
    return report


def main(argv=None):
    cli = argparse.ArgumentParser(description="Сравнить две платы KiCad без правки исходников")
    cli.add_argument("before", type=Path)
    cli.add_argument("after", type=Path)
    cli.add_argument("out", type=Path, help="Новый каталог для JSON и Markdown")
    cli.add_argument("--strict", action="store_true", help="Код 1 при разнице SHA-256 файлов")
    args = cli.parse_args(argv)
    try:
        report = build(args.before, args.after, args.out)
    except (OSError, ValueError, OverflowError, RecursionError) as exc:
        print(f"Проверка не завершена. {exc}", file=sys.stderr)
        return 2
    print(f'Изменений позиций {len(report["parts"])} · смен имени цепи {len(report["renamed_nets"])}'
          f' · прежних имён с другими выводами {len(report["reassigned_net_names"])}'
          f' · различается состав групп выводов — {_label(report["topology_changed"])}')
    return int(args.strict and report["before"]["sha256"] != report["after"]["sha256"])


if __name__ == "__main__":
    sys.exit(main())
