"""Check rendered page format and actual text fonts. Not a compliance certificate."""
import argparse
import pymupdf as pdf

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("file")
parser.add_argument("format", choices=["A3", "A4"])
parser.add_argument("pages", type=int)
parser.add_argument("--font", default="GOST", help="Case-insensitive substring")
args = parser.parse_args()
expected = {"A3":(420,297), "A4":(210,297)}[args.format]
issues = []
with pdf.open(args.file) as doc:
    if len(doc) != args.pages or not len(doc):
        issues.append(f"{len(doc)} pages, expected {args.pages}")
    for page in doc:
        number = page.number + 1
        size = tuple(x*25.4/72 for x in (page.rect.width,page.rect.height))
        if max(abs(x-y) for x,y in zip(size,expected)) > .2:
            issues.append(f"p. {number}: {size} mm")
        fonts = {s["font"] for b in page.get_text("dict",flags=pdf.TEXTFLAGS_TEXT)["blocks"]
                 for l in b.get("lines", []) for s in l["spans"] if s["text"].strip()}
        unexpected = [name for name in fonts if args.font.casefold() not in name.casefold()]
        if not fonts or unexpected:
            issues.append(f"p. {number}: unexpected fonts {unexpected} or no searchable text")
        if page.get_pixmap(dpi=36, colorspace=pdf.csGRAY).is_unicolor:
            issues.append(f"p. {number}: empty page")
if issues:
    raise SystemExit("\n".join(issues))
print(f"{args.file}: {args.pages} x {args.format}, {args.font}, OK")
