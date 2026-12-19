"""Generate a draft element list from inventory.csv and an optional approved mapping."""
import csv
import argparse
import re
from pathlib import Path
from inventory import order


def load(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def transform(rows, mapping):
    assigned, used, result = {}, set(), []
    for row in mapping:
        ref, target = row["Reference"].strip(), row["ESKD"].strip()
        if not ref or ref in assigned or not re.fullmatch(r"[A-Z]+[1-9][0-9]*", target):
            raise ValueError(f"Недопустимое соответствие {ref} → {target}")
        assigned[ref] = target
    for row in rows:
        ref = row["Reference"]
        target = assigned.pop(ref, ref)
        if target in used:
            raise ValueError(f"Повтор позиции {target}")
        used.add(target)
        notes = []
        if target != ref:
            notes.append(f"Исх. {ref}")
        if row["in_bom"] != "yes":
            notes.append("Проверить включение")
        if row["DNP"] != "no":
            notes.append("Не устанавливать" if row["DNP"] == "yes" else "Монтаж уточнить")
        if not row["MPN"]:
            notes.append("Уточнить тип")
        value = row["Value"]
        name = " ".join(dict.fromkeys(filter(None, (row["MPN"], value))))
        result.append((target, name, 1, ", ".join(notes)))
    if assigned:
        raise ValueError(f"Лишние исходные позиции {sorted(assigned)}")
    if len({r["Reference"] for r in rows}) != len(rows) or not result:
        raise ValueError("Повтор исходной позиции или пустой состав")
    return sorted(result, key=lambda row: order(row[0]))


def grouped_rows(rows):
    previous = None
    for row in rows:
        prefix = order(row[0])[0]
        if previous is not None and prefix != previous:
            yield ("", "", "", "")
        yield row
        previous = prefix


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("inventory", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--mapping", type=Path)
    args = cli.parse_args()
    result = transform(load(args.inventory), load(args.mapping) if args.mapping else [])
    with args.out.open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["Поз. обозначение", "Наименование", "Кол.", "Примечание"])
        writer.writerows(grouped_rows(result))
    print(f"Черновик, позиций {len(result)}. Проверь коды, типы, исполнения и применимость.")
