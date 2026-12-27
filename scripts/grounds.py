"""Check return networks by physical contacts, without inferring isolation."""
import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

from compare_xml import read_export
from connectivity import read_pins, layout, trace

# ГОСТ 2.709-89 table 2 and ГОСТ 2.721-74 table 6б. Returns have no dedicated sign.
SIGNS = {"E": "earth", "TE": "quiet", "PE": "pe", "MM": "chassis", "CC": "equipotential"}
RETURNS = {"PRIMARY", "SECONDARY", "ANALOG", "DIGITAL", "POWER", "RETURN"}
HEADER = ["Domain", "Role", "Reference", "Pin"]

# Search hints only. These names never set a role, a sign or a connection.
_HINT = re.compile(
    r"(?:[ADP]?VSS[A-Z]*|0[VВ][A-ZА-Я]*|COM|COMMON|RTN|RETURN|EARTH|CHASSIS|"
    r"CASE|SHIELD|SCREEN|PE|PEN|FG|ОБЩ|ОБЩИЙ|ЗЕМЛЯ|МАССА|ВОЗВРАТ|КОРП|КОРПУС|ЭКРАН)\d*"
)


def _hint(name):
    text = re.sub(r"0\s+([VВ])", r"0\1", name.upper())
    return (text in SIGNS or "GND" in text or
            any(_HINT.fullmatch(token) for token in re.split(r"[\W_]+", text)))


def _local(name, sheet_names):
    if not name.startswith("/"):
        return name  # A slash may also be part of a global label or pin name.
    for i in range(len(name) - 1, -1, -1):
        if name[i] == "/" and name[:i + 1] in sheet_names:
            return name[i + 1:]
    return name.rsplit("/", 1)[-1]


def candidates(pins, *, pin_data=None, sheet_names=()):
    """Keep distinct full names. A supply pin may reveal a net with a neutral name."""
    hints = {name for name in set(pins.values())
             if isinstance(name, str) and _hint(_local(name, sheet_names))}
    for key, (function, _) in (pin_data or {}).items():
        if key in pins and function and _hint(function):
            hints.add(pins[key])
    nets = {}
    for contact, name in sorted(pins.items()):
        if name in hints:
            nets.setdefault(name, []).append(list(contact))
    return nets


def read_profile(data):
    groups, used = {}, set()
    reader = csv.reader(io.StringIO(data.decode("utf-8-sig")), strict=True)
    try:
        if next(reader, []) != HEADER:
            raise ValueError("Нужны графы " + ",".join(HEADER))
        for row in reader:
            if len(row)!=4 or any(not v or v.strip()!=v or not v.isprintable() for v in row):
                raise ValueError(f"grounds.csv, строка {reader.line_num}. Проверь поля")
            domain, role, ref, pin = row
            if role not in RETURNS and role not in SIGNS:
                raise ValueError(f"{domain}. Неизвестная роль {role}")
            if (ref, pin) in used:
                raise ValueError(f"Повтор контакта {ref}.{pin}")
            used.add((ref, pin))
            groups.setdefault(domain, []).append((role, (ref, pin)))
    except csv.Error as err:
        raise ValueError(f"Повреждён grounds.csv. {err}") from err
    if not groups:
        raise ValueError("Пустой профиль земель")
    return groups


def diagnose(groups, pins, *, pin_data=None, strict_singletons=False):
    """Check all surviving anchors. A missing point must not hide a second fault."""
    totals = Counter(pins.values())
    nc = {}
    for key, (_, kind) in (pin_data or {}).items():
        base, *flags = kind.split("+")
        if "no_connect" in flags or base == "no_connect":
            nc[key] = "метка" if "no_connect" in flags else "тип"
    claimed, result, errors = {}, [], []
    for domain, entries in groups.items():
        witnesses = {}
        roles = set()
        for role, key in entries:
            roles.add(role)
            if key not in pins:
                errors.append(f"{domain}. Нет контакта {key[0]}.{key[1]}")
                continue
            net = pins[key]
            if not net or isinstance(net, str) and not net.strip():
                errors.append(f"{domain}. Нет цепи у {key[0]}.{key[1]}")
                continue
            witnesses.setdefault(net, key)
        if not witnesses:
            continue
        net, anchor = next(iter(witnesses.items()))
        for name, key in witnesses.items():
            if name != net:
                errors.append(f"Разрыв {domain}. {anchor} в цепи «{net}», {key} в цепи «{name}»")
            # A partial contact CSV may legitimately list just one terminal of a net.
            # A no-connect record never proves a separate return, even in a CSV.
            generated = isinstance(name, str) and re.fullmatch(r"(?:/.*?/|/)?unconnected-\(.+\)", name)
            if (totals[name] == 1 and key not in nc and
                    (generated or (strict_singletons and len(entries) == 1))):
                errors.append(f"{domain}. Одиночный или неподключённый вывод "
                              f"{key[0]}.{key[1]} в цепи «{name}»")
            elif generated and totals[name] > 1:
                errors.append(f"{domain}. Служебное имя «{name}» у цепи с несколькими выводами. "
                              "Уточни назначение в САПР")
            other, first = claimed.setdefault(name, (domain, key))
            if other != domain:
                errors.append(f"Объединены земли {other} {first} и {domain} {key} в цепи {name}")
        result.append(dict(domain=domain, net=net, contacts=len(entries), net_contacts=totals[net],
                           signs={r: SIGNS.get(r) for r in sorted(roles)}))
    for key, reason in nc.items():
        net = pins.get(key)
        if net in claimed:
            errors.append(f"{claimed[net][0]}. У {key[0]}.{key[1]} {reason} no_connect "
                          f"в XML цепи «{net}». Сверь исходник и назначение вывода")
    # Do not publish a partially verified set as independent domains.
    return ([] if errors else result), errors


def check(groups, pins):
    result, errors = diagnose(groups, pins)
    if errors:
        raise ValueError(" · ".join(errors))
    return result


def review(pins, groups=None, *, pin_data=None, sheet_names=(), strict_singletons=False):
    """Report only observed net membership. No profile means no independence check."""
    hints = candidates(pins, pin_data=pin_data, sheet_names=sheet_names)
    report = dict(candidates=hints, profile=bool(groups), errors=[], review=sorted(hints),
                  domains=[], contacts=len(pins), isolation_verified=None)
    if not groups:
        return report
    requested = {key for entries in groups.values() for _, key in entries}
    report["profile_contacts"] = len(requested)
    report["found_contacts"] = len(requested & pins.keys())
    report["single_anchor"] = [domain for domain, entries in groups.items() if len(entries) == 1]
    covered = {pins[key] for key in requested & pins.keys()}
    report["review"] = sorted(hints.keys() - covered)
    verified, errors = diagnose(groups, pins, pin_data=pin_data, strict_singletons=strict_singletons)
    if errors:
        report["errors"] = errors
        return report
    report.update(domains=verified, independent_pairs=len(groups) * (len(groups) - 1) // 2,
                  outside_profile=sum(v["net_contacts"] - v["contacts"] for v in verified))
    return report


def assess(folder, pins, drawn=None):
    path = folder / "grounds.csv"
    if not path.exists() and not path.is_symlink():
        return review(pins)
    data = path.read_bytes()
    groups = read_profile(data)
    report = review(pins, groups)
    if report["errors"]:
        raise ValueError(" · ".join(report["errors"]))
    if drawn is not None:
        actual = review(drawn, groups)
        diff = compare(groups, Source("contacts", pins, report), Source("contacts", drawn, actual))
        if actual["errors"] or diff["errors"]:
            raise ValueError(" · ".join(actual["errors"] + diff["errors"]))
        report["comparison"] = diff
    report["sha256"] = hashlib.sha256(data).hexdigest()
    return report


@dataclass
class Source:
    suffix: str
    pins: dict
    report: dict
    instances: dict = None
    off_board: frozenset = frozenset()


def observe(path, groups):
    """Keep KiCad pin types and instance IDs alongside the physical pin table."""
    suffix = path.suffix.lower()
    if suffix == ".xml":
        xml = read_export(path, allow_minimal=True)
        pins = {key: name for members, name in xml.groups.items() for key in members}
        report = review(pins, groups, pin_data=xml.pins, sheet_names=xml.sheet_names,
                        strict_singletons=True)
        return Source(suffix, pins, report,
                      {ref: instance for instance, ref in xml.instances.items()},
                      frozenset(ref for ref, part in xml.parts.items() if part["exclude_from_board"]))
    if suffix == ".kicad_pcb":
        unassigned = set()
        pins = read_pins(path, unassigned=unassigned)
        if not pins and not unassigned:
            raise ValueError("Нет контактов для сверки")
        # Keep the physical pads without treating 'no net' as a shared net.
        pins.update(dict.fromkeys(unassigned))
        report = review(pins, groups)
        report["unassigned"] = [list(key) for key in sorted(unassigned)]
        return Source(suffix, pins, report)
    pins = trace(*layout(path)) if suffix == ".svg" else read_pins(path)
    return Source(suffix, pins, review(pins, groups))


def _members(pins, anchors):
    """Collect all visible contacts on nets reached by the same profile anchors."""
    by_net = defaultdict(set)
    for key, domain in anchors.items():
        by_net[pins[key]].add(domain)
    return {key: by_net[name] for key, name in pins.items() if name in by_net}


def compare(groups, before, after):
    """Track pin membership even if every net was renamed. Ignore unrelated nets."""
    common = before.pins.keys() & after.pins.keys()
    profile = {key: domain for domain, entries in groups.items() for _, key in entries}
    anchors = {key: domain for key, domain in profile.items()
               if before.pins.get(key) and after.pins.get(key)}
    old, new = _members(before.pins, anchors), _members(after.pins, anchors)
    observed = old.keys() | new.keys()
    result = dict(contacts_compared=len(observed & common), instances_compared=None,
                  errors=[], unmatched=[], off_board=[])
    errors = result["errors"]
    left, right = before.suffix, after.suffix
    for key in sorted(observed - profile.keys()):
        was, now = old.get(key, set()), new.get(key, set())
        if was & now:
            continue  # The profile itself reports any merged domains.
        ref, pin = key
        if key in common:
            origin = ", ".join(sorted(was)) or "вне профиля"
            target = ", ".join(sorted(now)) or "вне профиля"
            errors.append(f"{ref}.{pin}. Изменена принадлежность группам {origin} → {target}. "
                          f"Цепь «{before.pins[key] or 'не назначена'}» → «{after.pins[key] or 'не назначена'}»")
        elif ((right == ".kicad_pcb" and ref in before.off_board) or
              (left == ".kicad_pcb" and ref in after.off_board)):
            result["off_board"].append(list(key))
        elif left != right:
            # One view may deliberately contain only a subset of physical pins.
            result["unmatched"].append(dict(contact=list(key), only="before" if was else "after"))
        else:
            change = "Исчез" if was else "Добавлен"
            errors.append(f"{change} контакт {ref}.{pin} в группе {', '.join(sorted(was or now))}")
    if before.instances is not None and after.instances is not None:
        result.update(instances_compared=0, unknown_instances=[])
        for ref in sorted({key[0] for key in observed & common}):
            first, second = before.instances.get(ref), after.instances.get(ref)
            if not first or not second:
                result["unknown_instances"].append(ref)
            elif first != second:
                errors.append(f"{ref}. Изменён путь экземпляра или идентификатор символа "
                              f"{first} → {second}. Сверь соответствие позиций")
            else:
                result["instances_compared"] += 1
    result["complete"] = not (before.report["errors"] or after.report["errors"] or errors or
                              result["unmatched"] or result["off_board"] or result.get("unknown_instances"))
    return result


def _show(row, first):
    if "candidates" not in row:
        return
    if first:
        print(json.dumps(row["candidates"], ensure_ascii=False))
    if row.get("unassigned"):
        print(f"Площадки без цепи. Сверь NC · {row['unassigned']}")
    if not row["profile"]:
        print("Только поиск по именам. Независимость не проверялась.")
        return
    if first and row["domains"]:
        print(json.dumps(row["domains"], ensure_ascii=False))
    print(f"{row['file']}. Найдено контактов профиля "
          f"{row['found_contacts']} из {row['profile_contacts']}")
    if row["single_anchor"]:
        print("Один контакт. Разрыв внутри группы не проверен · " + ", ".join(row["single_anchor"]))
    if row.get("independent_pairs") == 0:
        print("Одна группа. Разделение цепей не проверено.")
    if row.get("outside_profile"):
        print(f"Контактов этих цепей вне профиля · {row['outside_profile']}")
    if row["review"]:
        print("Проверь назначение цепей · " + ", ".join(row["review"]))
    diff = row.get("comparison")
    if diff:
        if diff["complete"]:
            print(f"{row['file']}. Проверено групп {len(row['domains'])}")
        else:
            print("Полное совпадение не подтверждено.")
        print(f"Сопоставлено контактов на отмеченных цепях · {diff['contacts_compared']}")
        if diff["instances_compared"] is not None:
            print(f"Совпало экземпляров · {diff['instances_compared']}")
            if diff["unknown_instances"]:
                print("Не подтверждены экземпляры · " + ", ".join(diff["unknown_instances"]))
        for item in diff["unmatched"]:
            side = "исходном" if item["only"] == "before" else "сравниваемом"
            print(f"Только в {side} файле · {item['contact']}. Связь не сопоставлена")
        if diff["off_board"]:
            print(f"Вне платы по XML · {diff['off_board']}")


def main(argv=None):
    cli = argparse.ArgumentParser(description="Сверка независимых общих проводов по контактам")
    cli.add_argument("reference", type=Path, help="CSV контактов, KiCad XML, .kicad_pcb или размеченный SVG")
    cli.add_argument("--profile", type=Path, help="Утверждённый CSV земель")
    cli.add_argument("--against", type=Path, action="append", default=[],
                     help="Сопоставить ещё один файл с исходным, включая размеченный SVG")
    cli.add_argument("--json", action="store_true", help="Единый отчёт по всем файлам")
    args = cli.parse_args(argv)
    try:
        if args.against and not args.profile:
            raise ValueError("Для сверки нужен --profile")
        groups = read_profile(args.profile.read_bytes()) if args.profile else None
    except (ValueError, OSError) as exc:
        if not args.json:
            cli.error(str(exc))
        print(json.dumps(dict(sources=[], errors=[str(exc)]), ensure_ascii=False))
        return 2
    rows, errors, baseline = [], [], None
    seen = {}
    for i, path in enumerate([args.reference, *args.against]):
        try:
            stat = path.stat()
            identity = (stat.st_dev, stat.st_ino)
            if identity in seen:
                raise ValueError(f"Пути «{seen[identity]}» и «{path}» указывают на один файл")
            seen[identity] = path
            source = observe(path, groups)
            row = source.report
            if not i:
                baseline = source
            elif baseline:
                row["comparison"] = compare(groups, baseline, source)
            else:
                row["errors"].append("Сопоставление невозможно. Не прочитан исходный файл")
        except (ValueError, OSError, KeyError, ET.ParseError) as exc:
            row = dict(errors=[str(exc)])
        row["file"] = path.name
        rows.append(row)
        for message in row["errors"] + row.get("comparison", {}).get("errors", []):
            errors.append(f"{path.name}. {message}")
        if not args.json:
            _show(row, not i)
    if args.json:
        print(json.dumps(dict(sources=rows, errors=errors), ensure_ascii=False))
    else:
        print("Принадлежность контактов сетям не подтверждает физическую изоляцию.")
        for message in errors:
            print(message, file=sys.stderr)
    return 2 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
