"""Проверка Э3 и ПЭ3 одной платы в общей области нумерации. Только чтение."""
import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

import compare_xml
from inventory import order
from listdata import read_items
from partproof import assess, ratings


def numbering(parts, aliases):
    if set(aliases) - set(parts):
        raise ValueError(f"Лишние позиции в соответствии {sorted(set(aliases) - set(parts))}")
    names = {old: aliases.get(old, old) for old in parts}
    if len(set(names.values())) != len(parts):
        raise ValueError("Позиции после преобразования не уникальны")
    starts = {}
    for printed in names.values():
        if not re.fullmatch(r"[A-Z]+[1-9][0-9]*", printed):
            raise ValueError(f"{printed!r}. Нужна простая позиция для одной области нумерации")
        prefix, n, _ = order(printed)
        starts[prefix] = min(n, starts.get(prefix, n))
    return names, {k: v for k, v in sorted(starts.items()) if v != 1}


def candidates(parts, groups, rows):
    """Propose checks, never infer a design requirement from shared rails.

    Search only two-terminal R/C parts. Keep the two node names intact.
    A tap, even a connector or DNP contact, interrupts a possible series chain.
    """
    terminals = defaultdict(list)
    degree = {}
    for nodes, name in groups.items():
        degree[name] = len(nodes)
        for ref, pin in nodes:
            terminals[ref].append(name)
    by_pair = defaultdict(list)
    by_node = defaultdict(list)
    for ref, part in parts.items():
        nets = terminals[ref]
        if (not re.fullmatch(r"[RC][1-9][0-9]*", ref) or len(nets) != 2 or nets[0] == nets[1]
                or part["dnp"] or part["exclude_from_board"] or part["exclude_from_bom"]):
            continue
        by_pair[ref[0], tuple(sorted(nets))].append(ref)
        for name in nets:
            by_node[ref[0], name].append(ref)

    def describe(refs, mode, nets):
        refs = sorted(refs, key=order)
        k = refs[0][0]
        values = [ratings(r, parts[r]["value"]) for r in refs]
        total = None
        if all(len(x) == 1 for x in values):
            numbers = [next(iter(v)) for v in values]
            if (k == "R") == (mode == "series"):
                total = sum(numbers)
            elif all(numbers):
                total = 1 / sum(1 / n for n in numbers)
        notes = sorted({rows[r].note for r in refs if r in rows and rows[r].note})
        noted = set().union(*(ratings(refs[0], note) for note in notes))
        return dict(mode=mode, refs=refs, nodes=nets, unit="Ф" if k == "C" else "Ом",
                    equivalent_si=None if total is None else str(total.normalize()),
                    notes=notes, noted_si=sorted(str(x.normalize()) for x in noted))

    for (kind, pair), refs in sorted(by_pair.items()):
        if len(refs) < 2:
            continue
        yield describe(refs, "parallel", pair)
        # Multiple decoupling parts may share both nodes. Show repeated types
        # as subgroups, with no assertion about which parts form one bank.
        repeated = defaultdict(list)
        for ref in refs:
            if parts[ref]["MPN"]:
                repeated[parts[ref]["MPN"]].append(ref)
        for subset in repeated.values():
            if 1 < len(subset) < len(refs):
                yield describe(subset, "parallel_subset", pair)

    adjacent = defaultdict(set)
    for (_, node), refs in by_node.items():
        if degree[node] == len(refs) == 2:
            a, b = refs
            adjacent[a].add(b)
            adjacent[b].add(a)
    seen = set()
    for start in sorted(adjacent, key=order):
        if start in seen:
            continue
        pending, chain = [start], set()
        while pending:
            ref = pending.pop()
            if ref not in chain:
                chain.add(ref)
                pending.extend(adjacent[ref])
        seen.update(chain)
        ends = set()
        for ref in chain:
            ends.symmetric_difference_update(terminals[ref])
        if len(ends) == 2:
            yield describe(chain, "series", sorted(ends))


def review(xml, *, aliases=None, table=None, root=None, position_field="Reference", pdf=None):
    raw, pins, nets = compare_xml.load(xml)
    names, starts = numbering(raw, aliases or {})
    parts = {names[r]: part for r, part in raw.items()}
    groups = {tuple((names[k], p) for k, p in group): n for group, n in nets.items()}
    report = dict(positions=len(parts), pins=len(pins), nets=len(nets),
                  dnp=sorted((r for r, p in parts.items() if p["dnp"]), key=order),
                  group_starts_to_review=starts, conflicts=[], review=[])
    rows = {}
    if table is not None:
        items = read_items(table)
        rows = {r.label.rstrip("*"):r for r in items}
        data = {k:dict(value=p["value"], mpn=p["MPN"], units={},
                       dnp="yes" if p["dnp"] else "no",
                       in_bom="no" if p["exclude_from_bom"] else "yes")
                for k, p in parts.items()}
        for entry in assess(data, items):
            for issue in entry["issues"]:
                key = "conflicts" if issue["level"] == "conflict" else "review"
                report[key].append(dict(ref=entry["reference"], **issue))
        report["quantity_column"] = sum(x.quantity for x in items)
        report["zero_quantity"] = [k for k, v in rows.items() if not v.quantity]
    report["candidates_to_review"] = list(candidates(parts, groups, rows))
    if root is not None:
        import papertrace
        checked, findings = papertrace.printed_aliases(root.resolve(), names, position_field, pdf)
        report["sections"] = checked
        report["review"].extend(findings)
    elif pdf is not None or position_field != "Reference":
        raise ValueError("--pdf и --field требуют --root")
    return report


def brief(report):
    """Collapse repetitive wording without dropping affected references."""
    refs = defaultdict(list)
    rest = []
    for finding in report["review"]:
        if finding.get("code") in ("value", "qualifier", "family", "unit", "in_bom"):
            refs[finding["code"]].append(finding["ref"])
        else:
            rest.append(finding)
    return dict(report, review=rest, review_by_code=dict(refs))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("xml", type=Path, help="Экспорт kicadxml")
    cli.add_argument("--list", type=Path, dest="table", help="ПЭ3, CSV по одной строке на позицию")
    cli.add_argument("--map", type=Path, help="CSV связи исходных и печатных обозначений")
    cli.add_argument("--old", default="old")
    cli.add_argument("--new", default="new")
    cli.add_argument("--brief", action="store_true", help="Сгруппировать однотипные замечания")
    cli.add_argument("--root", type=Path, help="Корень той же схемы для проверки печатного поля")
    cli.add_argument("--field", default="Reference", help="Поле позиции на Э3, например Позиция")
    cli.add_argument("--pdf", type=Path, help="PDF Э3 в порядке отдельных листов 1…N, нужен PyMuPDF")
    args = cli.parse_args()
    try:
        aliases = compare_xml.mapping(args.map, args.old, args.new)
        if args.map and not aliases:
            raise ValueError("Задана пустая таблица соответствия")
        report = review(args.xml, aliases=aliases, table=args.table, root=args.root,
                        position_field=args.field, pdf=args.pdf)
    except (ValueError, KeyError, OSError, csv.Error, ET.ParseError, ImportError) as err:
        cli.error(str(err))
    print(json.dumps(brief(report) if args.brief else report, ensure_ascii=False,
                     indent=None if args.brief else 2))
    return int(bool(report["conflicts"] or report["review"] or report["group_starts_to_review"]
                    or report["candidates_to_review"]))


if __name__ == "__main__":
    sys.exit(main())
