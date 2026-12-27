"""Compare KiCad XML exports conservatively. Order and net codes are irrelevant."""
import argparse
import xml.etree.ElementTree as ET

from compare_xml import read_export


def snapshot(path, *, allow_minimal=True):
    """Keep exact net names. Only the contact-table API accepts reduced XML."""
    data = read_export(path, allow_minimal=allow_minimal)
    nets = {key: (name, *data.pins[key]) for group, name in data.groups.items() for key in group}
    return data.parts, nets


def compare(before, after):
    for category, a, b in zip(("Элемент", "Вывод"), before, after):
        for key in sorted(a.keys() | b.keys()):
            if a.get(key) != b.get(key):
                yield f"{category} {key}: {a.get(key)} → {b.get(key)}"


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("before")
    cli.add_argument("after")
    args = cli.parse_args()
    try:
        base = snapshot(args.before, allow_minimal=False)
        diff = list(compare(base, snapshot(args.after, allow_minimal=False)))
    except (ValueError, ET.ParseError, OSError) as exc:
        cli.error(str(exc))
    print(f"Исходно {len(base[0])} позиций, {len(base[1])} выводов в цепях. Отличий {len(diff)}")
    if diff:
        raise SystemExit("\n".join(diff))
