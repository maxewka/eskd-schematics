"""Проверка шрифта и подозрительных подмен буквы з в печатной КД."""
import argparse
from collections import Counter
from pathlib import Path
import re
import pymupdf as fitz
from fontpaths import drawing_font
from printfont import describe, check_face


# Paper diagnostic for the target font. This is not a printing tolerance from a standard.
HEIGHTS = (2.5,3.5,5,7,10,14,20,28,40)


def heights(page, cap_ratio, type_b=False, tolerance=.025):
    """Estimate nominal capital height from the PDF text transform and actual TTF."""
    allowed=((1.8,)+HEIGHTS) if type_b else HEIGHTS
    used={}
    for span in page.get_texttrace():
        if span["type"] not in (0,1) or span.get("opacity",1)<=.01:
            continue
        chars="".join(chr(c[0]) for c in span["chars"] if 0<=c[0]<=0x10ffff).strip()
        if not chars:
            continue
        h=span["size"]*25.4/72*cap_ratio
        target=min(allowed,key=lambda x:abs(x-h))
        key=round(h,3)
        row=used.setdefault(key,dict(mm=key,nearest=target,in_series=abs(h-target)<=tolerance,
                                     characters=0,sample=""))
        row["characters"]+=len(chars)
        row["sample"]=(row["sample"]+" "+chars).strip()[:50]
    return [used[h] for h in sorted(used)]


def height_notes(records):
    for r in records:
        if not r['in_series']:
            yield f"Оценка высоты {r['mm']:g} мм вне ряда, ближайшая {r['nearest']:g} мм. Проверь «{r['sample']}»"


def height_audit(path,font,*,type_b=False):
    from pe3pdf import Lettering
    face=Lettering(font)
    with fitz.open(path) as doc:
        for i,page in enumerate(doc,1):
            records=heights(page,face.cap/face.em,type_b)
            if not records:
                yield f"{path.name}, лист {i}. Нет текстовых операций для оценки высоты"
            for problem in height_notes(records):
                yield f"{path.name}, лист {i}. {problem}"


def suspect(text):
    """Find suspicious glyph combinations. Never replace characters in a part number."""
    return [m[0] for m in re.finditer(
        r"(?<!\w)(?:[А-Яа-яЁё]+[З3Zz][а-яё]+|[3Zz][а-яё]{3,}|[Дд]райвер[ \t]+Затвора)(?!\w)",text)]


def verify_metrics(info):
    heights = info["height_mm_at_3_5"]
    if not all(heights.get(c, 0) > 0 for c in "озЗ3"):
        raise ValueError("Шрифт не содержит полного набора о з З 3")
    if abs(heights["з"]-heights["о"]) > .15 or heights["з"] >= min(heights["З"], heights["3"]):
        raise ValueError(f"Проверь высоту строчной з при h=3,5 мм. {heights}")


def visibility_note(page):
    """A search layer, a mask or a clipped label cannot prove visible lettering."""
    from visualaudit import visible_labels
    expected=Counter()
    seen=set()
    for span in page.get_texttrace():
        for code,_,origin,_ in span["chars"]:
            if not 0 <= code <= 0x10ffff or chr(code).isspace():
                continue
            # Fill+stroke lettering has two consecutive text operations.
            point=(code,tuple(origin))
            if span["type"]==1 and point in seen:
                continue
            if span["type"]==0:
                seen.add(point)
            expected[chr(code)]+=1
    actual=Counter(ch for label in visible_labels(page) for ch in label.text if not ch.isspace())
    if not actual or expected-actual:
        return (f"Не подтверждена видимость текста. Сверено {sum((expected & actual).values())} "
                f"из {sum(expected.values())} знаков без пробелов. Проверь слои, перекрытия и обрезку")


def audit(path, info):
    with fitz.open(path) as doc:
        check_face(doc, info["postscript"])
        for i, page in enumerate(doc, 1):
            text = page.get_text()
            if not text.strip():
                raise ValueError(f"{path}, лист {i}. Нет извлекаемого текста")
            note=visibility_note(page)
            if note:
                yield f"{path}, лист {i}. {note}"
            for word in suspect(text):
                yield f"{path}, лист {i}. Проверь «{word}»"


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--heights",action="store_true",help="Сверить номинальные высоты текста в PDF с рядом п. 2.2")
    cli.add_argument("--type-b",action="store_true",help="Учитывать 1,8 мм для согласованного шрифта типа Б")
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
        if args.heights:
            findings.extend(item for pdf in args.pdf for item in height_audit(pdf,font,type_b=args.type_b))
        if findings:
            cli.error("\n".join(findings))
    except (OSError, KeyError, ValueError, RuntimeError) as err:
        cli.error(str(err))
