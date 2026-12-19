"""Сборка многостраничной Э3 из размеченных SVG и общего ПЭ3."""
import argparse
from collections import defaultdict
from dataclasses import dataclass
from html import escape
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

from connectivity import layout, read_pins, trace, verify
from pe3pdf import generate, read_items


@dataclass(frozen=True)
class Port:
    key: str
    net: str
    page: int
    to: int
    zone: str
    target_zone: str
    xy: tuple

    @property
    def caption(self):
        zone = ", " + self.target_zone if self.target_zone else ""
        return f"{self.net} ({self.to}{zone})"


def port(sheet, key, net, to, x, y, side, zone="", target_zone=""):
    """Add an intersheet endpoint. The wire must reach (x,y) exactly."""
    if side not in ("left", "right"):
        raise ValueError("Для перехода задай left или right")
    text = Port(key, net, 0, to, zone, target_zone, (x, y)).caption
    pins = escape(json.dumps({"1": [x, y]}, separators=(",", ":")))
    sheet.data.append(f'<g data-eskd="part" data-ref="@{escape(key)}" data-pins="{pins}" '
                      f'data-net="{escape(net)}" data-to="{int(to)}" data-zone="{escape(zone)}" '
                      f'data-target-zone="{escape(target_zone)}">')
    sheet.label(x, y-5, text, anchor="end" if side == "right" else "start")
    sheet.data.append("</g>")


def _texts(node):
    return ["".join(el.itertext()).strip() for el in node.iter() if el.tag.endswith("}text")]


def _endpoint(obj, page, contacts):
    ref = obj.attrib["data-ref"]
    if not re.fullmatch(r"@[A-Za-z0-9._-]+", ref) or set(json.loads(obj.attrib["data-pins"])) != {"1"}:
        raise ValueError(f"{ref} требует код @ID и один контакт 1")
    p = Port(ref[1:], obj.attrib["data-net"], page, int(obj.attrib["data-to"]),
             obj.get("data-zone", ""), obj.get("data-target-zone", ""), contacts[ref, "1"])
    if not p.net.strip() or p.net.strip() != p.net or p.to == page:
        raise ValueError(f"{ref} требует имя цепи и адрес другого листа")
    if any(zone and not re.fullmatch(r"[A-Za-zА-Яа-яЁё0-9]+", zone)
           for zone in (p.zone, p.target_zone)):
        raise ValueError(f"{ref} требует буквенно-цифровые обозначения зон")
    if _texts(obj) != [p.caption]:
        raise ValueError(f"{ref} должна быть видна надпись «{p.caption}»")
    return p


def _check_arrows(root, page):
    # This profile has no intrasheet breaks. Native SVG markers on wires or
    # their groups are disallowed. Freehand artwork still needs visual review.
    def walk(el, marked=False):
        for key, value in el.attrib.items():
            if key.startswith("marker") and value != "none":
                marked = True
            if key == "style" and re.search(r"marker(?:-start|-mid|-end)?\s*:\s*url", value):
                marked = True
        if marked and el.get("data-eskd") == "wire":
            raise ValueError(f"Лист {page}. У межлистовых переходов не должно быть стрелок")
        for child in el:
            walk(child, marked)
    walk(root)


def _read_sheet(path, page, seen, links, physical, endpoints, items):
    geometry = layout(path)
    contacts = geometry[2]
    local = trace(*geometry)
    root = ET.parse(path).getroot()
    _check_arrows(root, page)
    labels = set(_texts(root))
    refs, values = {}, {}
    for obj in root.iter():
        if obj.get("data-eskd") != "part":
            continue
        ref = obj.attrib["data-ref"]
        if ref.startswith("@"):
            p = _endpoint(obj, page, contacts)
            links[p.key].append(p)
            endpoints[p] = (page, local[ref, "1"])
        else:
            pos = obj.get("data-position", ref)
            if ref in seen or pos in seen.values():
                raise ValueError(f"Лист {page}. Повтор позиции {ref} / {pos}")
            if pos not in items:
                raise ValueError(f"Лист {page}. В ПЭ3 нет позиции {pos}")
            item = items[pos]
            if item.label not in labels:
                raise ValueError(f"Лист {page}. Проверь видимую позицию {item.label}")
            if "data-value" in obj.attrib:
                rating = " ".join(obj.get("data-value").split())
                if not rating or rating not in (" ".join(t.split()) for t in _texts(obj)):
                    raise ValueError(f"{pos}. Проверь надпись номинала в группе УГО")
                if not re.search(r"(?<![\w.,])"+re.escape(rating)+r"(?!\w)", " ".join(item.name.split())):
                    raise ValueError(f"{pos}. Номинал «{rating}» отсутствует в ПЭ3")
                values[pos] = rating
            if not any(key[0] == ref for key in contacts):
                raise ValueError(f"Нет выводов {ref}")
            refs[ref] = seen[ref] = pos
    for key, cluster in local.items():
        if key[0] in refs:
            physical[key] = (page, cluster)
    return refs, values


def _join(links, endpoints, physical, expected):
    # Local cluster identities can coincide numerically on unrelated sheets.
    # Only reciprocal endpoint pairs create edges between local clusters.
    adj = defaultdict(set)
    if not links:
        raise ValueError("Нет межлистовых переходов")
    for key, pair in links.items():
        if len(pair) != 2:
            raise ValueError(f"@{key} требует ровно два конца, найдено {len(pair)}")
        p, q = pair
        if (p.page, p.to, p.zone, p.target_zone, p.net) != (q.to, q.page, q.target_zone, q.zone, q.net):
            raise ValueError(f"@{key}. Не совпадают встречные адреса, зоны или имена цепей")
        a, b = endpoints[p], endpoints[q]
        adj[a].add(b)
        adj[b].add(a)
    merged = {}
    for origin in adj:
        todo = [origin]
        while todo:
            here = todo.pop()
            if here not in merged:
                merged[here] = origin
                todo.extend(adj[here])
    drawn = {k: merged.get(v, v) for k, v in physical.items()}
    verify(expected, drawn)
    names = {cluster: expected[k] for k, cluster in drawn.items()}
    for p, local in endpoints.items():
        actual = names.get(merged[local])
        if actual != p.net:
            raise ValueError(f"Лист {p.page}, @{p.key}. Подпись «{p.net}», по эталону «{actual or 'нет выводов'}»")


def check(folder, reference=None):
    """Validate all physical pins, endpoint pairs, references and the common list."""
    meta = json.loads((folder / "project.json").read_text(encoding="utf-8-sig"))
    pages = meta["sheets"]
    code = meta["code"]
    if not (isinstance(pages, list) and 2 <= len(pages) <= 999 and code[:-2].strip()
            and code.endswith("Э3") and not code.endswith("ПЭ3")):
        raise ValueError("Нужны от 2 до 999 листов одной Э3")
    meta.setdefault("pe3_version", meta["version"])
    if not meta["name"].strip() or any(not 1 <= len(meta[k].strip()) <= 3 for k in ("version", "pe3_version")):
        raise ValueError("Нужны наименование и версия электронного документа")
    items = {item.prefix + str(item.start): item for item in read_items(folder / "PE3.csv")}
    expected = read_pins(reference or folder / "pins.csv")
    seen, physical, endpoints, links = {}, {}, {}, defaultdict(list)
    for i, page in enumerate(pages, 1):
        path = (folder / page["svg"]).resolve()
        if path.suffix.lower() != ".svg" or not path.is_relative_to(folder.resolve()):
            raise ValueError("SVG должен находиться в каталоге проекта")
        if not page["name"].strip():
            raise ValueError(f"Лист {i}. Задай название закладки")
        page["refs"], page["values"] = _read_sheet(path, i, seen, links, physical, endpoints, items)
        page["transitions"] = [vars(p) | {"caption": p.caption} for p in endpoints if p.page == i]
    _join(links, endpoints, physical, expected)
    if set(items) != set(seen.values()):
        raise ValueError(f"Позиции Э3 и ПЭ3 различаются {sorted(set(items) ^ set(seen.values()))}")
    meta["zones"] = any(item.zone for item in items.values())
    if any(bool(p.zone) != meta["zones"] for p in endpoints):
        raise ValueError("Проверь зоны на переходах и графу «Зона» перечня")
    meta["values_checked"] = sum(len(page["values"]) for page in pages)
    meta["counts"] = dict(parts=len(seen), pins=len(expected), nets=len(set(expected.values())),
                          transitions=len(links), sheets=len(pages))
    return meta


def _bookmarks(doc, pages):
    import fitz
    doc.set_toc([[1, f"{i}. {item['name']}", i] for i, item in enumerate(pages, 1)])
    for i, item in enumerate(pages):
        page = doc[i]
        for p in item["transitions"]:
            x, y = p["xy"]
            scale = 72/25.4
            hits = [r for r in page.search_for(p["caption"])
                    if min(abs(r.x0/scale-x), abs(r.x1/scale-x)) < 3
                    and abs((r.y0+r.y1)/scale/2-y) < 10]
            if len(hits) != 1:
                raise ValueError(f"Лист {i+1}. Проверь печать адреса {p['caption']} вблизи {x}, {y}")
            page.insert_link({"kind": fitz.LINK_GOTO, "from": hits[0],
                              "page": p["to"]-1, "to": fitz.Point(0, 0)})


def _audit_pdf(file, folder, report):
    import fitz
    from pdfcheck import inspect, check_frame, read_version, MM
    from printcheck import examine
    with fitz.open(file) as doc:
        if len(doc) != len(report["sheets"]):
            raise ValueError("Не совпало число листов Э3")
        for i, page in enumerate(doc, 1):
            item = report["sheets"][i-1]
            first = i == 1
            item["format"], refs, errors = inspect(page)
            errors += check_frame(page, "E3", first, electronic=True)
            item["connectors"] = []
            errors += examine(folder / item["svg"], page, connectors=item["connectors"])
            if read_version(page, "E3", first) != report["version"]:
                errors.append("версия в графе 35")
            if set(item["refs"].values()) - refs:
                errors.append("нет видимой позиции в PDF")
            w, h = page.rect.width*MM, page.rect.height*MM
            words = [((a+c)*MM/2, (b+d)*MM/2, word)
                     for a, b, c, d, word, *_ in page.get_text("words")]

            def field(x, y, width, height, expected):
                # Font metrics may extend past a 5 mm cell. Test the word centres.
                text = " ".join(word for a, b, word in words if x < a < x+width and y < b < y+height)
                if text != expected:
                    errors.append(f"ожидалось «{expected}», прочитано «{text}»")
            field(20, 5, 70, 14, report["code"])
            field(w-125, h-(60 if first else 20), 110 if first else 100, 15, report["code"])
            for pos, value in item["values"].items():
                if not page.search_for(value):
                    errors.append(f"{pos}. Отсутствует надпись «{value}»")
            if first:
                field(w-55, h-25, 20, 5, "Лист 1")
                field(w-35, h-25, 30, 5, f"Листов {len(doc)}")
                field(w-125, h-41, 70, 6, report["name"])
                field(w-125, h-35, 70, 6, "Схема электрическая")
                field(w-125, h-29, 70, 6, "принципиальная")
            else:
                field(w-15, h-15, 10, 10, str(i))
            targets = sorted(p["to"]-1 for p in item["transitions"])
            if sorted(link.get("page", -1) for link in page.get_links()) != targets:
                errors.append("не совпали PDF-ссылки")
            if errors:
                raise ValueError(f"Лист {i}. " + ". ".join(errors))


def _build_list(source, output, report):
    import fitz
    from pdfcheck import inspect, check_frame, read_version
    code = report["code"][:-2]+"ПЭ3"
    pages, qty = generate(source, output, report["name"], code, version=report["pe3_version"],
                          organization=report.get("organization", ""))
    positions = {pos for item in report["sheets"] for pos in item["refs"].values()}
    with fitz.open(output) as doc:
        if len(doc) != pages or qty != len(positions):
            raise ValueError("Проверь число страниц и записей ПЭ3")
        for i, page in enumerate(doc, 1):
            _, refs, errors = inspect(page, "A4")
            errors += check_frame(page, "PE3", i == 1, electronic=True, zones=report["zones"])
            if read_version(page, "PE3", i == 1) != report["pe3_version"]:
                errors.append("версия в графе 35")
            if code not in " ".join(page.get_text().split()):
                errors.append("обозначение документа")
            if errors:
                raise ValueError(f"ПЭ3, лист {i}. " + ". ".join(errors))
            positions -= refs
        if positions:
            raise ValueError(f"При печати ПЭ3 потеряны позиции {sorted(positions)}")
    report["pages_PE3"] = pages


def build(folder, destination, reference=None):
    """Publish only after a successful PDF round trip. Never replace user files."""
    import fitz
    if destination.exists():
        raise FileExistsError(f"Уже существует {destination}")
    report = check(folder, reference)
    destination.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        result = Path(tmp) / "ready"
        result.mkdir()
        pdf = result / "E3.pdf"
        with fitz.open() as doc:
            for i, item in enumerate(report["sheets"], 1):
                source = (folder / item["svg"]).resolve()
                output = (Path(tmp) / f"{i}.pdf").resolve()
                subprocess.run(["inkscape", str(source), "--export-area-page", "-o", str(output)],
                               check=True, timeout=120)
                with fitz.open(output) as part:
                    if len(part) != 1:
                        raise ValueError(f"{source} должен содержать один лист")
                    doc.insert_pdf(part)
            _bookmarks(doc, report["sheets"])
            doc.set_metadata({"title": report["name"] + ". " + report["code"]})
            doc.save(pdf, garbage=4, deflate=True)
        _audit_pdf(pdf, folder, report)
        _build_list(folder / "PE3.csv", result / "PE3.pdf", report)
        report["limitations"] = ("Проверена топология размеченных связей. Вручную сверь УГО, "
                                 "распиновку, зоны, номиналы и исходные документы.")
        (result / "checks.json").write_text(json.dumps(report, indent=2, ensure_ascii=False)+"\n",
                                           encoding="utf-8")
        result.rename(destination)
    return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("out", type=Path, nargs="?", help="Новый каталог с PDF и отчётом")
    cli.add_argument("--check-only", action="store_true", help="Проверить исходники без экспорта PDF")
    cli.add_argument("--reference", type=Path, help="Свой CSV, KiCad XML или плата вместо pins.csv")
    args = cli.parse_args()
    if args.check_only == bool(args.out):
        cli.error("Задай либо новый каталог, либо --check-only")
    result = (check(args.project, args.reference) if args.check_only
              else build(args.project, args.out, args.reference))
    print(json.dumps(result["counts"], ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError, ET.ParseError,
            subprocess.SubprocessError) as err:
        sys.exit(f"Проверка многостраничной Э3 не завершена. {err}")
