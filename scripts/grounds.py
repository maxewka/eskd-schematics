"""Check explicitly independent return networks by physical contacts."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import re

from connectivity import read_pins, layout, trace

# ГОСТ 2.709-89 table 2 and ГОСТ 2.721-74 table 6б. Returns have no dedicated sign.
SIGNS = {"E": "earth", "TE": "quiet", "PE": "pe", "MM": "chassis", "CC": "equipotential"}
RETURNS = {"PRIMARY", "SECONDARY", "ANALOG", "DIGITAL", "POWER", "RETURN"}
HEADER = ["Domain", "Role", "Reference", "Pin"]


def candidates(pins):
    nets = {}
    for contact, name in sorted(pins.items()):
        leaf = name.rsplit("/", 1)[-1].upper()
        if (leaf in SIGNS or "GND" in leaf or leaf in {"COM", "ОБЩ", "CHASSIS", "EARTH", "0V"}
                or re.fullmatch(r"0V[0-9_]+", leaf)):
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


def diagnose(groups, pins):
    """Check all surviving anchors. A missing point must not hide a second fault."""
    claimed, result, errors = {}, [], []
    for domain, entries in groups.items():
        witnesses = {}
        roles = set()
        for role, key in entries:
            roles.add(role)
            if key not in pins:
                errors.append(f"{domain}. Нет контакта {key[0]}.{key[1]}")
                continue
            witnesses.setdefault(pins[key], key)
        if not witnesses:
            continue
        net, anchor = next(iter(witnesses.items()))
        for name, key in witnesses.items():
            if name != net:
                errors.append(f"Разрыв {domain}. {anchor} и {key} попали в разные цепи")
            other, first = claimed.setdefault(name, (domain, key))
            if other != domain:
                errors.append(f"Объединены земли {other} {first} и {domain} {key} в цепи {name}")
        result.append(dict(domain=domain, net=net, contacts=len(entries),
                           signs={r: SIGNS.get(r) for r in sorted(roles)}))
    # Do not publish a partially verified set as independent domains.
    return ([] if errors else result), errors


def check(groups, pins):
    result, errors = diagnose(groups, pins)
    if errors:
        raise ValueError(" · ".join(errors))
    return result


def assess(folder, pins, drawn=None):
    path = folder / "grounds.csv"
    report = {"candidates": candidates(pins), "profile": False}
    if not path.exists() and not path.is_symlink():
        return report
    data = path.read_bytes()
    groups = read_profile(data)
    verified = check(groups, pins)
    if drawn is not None:
        check(groups, drawn)
    covered = {v["net"] for v in verified}
    report.update(profile=True, sha256=hashlib.sha256(data).hexdigest(), domains=verified,
                  independent_pairs=len(groups)*(len(groups)-1)//2,
                  review=sorted(report["candidates"].keys()-covered))
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="Сверка независимых общих проводов по контактам")
    cli.add_argument("reference", type=Path)
    cli.add_argument("--profile", type=Path, help="Утверждённый CSV земель")
    cli.add_argument("--against", type=Path, action="append", default=[])
    args = cli.parse_args()
    try:
        baseline = read_pins(args.reference)
        print(json.dumps(candidates(baseline), ensure_ascii=False))
        if args.profile:
            rules = read_profile(args.profile.read_bytes())
            print(json.dumps(check(rules, baseline), ensure_ascii=False))
            for path in args.against:
                actual = trace(*layout(path)) if path.suffix.lower()==".svg" else read_pins(path)
                check(rules, actual)
                print(f"{path.name}. Проверено групп {len(rules)}")
        elif args.against:
            cli.error("Для сверки нужен --profile")
        else:
            print("Только поиск имён. Независимость не проверялась.")
    except (ValueError, OSError, KeyError) as err:
        cli.error(str(err))
