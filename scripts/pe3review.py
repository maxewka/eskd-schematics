"""Проверка Э3 и ПЭ3 одной платы в общей области нумерации. Только чтение."""
import argparse
from collections import defaultdict
import csv
from decimal import Decimal
from fractions import Fraction
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

import compare_xml
from inventory import order
from listdata import read_sequence
from partproof import assess, part_number, ratings, value_si
import partfields


def parameters(parts, rows, report):
    """Report support for each explicit source attribute independently of MPN."""
    findings = report["parameter_checks"] = []
    normalized = set()
    for ref, row in rows.items():
        fields = partfields.evidence(ref, parts[ref], row)
        findings.extend(fields)
        if any(f["origin"]=="Value" for f in fields) and all(f["result"]=="same" for f in fields):
            normalized.add(ref)
        for f in fields:
            if "other_source" in f:
                report["review"].append(dict(ref=ref, code="source_parameter", field=f["field"],
                    value=f["source"], dedicated=f["other_source"],
                    message="Разные параметры в Value и отдельном поле. Уточни назначение и условия"))
            if f["result"] == "same":
                continue
            field = f["field"] if f["origin"]!="Value" else "Value / "+f["field"]
            report["review"].append(dict(ref=ref, code="component_field", field=field,
                source=f["source"], detected=f["detected"], result=f["result"],
                message="Сверь параметр с ПЭ3 и полным исполнением по документу изготовителя"))
    return normalized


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


def value_clue(entry):
    """Direct a manual Value review. No equivalence or substitution is inferred."""
    code = entry["mpn"]
    if not code or any(f["code"] == "mpn" for f in entry["issues"]):
        return "check_mpn"
    value = entry["value"]
    if value and value == entry["note"]:
        return "note_exact"
    if (re.search(r"[a-zA-Z]", value) and re.search(r"[0-9]", value)
            and len(code) > len(value) and code[:len(value)].lower() == value.lower()
            and not (value[-1].isdigit() and code[len(value)].isdigit())):
        return "mpn_prefix"
    return "compare_text"


_TOTAL = re.compile(r"(?:Л\.\s*[1-9][0-9]*\.\s*)?"
                    r"(?:([RC][0-9][0-9RC,\s–—-]{0,180})\s+)?"
                    r"(Суммарно|Сумма|Параллельно|Последовательно|Σ|∑)\s*[:=]?\s*"
                    r"((?:[0-9]|[.,R][0-9]).*)", re.I | re.S)


def _named(text, kind):
    """Return None for implicit scope and an empty tuple for a malformed selection."""
    if not text:
        return None
    item = kind + r"([1-9][0-9]{0,6})"
    span = re.fullmatch(item + r"\s*[-–—]\s*" + item, text.strip())
    if span:
        first, last = map(int, span.groups())
        if first < last < first + 1000:
            return tuple(f"{kind}{i}" for i in range(first, last + 1))
        return ()
    refs = [x.strip() for x in text.split(",")]
    if len(set(refs)) == len(refs) > 1 and all(re.fullmatch(item, r) for r in refs):
        return tuple(sorted(refs, key=order))
    return ()


def total_notes(refs, rows, mode, exact):
    """Keep provenance even for identical notes on distinct banks on the same rail."""
    marked = defaultdict(list)
    for ref in refs:
        if ref in rows and _TOTAL.fullmatch(rows[ref].note):
            marked[rows[ref].note].append(ref)
    for note, found in marked.items():
        text, term, value = _TOTAL.fullmatch(note).groups()
        named = _named(text, refs[0][0])
        declared = value_si(refs[0], value)
        direction = {"параллельно": "parallel", "последовательно": "series"}.get(term.lower())
        # A note carried by only some items cannot be checked against the total
        # of the surrounding group. The same applies to the inferred direction.
        if named is not None and (not named or not set(found) <= set(named) <= set(refs)):
            result = "scope"
        elif len(found) != len(refs):
            result = "partial"
        elif direction and direction != mode.split("_")[0]:
            result = "direction"
        elif exact is None or declared is None:
            result = "unknown"
        elif exact == declared:
            result = "same"
        elif declared and 2 * abs(exact - Fraction(declared)) <= Fraction(10) ** declared.as_tuple().exponent:
            result = "rounding"
        else:
            result = "different"
        yield dict(refs=found, note=note, result=result, named_refs=named,
                   declared_si=str(declared) if declared is not None else None)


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
        values = [ratings(r, partfields.without_code(parts[r]["value"], part_number(parts[r]["MPN"])))
                  for r in refs]
        total = None
        if all(len(x) == 1 for x in values):
            numbers = [Fraction(next(iter(v))) for v in values]
            if (k == "R") == (mode == "series"):
                total = sum(numbers)
            elif all(numbers):
                total = 1 / sum(1 / n for n in numbers)
            elif k == "R":
                total = Fraction(0)
        notes = sorted({rows[r].note for r in refs if r in rows and rows[r].note})
        noted = set().union(*(ratings(refs[0], note) for note in notes))
        return dict(mode=mode, refs=refs, nodes=nets, unit="Ф" if k == "C" else "Ом",
                    equivalent_si=None if total is None else str(
                        (Decimal(total.numerator) / total.denominator).normalize()),
                    total_notes=list(total_notes(refs, rows, mode, total)),
                    notes=notes, noted_si=sorted(str(x.normalize()) for x in noted))

    for (kind, pair), refs in sorted(by_pair.items()):
        if len(refs) < 2:
            continue
        yield describe(refs, "parallel", pair)
        # Multiple decoupling parts may share both nodes. Show repeated types
        # as subgroups, with no assertion about which parts form one bank.
        repeated = defaultdict(list)
        for ref in refs:
            if part_number(parts[ref]["MPN"]):
                repeated[parts[ref]["MPN"]].append(ref)
        emitted = set()
        for subset in repeated.values():
            if 1 < len(subset) < len(refs):
                emitted.add(tuple(sorted(subset, key=order)))
                yield describe(subset, "parallel_subset", pair)
        # A note may name a combination of different values or MPNs. Only
        # compare it within one proven pair of nodes. Never add a guessed part.
        eligible = set(refs)
        for r in sorted(refs, key=order):
            statement = r in rows and _TOTAL.fullmatch(rows[r].note)
            named = statement and _named(statement[1], kind)
            if named and r in named and set(named) < eligible and named not in emitted:
                emitted.add(named)
                yield describe(named, "parallel_named", pair)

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


def check_connectors(root, names, groups, ink, profile, report, *, pdf=None):
    """Report uncovered pins as well as mismatches. Do not equate Net with Circuit."""
    import papertrace
    from projectaudit import hierarchy
    pins = {(ref, n): net for group, net in groups.items() for ref, n in group
            if ref.startswith("X")}
    approved = papertrace.pin_profile(profile, pins)
    if not pins:
        return
    expected = {(c["reference"], c["pin"]):c for c in approved}
    tables = papertrace.collect(root, hierarchy(root)[0], names=names)
    covered, numbers, circuits = set(), set(), set()
    evidence = []
    for page, symbols in tables.items():
        labels = papertrace.LocalLabels(ink[page])
        marks = None
        for obj in symbols:
            ref = names[obj["ref"]]
            if not ref.startswith("X") or not obj["table"]:
                continue

            def flag(code, message, level="review"):
                report["conflicts" if level == "conflict" else "review"].append(
                    dict(ref=ref, sheet=page, code=code, message=message))

            if pdf is not None and ref in report.get("dnp", ()):
                if marks is None:
                    marks = papertrace.cross_marks(pdf, page)
                for code, message in papertrace.table_obstructions(obj["table"], marks):
                    flag(code, message)
            if obj["table"].get("detached"):
                report.setdefault("sheet_tables", []).append(dict(ref=ref, sheet=page, unit=obj["unit"]))
            rows = papertrace.check_table(obj["table"], ref, labels, pins, expected, flag)
            for cell in rows:
                key = ref, cell["pin"]
                evidence.append(dict(ref=ref, sheet=page, **cell))
                if key not in pins:
                    continue
                if key in covered:
                    flag("pin_repeated", f"Повтор строки контакта {key[1]}. Сверь повторные изображения")
                covered.add(key)
                if cell["printed"] == [key[1]]:
                    numbers.add(key)
                source = expected.get(key)
                if source:
                    if cell["circuit"] == [source["circuit"]]:
                        circuits.add(key)
                elif not expected and cell["circuit"] != [pins[key]]:
                    flag("circuit_name", f"Вывод {key[1]}. Цепь {cell['circuit']}, в XML «{pins[key]}». "
                         "Сверь функцию, границы иерархии и надпись по документации")
    for key in sorted(set(pins) - covered):
        record = expected.get(key)
        if record and record["net"] and record["net"] != pins[key]:
            report["conflicts"].append(dict(ref=key[0], code="pin_net",
                message=f"Вывод {key[1]}. В профиле «{record['net']}», в XML «{pins[key]}»"))
        report["review"].append(dict(ref=key[0], code="pin_unchecked",
            message=f"Вывод {key[1]}. Сверь УГО и цепь вручную, строка таблицы не найдена"))
    report["connector_check"] = dict(expected_pins=len(pins), located_pins=len(covered),
        number_matches=len(numbers), supplied_names=len(expected), approved_name_matches=len(circuits))
    report["contact_rows"] = evidence


def check_fit(parts, rows, report, basis, expected_dnp):
    """Check one complete variant. Do not deduce its intended policy from a total."""
    if basis not in (None, "positions", "mounted"):
        raise ValueError("Для количества выбери positions или mounted")
    if basis and not rows:
        raise ValueError("Для сверки количества нужна таблица --list")
    actual = set(report["dnp"])
    omitted = actual
    if expected_dnp is not None:
        if isinstance(expected_dnp, str):
            raise ValueError("Нужен список позиций DNP")
        refs = list(expected_dnp)
        omitted = set(refs)
        if len(omitted) != len(refs) or omitted - parts.keys():
            raise ValueError("Сверь повторы и обозначения Э3 в ожидаемом списке DNP")
        for ref in sorted(actual ^ omitted, key=order):
            report["conflicts"].append(dict(code="order_dnp", ref=ref, expected=ref in omitted,
                actual=ref in actual, message="Признак DNP в XML отличается от задания на исполнение"))
    counts = dict(basis=basis, source="order" if expected_dnp is not None else "xml",
                  excluded=sorted(omitted, key=order), positions=len(parts),
                  non_dnp=len(parts) - len(omitted), checked_rows=0)
    if basis:
        counts["expected_column"] = counts["non_dnp"] if basis == "mounted" else len(parts)
        for ref, row in rows.items():
            n = int(basis != "mounted" or ref not in omitted)
            counts["checked_rows"] += 1
            if row.quantity != n:
                report["conflicts"].append(dict(code="quantity_basis", ref=ref,
                    basis=basis, expected=n, actual=row.quantity,
                    message="Количество в перечне расходится с выбранным способом учёта"))
    report["fit_check"] = counts


def check_order_codes(entries, report, strict):
    """Note reciprocal order-code transpositions. Never automatically rename a part."""
    source = defaultdict(list)
    missing = {}
    unmatched = {}
    for entry in entries:
        ref, code = entry["reference"], entry["mpn"]
        if not part_number(code):
            if strict and not code:
                report["review"].append(dict(code="missing_mpn", ref=ref,
                    message="У позиции нет MPN в XML. Проверка полного артикула невозможна"))
            continue
        source[code].append(ref)
        if any(f["code"] == "mpn" for f in entry["issues"]):
            missing[ref] = code
            unmatched[ref] = " ".join(entry["name"].split())
    # If two missing codes uniquely point to one another, show the pair.
    # An unrecognised description is never proof of a swap.
    cross = {}
    for ref, code in missing.items():
        if len(source[code]) != 1:
            continue
        pattern = part_number(code)
        matches = [r for r, text in unmatched.items() if pattern.search(text)]
        if len(matches) == 1:
            cross[ref] = matches[0]
    pairs = []
    for a, b in cross.items():
        if cross.get(b) == a and order(a) < order(b):
            pairs.append([a, b])
            report["review"].append(dict(code="mpn_swap", ref=a, other=b, expected=missing[a],
                other_expected=missing[b], message="У двух позиций встречные артикулы. Сверь исходник и редакции"))
    total = sum(map(len, source.values()))
    report["mpn_check"] = dict(required=strict, known=total, name_matches=total-len(missing),
                               without_code=len(entries)-total, possible_swaps=pairs)
    return missing


def check_order(sequence, report, required):
    """Flag neighbouring inversions in the input, never in the re-sorted working copy."""
    findings = []
    for (prev, start), (key, end) in zip(sequence, sequence[1:]):
        if prev <= key:
            continue
        issue = dict(previous='%s%d' % prev, ref='%s%d' % key,
                     previous_line_end=start, line_end=end)
        findings.append(issue)
        if required:
            report["review"].append(dict(code="list_order", **issue,
                message="Сверь порядок групп и номеров в ПЭ3 по ГОСТ 2.701-2008, п. 5.7.6"))
    report["input_order"] = dict(checked=len(sequence), required=required, inversions=findings)


def check_origin(original, exported, names, report):
    """Prevent a stale netlist and its own stale list from confirming one another."""
    count = 0
    for ref, source in original.items():
        xml = exported[ref]
        for field in ("value", "footprint", "MPN", "LCSC", "dnp", "in_bom", "on_board"):
            before = source[field.lower()]
            if field in ("dnp", "in_bom", "on_board"):
                if before == "?":
                    continue
                flag = {"dnp": xml["dnp"], "in_bom": not xml["exclude_from_bom"],
                        "on_board": not xml["exclude_from_board"]}[field]
                after = "yes" if flag else "no"
            else:
                after = xml[field].strip()
            if before == after:
                continue
            count += 1
            report["review"].append(dict(code="source_xml", ref=names[ref], original=ref,
                field=field, source=before, xml=after,
                message="Сверь исполнение, переменные и поля исходника. Повтори экспорт XML"))
    report["source_check"] = dict(positions=len(original), differences=count)


def review(xml, *, aliases=None, table=None, root=None, position_field="Reference", pdf=None,
           contacts=None, svgs=(), quantity_basis=None, expected_dnp=None, require_mpn=False,
           check_list_order=False):
    raw, pins, nets = compare_xml.load(xml, component_fields=partfields.FIELDS if table is not None else ())
    names, starts = numbering(raw, aliases or {})
    parts = {names[r]: part for r, part in raw.items()}
    groups = {tuple((names[k], p) for k, p in group): n for group, n in nets.items()}
    report = dict(positions=len(parts), pins=len(pins), nets=len(nets),
                  dnp=sorted((r for r, p in parts.items() if p["dnp"]), key=order),
                  group_starts_to_review=starts, conflicts=[], review=[])
    rows = {}
    if require_mpn and table is None:
        raise ValueError("--require-mpn требует --list")
    if check_list_order and table is None:
        raise ValueError("--check-order требует --list")
    if table is not None:
        items, sequence = read_sequence(table)
        check_order(sequence, report, check_list_order)
        rows = {r.label.rstrip("*"):r for r in items}
        data = {k:dict(value=p["value"], mpn=p["MPN"], units={},
                       dnp="yes" if p["dnp"] else "no",
                       in_bom="no" if p["exclude_from_bom"] else "yes")
                for k, p in parts.items()}
        checked = assess(data, items)
        missing_codes = check_order_codes(checked, report, require_mpn)
        explained = parameters(parts, rows, report)
        report["qualified_values"] = []
        report["value_clues"] = {}
        for entry in checked:
            for issue in entry["issues"]:
                # An exact SI match for the nominal is established separately
                # by assess(). Only the remaining fully parsed attributes can
                # resolve a generic "check the other parameters" question.
                ref = entry["reference"]
                if issue["code"] == "value":
                    hint = value_clue(entry)
                    report["value_clues"].setdefault(hint, []).append(ref)
                if issue["code"] == "qualifier" and ref in explained:
                    report["qualified_values"].append(ref)
                    continue
                if require_mpn and issue["code"] == "mpn" and ref in missing_codes:
                    issue = dict(issue, level="conflict")
                key = "conflicts" if issue["level"] == "conflict" else "review"
                report[key].append(dict(ref=ref, **issue))
        report["quantity_column"] = sum(x.quantity for x in items)
        report["zero_quantity"] = [k for k, v in rows.items() if not v.quantity]
    check_fit(parts, rows, report, quantity_basis, expected_dnp)
    report["candidates_to_review"] = list(candidates(parts, groups, rows))
    for group in report["candidates_to_review"]:
        for evidence in group["total_notes"]:
            if evidence["result"] in ("different", "direction"):
                report["review"].append(dict(code="total_mismatch", refs=group["refs"],
                    expected_si=group["equivalent_si"], mode=group["mode"], note=evidence["note"],
                    reason=evidence["result"], message="Примечание расходится с расчётом. Проверь назначение группы"))
    # DNP, a tap or a broken connection may leave a declared total without
    # even a proposed grouping. Do not lose that declaration on successful exit.
    covered = {ref for group in report["candidates_to_review"] for ref in group["refs"]}
    for ref, row in rows.items():
        if row.prefix in ("R", "C") and ref not in covered and _TOTAL.fullmatch(row.note):
            report["review"].append(dict(code="total_scope", ref=ref, note=row.note,
                message="Для примечания нет простой группы. Проверь схему, ответвления и монтаж"))
    if svgs and (root is None or pdf is None):
        raise ValueError("--svg требует --root и --pdf")
    if contacts is not None and (root is None or pdf is None):
        raise ValueError("--contacts требует --root и --pdf")
    if root is not None:
        import papertrace
        from sheetlinks import source_pins
        sheets, original, _, _ = source_pins(root, xml, check_source=True)
        check_origin(original, raw, names, report)
        ink, rescued = {}, []
        checked, findings = papertrace.printed_aliases(root.resolve(), names, position_field, pdf,
                                                       table_ink=ink, svgs=svgs, via_svg=rescued,
                                                       bound=(sheets, original))
        if svgs:
            report["svg_anchors"] = rescued
        if pdf is not None:
            check_connectors(root.resolve(), names, groups, ink, contacts, report, pdf=pdf)
        report["sections"] = checked
        report["review"].extend(findings)
    elif pdf is not None or position_field != "Reference":
        raise ValueError("--pdf и --field требуют --root")
    # Keep the conclusion ahead of potentially long per-part results in both
    # output modes. Stale XML invalidates even a perfectly matching CSV.
    mismatches = report.get("source_check", {}).get("differences")
    result = ("source_mismatch" if mismatches else
              "conflict" if report["conflicts"] else
              "review" if report["review"] or starts or report["candidates_to_review"] else
              "no_findings")
    # fit_check.non_dnp follows the selected quantity policy. Show the other
    # observations next to it, especially when an order and an old XML agree.
    by_source = dict(schematic=None, xml=len(parts)-len(report["dnp"]),
                     order=report["fit_check"]["non_dnp"] if expected_dnp is not None else None)
    if root is not None:
        flags = [c["dnp"] for c in original.values()]
        if all(flag in ("yes", "no") for flag in flags):
            by_source["schematic"] = flags.count("no")
    assessment = dict(result=result, source_differences=mismatches,
                      non_dnp_by_source=by_source, quantity_column=report.get("quantity_column"),
                      conflicts=len(report["conflicts"]), review_items=len(report["review"]),
                      group_starts=len(starts), candidate_groups=len(report["candidates_to_review"]),
                      list_checked=table is not None, order_required=check_list_order,
                      dnp_against_order=expected_dnp is not None, quantity_basis=quantity_basis)
    return dict(assessment=assessment, **report)


def brief(report):
    """Collapse repetitive wording without dropping affected references."""
    refs = defaultdict(list)
    rest, fields, moves = [], defaultdict(list), defaultdict(list)
    for finding in report["review"]:
        if finding.get("code") in ("value", "qualifier", "family", "unit", "in_bom"):
            refs[finding["code"]].append(finding["ref"])
        elif finding.get("code") == "component_field":
            key = (finding["field"], finding["source"], tuple(finding["detected"]), finding["result"])
            fields[key].append(finding["ref"])
        elif finding.get("code") == "print_anchor" and len(finding["other_pages"]) == 1:
            moves[finding["sheet"], finding["other_pages"][0]].append(
                f'{finding["ref"]}.{finding["unit"]}')
            if finding["nearby"]:
                rest.append(finding)
        else:
            rest.append(finding)
    grouped = [dict(field=k, source=v, detected=list(found), result=result, refs=items)
               for (k, v, found, result), items in fields.items()]
    pages = [dict(sheet=sheet, pdf_page=page, sections=refs)
             for (sheet, page), refs in moves.items()]
    reduced = {key:v for key,v in report.items() if key != "contact_rows"}
    if "parameter_checks" in reduced:
        fields_count = defaultdict(int)
        for row in reduced["parameter_checks"]:
            fields_count[row["result"]] += 1
        reduced["parameter_checks"] = dict(fields_count)
        reduced["qualified_values"] = len(reduced["qualified_values"])
    if "svg_anchors" in reduced:
        reduced["svg_anchors"] = len(reduced["svg_anchors"])
    return dict(reduced, review=rest, review_by_code=dict(refs), fields_to_review=grouped,
                page_order_to_review=pages)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("xml", type=Path, help="Экспорт kicadxml")
    cli.add_argument("--list", type=Path, dest="table", help="ПЭ3, CSV по одной строке на позицию")
    cli.add_argument("--map", type=Path, help="CSV связи исходных и печатных обозначений")
    cli.add_argument("--old", default="old")
    cli.add_argument("--new", default="new")
    cli.add_argument("--brief", action="store_true", help="Сгруппировать однотипные замечания")
    cli.add_argument("--root", type=Path, help="Корень схемы для сверки с XML и проверки печатного поля")
    cli.add_argument("--field", default="Reference", help="Поле позиции на Э3, например Позиция")
    cli.add_argument("--svg", type=Path, action="append", default=[],
                     help="Свежий прямой экспорт SVG KiCad, повтори параметр для каждого листа")
    cli.add_argument("--contacts", type=Path, help="Ожидаемые надписи соединителей в обозначениях Э3")
    cli.add_argument("--pdf", type=Path, help="PDF Э3 в порядке отдельных листов 1…N, нужен PyMuPDF")
    cli.add_argument("--quantity-basis", choices=("positions", "mounted"),
                     help="Для одного исполнения учитывай все места или только устанавливаемые позиции")
    cli.add_argument("--expected-dnp", metavar="REF,REF",
                     help="Полный список DNP заказа в обозначениях Э3 через запятую, дефис для пустого")
    cli.add_argument("--require-mpn", action="store_true",
                     help="В этом проекте точный артикул MPN обязателен в наименовании каждой позиции")
    cli.add_argument("--check-order", action="store_true",
                     help="Требовать порядок групп и номеров в передаваемом плоском ПЭ3 CSV")
    args = cli.parse_args()
    try:
        aliases = compare_xml.mapping(args.map, args.old, args.new)
        if args.map and not aliases:
            raise ValueError("Задана пустая таблица соответствия")
        expected = args.expected_dnp
        if expected is not None:
            expected = [] if expected == "-" else [r.strip() for r in expected.split(",")]
        report = review(args.xml, aliases=aliases, table=args.table, root=args.root,
                        position_field=args.field, pdf=args.pdf, contacts=args.contacts, svgs=args.svg,
                        quantity_basis=args.quantity_basis, expected_dnp=expected,
                        require_mpn=args.require_mpn, check_list_order=args.check_order)
    except (ValueError, KeyError, IndexError, TypeError, OSError, csv.Error, ET.ParseError, ImportError) as err:
        cli.error(str(err))
    print(json.dumps(brief(report) if args.brief else report, ensure_ascii=False,
                     indent=None if args.brief else 2))
    return int(report["assessment"]["result"] != "no_findings")


if __name__ == "__main__":
    sys.exit(main())
