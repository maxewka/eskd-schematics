"""Export a single KiCad schematic through its paired SVG text and stroke groups."""
import argparse
from collections import Counter
import fitz
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

import printfont
from fontpaths import drawing_font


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
        if text.text in {"Инв. N° подл.", "Взам. инв. N°", "Инв. N° дубл.", "N° докум."}:
            text.text = text.text.replace("N°", "№")
        # Keep KiCad's baseline, anchor and parent rotation. Its SVG em is 4/3
        # of the requested cap height. Use the intermediate scale of printfont.
        cap = float(text.attrib["font-size"]) * .75
        for key in ("textLength","lengthAdjust","opacity","stroke-opacity"):
            text.attrib.pop(key, None)
        text.attrib.update({"font-family":"osifont", "font-size":str(cap/printfont._OSI_CAP),
                            "stroke":"none", "fill":"#000000", "fill-opacity":"1"})
        parents[group].remove(group)
    doc.write(target, encoding="utf-8")
    return len(texts)


def export(schematic, pdf, font=None, cli="kicad-cli", drawing_sheet=None):
    schematic = schematic.resolve(strict=True)
    font = drawing_font(font)
    extra = ["--drawing-sheet", str(drawing_sheet.resolve(strict=True))] if drawing_sheet else []
    if pdf.exists() or pdf.is_symlink():
        raise FileExistsError(pdf)
    with TemporaryDirectory() as work:
        tmp = Path(work)
        plots = tmp/"plots"
        plots.mkdir()
        subprocess.run([cli,"sch","export","svg","-b","-o",str(plots),*extra,str(schematic)],
                       cwd=schematic.parent, check=True, capture_output=True, timeout=120)
        pages = list(plots.glob("*.svg"))
        if len(pages)!=1:
            raise ValueError("Для печати нужна ровно одна страница схемы KiCad")
        count = prepare(pages[0], tmp/"sheet.svg")
        printfont.render(tmp/"sheet.svg", tmp/"proof.pdf", font)
        # A searchable but invisible PDF text layer is not an acceptable proof.
        with fitz.open(tmp/"proof.pdf") as doc:
            page = doc[0]
            spans = page.get_texttrace()
            if not spans or any(s["type"]!=0 or s["opacity"]<.99 for s in spans):
                raise ValueError("Скрытый или прозрачный текст при печати KiCad")
            visible = Counter(chr(c[0]) for s in spans for c in s["chars"] if not chr(c[0]).isspace())
            if visible != Counter(c for c in page.get_text() if not c.isspace()):
                raise ValueError("Расхождение видимых и извлечённых символов KiCad")
        with pdf.open("xb") as out:
            out.write((tmp/"proof.pdf").read_bytes())
        return dict(texts=count, **printfont.describe(font))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("schematic", type=Path)
    cli.add_argument("pdf", type=Path)
    cli.add_argument("--font", type=Path)
    cli.add_argument("--drawing-sheet", type=Path)
    args = cli.parse_args()
    try:
        print(export(args.schematic, args.pdf, args.font, drawing_sheet=args.drawing_sheet))
    except (ValueError, OSError, subprocess.SubprocessError, ET.ParseError, KeyError) as err:
        cli.error(str(err))
