"""Проверка шрифта и подозрительных подмен буквы з в печатной КД."""
import argparse
from pathlib import Path
import re
import fitz
from fontpaths import drawing_font
from printfont import describe, check_face


def suspect(text):
    return re.findall(r"[А-Яа-яЁё]+[З3Zz][а-яё]+", text)


def verify_metrics(info):
    heights = info["height_mm_at_3_5"]
    if not all(heights.get(c, 0) > 0 for c in "озЗ3"):
        raise ValueError("Шрифт не содержит полного набора о з З 3")
    if abs(heights["з"]-heights["о"]) > .15 or heights["з"] >= min(heights["З"], heights["3"]):
        raise ValueError(f"Проверь высоту строчной з при h=3,5 мм. {heights}")


def audit(path, info):
    with fitz.open(path) as doc:
        check_face(doc, info["postscript"])
        for i, page in enumerate(doc, 1):
            text = page.get_text()
            if not text.strip():
                raise ValueError(f"{path}, лист {i}. Нет извлекаемого текста")
            for word in suspect(text):
                yield f"{path}, лист {i}. Проверь «{word}»"


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--font", type=Path)
    cli.add_argument("pdf", nargs="*", type=Path)
    args = cli.parse_args()
    try:
        font = drawing_font(args.font)
        if not font:
            raise ValueError("Укажи --font с проверенным TTF по ГОСТ 2.304-81")
        info = describe(font)
        verify_metrics(info)
        print(info)
        findings = [item for pdf in args.pdf for item in audit(pdf, info)]
        if findings:
            cli.error("\n".join(findings))
    except (OSError, KeyError, ValueError, RuntimeError) as err:
        cli.error(str(err))
