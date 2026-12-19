"""Compare KiCad XML exports conservatively. Order and net codes are irrelevant."""
import argparse
import xml.etree.ElementTree as ET


def snapshot(path):
    doc = ET.parse(path).getroot()
    parts, nets = {}, {}
    if doc.tag != "export":
        raise ValueError(f"{path}: нужен экспорт kicadxml")
    for comp in doc.findall("./components/comp"):
        ref = comp.attrib["ref"]
        if not ref or ref in parts:
            raise ValueError(f"{path}: повтор или пустая позиция {ref}")
        lib = comp.find("libsource")
        parts[ref] = (
            comp.findtext("value"), comp.findtext("footprint"),
            None if lib is None else (lib.get("lib"), lib.get("part")),
            tuple(sorted(x.get("name") for x in comp.findall("property")
                         if x.get("name") in {"dnp", "exclude_from_bom", "exclude_from_board"}))
        )
    seen = set()
    for net in doc.findall("./nets/net"):
        name = net.attrib["name"]
        if not name or name in seen:
            raise ValueError(f"{path}: пустое или неоднозначное имя цепи {name}")
        seen.add(name)
        for node in net.findall("node"):
            ref, pin = node.attrib["ref"], node.attrib["pin"]
            key = (ref, pin)
            if ref not in parts or not pin or key in nets:
                raise ValueError(f"{path}: неизвестная позиция или неоднозначный вывод {key}")
            nets[key] = (name, node.get("pinfunction"), node.get("pintype"))
    if not parts or not nets:
        raise ValueError(f"{path}: нет элементов или цепей")
    return parts, nets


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
    base = snapshot(args.before)
    diff = list(compare(base, snapshot(args.after)))
    print(f"Исходно {len(base[0])} позиций, {len(base[1])} выводов в цепях. Отличий {len(diff)}")
    if diff:
        raise SystemExit("\n".join(diff))
