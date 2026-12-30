"""Сравнить электрические данные двух комплектов issue.py без запуска KiCad."""
import argparse
from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sys

import compare_xml
import orderdelta
import partfields
import verifyissue
from verifyissue import checked_json


FIELDS = ("value", "library", "footprint", "mpn", "lcsc", "dnp", "in_bom", "on_board")
PRINT = ("identity", "list_identity", "font", "compact", "electronic", "fixed_frame")
SUMMARY = {
    "unchecked": "Не проверено. Данных для полного сопоставления недостаточно.",
    "renamed": "При совпадающих группах контактов и полях изменились имена цепей.",
    "publication": "Изменились параметры оформления. Сравнённые электрические данные совпали.",
    "same": "Сравнённые электрические данные совпали.",
}


@dataclass
class Snapshot:
    report: dict
    coverage: dict
    pins: dict
    groups: dict
    parts: dict
    instances: dict
    alternates: dict | None
    cad: dict
    order: dict | None = None


def _token(value):
    return isinstance(value, str) and value and value == value.strip() and value.isprintable()


def baseline_changes(before_cad, after_cad):
    """Compare the recorded references independently of the two current schematics."""
    gaps = []

    def evidence(cad, label):
        if not isinstance(cad, dict):
            raise ValueError(f"{label}. В CAD.json нужен объект")
        if "comparison" not in cad:
            return None, {}
        record = cad["comparison"]
        if not isinstance(record, dict):
            record = {}
        root, files = record.get("base_root"), record.get("base_files")
        if (not _token(root) or not root.lower().endswith(".kicad_sch")
                or any(c in root for c in "/\\:")):
            root = None
            gaps.append(f"{label}. Не определён корень эталона base_root")
        if (not isinstance(files, dict) or not files or any(
                not _token(k) or not k.startswith(("sch/", "lib/", "pro/", "frame/"))
                or "\\" in k or ":" in k or any(p in ("", ".", "..") for p in k.split("/"))
                or not isinstance(d, str) or not re.fullmatch("[0-9a-f]{64}", d)
                for k, d in files.items())):
            files = None
            gaps.append(f"{label}. Нет надёжной ведомости эталона base_files")
        elif root and "sch/" + root not in files:
            gaps.append(f"{label}. В base_files нет корневого листа эталона")
        ok, errors = record.get("ok"), record.get("errors")
        info = dict(root=root, files=len(files) if files else None, ok=ok if type(ok) is bool else None,
                    errors=len(errors) if isinstance(errors, list) else None)
        return info, files

    before, a = evidence(before_cad, "До")
    after, b = evidence(after_cad, "После")
    added = removed = changed = None
    if a is not None and b is not None:
        added = sorted(b.keys() - a.keys())
        removed = sorted(a.keys() - b.keys())
        changed = sorted(k for k in a.keys() & b.keys() if a[k] != b[k])
    if gaps:
        status = "unchecked"
    elif before is None:
        status = "absent" if after is None else "added"
    elif after is None:
        status = "removed"
    else:
        status = "changed" if a != b or before["root"] != after["root"] else "same"
    return dict(status=status, before=before, after=after, added=added, removed=removed,
                changed=changed, gaps=gaps)


def _alternates(data, pins, parts):
    """Absence of the source check never means that the primary function was selected."""
    if "alternates" not in data:
        return None, ["В выпуске нет сведений о выборе alternate. Повтори сборку по исходнику."]
    record = data["alternates"]
    items, review = record["items"], record["review"]
    if (type(record["complete"]) is not bool or not isinstance(items, list)
            or not isinstance(review, list) or not all(isinstance(s, str) for s in review)):
        raise ValueError("Проверь данные о выборе alternate в CAD.json")
    selected = {}
    for row in items:
        ref, pin = row["reference"], row["pin"]
        choice = {key: row[key] for key in ("unit", "function", "type", "shape")}
        if (not all(map(_token, (ref, pin, *choice.values()))) or (ref, pin) in selected
                or (ref, pin) not in pins or ref not in parts or row["unit"] not in parts[ref]["units"]
                or pins[ref, pin][0] != row["function"]):
            raise ValueError(f"{ref}.{pin}. Неоднозначный выбор alternate в CAD.json")
        # XML can retain the primary type. Keep both records independent.
        selected[ref, pin] = choice
    return (selected if record["complete"] else None), review


def snapshot(report, cad, audit):
    """Reconstruct the physical partition and cross-check it against the hierarchy."""
    data = cad["netlist"]
    rows = data["contacts"]
    discrepancies = data["discrepancies"]
    if (not isinstance(rows, list) or not rows or not isinstance(discrepancies, list)
            or not all(_token(item) for item in discrepancies)):
        raise ValueError("Проверь таблицу контактов и замечания в CAD.json")
    gaps = discrepancies.copy()
    pins, nets, numbers = {}, defaultdict(list), defaultdict(set)
    for row in rows:
        ref, pin, net = row["reference"], row["pin"], row["net"]
        func, kind = row["function"], row["type"]
        if (not all(map(_token, (ref, pin, net))) or not re.fullmatch(r"[A-Z]+[1-9][0-9]*", ref)
                or not isinstance(func, str) or not isinstance(kind, str)):
            raise ValueError("Неоднозначная запись контакта в CAD.json")
        if (ref, pin) in pins:
            raise ValueError(f"Повтор контакта {ref}.{pin} в CAD.json")
        if not _token(kind):
            gaps.append(f"{ref}.{pin}. Не определён электрический тип")
        pins[ref, pin] = func, kind
        nets[net].append((ref, pin))
        numbers[ref].add(pin)
    for key, actual in (("pins", len(pins)), ("parts", len(numbers)), ("nets", len(nets))):
        if type(data[key]) is not int or data[key] != actual:
            raise ValueError(f"Счётчик {key} расходится с таблицей контактов CAD.json")

    fields, instances, expected = {}, {}, set()
    sheets = {sheet["path"]: set(sheet["parts"]) for sheet in audit["sheets"]}
    if len(sheets) != len(audit["sheets"]):
        raise ValueError("Повтор пути экземпляра листа в Audit/audit.json")
    unseen = {(sheet, ref) for sheet, refs in sheets.items() for ref in refs}
    parts = audit["parts"]
    if not isinstance(parts, dict) or not parts:
        raise ValueError("Нет позиций в Audit/audit.json")
    for ref in sorted(parts):
        part = parts[ref]
        labels = part["pins"]
        if (not re.fullmatch(r"[A-Z]+[1-9][0-9]*", ref) or not isinstance(labels, list)
                or not all(map(_token, labels)) or len(set(labels)) != len(labels)
                or not all(isinstance(part[k], str) for k in FIELDS)):
            raise ValueError(f"{ref}. Проверь запись позиции и её выводы в Audit/audit.json")
        expected.update((ref, pin) for pin in labels)
        if not labels or set(labels) != numbers.get(ref):
            gaps.append(f"{ref}. Выводы схемы {sorted(labels)}, экспорт {sorted(numbers.get(ref, []))}")
        fields[ref] = {k: part[k] for k in FIELDS}
        for key in partfields.FIELDS:
            if key in part and not isinstance(part[key], str):
                raise ValueError(f"{ref}. Проверь поле {key} в Audit/audit.json")
            fields[ref][key] = part.get(key)
        for key in ("dnp", "in_bom", "on_board"):
            if part[key] not in ("yes", "no"):
                gaps.append(f"{ref}. Не определён признак {key}")
        if not part["value"].strip() or not part["library"].strip():
            gaps.append(f"{ref}. Нет значения или ссылки на УГО")
        units = part["units"]
        if not isinstance(units, dict) or not units:
            gaps.append(f"{ref}. Нет данных об экземплярах секций")
            continue
        for unit, item in units.items():
            # A symbol UUID alone repeats on every instance of a child sheet.
            sheet, path = item["sheet_path"], item["path"]
            if (not all(map(_token, (unit, sheet, path))) or (sheet, path) in instances
                    or ref not in sheets.get(sheet, ()) or not sheet.startswith("/") or sheet.endswith("/")
                    or not path.startswith("/") or path.endswith("/")
                    or path.split("/")[1:-1] != sheet.split("/")[2:]):
                gaps.append(f"{ref}.{unit}. Неоднозначный путь экземпляра")
            else:
                instances[sheet, path] = ref, unit
                unseen.discard((sheet, ref))
    for sheet, ref in sorted(unseen):
        gaps.append(f"{ref}. На листе {sheet} не подтверждён экземпляр позиции")
    for ref in sorted(numbers.keys() - parts.keys()):
        gaps.append(f"{ref}. В экспорте есть позиция без пары в схеме")
    groups = {tuple(sorted(group)): name for name, group in nets.items()}
    alternates, review = _alternates(data, pins, parts)
    coverage = dict(code=report["identity"]["code"], version=report["identity"]["version"],
                    revision=audit["sheets"][0]["revision"], parts=len(parts), nets=len(groups),
                    attribute_records=sum(all(k in p for k in partfields.FIELDS) for p in parts.values()),
                    pins=len(pins), expected=len(expected), matched=len(expected.intersection(pins)),
                    named=sum(bool(name) for name, _ in pins.values()), gaps=gaps,
                    alternates=None if alternates is None else len(alternates), alternate_review=review)
    return Snapshot(report, coverage, pins, groups, fields, instances, alternates, cad, orderdelta.read(report, audit))


def read(folder):
    report = verifyissue.manifest(folder)
    return snapshot(report, checked_json(folder, report, "CAD.json"),
                    checked_json(folder, report, "Audit/audit.json"))


def compare(before, after):
    """Compare by exact reference and pin. Never guess a renumbering."""
    common = before.pins.keys() & after.pins.keys()
    a, b = before.instances, after.instances
    # A new or deleted part has no counterpart by design. A preserved instance
    # with a different reference, or a reused reference, needs a verified map.
    unpaired = set()
    common_refs = before.parts.keys() & after.parts.keys()
    for key in a.keys() | b.keys():
        if a.get(key) != b.get(key):
            for item in (a, b):
                if key in item and (item[key][0] in common_refs or key in a and key in b):
                    unpaired.add(item[key][0])
    topology = compare_xml.topology_review(before.groups, after.groups)
    pins = compare_xml.pin_review(before.pins, after.pins)
    # Older issues did not record characteristics. Do not invent a removal
    # or a match by interpreting a missing key as an empty KiCad property.
    incomplete = defaultdict(list)
    comparable = []
    for data in (before.parts, after.parts):
        comparable.append({ref: dict(row) for ref, row in data.items()})
    with_attributes = any(row[key] is not None for items in comparable
                          for row in items.values() for key in partfields.FIELDS)
    for ref in sorted(common_refs):
        for key in partfields.FIELDS:
            left, right = (items[ref][key] for items in comparable)
            if with_attributes and (left is None or right is None):
                incomplete[key].append(ref)
                for items in comparable:
                    items[ref].pop(key)
    parts = compare_xml.part_review(*comparable)
    old, new = before.alternates, after.alternates
    alternates = None
    if old is not None and new is not None:
        alternates = [dict(pin=key, before=old.get(key), after=new.get(key))
                      for key in sorted(common & (old.keys() | new.keys())) if old.get(key) != new.get(key)]
    renamed = [dict(before=before.groups[group], after=after.groups[group],
                    sample_pin=group[0], contacts=len(group))
               for group in sorted(before.groups.keys() & after.groups.keys())
               if before.groups[group] != after.groups[group]]
    left, right = before.report, after.report
    printed = [k for k in PRINT if left[k] != right[k]]
    a, b = left["sources"], right["sources"]
    inputs = sorted({k.split("/", 1)[0] for k in a.keys() | b.keys() if a.get(k) != b.get(k)})
    baseline = baseline_changes(before.cad, after.cad)
    order = orderdelta.compare(before.order, after.order)
    warnings = []
    if order["status"] in ("added", "removed"):
        warnings.append("Заказ есть только у одного выпуска. Изменение состава заказа не проверено.")
    elif order["status"] == "unchecked":
        warnings.extend(order["gaps"])
    elif order["status"] == "same" and not order["same_file"]:
        warnings.append("Файлы BOM различны. Распознанные графы по позициям совпали. Сверь остальные данные.")
    if incomplete:
        warnings.append("Неполный охват характеристик. Повтори сверку исходников по полям " +
                        ", ".join(sorted(incomplete)) + ".")
    elif any(c["attribute_records"] < c["parts"] for c in (before.coverage, after.coverage)):
        warnings.append("В старых отчётах отдельные характеристики не записаны. Их совпадение не подтверждено.")
    if baseline["status"] == "unchecked":
        warnings.append("Сопоставление эталонов не проверено полностью. Уточни входы --baseline.")
    elif baseline["status"] in ("changed", "added", "removed"):
        warnings.append("Изменился эталон --baseline. Сверь замечания каждого выпуска с его эталоном.")
    if renamed:
        warnings.append("Внимание! Сверь все новые имена цепей, в том числе питание, общий провод и PE. "
                        "Состав узла не подтверждает его назначение.")
    if unpaired:
        warnings.append("Сверь экземпляры и перенумерацию по исходным схемам и таблице замен.")
    if not common:
        warnings.append("Нет общей пары «позиция, вывод». Проверь изделие и аннотацию.")
    if alternates is None:
        warnings.append("Сравнение alternate не выполнено. Один и тот же XML-тип возможен при разных функциях.")
    if before.coverage["gaps"] or after.coverage["gaps"] or unpaired or not common:
        topology["equal"] = None
    changes = [label for label, changed in (("группы контактов", topology["equal"] is False),
               ("поля выводов в XML", pins), ("выбранные функции alternate", alternates),
               ("данные позиций", any(parts.values())), ("записи заказа", order["status"] == "changed")) if changed]
    if topology["equal"] is None or alternates is None or incomplete or order["status"] == "unchecked":
        status = "unchecked"
    elif changes:
        status = "changed"
    elif renamed:
        status = "renamed"
    elif (printed or inputs) and set(inputs) <= {"frame", "font", "template", "title", "stamp"}:
        status = "publication"
    else:
        status = "same"
    warnings.append("Сравнены только записи двух выпусков. Текущие исходники, "
                    "печать, плата и фактический монтаж не проверены.")
    summary = "Различаются " + ", ".join(changes) + "." if status == "changed" else SUMMARY[status]
    return dict(schema=1, status=status, summary=summary, before=before.coverage,
                after=after.coverage, common_pins=len(common), unpaired_instances=sorted(unpaired),
                topology=topology, pins=pins, alternates=alternates, parts=parts, renamed=renamed,
                unchecked_attributes=dict(incomplete), order=order, print_fields=printed, changed_inputs=inputs,
                changed_baseline=baseline, warnings=warnings)


def _choice(row):
    if row is None:
        return "основная функция"
    return f"секция {row['unit']}, {row['function']}, {row['type']}, {row['shape']}"


def describe(result):
    yield result["summary"]
    for side, label in (("before", "До"), ("after", "После")):
        c = result[side]
        selected = "alternate не проверено" if c["alternates"] is None else f"выбрано alternate {c['alternates']}"
        yield (f"{label} · {c['code']} · ревизия {c['revision'] or '—'} · версия {c['version'] or '—'} · "
               f"цепей {c['nets']} · выводов в экспорте {c['pins']}, с функцией {c['named']} · "
               f"сверено со схемой {c['matched']} из {c['expected']} · {selected}")
        yield from c["gaps"]
        yield from c["alternate_review"]
    state = {True: "совпали", False: "различаются", None: "не проверено"}
    yield f"Пар по позиции и номеру {result['common_pins']} · группы контактов {state[result['topology']['equal']]}"
    order = result["order"]
    if order["status"] != "absent":
        state = dict(added="есть только после", removed="есть только до", changed="различаются записи",
                     unchecked="неполный охват", same="сопоставленные данные совпали")
        yield "Заказ · " + state[order["status"]]
        for field, label in (("added", "только после"), ("missing", "только до")):
            if order[field]:
                yield f"  {label} · " + ", ".join(order[field])
        for key, group in order["fields"].items():
            yield f"  {partfields.LABELS.get(key,key)} · {group['count']}"
            for row in group["examples"]:
                match = " · равные величины" if row.get("relation") == "same" else ""
                yield (f"  {row['ref']} · строка {row['before_line']} → {row['after_line']} · "
                       f"{row['before']!r} → {row['after']!r}{match}")
    base = result["changed_baseline"]
    if base["status"] != "absent":
        labels = dict(added="добавлен", removed="снят", changed="изменён", same="прежний",
                      unchecked="не проверено")
        yield "Эталон --baseline · " + labels[base["status"]]
        for side, label in (("before", "До"), ("after", "После")):
            item = base[side]
            if item is not None:
                errors = item["errors"] if item["errors"] is not None else "нет данных"
                yield f"  {label} · {item['root'] or '—'} · расхождений с эталоном {errors}"
        for key, label in (("added", "Добавлены"), ("removed", "Сняты"), ("changed", "Изменены")):
            if base[key]:
                yield "  " + label + " · " + ", ".join(base[key])
        yield from base["gaps"]
    for field, label in (("unpaired_instances", "Без пары по экземпляру"),
                         ("changed_inputs", "Изменённые входы"), ("print_fields", "Оформление")):
        if result[field]:
            yield label + " · " + ", ".join(result[field])
    for row in result["renamed"]:
        yield f"Имя цепи · {'.'.join(row['sample_pin'])} · {row['before']} → {row['after']}"
    for row in result["alternates"] or []:
        yield f"alternate · {'.'.join(row['pin'])} · {_choice(row['before'])} → {_choice(row['after'])}"
    for key, label in (("missing", "Позиции только до"), ("added", "Позиции только после")):
        if result["parts"][key]:
            yield label + " · " + ", ".join(result["parts"][key])
    for key, label in (("splits", "Разделение"), ("merges", "Объединение"),
                       ("missing", "Выводы только до"), ("added", "Выводы только после")):
        data = result["topology"][key]
        if data["count"]:
            yield f"{label} · {data['count']}"
            for row in data["examples"]:
                if "witnesses" in row:
                    show = [f"{'.'.join(x['pin'])} ({x['net']})" for x in row["witnesses"]]
                    yield f"  {row['net']} · " + ", ".join(show)
                else:
                    yield f"  {'.'.join(row['pin'])} · {row['net']}"
    for fields, label in ((result["pins"], "Выводы"), (result["parts"]["fields"], "Позиции")):
        for key, group in fields.items():
            yield f"{label} · {key} · {group['count']}"
            for row in group["examples"]:
                tag = row["ref"] if "ref" in row else ".".join(row["pin"])
                yield f"  {tag} · {row['before']!r} → {row['after']!r}"
    yield from result["warnings"]


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("before", type=Path, help="Старый каталог issue.py")
    cli.add_argument("after", type=Path, help="Новый каталог issue.py")
    cli.add_argument("--json", action="store_true", help="Отчёт JSON вместо текста")
    args = cli.parse_args(argv)
    try:
        result = compare(read(args.before), read(args.after))
        print(json.dumps(result, ensure_ascii=False, allow_nan=False) if args.json else "\n".join(describe(result)))
        return int(result["status"] in ("changed", "unchecked"))
    except (ValueError, OSError, TypeError, KeyError, AttributeError, IndexError, RuntimeError) as exc:
        message = f"Не проверено. Ошибка чтения комплекта · {exc}"
        if args.json:
            print(json.dumps(dict(schema=1, status="unchecked", error=message), ensure_ascii=False))
        else:
            print(message, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
