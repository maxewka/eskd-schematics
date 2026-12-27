"""Export KiCad sheets through its paired SVG text and stroke groups."""
import argparse
import re
from collections import Counter
import pymupdf as fitz
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

import printfont
from fontpaths import drawing_font


def label_cap(text, group):
    """KiCad 9's SVG em follows *width* for anisotropic stroke text.

    Only recover the known compact 2.5 × 1.8 contact-cell style when the
    actual outline independently agrees. Do not blanket-enlarge user text.
    """
    cap=float(text.attrib["font-size"])*.75
    if abs(cap-1.8)>.001 or not text.get("y"):
        return cap
    ordinates=[float(y) for path in group.findall("{*}path")
               for y in re.findall(r"[ML][-0-9.]+ ([-0-9.]+)",path.get("d",""))]
    if not ordinates:
        return cap
    top=float(text.get("y"))-min(ordinates)
    span=max(ordinates)-min(ordinates)
    # Stroke grid pitch of the supported KiCad 9 fixture is 2.5/21 mm.
    if (any(abs(top-t)<.008 for t in (2.6065,2.7255))
            and any(abs(span-2.5*n/21)<.008 for n in (21,22,26,27))):
        return 2.5
    return cap


def prepare(source, target):
    doc = ET.parse(source)
    root = doc.getroot()
    texts = root.findall(".//{*}text")
    strokes = root.findall('.//{*}g[@class="stroked-text"]')
    if not texts or len(texts) != len(strokes):
        raise ValueError("Ожидалась пара text и stroked-text для каждой надписи KiCad")
    parents = {child: group for group in root.iter() for child in group}
    for text, group in zip(texts, strokes):
        sibling = text
        if parents[text] is not parents[group]:
            sibling = parents[text]
        siblings = list(parents[group])
        if sibling not in siblings or siblings.index(sibling)+1 != siblings.index(group):
            raise ValueError("Разнесённые слои текста KiCad")
        desc = group.find("{*}desc")
        if (desc is None or not text.text or desc.text != text.text or len(text)
                or text.get("opacity") != "0" or text.get("stroke-opacity") != "0"
                or any(child.tag.rsplit("}",1)[-1] not in ("desc","path") for child in group)):
            raise ValueError(f"Неоднозначная надпись KiCad {text.text!r}")
        if re.search(r"[~_^]\{",text.text):
            raise ValueError(f"В надписи {text.text!r} есть инверсия или индекс. Для сохранения смысла нужен отдельный экспорт")
        if text.text in {"Инв. N° подл.", "Взам. инв. N°", "Инв. N° дубл.", "N° докум."}:
            text.text = text.text.replace("N°", "№")
        # Keep KiCad's baseline, anchor and parent rotation. Its SVG em is 4/3
        # of the requested cap height. Use the intermediate scale of printfont.
        cap = label_cap(text, group)
        for key in ("textLength","lengthAdjust","opacity","stroke-opacity"):
            text.attrib.pop(key, None)
        text.attrib.update({"font-family":"osifont", "font-size":str(cap/printfont._OSI_CAP),
                            "stroke":"none", "fill":"#000000", "fill-opacity":"1"})
        parents[group].remove(group)
    doc.write(target, encoding="utf-8")
    return len(texts)


def ordered_sheets(sheets):
    """Match printed page numbers against annotation, never against SVG filenames."""
    if len(sheets) == 1 and sheets[0]["page"] in ("","1"):
        return [dict(sheets[0],page="1")]
    numbers = {s["page"] for s in sheets}
    if (not sheets or sheets[0]["page"] != "1" or
            numbers != {str(i+1) for i in range(len(sheets))}):
        raise ValueError("Для печати иерархии нужны корневой лист 1 и уникальные номера 1…N без пропусков")
    return sorted(sheets,key=lambda s:int(s["page"]))


def page_number(svg, total):
    """Only support ordinary form 1 and 2a stamps in KiCad's unscaled mm viewBox."""
    root = ET.parse(svg).getroot()
    x0,y0,w,h = map(float, root.get("viewBox","").split())
    if x0 != 0 or y0 != 0 or min(w,h) <= 0:
        raise ValueError("Неизвестный масштаб листа KiCad")
    first = []
    following = []
    count = []
    for t in root.findall(".//{*}text"):
        dx,dy = w-float(t.get("x","0")), h-float(t.get("y","0"))
        text = " ".join((t.text or "").split())
        if 28 < dx < 55 and 18 < dy < 26 and re.fullmatch(r"(?:Лист )?[0-9]+",text):
            first.append(text.split()[-1])
        if 5 < dx < 28 and 18 < dy < 26 and re.fullmatch(r"(?:Листов )?[0-9]+",text):
            count.append(text.split()[-1])
        if 5 < dx < 15 and 5 < dy < 15 and re.fullmatch(r"[0-9]+",text):
            following.append(text)
    if first == ["1"] and count == [str(total)] and not following:
        return 1
    # On a continuation page the first-sheet page cells lie above the short stamp.
    # A legitimate numeric note there must not hide an unambiguous page number.
    if not (first == ["1"] and count == [str(total)]) and len(following)==1 and following[0] in {str(n+1) for n in range(1,total)}:
        return int(following[0])
    raise ValueError(f"{svg.name}. Не подтверждены графы «Лист» и «Листов» форм 1 и 2а")


def _visible(page):
    spans = page.get_texttrace()
    if not spans or any(s["type"]!=0 or s["opacity"]<.99 for s in spans):
        raise ValueError("Скрытый или прозрачный текст при печати KiCad")
    visible = Counter(chr(c[0]) for s in spans for c in s["chars"] if not chr(c[0]).isspace())
    if visible != Counter(c for c in page.get_text() if not c.isspace()):
        raise ValueError("Расхождение видимых и извлечённых символов KiCad")
    return visible


def export(schematic, pdf, font=None, cli="kicad-cli", drawing_sheet=None, *, sheets=None):
    schematic = schematic.resolve(strict=True)
    font = drawing_font(font)
    extra = ["--drawing-sheet", str(drawing_sheet.resolve(strict=True))] if drawing_sheet else []
    if pdf.exists() or pdf.is_symlink():
        raise FileExistsError(pdf)
    order = ordered_sheets(sheets) if sheets is not None else [None]
    with TemporaryDirectory() as work:
        tmp = Path(work)
        plots = tmp/"plots"
        plots.mkdir()
        # In KiCad 9.0.2 --pages 2 can silently export the root. Always plot the entire tree.
        subprocess.run([cli,"sch","export","svg","-b","-o",str(plots),*extra,str(schematic)],
                       cwd=schematic.parent, check=True, capture_output=True, timeout=120)
        pages = list(plots.glob("*.svg"))
        if len(pages)!=len(order):
            raise ValueError(f"Ожидалось листов {len(order)}, KiCad построил {len(pages)}. Проверь иерархию и --hierarchy")
        if len(order)>1:
            keyed = {page_number(p,len(order)):p for p in pages}
            if len(keyed)!=len(order):
                raise ValueError("Повтор номера в штампе. Порядок печати не подтверждён")
            pages = [keyed[int(s["page"])] for s in order]
        info = printfont.describe(font)
        count = 0
        traces = []
        proofs = []
        with fitz.open() as merged:
            for i, svg in enumerate(pages,1):
                source = tmp/f"sheet{i}.svg"
                proof = tmp/f"proof{i}.pdf"
                count += prepare(svg, source)
                printfont.render(source, proof, font)
                with fitz.open(proof) as doc:
                    traces.append(_visible(doc[0]))
                    if len(order)>1:
                        merged.insert_pdf(doc)
                proofs.append(proof)
            if len(order)>1:
                merged.set_toc([[1, f"Лист {s['page']} · {s['file']}", int(s["page"])] for s in order])
                result = tmp/"all.pdf"
                merged.save(result,garbage=3,deflate=True)
            else:
                result = proofs[0]
        with fitz.open(result) as doc:
            printfont.check_face(doc,info["postscript"])
            if [_visible(p) for p in doc] != traces:
                raise ValueError("Нарушена последовательность или текст листов при объединении")
        with pdf.open("xb") as out:
            out.write(result.read_bytes())
        return dict(texts=count, pages=len(pages), **info)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("schematic", type=Path)
    cli.add_argument("pdf", type=Path)
    cli.add_argument("--font", type=Path)
    cli.add_argument("--drawing-sheet", type=Path)
    cli.add_argument("--hierarchy", action="store_true",help="Проверить нумерацию и объединить листы по штампам")
    args = cli.parse_args()
    try:
        import projectaudit
        sheets = projectaudit.hierarchy(args.schematic.resolve())[0] if args.hierarchy else None
        print(export(args.schematic, args.pdf, args.font, drawing_sheet=args.drawing_sheet,sheets=sheets))
    except (ValueError, OSError, subprocess.SubprocessError, ET.ParseError, KeyError) as err:
        cli.error(str(err))
