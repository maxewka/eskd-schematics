"""Independently compare a merged PDF to ordered source PDFs."""
import argparse
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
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


def check(merged, sources, dpi=216, extra=()):
    import fitz
    if not sources or not 144 <= dpi <= 300:
        raise ValueError("Нужны исходные PDF и разрешение от 144 до 300 dpi")
    with ExitStack() as stack:
        def opened(path):
            pdf = stack.enter_context(fitz.open(path))
            if not pdf.is_pdf or pdf.needs_pass or not len(pdf):
                raise ValueError(f"Недоступен PDF {path}")
            return pdf
        result = opened(merged)
        originals = [opened(p) for p in sources]
        if len(result) != sum(map(len, originals)):
            raise ValueError("Неверное количество страниц в сборнике")
        expected = Counter(extra)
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
                for annots in (False, True) if src.first_annot or dst.first_annot else (True,):
                    def raster(page):
                        return page.get_pixmap(dpi=dpi, colorspace=fitz.csRGB, annots=annots)
                    a,b = raster(src),raster(dst)
                    if a.digest != b.digest and not near(a, b):
                        raise ValueError(f"{label}. Изображение отличается при {dpi} dpi")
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
                        items.append((link["page"] + shift, tuple(link["from"]), tuple(point)))
                    return sorted(items)
                before, after = Counter(links(src, offset)), Counter(links(dst, 0))
                new = after - before
                added = Counter()
                for (target, _, _), count in new.items():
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
    parser.add_argument("--add-link", action="append", nargs=2, type=int, default=[],
                        metavar=("FROM", "TO"), help="Дополнительный переход по номерам листов с единицы")
    args = parser.parse_args()
    try:
        count = check(args.merged, args.sources, args.dpi, map(tuple, args.add_link))
    except (ValueError, RuntimeError, OSError, TypeError, ImportError) as exc:
        print("Проверка не пройдена.", exc, file=sys.stderr)
        return 1
    print(f"Листов сверено {count}, разрешение {args.dpi} dpi")
    return 0


if __name__ == "__main__":
    sys.exit(main())
