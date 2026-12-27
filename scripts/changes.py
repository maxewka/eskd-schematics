"""Сравнить состав, обозначения и электрические связи двух комплектов release.py."""
import argparse
import csv
from collections import defaultdict
import json
from pathlib import Path
import re
import sys
import tempfile
import xml.etree.ElementTree as ET

import release
from bundle import list_settings, read_settings
from connectivity import _coordinates, add


def _records(path, fields, *, extra=False, listing=False):
    """Проверить шапку до создания словаря, чтобы повтор графы не затёр значение."""
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = next(reader, [])
        keys = [field.strip().casefold() for field in header]
        allowed = set(fields) | ({"Зона"} if listing else set())
        if ("" in keys or len(set(keys)) != len(keys) or not set(fields).issubset(header)
                or (not extra and set(header) - allowed)):
            raise ValueError(f"{path.name}. Проверь заголовок и повторы граф")
        for cells in reader:
            if not cells or (listing and not any(s.strip() for s in cells)):
                continue
            if len(cells) != len(header):
                raise ValueError(f"{path.name}, строка {reader.line_num}. Число граф не совпадает с шапкой")
            yield dict(zip(header, (s.strip() for s in cells)))


def _contacts(folder):
    labels, pins, source = {}, {}, {}
    fields = ("Reference", "Pin", "Net")
    for row in _records(folder / "connections.csv", (*fields, "ESKD")):
        ref, label = row["Reference"], row["ESKD"]
        if not label or labels.setdefault(ref, label) != label:
            raise ValueError(f"{ref}. Проверь соответствие позиций")
        add(pins, ref, row["Pin"], row["Net"])
    # В исходной ведомости могут быть дополнительные графы экспортёра.
    for row in _records(folder / "source/pins.csv", fields, extra=True):
        add(source, row["Reference"], row["Pin"], row["Net"])
    if not pins or pins != source:
        raise ValueError("Разные контакты или имена цепей в connections.csv и pins.csv")
    return labels, pins


def _documents(cfg):
    """Resolve defaults just like release.py and keep only the four public fields."""
    listing = list_settings(cfg)
    return dict(code=cfg["code"], version=cfg.get("version", ""),
                pe3_code=listing["pe3_code"], pe3_version=listing["version"])


def snapshot(folder):
    release.verify_release(folder)
    source = folder / "source"
    doc = _documents(read_settings(source / "project.json"))
    labels, pins = _contacts(folder)
    pin_numbers = defaultdict(set)
    for ref, number in pins:
        pin_numbers[ref].add(number)

    originals = {label: ref for ref, label in labels.items()}
    if len(originals) != len(labels):
        raise ValueError("Одна позиция Э3 относится к разным исходным позициям")
    ratings = {}
    for el in ET.parse(source / "E3.svg").iter():
        if el.get("data-eskd") == "part":
            ref = el.attrib["data-ref"]
            if ref in ratings or labels.get(ref) != el.get("data-position", ref):
                raise ValueError(f"{ref}. Сверь обозначения в Э3 и connections.csv")
            try:
                numbers = set(_coordinates(el.get("data-pins", "")))
            except (TypeError, ValueError, OverflowError) as error:
                raise ValueError(f"{ref}. Проверь номера и координаты в data-pins на Э3") from error
            if numbers != pin_numbers[ref]:
                raise ValueError(f"{ref}. Номера выводов в data-pins расходятся с connections.csv")
            ratings[ref] = el.get("data-value", "")
    if ratings.keys() != labels.keys():
        raise ValueError("Разный состав в Э3 и connections.csv")
    parts = {}
    fields = ("Поз. обозначение", "Наименование", "Кол.", "Примечание")
    for row in _records(source / "PE3.csv", fields, listing=True):
        pos = row["Поз. обозначение"]
        ref = originals.get(pos.removesuffix("*"))
        if not ref or ref in parts or not re.fullmatch(r"[A-Z]+[1-9][0-9]*[*]?", pos):
            raise ValueError(f"Проверь позицию {pos} в ПЭ3")
        if row["Кол."] != "1":
            raise ValueError(f"{pos}. В исходном ПЭ3 нужна одна позиция с количеством 1")
        name, note = row["Наименование"], row["Примечание"]
        if not (name or note) or (pos.endswith("*") and not note) or ("Зона" in row and not row["Зона"]):
            raise ValueError(f"{pos}. Проверь наименование, примечание и зону в ПЭ3")
        parts[ref] = dict(rating=ratings[ref], name=name, qty=1, note=note,
                          zone=row.get("Зона", ""), adjustable=pos.endswith("*"))
    if parts.keys() != labels.keys():
        raise ValueError("Разный состав в ПЭ3 и connections.csv")
    return doc, labels, parts, pins


def _groups(pins):
    nets = defaultdict(set)
    for pin, net in pins.items():
        nets[net].add(pin)
    return {tuple(sorted(group)): name for name, group in nets.items()}


def _diff(left, right, keys):
    return [dict(ref=k, before=left.get(k), after=right.get(k))
            for k in sorted(keys) if left.get(k) != right.get(k)]


def compare(before, after):
    a, left, old, pins = snapshot(before)
    b, right, new, updated = snapshot(after)
    g, h = _groups(pins), _groups(updated)

    def removed(source, other):
        return [dict(net=source[k], pins=k) for k in sorted(source.keys() - other.keys())]

    return dict(before=a, after=b, positions=_diff(left, right, left.keys() | right.keys()),
                parts=_diff(old, new, old.keys() | new.keys()),
                removed_pins=sorted(pins.keys() - updated.keys()),
                added_pins=sorted(updated.keys() - pins.keys()),
                renamed_nets=[dict(before=g[k], after=h[k], pins=k)
                              for k in sorted(g.keys() & h.keys()) if g[k] != h[k]],
                removed_groups=removed(g, h), added_groups=removed(h, g),
                topology_changed=g.keys() != h.keys())


def markdown(report):
    """Indent variable text as literal Markdown so user-supplied values stay data."""
    def value(v):
        if v is None:
            return "—"
        text = str(v)
        # Keep line breaks and non-breaking spaces distinguishable on one line.
        return text if text and text.isprintable() else repr(text)

    def contacts(items):
        return ", ".join(f"{value(ref)}.{value(n)}" for ref,n in items)

    lines = ["# Сравнение комплектов Э3 и ПЭ3", ""]
    # Older saved reports contain only the E3 fields.
    docs = (("Ранее", _documents(report["before"])), ("Теперь", _documents(report["after"])))
    for form, code, version in (("Э3", "code", "version"), ("ПЭ3", "pe3_code", "pe3_version")):
        for title, doc in docs:
            lines.append(f'    {form:3}  {title:6}  {value(doc[code])}  Версия {value(doc[version] or "—")}')
    lines += ["", "Группы связанных выводов " + ("изменились." if report["topology_changed"]
                                               else "совпадают."), "",
              "Сверь исходные позиции. При перенумерации в САПР соответствие деталей может измениться."]

    def section(title, rows):
        lines.extend(["", f"## {title} ({len(rows)})", ""])
        lines.extend("    " + item for item in rows)

    section("Позиции на Э3", [f'{value(v["ref"])}   {value(v["before"])} → {value(v["after"])}'
                              for v in report["positions"]])
    fields = dict(rating="Номинал на Э3", name="Наименование", qty="Количество",
                  note="Примечание", zone="Зона", adjustable="Подбор")
    lines += ["", f"## Номиналы Э3 и строки ПЭ3 ({len(report['parts'])})"]
    for item in report["parts"]:
        a, b = item["before"] or {}, item["after"] or {}
        lines += ["", "    " + value(item["ref"])]
        for field, title in fields.items():
            x, y = a.get(field), b.get(field)
            if x != y and (x or y):
                if field == "adjustable":
                    x, y = (None if flag is None else "да" if flag else "нет" for flag in (x, y))
                lines.append(f"      {title}  {value(x)} → {value(y)}")
    for prefix,title in (("removed","Убраны"), ("added","Добавлены")):
        section(title+" выводы", [contacts([pin]) for pin in report[prefix+"_pins"]])
    section("Переименованы цепи с тем же составом",
            [f'{value(s["before"])} → {value(s["after"])}   {contacts(s["pins"])}'
             for s in report["renamed_nets"]])
    for key,title in (("removed_groups","Прежние группы выводов"), ("added_groups","Новые группы выводов")):
        section(title, [f'{value(s["net"])}   {contacts(s["pins"])}' for s in report[key]])
    return "\n".join(lines)+"\n"


def build(before, after, out):
    if out.exists() or out.is_symlink() or any(
            root.resolve() in out.resolve().parents for root in (before, after)):
        raise ValueError("Выбери новый каталог вне обоих комплектов")
    report = compare(before, after)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "report"
        stage.mkdir()
        (stage/"changes.md").write_text(markdown(report), encoding="utf-8")
        (stage/"changes.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n",
                                          encoding="utf-8")
        stage.rename(out)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    try:
        build(args.before, args.after, args.out)
    except (OSError, ValueError, TypeError, KeyError, ET.ParseError, csv.Error) as err:
        sys.exit(f"Сравнение остановлено. {err}")
    print("Сравнение сохранено в", args.out)
