"""Сборка многостраничной Э3 из размеченных SVG и общего ПЭ3."""
import argparse
from collections import defaultdict
from dataclasses import dataclass
from html import escape
import hashlib
import shutil
import json

import stamp
from readback import add_workbook, check_pdf_stamp
from pathlib import Path
from fontpaths import drawing_font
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


def _endpoint(obj, page, contacts, neighbours):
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
    label = next(el for el in obj.iter() if el.tag.endswith("}text"))
    for el in (obj, label):
        attrs = dict(el.attrib)
        for rule in el.get("style", "").split(";"):
            prop, sep, value = rule.partition(":")
            if sep:
                attrs[prop.strip().lower()] = value.strip().lower().removesuffix("!important").strip()
        if (attrs.get("display") == "none" or attrs.get("visibility") in ("hidden", "collapse")
                or (el is label and attrs.get("fill") in ("none", "transparent", "white", "#fff", "#ffffff"))
                or any(re.fullmatch(r"[+-]?(?:0+\.?0*|\.0+)(?:%|px|mm|pt)?", attrs.get(k, "1"))
                       for k in ("opacity", "fill-opacity", "font-size"))):
            raise ValueError(f"Лист {page}, {ref}. Проверь видимость и стиль надписи «{p.caption}»")
    x, y = p.xy
    other_x, other_y = neighbours[p.xy]
    anchor = "start" if other_x > x else "end"
    transform = label.get("transform", "").strip()
    if (other_y != y or label.get("text-anchor") != anchor
            or not abs(float(label.get("x", "nan")) - x) < 3
            or not 0 < y - float(label.get("y", "nan")) < 10
            or label not in list(obj) or len(label) or "dx" in label.attrib or "dy" in label.attrib
            or (transform and not re.fullmatch(r"rotate\(0(?:\.0+)?(?: [^ ]+ [^ ]+)?\)", transform))):
        raise ValueError(f"Лист {page}, {ref}. Проверь привязку надписи «{p.caption}» к обрыву {p.xy}")
    return p


def _check_arrows(root, page):
    # This profile has no intrasheet breaks. Native SVG markers on wires or
    # their groups are disallowed. Freehand artwork still needs visual review.
    def walk(el, marked=False):
        for key, value in el.attrib.items():
            if key.startswith("marker") and value != "none":
                marked = True
            if key == "style" and re.search(r"marker(?:-start|-mid|-end)?\s*:\s*url", value, re.I):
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
    # trace guarantees a single incident segment at each contact.
    neighbours = {}
    for a, b in geometry[0]:
        neighbours[a], neighbours[b] = b, a
    root = ET.parse(path).getroot()
    _check_arrows(root, page)
    labels = set(_texts(root))
    refs, values = {}, {}
    for obj in root.iter():
        if obj.get("data-eskd") != "part":
            continue
        ref = obj.attrib["data-ref"]
        if ref.startswith("@"):
            p = _endpoint(obj, page, contacts, neighbours)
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


def _sources(folder, reference):
    """Fingerprint only declared inputs and keep the path of any external reference private."""
    from release import digest
    config = folder/"project.json"
    files = {"project.json": digest(config), "PE3.csv": digest(folder/"PE3.csv"),
             "reference": digest(reference or folder/"pins.csv")}
    if (folder/"grounds.csv").exists():
        files["grounds.csv"] = digest(folder/"grounds.csv")
    sheets = json.loads(config.read_text(encoding="utf-8-sig"))["sheets"]
    if not isinstance(sheets, list) or not 2 <= len(sheets) <= 999:
        raise ValueError("Нужны от 2 до 999 листов одной Э3")
    seen = set()
    for i, record in enumerate(sheets, 1):
        rel = Path(record["svg"])
        dest = (folder/rel).resolve()
        if (rel.is_absolute() or ".." in rel.parts or dest.suffix.lower() != ".svg"
                or not dest.is_relative_to(folder.resolve()) or dest in seen):
            raise ValueError(f"Лист {i}. Ожидается отдельный SVG внутри проекта")
        seen.add(dest)
        files[f"sheet_{i}"] = digest(dest)
    return files


def verify_package(folder):
    """Verify an unchanged, flat multi-sheet package using only actual filenames."""
    from release import digest, read_manifest
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError("Нужна папка готовой многостраничной схемы без ссылок")
    actual = {}
    for p in folder.iterdir():
        if p.is_symlink() or not p.is_file():
            raise ValueError(f"Посторонний объект в комплекте. {p.name}")
        if p.name != "manifest.json":
            actual[p.name] = digest(p)
    manifest = read_manifest(folder/"manifest.json")
    if not isinstance(manifest, dict) or manifest.get("format") != "eskd-multisheet/1":
        raise ValueError("Ожидается опись многостраничной Э3")
    expected = manifest.get("files")
    required = {"checks.json", "E3.pdf", "PE3.pdf", "Review.pdf", "PE3.xlsx"}
    if not isinstance(expected, dict) or not required.issubset(expected):
        raise ValueError("Опись комплекта неполна")
    diffs = sorted(name for name in set(actual) | set(expected)
                   if name not in actual or actual[name] != expected.get(name))
    if diffs:
        raise ValueError("Изменены файлы комплекта. " + ", ".join(diffs))
    report = json.loads((folder/"checks.json").read_bytes())
    actual.pop("checks.json")
    if actual != report["sha256"]:
        raise ValueError("Опись и отчёт содержат разные контрольные суммы")
    return len(expected)


def check(folder, reference=None):
    """Validate all physical pins, endpoint pairs, references and the common list."""
    meta = json.loads((folder / "project.json").read_text(encoding="utf-8-sig"))
    if not isinstance(meta,dict):
        raise ValueError("Нужен объект с описанием многостраничной схемы")
    if "print_font" in meta or "print_font_sha256" in meta:
        raise ValueError("Задай шрифт через --font, описание печати сохраняется в checks.json")
    meta["stamp"] = stamp.validate(meta.get("stamp"))
    meta["organization"] = stamp.clean_organization(meta.get("organization", ""))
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
        rel = Path(page["svg"])
        if (rel.is_absolute() or ".." in rel.parts or
                path.suffix.lower() != ".svg" or not path.is_relative_to(folder.resolve())):
            raise ValueError("SVG должен находиться в каталоге проекта")
        if not page["name"].strip():
            raise ValueError(f"Лист {i}. Задай название закладки")
        page["refs"], page["values"] = _read_sheet(path, i, seen, links, physical, endpoints, items)
        page["transitions"] = [vars(p) | {"caption": p.caption} for p in endpoints if p.page == i]
    _join(links, endpoints, physical, expected)
    from grounds import assess
    meta["grounds"] = assess(folder, expected)
    if set(items) != set(seen.values()):
        raise ValueError(f"Позиции Э3 и ПЭ3 различаются {sorted(set(items) ^ set(seen.values()))}")
    meta["zones"] = any(item.zone for item in items.values())
    if any(bool(p.zone) != meta["zones"] for p in endpoints):
        raise ValueError("Проверь зоны на переходах и графу «Зона» перечня")
    meta["values_checked"] = sum(len(page["values"]) for page in pages)
    meta["counts"] = dict(parts=len(seen), pins=len(expected), nets=len(set(expected.values())),
                          transitions=len(links), sheets=len(pages))
    return meta


def _caption_boxes(page, transitions):
    """Match complete printed lines, preserving case and the port location."""
    import fitz
    lines = defaultdict(list)
    for block in page.get_text("dict", flags=0)["blocks"]:
        for line in block.get("lines", []):
            text = "".join(span["text"] for span in line["spans"])
            lines[" ".join(text.split())].append(fitz.Rect(line["bbox"]))
    boxes = []
    scale = 72/25.4
    for p in transitions:
        x, y = p["xy"]
        hits = [r for r in lines[" ".join(p["caption"].split())]
                if min(abs(r.x0/scale-x), abs(r.x1/scale-x)) < 3
                and 0 < y-(r.y0+r.y1)/scale/2 < 10]
        if len(hits) != 1 or any(hits[0].intersects(other) for other, _ in boxes):
            raise ValueError(f"Лист {page.number+1}. Проверь печать адреса {p['caption']} вблизи {x}, {y}")
        boxes.append((hits[0], p["to"]-1))
    return boxes


def _check_links(page, transitions):
    import fitz
    links = page.get_links()
    boxes = _caption_boxes(page, transitions)
    if len(links) != len(boxes):
        raise ValueError(f"Лист {page.number+1}. Не совпало число PDF-ссылок")
    for box, target in boxes:
        matches = [link for link in links if link["kind"] == fitz.LINK_GOTO
                   and link.get("page") == target
                   and all(abs(a-b) < .1 for a, b in zip(link["from"], box))]
        if len(matches) != 1:
            raise ValueError(f"Лист {page.number+1}. Проверь PDF-ссылку на лист {target+1} у {box}")
        links.remove(matches[0])


def _bookmarks(doc, pages):
    import fitz
    doc.set_toc([[1, f"{i}. {item['name']}", i] for i, item in enumerate(pages, 1)])
    for i, item in enumerate(pages):
        page = doc[i]
        for box, target in _caption_boxes(page, item["transitions"]):
            page.insert_link({"kind": fitz.LINK_GOTO, "from": box,
                              "page": target, "to": fitz.Point(0, 0)})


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
                check_pdf_stamp(page, "E3", report)
                field(w-55, h-25, 20, 5, "Лист 1")
                field(w-35, h-25, 30, 5, f"Листов {len(doc)}")
                field(w-125, h-41, 70, 6, report["name"])
                field(w-125, h-35, 70, 6, "Схема электрическая")
                field(w-125, h-29, 70, 6, "принципиальная")
            else:
                field(w-15, h-15, 10, 10, str(i))
            _check_links(page, item["transitions"])
            if errors:
                raise ValueError(f"Лист {i}. " + ". ".join(errors))


def _build_list(source, output, report, font=None):
    import listpdf
    import fitz
    from pdfcheck import inspect, check_frame, read_version
    code = report["code"][:-2]+"ПЭ3"
    pages, qty = generate(source, output, report["name"], code, version=report["pe3_version"],
                          organization=report["organization"], stamp=report["stamp"], font_path=font)
    cfg = dict(report, version=report["pe3_version"])
    report["pdf_list_checked"] = listpdf.check(source, output, font_path=font)
    checked = report["pdf_list_checked"]
    if (checked["pages"], checked["positions"]) != (pages, qty):
        raise ValueError("Повторное чтение напечатанных строк ПЭ3 дало другой итог")
    positions = {pos for item in report["sheets"] for pos in item["refs"].values()}
    with fitz.open(output) as doc:
        if len(doc) != pages or qty != len(positions):
            raise ValueError("Проверь число страниц и записей ПЭ3")
        for i, page in enumerate(doc, 1):
            if i == 1:
                check_pdf_stamp(page, "PE3", cfg)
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
    report["positions"] = qty
    add_workbook(source, output.with_suffix(".xlsx"), cfg, report, font)


def _review(stage, report):
    """Keep the original E3 destinations, then verify every link after merging."""
    import fitz
    import printfont
    pages = len(report["sheets"])
    path = stage/"Review.pdf"
    with fitz.open(stage/"E3.pdf") as doc, fitz.open(stage/"PE3.pdf") as listing:
        links = [[(link["page"], tuple(link["from"])) for link in p.get_links()] for p in doc]
        doc.insert_pdf(listing)
        doc.set_toc([[1, report["code"], 1],
                     *[[2, f"{i}. {item['name']}", i] for i, item in enumerate(report["sheets"], 1)],
                     [1, report["code"][:-2]+"ПЭ3", pages+1]])
        doc.set_metadata({"title": report["name"] + ". Схема и перечень для просмотра"})
        doc.save(path, garbage=4, deflate=True)
    with fitz.open(path) as doc:
        if len(doc) != pages+report["pages_PE3"]:
            raise ValueError("Проверь число листов в экземпляре для просмотра")
        for i, expected in enumerate(links):
            actual = [(link["page"], tuple(link["from"])) for link in doc[i].get_links()]
            if sorted(actual) != sorted(expected):
                raise ValueError(f"В экземпляре для просмотра изменились переходы на листе {i+1}")
        if "print_font" in report:
            printfont.check_face(doc, report["print_font"]["postscript"])
    report["links_checked"] = sum(map(len, links))


def build(folder, destination, reference=None, *, font=None, inkscape="inkscape"):
    """Publish only after a successful PDF round trip. Never replace user files."""
    import fitz
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"Уже существует {destination}")
    sources = _sources(folder, reference)
    report = check(folder, reference)
    report["input_sha256"] = sources
    destination.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        result = Path(tmp) / "ready"
        result.mkdir()
        import printfont
        if font:
            local = Path(tmp) / "print.ttf"
            shutil.copyfile(font, local)
            font = local
            report["print_font_sha256"] = hashlib.sha256(font.read_bytes()).hexdigest()
        pdf = result / "E3.pdf"
        with fitz.open() as doc:
            for i, item in enumerate(report["sheets"], 1):
                source = (folder / item["svg"]).resolve()
                output = (Path(tmp) / f"{i}.pdf").resolve()
                if i == 1 and report["stamp"]:
                    work = Path(tmp)/"first.svg"
                    shutil.copyfile(source, work)
                    source = work
                    stamp.apply_svg(source, report["stamp"], report["organization"], font_path=font)
                if font:
                    artwork = printfont.render(source, output, font, inkscape=inkscape)
                    if i == 1:
                        report["print_font"] = printfont.describe(font)
                    artwork.rename(result/f"E3-{i:02}-print.svg")
                else:
                    if i == 1 and report["stamp"]:
                        shutil.copyfile(source, result/"E3-01-print.svg")
                    subprocess.run([inkscape, str(source), "--export-area-page", "-o", str(output)],
                                   check=True, timeout=120)
                with fitz.open(output) as part:
                    if len(part) != 1:
                        raise ValueError(f"{source} должен содержать один лист")
                    doc.insert_pdf(part)
            _bookmarks(doc, report["sheets"])
            doc.set_metadata({"title": report["name"] + ". " + report["code"]})
            doc.save(pdf, garbage=4, deflate=True)
        _audit_pdf(pdf, folder, report)
        _build_list(folder / "PE3.csv", result / "PE3.pdf", report, font)
        _review(result, report)
        from mergedcheck import check as check_merged
        check_merged(result/"Review.pdf", [result/"E3.pdf", result/"PE3.pdf"])
        report["sha256"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                            for p in sorted(result.iterdir())}
        report["limitations"] = ("Проверена топология размеченных связей. Вручную сверь УГО, "
                                 "распиновку, зоны, номиналы и исходные документы.")
        (result / "checks.json").write_text(json.dumps(report, indent=2, ensure_ascii=False)+"\n",
                                           encoding="utf-8")
        from release import digest
        manifest = {"format":"eskd-multisheet/1",
                    "files":dict(report["sha256"], **{"checks.json":digest(result/"checks.json")})}
        (result/"manifest.json").write_text(json.dumps(manifest, indent=2)+"\n", encoding="utf-8")
        verify_package(result)
        if _sources(folder, reference) != sources:
            raise ValueError("Исходные файлы изменились во время сборки")
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(destination)
        result.rename(destination)
    return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("out", type=Path, nargs="?", help="Новый каталог с PDF и отчётом")
    cli.add_argument("--verify", action="store_true", help="Проверить опись готового комплекта")
    cli.add_argument("--check-only", action="store_true", help="Проверить исходники без экспорта PDF")
    cli.add_argument("--reference", type=Path, help="Свой CSV, KiCad XML или плата вместо pins.csv")
    cli.add_argument("--font", type=Path, help="Один TTF для всех листов Э3 и ПЭ3")
    cli.add_argument("--inkscape", default="inkscape", help="Путь к Inkscape")
    args = cli.parse_args()
    if args.verify:
        if args.out or args.reference or args.check_only or args.font or args.inkscape!="inkscape":
            cli.error("Для --verify нужен только каталог готового комплекта")
        print(f"Сверено файлов — {verify_package(args.project)}")
        return
    if args.check_only and args.font:
        cli.error("--font требует сборки и проверки печатных листов")
    if args.check_only == bool(args.out):
        cli.error("Задай либо новый каталог, либо --check-only")
    result = (check(args.project, args.reference) if args.check_only
              else build(args.project, args.out, args.reference, font=drawing_font(args.font), inkscape=args.inkscape))
    print(json.dumps(result["counts"], ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError, ET.ParseError,
            subprocess.SubprocessError) as err:
        sys.exit(f"Проверка многостраничной Э3 не завершена. {err}")
