"""Read-only, limited KiCad schematic inventory. Python 3.9+."""
import argparse
import csv
import json
import re
from pathlib import Path


def parse(path, root_tag="kicad_sch", *, net_codes=False):
    """Opt in to retain the distinction between (net 1) and (net "1") on a PCB."""
    stack = [[]]
    for token in re.findall(r'"(?:\\.|[^"\\])*"|[()]|[^\s()"]+', path.read_text(encoding="utf-8-sig")):
        if token == "(":
            stack.append([])
        elif token == ")":
            if len(stack) < 2:
                raise ValueError(f"{path}: лишняя скобка")
            node = stack.pop()
            stack[-1].append(node)
        elif net_codes and stack[-1] == ["net"] and not token.startswith('"'):
            if not re.fullmatch(r"[0-9]+", token):
                raise ValueError(f"{path.name}. Проверь числовой код или кавычки имени цепи {token!r}")
            stack[-1].append(int(token))
        else:
            stack[-1].append(json.loads(token) if token.startswith('"') else token)
    if len(stack) != 1 or len(stack[0]) != 1 or not isinstance(stack[0][0], list) or not stack[0][0] or stack[0][0][0] != root_tag:
        raise ValueError(f"{path}: неверная структура")
    return stack[0][0]


def children(node, key):
    return [x for x in node[1:] if isinstance(x, list) and x and x[0] == key]


def field(node, key, default=""):
    return next((x[1] for x in children(node, key)), default)


def property_pair(prop):
    """KiCad 10 can prefix a name/value pair with the unquoted flag private.

    Private fields can still be visible on a sheet. A normal field named
    "private" has only two scalar arguments, followed by its optional effects.
    """
    offset = 2 if (len(prop) > 3 and str(prop[1]) == "private"
                   and isinstance(prop[3], str)) else 1
    pair = prop[offset:offset+2]
    if len(pair) != 2 or not all(isinstance(s, str) for s in pair):
        raise ValueError("У свойства KiCad требуются имя и значение")
    return pair[0], pair[1]


def props(node, *, checked=()):
    """Optionally reject conflicting repeated fields before folding names to lowercase."""
    values = {}
    for prop in children(node, "property"):
        name, value = property_pair(prop)
        key = name.lower()
        if key in checked and key in values and values[key].strip() != value.strip():
            ref = values.get("reference") or field(node, "uuid") or node[0]
            raise ValueError(f"{ref}. Разные значения свойства KiCad «{name}» — «{values[key]}» и «{value}»")
        values[key] = value
    return values


def collect(root):
    seen, units, parts = set(), set(), {}
    base = root.resolve().parent

    def visit(path):
        path = path.resolve()
        if path in seen or not path.is_relative_to(base):
            raise ValueError(f"Повторный лист или путь вне проекта: {path}. Нужен экспорт из KiCad.")
        seen.add(path)
        doc = parse(path)
        for sym in children(doc, "symbol"):
            p = props(sym)
            ref = p.get("reference", "")
            if ref.startswith("#"):
                continue
            if not re.fullmatch(r"[A-Za-z]+\d+", ref):
                raise ValueError(f"{path.name}: проверь позицию {ref!r}")
            unit = field(sym, "unit", "1")
            for inst in children(sym, "instances"):
                for project in children(inst, "project"):
                    for branch in children(project, "path"):
                        if field(branch, "reference", ref) != ref or field(branch, "unit", unit) != unit:
                            raise ValueError(f"{ref}: неоднозначная аннотация экземпляров")
            if (ref, unit) in units:
                raise ValueError(f"{ref}.{unit}: дубль")
            units.add((ref, unit))
            row = (p.get("value", ""), p.get("mpn", ""), p.get("footprint", ""),
                   field(sym, "in_bom", "?"), field(sym, "dnp", "?"), field(sym, "lib_id"))
            item, sheets = parts.setdefault(ref, (row, set()))
            if row != item or not row[0]:
                raise ValueError(f"{ref}: разные секции или нет значения")
            sheets.add(str(path.relative_to(base)))
        for sheet in children(doc, "sheet"):
            visit(path.parent / props(sheet)["sheetfile"])
    visit(root)
    if not parts:
        raise ValueError("Нет позиций")
    return parts, seen


def order(ref):
    prefix, number = re.fullmatch(r"([A-Za-z]+)(\d+)", ref).groups()
    return prefix, int(number), ref


def check_bom(parts, source):
    bom = {}
    with source.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            refs = [x.strip() for x in row["Reference"].split(",")]
            if len(refs) != int(row["Quantity"]):
                raise ValueError(f"{refs}: количество")
            for ref in refs:
                if not ref or ref in bom:
                    raise ValueError(f"{ref}: пустая или повторная позиция BOM")
                bom[ref] = row
    expected = {r for r in parts if parts[r][0][3] == "yes"}
    errors = []
    for ref in sorted(expected | set(bom)):
        if ref not in expected or ref not in bom:
            errors.append(f"{ref}: только в {'BOM' if ref in bom else 'схеме (in_bom yes)'}")
            continue
        for key, i in [("Value", 0), ("MPN", 1), ("Footprint", 2)]:
            if key in bom[ref] and bom[ref][key] != parts[ref][0][i]:
                errors.append(f"{ref}: {key} {bom[ref][key]!r} / {parts[ref][0][i]!r}")
    return errors


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--bom", type=Path)
    args = cli.parse_args()
    parts, sheets = collect(args.root)
    errors = check_bom(parts, args.bom) if args.bom else []
    with args.out.open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["Reference", "Value", "MPN", "Footprint", "in_bom", "DNP", "Library", "Sheets"])
        for ref in sorted(parts, key=order):
            row, files = parts[ref]
            writer.writerow([ref, *row, " | ".join(sorted(files))])
    print(f"Листов {len(sheets)}, позиций {len(parts)}, различий с BOM {len(errors) if args.bom else '—'}")
    if errors:
        raise SystemExit("\n".join(errors))
