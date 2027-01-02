"""Check rendered page format and actual text fonts. Not a compliance certificate."""
import argparse
from contextlib import ExitStack
from collections import Counter
import pymupdf as pdf
MM = 25.4/72


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    parser.add_argument("format", choices=["A3", "A4"])
    parser.add_argument("pages", type=int)
    parser.add_argument("--font", default="GOST", help="Case-insensitive substring")
    parser.add_argument("--orientation", choices=["portrait","landscape","either"],
                        help="Проверять видимую рамку и единое направление всех страниц")
    parser.add_argument("--imposed-from", metavar="A4.pdf",
                        help="Сверить каждую половину А3 с исходной последовательностью А4")
    args = parser.parse_args()
    if args.imposed_from and args.format!="A3":
        parser.error("--imposed-from требует A3")
    if args.pages<1:
        parser.error("Нужно положительное число страниц")
    if args.orientation or args.imposed_from:
        from printgrid import frame, halves, missing, raster
    issues = []
    paired = []
    with ExitStack() as stack:
        try:
            doc = stack.enter_context(pdf.open(args.file))
            source = stack.enter_context(pdf.open(args.imposed_from)) if args.imposed_from else None
            if any(not f.is_pdf or f.needs_pass or not len(f) for f in (doc,source) if f is not None):
                parser.error("Нужен непустой доступный PDF")
        except (OSError,ValueError,RuntimeError) as exc:
            parser.error(str(exc))
        if len(doc) != args.pages:
            issues.append(f"{len(doc)} pages, expected {args.pages}")
        if source is not None and (len(source)+1)//2!=len(doc):
            issues.append(f"p. {min(len(doc),(len(source)+1)//2)+1}: число страниц А3 не соответствует оригиналу")
        orientation = args.orientation or ("portrait" if args.format=="A4" else "landscape")
        if orientation=="either":
            votes = Counter(p.rect.width<p.rect.height for p in doc)
            if votes[True]==votes[False]:
                issues.append("Смешаны направления страниц. Укажи требуемое направление")
                issues.extend(f"p. {p.number+1}: {p.rect.width*MM:.2f} × {p.rect.height*MM:.2f} mm" for p in doc)
            portrait = votes.most_common(1)[0][0]
        else:
            portrait = orientation=="portrait"
        short,long = {"A3":(297,420), "A4":(210,297)}[args.format]
        expected = (short,long) if portrait else (long,short)
        for page in doc:
            number = page.number + 1
            size = tuple(x*MM for x in (page.rect.width,page.rect.height))
            if max(abs(x-y) for x,y in zip(size,expected)) > .2:
                issues.append(f"p. {number}: {size} mm")
                continue
            fonts = {s["font"] for b in page.get_text("dict",flags=pdf.TEXTFLAGS_TEXT)["blocks"]
                     for l in b.get("lines", []) for s in l["spans"] if s["text"].strip()}
            unexpected = [name for name in fonts if args.font.casefold() not in name.casefold()]
            if not fonts or unexpected:
                issues.append(f"p. {number}: unexpected fonts {unexpected} or no searchable text")
            if page.get_pixmap(dpi=36, colorspace=pdf.csGRAY).is_unicolor:
                issues.append(f"p. {number}: empty page")
            if not args.orientation and source is None:
                continue
            notes = []
            if source is None:
                notes = missing(raster(page),frame(*expected,binding_top=args.format=="A4" and not portrait))
            if args.format=="A3" and (source is not None or notes):
                pair_notes = list(halves(page,portrait,source))
                if source is not None or not pair_notes:
                    paired.append(number)
                    notes = pair_notes
                else:
                    notes = ["рамка А3 или раскладка А4 — "+s for s in pair_notes]
            issues.extend(f"p. {number}: {s}" for s in notes)
        if paired and source is None:
            print("Рамки отдельных А4 на А3. Для проверки состава и порядка укажи --imposed-from")
        if issues:
            raise SystemExit("\n".join(issues))
        if source is not None:
            print(f"Листы А4 сверены в порядке оригинала. Всего {len(source)}")
    print(f"{args.file}: {args.pages} x {args.format}, {args.font}, OK")


if __name__=="__main__":
    main()
