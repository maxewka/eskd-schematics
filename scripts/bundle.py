"""Build separate E3 and PE3 PDFs, review copy and integrity manifest."""
import argparse
import csv
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from fontpaths import drawing_font

from connectivity import read_pins, layout, trace, verify


def audit(svg, listing, reference):
    pins = read_pins(reference)
    verify(pins, trace(*layout(svg)))
    doc = ET.parse(svg)
    refs, ratings, adjusted = {}, {}, set()
    for part in doc.iter():
        if part.get("data-eskd") == "part":
            ref = part.attrib["data-ref"]
            shown = part.get("data-position", ref)
            if ref in refs or shown in refs.values() or not re.fullmatch(r"[A-Z]+[1-9][0-9]*", shown):
                raise ValueError(f"Неоднозначная позиция {ref} / {shown}")
            labels = [t.text.split()[0] for t in part.iter() if t.tag.endswith("}text") and t.text and t.text.split()]
            if any(re.fullmatch(r"[A-Z]+[1-9][0-9]*[*]?", t) for t in labels) and shown not in labels and shown+"*" not in labels:
                raise ValueError(f"Проверь видимую позицию {shown} внутри группы {ref}")
            visible = [" ".join("".join(t.itertext()).split()) for t in part.iter()
                       if t.tag.endswith("}text")]
            if shown+"*" in labels:
                adjusted.add(shown)
            if "data-value" in part.attrib:
                rating = " ".join(part.get("data-value").split())
                if not rating or rating not in visible:
                    raise ValueError(f"{shown}. Сверь номинал с надписью в группе УГО")
                ratings[shown] = rating
            refs[ref] = shown
    if set(refs) != {key[0] for key in pins}:
        raise ValueError("Различается набор исходных позиций")
    with listing.open(encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f) if any((v or "").strip() for v in r.values())]
    listed = set()
    for row in rows:
        pos = row["Поз. обозначение"].strip()
        key = pos.removesuffix("*")
        if key in listed or row["Кол."].strip() != "1":
            raise ValueError(f"{pos}: дубль или количество отличается от единицы")
        if key in ratings:
            name = " ".join(row["Наименование"].split())
            if not re.search(r"(?<![\w.,])"+re.escape(ratings[key])+r"(?!\w)",name):
                raise ValueError(f"{key}. В ПЭ3 не найден номинал {ratings[key]}")
        if key in adjusted and not pos.endswith("*"):
            raise ValueError(f"{key}. Пропущен знак подбора в перечне")
        if pos.endswith("*"):
            texts = (" ".join("".join(t.itertext()).split()) for t in doc.iter()
                     if t.tag.endswith("}text"))
            if not any(t.split()[0:1]==[pos] for t in texts):
                raise ValueError(f"{key}. На Э3 не найден знак подбора")
        listed.add(key)
    expected = set(refs.values())
    if expected != listed:
        raise ValueError(f"Отсутствуют в ПЭ3 {sorted(expected-listed)}, только в ПЭ3 {sorted(listed-expected)}")
    return refs, pins


def build(project, output, reference=None, font=None, inkscape="inkscape", *, print_font=None):
    import fitz
    import pe3pdf
    from pdfcheck import inspect, check_frame, read_version
    from printcheck import examine

    if print_font is not None and font is not None:
        raise ValueError("Выбери один шрифт печати или отдельный шрифт ПЭ3")
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Выбери новый каталог вместо {output}")
    cfg = json.loads((project / "project.json").read_text(encoding="utf-8-sig"))
    import stamp
    from readback import check_pdf_stamp
    fields = stamp.validate(cfg.get("stamp"))
    org = cfg.get("organization", "")
    if not isinstance(org, str):
        raise ValueError("organization должна быть строкой")
    code = cfg["code"].strip()
    if not code.endswith("Э3") or code.endswith("ПЭ3") or not code[:-2].strip():
        raise ValueError("Нужно обозначение документа с кириллическим кодом Э3")
    pe_code = code[:-2] + "ПЭ3"
    svg, csv_path = project / "E3.svg", project / "PE3.csv"
    reference = reference or project / "pins.csv"
    refs, pins = audit(svg, csv_path, reference)
    from grounds import assess
    grounds = assess(project, pins)
    aliases = 0
    if (project/"native.json").is_file():
        from connectorcheck import check_aliases
        native = json.loads((project/"native.json").read_text(encoding="utf-8-sig"))
        aliases = check_aliases(svg, native, pins)
    if "compact" in cfg and not isinstance(cfg["compact"], bool):
        raise ValueError("compact должен быть логическим значением JSON")
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        tmp = Path(tmp)
        stage = tmp / "result"
        stage.mkdir()
        pdf, table = stage/"E3.pdf", stage/"PE3.pdf"
        # Do not stamp source/E3.svg: a release must be rebuildable without
        # duplicating roles. Verify the base SVG against the final PDF ink.
        artwork = svg
        if fields:
            artwork = tmp/"E3.svg"
            shutil.copyfile(svg, artwork)
            stamp.apply_svg(artwork, fields, org, font_path=print_font)
        if print_font:
            import printfont
            printfont.render(artwork, pdf, print_font, inkscape=inkscape)
            metrics = printfont.describe(print_font)
        else:
            subprocess.run([inkscape, str(artwork.resolve()), "--export-area-page", "-o", str(pdf.resolve())],
                           check=True, timeout=180)
            if fields:
                shutil.copyfile(artwork, stage/"E3-print.svg")
        pages, qty = pe3pdf.generate(csv_path, table, cfg["name"], pe_code,
                                    version=cfg.get("version",""), organization=cfg.get("organization",""),
                                    compact=cfg.get("compact",False), groups=cfg.get("groups",{}),
                                    font_path=print_font or font, stamp=fields)
        import listpdf
        printed = listpdf.check(csv_path, table, compact=cfg.get("compact", False),
                                groups=cfg.get("groups", {}), font_path=print_font or font)
        if (printed["positions"], printed["pages"]) != (qty, pages):
            raise ValueError("Повторное чтение напечатанных строк ПЭ3 дало другой итог")
        if qty != len(refs):
            raise ValueError("Изменилось количество позиций при печати")
        with csv_path.open(encoding="utf-8-sig", newline="") as stream:
            zones = next(csv.reader(stream))[0] == "Зона"
        notices, tables = [], []
        with fitz.open() as merged:
            for src, n, expected in [(pdf, 1, code), (table, pages, pe_code)]:
                with fitz.open(src) as doc:
                    if print_font and src == table:
                        printfont.check_face(doc, metrics["postscript"])
                    if len(doc) != n:
                        raise ValueError(f"{src.name}: число листов")
                    for i, page in enumerate(doc, 1):
                        size, found, notes = inspect(page,"A4" if src == table else None)
                        notes.extend(check_frame(page, "PE3" if src == table else "E3",
                                                 i == 1, bool(cfg.get("version")), zones))
                        if cfg.get("version"):
                            got = read_version(page,"PE3" if src==table else "E3",i==1)
                            if got != str(cfg["version"]).strip():
                                raise ValueError(f"{src.name}: лист {i}, в графе 35 прочитано {got!r}")
                        if size.startswith("?") or (src == table and not size.startswith("A4")):
                            raise ValueError(f"{src.name}: {size}")
                        text = " ".join(page.get_text().split())
                        if " ".join(expected.split()) not in text:
                            raise ValueError(f"{src.name}: лист {i}, проверь обозначение {expected}")
                        if i == 1 and " ".join(cfg["name"].split()) not in text:
                            raise ValueError(f"{src.name}: не найдено наименование изделия")
                        if i == 1:
                            check_pdf_stamp(page, "E3" if src == pdf else "PE3", cfg)
                        if src == pdf:
                            notes.extend(examine(artwork, page, connectors=tables))
                            missing = set(refs.values()) - found
                            if missing:
                                raise ValueError(f"В PDF Э3 не найдены позиции {sorted(missing)}")
                        notices.extend(f"{src.name}, лист {i}: {note}" for note in notes)
                    merged.insert_pdf(doc)
            merged.set_metadata({"title": cfg["name"] + ". Схема и перечень для просмотра"})
            merged.set_toc([[1, code, 1], [1, pe_code, 2]])
            merged.save(stage/"Review.pdf", garbage=4, deflate=True)
        from mergedcheck import check as check_merged
        check_merged(stage/"Review.pdf", [stage/"E3.pdf", stage/"PE3.pdf"])
        with (stage/"connections.csv").open("x", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["Reference","ESKD","Pin","Net"])
            for (ref,pin), name in sorted(pins.items()):
                writer.writerow([ref,refs[ref],pin,name])
        result = dict(aliases_checked=aliases, positions=len(refs), contacts=len(pins), nets=len(set(pins.values())),
                      pages_E3=1, pages_PE3=pages, warnings=notices, connectors=tables,
                      values_checked=sum("data-value" in elem.attrib and elem.get("data-eskd")=="part"
                                         for elem in ET.parse(svg).iter()),
                      version_checked=cfg.get("version") or None,
                      limitations="Проверены позиции и топология по разметке. Нужна сверка графики, номиналов с первоисточником и реквизитов.",
                      sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest()
                              for p in (svg, csv_path, project/"project.json", reference, pdf, table,
                                        stage/"Review.pdf",stage/"connections.csv")})
        if fields:
            result["stamp_checked"] = sorted(fields)
        result["grounds"] = grounds
        result["pdf_list_checked"] = printed
        if (stage/"E3-print.svg").exists():
            result["sha256"]["E3-print.svg"] = hashlib.sha256((stage/"E3-print.svg").read_bytes()).hexdigest()
        if print_font:
            result["lettering"] = metrics
            result["print_font_sha256"] = hashlib.sha256(print_font.read_bytes()).hexdigest()
        (stage/"checks.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n", encoding="utf-8")
        stage.rename(output)
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--reference", type=Path, help="Другая эталонная таблица, плата KiCad или XML")
    fonts = cli.add_mutually_exclusive_group()
    fonts.add_argument("--print-font", type=Path, help="Один TTF для обоих PDF, включая Э3")
    fonts.add_argument("--font", type=Path, help="TTF для ПЭ3, шрифт SVG установи в системе отдельно")
    cli.add_argument("--inkscape", default="inkscape", help="Путь к исполняемому файлу Inkscape")
    args = cli.parse_args()
    try:
        r = build(args.project,args.out,args.reference,args.font,args.inkscape,print_font=args.print_font if args.font else drawing_font(args.print_font))
    except (ValueError, KeyError, TypeError, OSError, ImportError, ET.ParseError, subprocess.SubprocessError) as err:
        sys.exit(f"Сборка остановлена: {err}")
    print(f"Позиций {r['positions']}, контактов {r['contacts']}, цепей {r['nets']}. Замечаний PDF {len(r['warnings'])}.")
    for notice in r["warnings"]:
        print(notice)
