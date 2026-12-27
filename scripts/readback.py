"""Read back the generated first-page title blocks and check printed identity."""
import stamp


def _match(form, field, expected, actual):
    if "".join(expected.split()) != "".join(actual.split()):
        raise ValueError(f"{form}, {field}. Ожидалось {expected!r}, прочитано {actual!r}")


def list_code(cfg):
    """A shared E3 can refer to an individual PE3 with a different designation."""
    if "pe3_code" in cfg:
        code = cfg["pe3_code"]
        if (not isinstance(code, str) or not code.isprintable() or code != code.strip()
                or not code.endswith("ПЭ3") or not code[:-3].strip() or code.endswith("ППЭ3")):
            raise ValueError("Проверь полное обозначение pe3_code с суффиксом ПЭ3")
        return code
    return cfg["code"].strip()[:-2] + "ПЭ3"


def check_pdf_stamp(page, form, cfg):
    """Use baselines instead of PDF font boxes, which can span several rows."""
    fields = stamp.validate(cfg.get("stamp"))
    organization = cfg.get("organization", "")
    version = str(cfg.get("version") or "").strip()
    code = cfg["code"].strip()
    if form == "PE3":
        code = list_code(cfg)
    mm = 25.4 / 72
    x = round(page.rect.width * mm) - 190
    y = round(page.rect.height * mm) - (60 if form == "E3" else 45)
    chars = [(c["origin"][0]*mm, c["origin"][1]*mm, c["c"])
             for b in page.get_text("rawdict", flags=0)["blocks"] for line in b.get("lines", [])
             for s in line["spans"] for c in s["chars"]]

    def cell(left, top, width, height):
        return "".join(c for a,b,c in chars
                       if left <= a-x < left+width and top <= b-y < top+height)

    _match(form, "обозначение", code, cell(65, 0, 110 if version else 120, 15))
    if version:
        _match(form, "графа 35", version, cell(175, 5, 10, 10))
    if form == "E3":
        _match(form, "верхнее обозначение", code, cell(20-x, 5-y, 70, 14))
        _match(form, "наименование", cfg["name"], cell(65, 15, 70, 10))
    else:
        _match(form, "наименование", cfg["name"], cell(65, 15, 70, 17))
    if not fields and not organization:
        return
    rows = (25, 30, 35, 45, 50) if form == "E3" else (15, 20, 25, 30, 35)
    if fields:
        for key, top in zip(stamp.ROLE_KEYS, rows):
            _match(form, key, fields.get(key, ""), cell(17, top, 23, 5))
    lines = stamp.organization_lines(organization, fields)
    top = 40 if form == "E3" else 25
    if len(lines) == 2:
        for i, line in enumerate(lines):
            _match(form, ("organization", "group")[i], line, cell(135, top+7.5*i, 50, 7.5))
    else:
        _match(form, "организация / группа", "".join(lines), cell(135, top, 50, 15))


def check_workbook(path, cfg, pages, font_path=None):
    """Check what was actually serialized in the workbook, independently of cell IDs."""
    from openpyxl import load_workbook
    from pe3xlsx import DIGIT_PX, PX_PER_MM
    from fontTools.ttLib import TTFont
    fields = stamp.validate(cfg.get("stamp"))
    family = None
    if font_path:
        with TTFont(font_path) as face:
            family = face["name"].getDebugName(1)
    book = load_workbook(path)
    try:
        if len(book.worksheets) != pages:
            raise ValueError("Разное число страниц ПЭ3 в Excel и PDF")
        for i, sheet in enumerate(book, 1):
            values = {}
            x = 8
            xs = {}
            for dim in sorted(sheet.column_dimensions.values(), key=lambda d: d.min):
                xs[dim.min] = round(x, 2)
                x += dim.width * DIGIT_PX / PX_PER_MM
            y = 5
            for row in sheet.rows:
                for c in row:
                    if c.value is None:
                        continue
                    if c.data_type == "f":
                        raise ValueError(f"Формула в ПЭ3, лист {i}, {c.coordinate}")
                    if family and c.font.name != family:
                        raise ValueError(f"Подмена шрифта в ПЭ3, лист {i}, {c.coordinate}")
                    values[xs[c.column],round(y*2)/2] = str(c.value)
                y += sheet.row_dimensions[row[0].row].height * 25.4 / 72
            _match("XLSX", f"обозначение на листе {i}", list_code(cfg),
                   values.get((85, 252 if i == 1 else 277), ""))
            version = str(cfg.get("version") or "").strip()
            _match("XLSX", f"версия на листе {i}", version,
                   values.get((195,257) if i == 1 else (185,282), ""))
            if i == 1:
                title = "".join(values.get((85,t), "") for t in (267, 275))
                _match("XLSX", "наименование", cfg["name"], title)
                for j, key in enumerate(stamp.ROLE_KEYS):
                    _match("XLSX", key, fields.get(key, ""), values.get((37, 267+5*j), ""))
                lines = stamp.organization_lines(cfg.get("organization", ""), fields)
                for j, text in enumerate(lines):
                    _match("XLSX", "организация / группа", text, values.get((155,277+7.5*j), ""))
    finally:
        book.close()


def add_workbook(source, destination, cfg, result, font=None):
    """Build the editable list and verify the same page breaks as the printed list."""
    import pe3xlsx
    import listcheck
    pages, qty = pe3xlsx.generate(
        source, destination, cfg["name"], list_code(cfg),
        organization=cfg.get("organization", ""), version=cfg.get("version", ""),
        compact=cfg.get("compact", False), groups=cfg.get("groups", {}),
        stamp=cfg.get("stamp"), font_path=font)
    if (pages, qty) != (result["pages_PE3"], result["positions"]):
        raise ValueError("Сверь число листов ПЭ3 и итоговое количество в XLSX и PDF")
    check_workbook(destination, cfg, pages, font)
    lists = listcheck.check(source, destination, groups=cfg.get("groups", {}))
    if (lists["positions"], lists["pages"]) != (qty, pages):
        raise ValueError("Повторное чтение XLSX дало другой итог")
    printed = result["pdf_list_checked"]
    for key in ("positions_by_page", "entries", "separators"):
        if lists[key] != printed[key]:
            raise ValueError(f"В PDF и Excel разная разбивка ПЭ3. Проверь {key}")
    result["xlsx_checked"] = lists
