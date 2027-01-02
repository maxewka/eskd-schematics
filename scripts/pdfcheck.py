"""PDF preflight, not a normative compliance test. Requires PyMuPDF."""
import argparse
import re
import pymupdf as fitz

MM = 25.4 / 72
FORMATS = {"A4": (210, 297), "A3": (297, 420), "A2": (420, 594),
           "A1": (594, 841), "A0": (841, 1189)}


POSITION = r"[A-Z]+[1-9][0-9]*"


def tokens(content, requested):
    # Inside a code, punctuation is literal. Exclude substrings of longer codes.
    edge = r"[\w./+\-‐‑–]"
    return {t for t in requested if re.search(r"(?<!"+edge+")"+re.escape(t)+
            r"(?![\w/+\-‐‑–]|\.[\w])", content)}


def reference_tolerance(length):
    """ГОСТ 2.301-68, table 3. Apply separately to each side."""
    return 1.5 if length <= 150 else 2 if length <= 600 else 3


def inspect(page, required=None, tol=.5, *, visible_only=False, requested=(), matched=None, group_sp=False):
    problems = []
    w, h = page.rect.width * MM, page.rect.height * MM
    fmt = next((name for name, dims in FORMATS.items()
                if all(abs(a-b) <= (reference_tolerance(b) if tol is None else tol) for a, b in zip(sorted((w, h)), dims))), None)
    if not fmt or required and fmt != required:
        problems.append("проверить размер листа")
    if fmt == "A4" and w > h and not group_sp:
        problems.append("А4 горизонтально, проверить применимость")
    media, crop = page.mediabox, page.cropbox
    if abs(media.width-crop.width) > 1 or abs(media.height-crop.height) > 1:
        problems.append("MediaBox и CropBox различаются, проверь обрезку")
    content = page.get_text()
    if not content.strip():
        problems.append("текст не извлекается, проверить визуально")
    if "\ufffd" in content:
        problems.append("ошибка кодировки или подстановка глифа")
    for item in page.get_text("words"):
        rect = fitz.Rect(item[:4]) * page.rotation_matrix
        if not (page.rect + (-1, -1, 1, 1)).contains(rect):
            problems.append(f"текст у обреза {item[4]!r}")
    fonts = page.get_fonts()
    for xref, ext, kind, name, *_ in fonts:
        if not xref or ext == "n/a" and kind != "Type3":
            problems.append(f"проверить встраивание {name}")
    if visible_only:
        from visualaudit import visible_labels
        visible = visible_labels(page)
        if not visible and content.strip():
            problems.append("извлечённый текст не подтверждён видимыми надписями")
        content = "\n".join(label.text for label in visible)
    if matched is not None:
        matched.update(tokens(content, requested))
    refs = set(re.findall(r"(?<!\w)" + POSITION + r"(?!\w)", content))
    return f"{fmt or '?'} {w:.2f} × {h:.2f} мм", refs, sorted(set(problems))


def read_version(page, form, first=True, *, visible_only=False):
    """Read graph 35 in a standard title block with selectable text."""
    w, h = page.rect.width * MM, page.rect.height * MM
    x = w - (15 if first else 25)
    top = h-5-((55 if form=="E3" else 40) if first else 15)
    chars = []
    if visible_only:
        from visualaudit import visible_labels
        words = ((label.rect, label.text) for label in visible_labels(page))
    else:
        words = ((fitz.Rect(word[:4]), word[4]) for word in page.get_text("words"))
    for box, text in words:
        rect = box * page.rotation_matrix
        a,b = (rect.x0+rect.x1)*MM/2,(rect.y0+rect.y1)*MM/2
        if x < a < x+10 and top+5 < b < top+15:
            chars.append((a,text))
    return "".join(t for _,t in sorted(chars))


def check_frame(page, form, first=True, electronic=False, zones=False, grid=None):
    """Raster probes of an ordinary one-sided form. These are engineering checks."""
    if form == "SP-B":
        from printgrid import group_check
        return group_check(page,first,electronic)
    # Keep the diagnostic bounded even if the page units are inappropriate for paper.
    if max(page.rect.width, page.rect.height) * MM > 1250:
        return ["размер вне поддерживаемых форматов А4–А0, рамка не проверена"]
    mm_scale = 6
    pix = page.get_pixmap(matrix=fitz.Matrix(mm_scale*MM, mm_scale*MM),
                          colorspace=fitz.csGRAY, alpha=False, annots=False)
    w, h = page.rect.width * MM, page.rect.height * MM
    x, b = w-190, h-5
    top = b-((55 if form=="E3" else 40) if first else 15)
    segments = [
        ("левая рамка",20,5,20,b), ("правая рамка",w-5,5,w-5,b),
        ("верхняя рамка",20,5,w-5,5), ("нижняя рамка",20,b,w-5,b),
        ("верх надписи",x,top,w-5,top), ("левый край надписи",x,top,x,b),
        ("графа документа",x+65,top,x+65,b),
    ]
    if first:
        segments += [("низ обозначения",x+65,top+15,w-5,top+15),
                     ("графа наименования",x+135,top+15,x+135,b)]
    else:
        segments += [("графа листа",x+175,top,x+175,b)]
    if electronic:
        vx = x+(175 if first else 165)
        segments += [("графа версии",vx,top,vx,top+15),
                     ("заголовок версии",vx,top+5,vx+10,top+5)]
    notes = []
    if form == "TE4" and grid is not None:
        from te4grid import checks
        extra, notes = checks(page, grid, MM)
        segments.extend(extra)
    elif form == "TE4":
        segments.extend((f"графа ТЭ4 x={a}",a,5,a,20) for a in (46,79,112,165))
    if form == "SP":
        segments.extend((f"графа СП x={a}",a,5,a,top) for a in (26,32,40,110,173,183))
        segments.append(("головка СП",20,20,205,20))
    if form == "PE3":
        segments.extend((f"графа ПЭ3 x={a}",a,5,a,top) for a in ((28,48,158,168) if zones else (40,150,160)))
    data = pix.samples_mv
    def dark(a, b):
        return 0 <= a < pix.width and 0 <= b < pix.height and data[b*pix.stride+a] < 170
    for label, x1, y1, x2, y2 in segments:
        count = round(max(abs(x1-x2),abs(y1-y2))*2)
        hits = contrast = 0
        if count <= 0:
            notes.append(f"{label}. Не определена длина линии")
            continue
        for i in range(count):
            u = (i+.5)/count
            a = round((x1+u*(x2-x1))*mm_scale)
            b = round((y1+u*(y2-y1))*mm_scale)
            if any(dark(a+j,b) if x1==x2 else dark(a,b+j) for j in range(-2,3)):
                hits += 1
                # A line needs light background as well as a dark centre. A black
                # rectangle cannot serve as every missing line of a title block.
                contrast += any(not (dark(a+j,b) if x1==x2 else dark(a,b+j))
                                for j in (-7, 7, -5, 5))
        if hits < .95*count:
            notes.append(f"{label}: линия обнаружена на {hits/count:.0%} длины")
        elif contrast < .5*count:
            notes.append(f"{label}. Линию нельзя отличить от сплошной заливки")
    if form == "TE4" and grid is None and any(n.startswith("графа ТЭ4") for n in notes):
        notes = [n for n in notes if not n.startswith("графа ТЭ4")]
        notes.append("ТЭ4. Штатная головка не подтверждена. Сверь форму или задай --te4-grid")
    return notes


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("pdf")
    cli.add_argument("--format", choices=FORMATS)
    cli.add_argument("--pages", type=int)
    cli.add_argument("--expect", nargs="+", help="Позиции из заглавных латинских букв и номера без начального нуля, например QF1")
    cli.add_argument("--expect-token", nargs="+", action="extend", help="Точные марки и артикулы, например B02 M636132C")
    cli.add_argument("--te4-grid", help="JSON с полосами ТЭ4 по листам, только для --form TE4")
    cli.add_argument("--visible-only", action="store_true",
                     help="Для меток и --version учитывать только видимые полные надписи")
    cli.add_argument("--paper-tolerance", action="store_true", help="Допуски сторон по таблице 3 ГОСТ 2.301-68")
    cli.add_argument("--form", choices=["E3","PE3","TE4","SP","SP-B"], help="Проверить рамку и часть граф, SP-B для групповой СП, формы 1б и 1в")
    cli.add_argument("--electronic", action="store_true", help="Проверить линии графы 35 вместе с --form")
    cli.add_argument("--zones", action="store_true", help="ПЭ3 с дополнительной графой Зона")
    cli.add_argument("--version", help="Ожидаемая версия в графе 35, подразумевает --electronic")
    cli.add_argument("--form1-pages", type=int, nargs="+", default=[],
                     help="Последующие листы Э3 с формой 1 вместо 2а")
    args = cli.parse_args()
    if args.form=="SP-B" and args.format not in (None,"A4"):
        cli.error("Для СП формы Б нужен формат A4")
    if args.version:
        args.electronic = True
    if args.zones and args.form!="PE3":
        cli.error("--zones требует --form PE3")
    if args.electronic and not args.form:
        cli.error("--electronic требует --form")
    for ref in args.expect or []:
        if not re.fullmatch(POSITION, ref):
            cli.error(f"{ref} вне формата --expect. Для марки используй --expect-token")
    requested = set(args.expect_token or [])
    if any(not t or re.search(r"\s", t) for t in requested):
        cli.error("--expect-token требует отдельные непустые коды без пробелов")
    if args.te4_grid and args.form != "TE4":
        cli.error("--te4-grid требует --form TE4")
    warnings, found, matched = 0, set(), set()
    with fitz.open(args.pdf) as doc:
        grids = [None]*len(doc)
        if args.te4_grid:
            from te4grid import read
            try:
                grids = read(args.te4_grid,len(doc))
            except (OSError,ValueError) as exc:
                cli.error(str(exc))
        if args.form1_pages and (args.form != "E3" or
                                 any(i < 2 or i > len(doc) for i in args.form1_pages)):
            cli.error("--form1-pages только для последующих листов --form E3")
        if args.pages and len(doc) != args.pages:
            print(f"Ожидалось листов {args.pages}, найдено {len(doc)}")
            warnings += 1
        for i, page in enumerate(doc, 1):
            size, refs, notes = inspect(page, args.format or ("A4" if args.form in ("PE3","TE4","SP","SP-B") else None),
                                        None if args.paper_tolerance else .5, visible_only=args.visible_only, requested=requested, matched=matched, group_sp=args.form=="SP-B")
            if args.form:
                full = i == 1 or i in args.form1_pages
                notes.extend(check_frame(page, args.form, full, args.electronic, args.zones, grids[i-1]))
                if args.form=="TE4":
                    if args.te4_grid:
                        print(f"ТЭ4, лист {i}. Только заданные линии и отмеченные поля до Y={grids[i-1][-1]['to']} мм. Состав и смысл данных сверь отдельно")
                    else:
                        print("ТЭ4. Только вертикали штатной головки. Строки и содержание не проверены")
                if args.version and read_version(page,args.form,full,visible_only=args.visible_only) != args.version:
                    notes.append("не найдена ожидаемая версия в графе 35")
            found.update(refs)
            warnings += len(notes)
            print(f"Лист {i}, {size}", *notes, sep=" | ")
    for ref in sorted(set(args.expect or []) - found):
        print(f"Не найдено в тексте PDF {ref}")
        warnings += 1
    for token in sorted(requested - matched):
        print(f"Не подтверждена маркировка {token}")
        warnings += 1
    raise SystemExit(int(warnings > 0))
