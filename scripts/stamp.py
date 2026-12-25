"""Имена исполнителей для графы 11 и вторая строка графы 9. Подписи не создаются."""
import json
from pathlib import Path
import xml.etree.ElementTree as ET

ROLE_KEYS = ("developer", "checker", "tech_control", "norm_control", "approver")
SVG = "{http://www.w3.org/2000/svg}"


def _text(value, key):
    if not isinstance(value, str) or not value.isprintable():
        raise ValueError(f"{key} — одна строка без управляющих символов")
    return " ".join(value.split())


def clean_organization(organization):
    return _text(organization, "organization")


def validate(stamp):
    """Проверить структуру до вёрстки. Габариты проверяются с выбранным шрифтом."""
    if stamp is None:
        return {}
    if not isinstance(stamp, dict):
        raise ValueError("Поле stamp должно быть объектом JSON")
    fields = {}
    for key, value in stamp.items():
        if key not in (*ROLE_KEYS, "group"):
            raise ValueError(f"Неизвестная графа stamp.{key}")
        value = _text(value, f"stamp.{key}")
        if value:
            fields[key] = value
    return fields


def load(path):
    if path is None:
        return {}
    return validate(json.loads(Path(path).read_text(encoding="utf-8-sig")))


def roles(fields):
    """У формы 2 третья строка свободная. Добавлять роль только при явном запросе."""
    labels = ("Разраб.", "Пров.", "Т. контр." if "tech_control" in fields else "", "Н. контр.", "Утв.")
    return [(label, fields.get(key, "")) for label, key in zip(labels, ROLE_KEYS)]


def organization_lines(organization, fields):
    return [s for s in (clean_organization(organization), fields.get("group")) if s]


def _size(font, text, heights, width, room):
    """SVG центрирует по ширине набора, с запасом на выносы наклонных глифов."""
    for h in heights:
        a, b, c, d = font.bounds(text, h)
        half = sum(font.glyph[ch][0] for ch in text) * h / (2 * font.cap)
        if max(half-a, c-half) <= width/2 and max(d-.49*h, .49*h-b) <= room/2:
            return h
    raise ValueError(f"Текст {text!r} не помещается в графу Э3, сократи запись")


def apply_svg(svg_path, stamp, organization="", *, font_path=None):
    """Заполнить свободные поля в рабочей копии однолистовой Э3 Circuit перед сменой шрифта."""
    fields = validate(stamp)
    if not fields:
        return
    from circuit import Circuit
    from pe3pdf import Lettering

    org = clean_organization(organization)
    path = Path(svg_path)
    root = ET.parse(path, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))).getroot()
    frames = root.findall(f"{SVG}g[@id='frame']")
    paper = {"0 0 210 297": "A4", "0 0 420 297": "A3", "0 0 594 420": "A2"}.get(root.get("viewBox"))
    if not paper or len(frames) != 1 or frames[0].get("transform"):
        raise ValueError("Нужна одна стандартная рамка Circuit с id=frame")
    frame = frames[0]
    drawing = Circuit(paper)
    x, y = drawing.w-190, drawing.h-60
    if not any(tuple(float(r.get(k, -1)) for k in ("x", "y", "width", "height"))
               == (x, y, 185, 55) for r in frame.findall(SVG+"rect")):
        raise ValueError("В рамке Э3 не найдена форма 1 размером 185 × 55 мм")
    if frame.get("data-stamped"):
        raise ValueError("Основная надпись уже заполнена, используй исходный SVG")

    # Эталон RLC размещает название организации сразу после группы frame.
    # Можно перенести его внутрь, только если исходная надпись совпадает с заданной.
    old_org = None
    for node in root.iter(SVG+"text"):
        content = " ".join("".join(node.itertext()).split())
        if not content:
            continue
        tx, ty = float(node.get("x")), float(node.get("y"))
        if x+17 < tx < x+40 and y+25 < ty < y+55:
            raise ValueError("Графа 11 Э3 уже заполнена, проверь исходный SVG")
        if x+135 < tx < x+185 and y+40 < ty < y+55:
            if old_org is not None or content != org or len(node) or (node not in frame and node not in root):
                raise ValueError("Проверь имеющуюся запись в графе 9 Э3 и поле organization")
            old_org = node
    if old_org is not None:
        (frame if old_org in frame else root).remove(old_org)

    font = Lettering(font_path)
    for key, row in zip(ROLE_KEYS, (0, 1, 2, 4, 5)):
        if key in fields:
            value = fields[key]
            h = _size(font, value, (2.5,), 22, 4.1)
            drawing.label(x+28.5, y+27.5+5*row, value, h)
    lines = organization_lines(org, fields)
    for text, offset in zip(lines, (43.75, 51.25) if len(lines) == 2 else (47.5,)):
        h = _size(font, text, (3.5, 2.5), 46, 6.5)
        drawing.label(x+160, y+offset, text, h)
    for label in drawing.data[1:]:
        frame.append(ET.fromstring(label))
    frame.set("data-stamped", "1")
    ET.register_namespace("", SVG[1:-1])
    path.write_bytes(ET.tostring(root, encoding="utf-8"))
