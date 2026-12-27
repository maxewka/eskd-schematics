"""Печатная копия одного листа Circuit с внешним TrueType."""
from collections import Counter
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET

import pymupdf as fitz
from fontTools.ttLib import TTFont, TTLibError


# Circuit.label sizes are expressed in SVG millimetres. Nominal height is
# measured on Cyrillic capital Н, independently of descenders and accents.
_OSI_CAP = 1511 / 2048
_SVG = "http://www.w3.org/2000/svg"


def _prepare(source, target, font):
    doc = ET.parse(source)
    root = doc.getroot()
    if root.tag != f"{{{_SVG}}}svg" or root.find(".//{*}style") is not None:
        raise ValueError("Ожидается Circuit SVG без таблиц стилей")
    chars = Counter()
    try:
        with TTFont(font) as face:
            cmap = face.getBestCmap()
            if "glyf" not in face or not cmap or ord("Н") not in cmap or "fvar" in face:
                raise ValueError("Нужен обычный TrueType с кириллицей и глифом Н")
            if "OS/2" in face and face["OS/2"].fsType & 0x302:
                raise ValueError("У файла шрифта ограничено встраивание поднабора")
            glyphs = face["glyf"]
            cap = glyphs[cmap[ord("Н")]]
            if not cap.numberOfContours or cap.yMax <= cap.yMin:
                raise ValueError("Невозможно измерить высоту прописной Н")
            scale = _OSI_CAP * face["head"].unitsPerEm / (cap.yMax - cap.yMin)
            family = face["name"].getDebugName(16) or face["name"].getDebugName(1)
            postscript = face["name"].getDebugName(6)
            if not family or not postscript:
                raise ValueError("Нет имени семейства или PostScript в TTF")
            style = face["head"].macStyle
            for el in root.findall(".//{*}text"):
                if len(el) or el.get("style") or el.get("font-family", "").split(",", 1)[0].strip().lower() != "osifont":
                    raise ValueError("Нужны простые надписи исходного Circuit SVG с OSIFont")
                size = float(el.get("font-size", "0")) * scale
                if not math.isfinite(size) or size <= 0:
                    raise ValueError("Некорректная высота надписи")
                chars.update(ch for ch in el.text or "" if not ch.isspace())
                el.set("font-family", family)
                el.set("font-style", "italic" if style & 2 else "normal")
                el.set("font-weight", "bold" if style & 1 else "normal")
                el.set("font-size", f"{size:.5f}")
            if not chars:
                raise ValueError("В исходнике нет надписей")
            for ch in chars:
                glyph = cmap.get(ord(ch))
                if not glyph or glyph == ".notdef" or not glyphs[glyph].numberOfContours:
                    raise ValueError(f"{family}. Нет глифа {ch!r} (U+{ord(ch):04X})")
    except (TTLibError, KeyError) as err:
        raise ValueError(f"Не удалось прочитать TrueType. {err}") from err
    ET.register_namespace("", _SVG)
    doc.write(target, encoding="utf-8")
    return postscript, chars


def check_face(doc, postscript):
    """Check page resources including ReportLab subsets in a multi-page PE3."""
    checked = set()
    for page in doc:
        fonts = page.get_fonts()
        if not fonts:
            raise ValueError(f"На листе {page.number+1} отсутствуют шрифты")
        for xref, ext, kind, name, *_ in fonts:
            if re.sub(r"^[A-Z]{6}\+", "", name) != postscript:
                raise ValueError(f"Подмена шрифта при печати. Ожидался {postscript}, получен {name}")
            if xref not in checked and (not xref or not doc.extract_font(xref)[3]):
                raise ValueError(f"Шрифт {name} не встроен в PDF")
            checked.add(xref)


def describe(font_path):
    """Actual ink heights for distinguishing Cyrillic з, З and digit 3."""
    with TTFont(font_path) as f:
        cmap, glyphs = f.getBestCmap(), f["glyf"]
        def height(ch):
            glyph = glyphs[cmap[ord(ch)]]
            return glyph.yMax - glyph.yMin
        cap = height("Н")
        return {"postscript": f["name"].getDebugName(6),
                "height_mm_at_3_5": {c: round(3.5*height(c)/cap, 2)
                                     for c in "озЗ3" if ord(c) in cmap and glyphs[cmap[ord(c)]].numberOfContours}}


def _check(pdf, postscript, chars):
    with fitz.open(pdf) as doc:
        if len(doc) != 1:
            raise ValueError("Нужен один лист с текстом и встроенным шрифтом")
        check_face(doc, postscript)
        found = Counter(ch for ch in doc[0].get_text() if not ch.isspace())
        if found != chars:
            diff = (chars - found) + (found - chars)
            raise ValueError(f"Изменились символы после печати Э3. Проверь {''.join(diff)!r}")


def render(svg_path, pdf_path, font_path, inkscape="inkscape"):
    """Build fresh PDF and editable <stem>-print.svg, returning the SVG path."""
    pdf = Path(pdf_path)
    svg = pdf.with_name(pdf.stem + "-print.svg")
    for out in (pdf, svg):
        if out.exists() or out.is_symlink():
            raise FileExistsError(out)
    with tempfile.TemporaryDirectory() as work:
        tmp = Path(work).resolve()
        fonts = tmp / "fonts"
        fonts.mkdir()
        ttf = fonts / "local.ttf"
        shutil.copyfile(font_path, ttf)
        copy, proof = tmp / "sheet.svg", tmp / "sheet.pdf"
        postscript, chars = _prepare(svg_path, copy, ttf)
        config = ET.Element("fontconfig")
        ET.SubElement(config, "dir").text = fonts.as_posix()
        ET.SubElement(config, "cachedir").text = (tmp / "cache").as_posix()
        ET.ElementTree(config).write(tmp / "fonts.conf", encoding="utf-8")
        env = dict(os.environ, FONTCONFIG_FILE=str(tmp / "fonts.conf"))
        subprocess.run([inkscape, str(copy), "--export-area-page", "-o", str(proof)],
                       env=env, check=True, timeout=180)
        _check(proof, postscript, chars)
        with pdf.open("xb") as f:
            f.write(proof.read_bytes())
        with svg.open("xb") as f:
            f.write(copy.read_bytes())
    return svg
