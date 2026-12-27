"""Новый набор исходников для той же схемы с другим обозначением."""
import argparse
import csv
import json
from pathlib import Path
import shutil
import tempfile
import xml.etree.ElementTree as ET

from bundle import audit, list_settings, read_settings
from circuit import Circuit
from connectivity import layout
import stamp


def _frame(fmt, cfg, organization):
    drawing = Circuit(fmt)
    drawing.frame(cfg["code"], cfg["name"], 1, 1, cfg.get("version") or None,
                  organization=organization)
    return ET.fromstring("".join(drawing.data)+"</svg>")[0]


def _signature(node):
    """Match the stock Circuit template, ignoring indentation and attribute order."""
    return (node.tag, node.attrib, (node.text or "").strip(), (node.tail or "").strip(),
            [_signature(child) for child in node])


def _change_frame(svg, old, new):
    doc = ET.parse(svg)
    root = doc.getroot()
    fmt = {"0 0 210 297":"A4", "0 0 420 297":"A3", "0 0 594 420":"A2"}.get(root.get("viewBox"))
    frames = root.findall("{*}g[@id='frame']")
    if not fmt or len(frames) != 1:
        raise ValueError("Нужна стандартная рамка Circuit формата А4, А3 или А2")
    frame = frames[0]
    x, y = Circuit(fmt).w-190, Circuit(fmt).h-60
    # Some earlier templates put the organization just after the frame group.
    old_org = old.get("organization", "")
    inside = set(frame.iter())
    standalone = None
    for node in root.iter(stamp.SVG+"text"):
        if node in inside:
            continue
        tx, ty = float(node.get("x")), float(node.get("y"))
        if x+17 <= tx <= x+65 and y+25 <= ty <= y+55:
            raise ValueError("Уже заполнены фамилии, подписи или даты на Э3")
        if x+135 < tx < x+185 and y+40 < ty < y+55:
            if not old_org or standalone is not None or node not in root or len(node) or node.text != old_org:
                raise ValueError("Неоднозначная запись организации на Э3")
            standalone = node
    expected = _frame(fmt, old, old_org if standalone is None else None)
    if _signature(frame) != _signature(expected):
        raise ValueError("Рамка отличается от чистого образца Circuit с данными project.json")
    if standalone is not None:
        root.remove(standalone)
    root[list(root).index(frame)] = _frame(fmt, new, new.get("organization"))
    ET.register_namespace("", stamp.SVG[1:-1])
    doc.write(svg, encoding="utf-8")


def _settings(old, fields):
    if not isinstance(fields, dict) or set(fields)-{"code","version","pe3_code","pe3_version","organization","stamp"}:
        raise ValueError("Допустимы только code, version, pe3_code, pe3_version, organization, stamp")
    if "code" not in fields:
        raise ValueError("Задай полное обозначение code с кодом Э3")
    if stamp.validate(old.get("stamp")):
        raise ValueError("В исходнике уже есть реквизиты stamp. Используй чистый образец")
    if "version" in fields and (not old.get("version") or not isinstance(fields["version"], str)
                                or not fields["version"].isprintable() or not fields["version"].strip()):
        raise ValueError("Можно только заменить заполненную версию в графе 35")
    cfg = dict(old, **fields)
    if cfg["code"] != old["code"] and "pe3_code" in old and "pe3_code" not in fields:
        raise ValueError("При смене обозначения Э3 подтверди или замени прежнее pe3_code")
    pe_cfg = list_settings(cfg)
    if ("pe3_version" in old and "pe3_version" not in fields
            and pe_cfg["pe3_code"] != list_settings(old)["pe3_code"]):
        raise ValueError("При смене обозначения ПЭ3 подтверди или замени прежнюю pe3_version")
    if "stamp" in cfg:
        cfg["stamp"] = stamp.validate(cfg["stamp"])
    cfg["organization"] = stamp.clean_organization(cfg.get("organization", ""))
    return cfg


def build(project, fields_path, destination, *, font=None):
    project, fields_path, destination = map(Path, (project, fields_path, destination))
    if destination.exists() or destination.is_symlink() or project.resolve() in destination.resolve().parents:
        raise ValueError("Выбери новый каталог вне исходного проекта")
    old = read_settings(project/"project.json")
    cfg = _settings(old, read_settings(fields_path))
    destination.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp)/"source"
        stage.mkdir()
        for name in ("E3.svg", "pins.csv", "PE3.csv", "native.json", "grounds.csv"):
            if name not in ("native.json", "grounds.csv") or (project/name).exists() or (project/name).is_symlink():
                shutil.copyfile(project/name, stage/name)
        svg = stage/"E3.svg"
        before = layout(svg)
        _change_frame(svg, old, cfg)
        if before != layout(svg):
            raise ValueError("Изменилась геометрия электрических связей")
        from grounds import assess
        _, pins = audit(svg, stage/"PE3.csv", stage/"pins.csv")
        assess(stage, pins)
        if cfg.get("stamp"):
            proof = Path(tmp)/"proof.svg"
            shutil.copyfile(svg, proof)
            stamp.apply_svg(proof, cfg["stamp"], cfg["organization"], font_path=font)
        (stage/"project.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
        stage.rename(destination)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("fields", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--font", type=Path, help="TTF для проверки размеров полей stamp перед печатью")
    args = cli.parse_args()
    try:
        build(args.project, args.fields, args.out, font=args.font)
    except (ValueError, KeyError, TypeError, ET.ParseError, OSError, csv.Error) as err:
        cli.error(str(err))
    print("Сохранена копия исходников.", args.out)
