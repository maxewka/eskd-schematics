"""Compare a merged PDF with ordered sources, or a new print with one reference."""
import argparse
from collections import Counter
from contextlib import ExitStack
from itertools import zip_longest
from math import isfinite
from pathlib import Path
import re
import sys


def near(a, b):
    """Allow small colour management differences, with no spatial tolerance."""
    if (a.width, a.height) != (b.width, b.height):
        return False
    try:
        from PIL import Image, ImageChops
    except ImportError:
        return all(abs(x-y) <= 3 for x,y in zip(a.samples_mv, b.samples_mv))
    images = [Image.frombytes("RGB", (p.width, p.height), p.samples) for p in (a,b)]
    return all(high <= 3 for low,high in ImageChops.difference(*images).getextrema())


def _bookmarks(doc):
    """Order and destinations survive a rebuild even if PDF object ids change."""
    import fitz
    for level, title, page, action in doc.get_toc(simple=False):
        if action.get('kind') == fitz.LINK_NONE and page == -1:
            yield level, title, None
            continue
        point = action.get('to')
        zoom = action.get('zoom', 0)
        if (action.get('kind') != fitz.LINK_GOTO or not 1 <= page <= len(doc)
                or action.get('page') != page-1 or not isinstance(point, fitz.Point)
                or not all(isfinite(x) for x in (*point, zoom))):
            raise ValueError(f'Закладка «{title}». Нужен однозначный внутренний переход')
        yield level, title, (page, tuple(point), zoom)


def _letters(page):
    """Include invisible search text. Do not compare subset glyph indices."""
    for span in page.get_texttrace():
        name = re.sub(r'^[A-Z]{6}\+', '', span['font'])
        style = name, span['type'], round(span['size'], 3), tuple(span['dir'])
        for code, _, origin, _ in span['chars']:
            yield code, style, tuple(round(v, 3) for v in origin)


def _reprint_index(src, dst):
    if src.get_page_labels() != dst.get_page_labels():
        raise ValueError('Изменились метки страниц PDF')
    for i, (a, b) in enumerate(zip_longest(_bookmarks(src), _bookmarks(dst)), 1):
        if a != b:
            raise ValueError(f'Закладка {i}. Изменились название, порядок, уровень или назначение')


def check(merged, sources, dpi=216, extra=(), *, reprint=False):
    import fitz
    if not sources or not 144 <= dpi <= 300:
        raise ValueError("Нужны исходные PDF и разрешение от 144 до 300 dpi")
    expected = Counter(extra)
    if reprint:
        if len(sources) != 1 or expected:
            raise ValueError('Для повторной печати задай один эталон без дополнительных переходов')
        if Path(merged).samefile(sources[0]):
            raise ValueError('Для сверки нужны два разных файла')
    with ExitStack() as stack:
        def opened(path):
            pdf = stack.enter_context(fitz.open(path))
            if not pdf.is_pdf or pdf.needs_pass or not len(pdf):
                raise ValueError(f"Недоступен PDF {path}")
            return pdf
        result = opened(merged)
        originals = [opened(p) for p in sources]
        if len(result) != sum(map(len, originals)):
            raise ValueError("Неверное количество страниц в PDF")
        if reprint:
            _reprint_index(originals[0], result)
        offset = 0
        for original in originals:
            for src in original:
                index = offset + src.number
                dst = result[index]
                label = f"Лист {index+1}"
                if src.rotation != dst.rotation or src.rect != dst.rect or src.cropbox != dst.cropbox:
                    raise ValueError(f"{label}. Изменены размер, обрезка или поворот")
                if src.rect.get_area() * (dpi/72)**2 > 80_000_000:
                    raise ValueError(f"{label}. Для крупного формата уменьши dpi")
                if src.get_text() != dst.get_text():
                    raise ValueError(f"{label}. Изменён текстовый слой")
                if reprint and any(x != y for x,y in zip_longest(_letters(src), _letters(dst))):
                    raise ValueError(f"{label}. Изменились символы, шрифт, режим или координаты текста")
                for annots in (False, True) if src.first_annot or dst.first_annot else (True,):
                    def raster(page):
                        return page.get_pixmap(dpi=dpi, colorspace=fitz.csRGB, annots=annots)
                    a,b = raster(src),raster(dst)
                    if a.digest != b.digest and not near(a, b):
                        raise ValueError(f"{label}. Изображение отличается при {dpi} dpi")
                    del a, b
                def links(page, shift):
                    items = []
                    for link in page.get_links():
                        if link["kind"] != fitz.LINK_GOTO or link.get("page",-1) < 0:
                            raise ValueError(f"{label}. Допустимы только внутренние переходы")
                        point = link.get("to")
                        if not isinstance(point, fitz.Point) or link["page"] >= len(page.parent):
                            raise ValueError(f"{label}. Не определена цель ссылки")
                        if link["from"].is_empty or not page.rect.contains(link["from"]):
                            raise ValueError(f"{label}. Область ссылки вне листа")
                        items.append((link["page"] + shift, tuple(link["from"]), tuple(point),
                                      link.get("zoom",0) if reprint else 0))
                    return sorted(items)
                before, after = Counter(links(src, offset)), Counter(links(dst, 0))
                new = after - before
                added = Counter()
                for (target, _, _, _), count in new.items():
                    added[(index+1, target+1)] += count
                if before - after or added - expected:
                    raise ValueError(f"{label}. Изменились межлистовые ссылки")
                expected -= added
            offset += len(original)
        if expected:
            raise ValueError("Не хватает заявленных дополнительных переходов")
        return offset


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("merged", type=Path)
    parser.add_argument("sources", nargs="+", type=Path)
    parser.add_argument("--dpi", type=int, default=216)
    parser.add_argument("--reprint", action="store_true",
                        help="Сверить новую печать с одним PDF, включая закладки и положение текста")
    parser.add_argument("--add-link", action="append", nargs=2, type=int, default=[],
                        metavar=("FROM", "TO"), help="Дополнительный переход по номерам листов с единицы")
    args = parser.parse_args()
    try:
        count = check(args.merged, args.sources, args.dpi, map(tuple, args.add_link), reprint=args.reprint)
    except (ValueError, RuntimeError, OSError, TypeError, ImportError) as exc:
        print("Проверка не пройдена.", exc, file=sys.stderr)
        return 1
    print(f"Листов сверено {count}, разрешение {args.dpi} dpi")
    return 0


if __name__ == "__main__":
    sys.exit(main())
