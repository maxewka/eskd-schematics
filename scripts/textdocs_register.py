"""Реестр связей ТУ и ПМ с навигацией по полям исходных данных."""
from textwrap import TextWrapper
from itertools import zip_longest

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.hyperlink import Hyperlink
from openpyxl.worksheet.properties import PageSetupProperties

from textdocs_trace import CHECK_FIELDS, METHOD_FIELDS, TEST, MISSING, limits_text, links, prefixes


def _chunks(value, width):
    """Сохранить длинные поля целиком, не полагаясь на автоподбор высоты Excel."""
    wrapper = TextWrapper(width=max(5, int(width*.75)), expand_tabs=False,
                          replace_whitespace=False, drop_whitespace=False, break_on_hyphens=False)
    lines = []
    for part in str(value).splitlines(keepends=True):
        lines.extend(wrapper.wrap(part) or [""])
    for i in range(0, len(lines), 14):
        yield "".join(lines[i:i+14]), len(lines[i:i+14])


class RegisterSheet:
    def __init__(self, book, name, title, caption, columns, family, italic):
        self.sheet = ws = book.create_sheet(name)
        self.widths = [width for _, width in columns]
        self.family, self.italic = family, italic
        ws.sheet_view.showGridLines = False
        ws.freeze_panes = "C4"
        ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
        ws.page_setup.orientation = "landscape"
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.print_title_rows = "1:3"
        ws.oddFooter.right.text = "&P / &N"
        ws.oddFooter.right.font = family + (",Italic" if italic else ",Regular")
        for i, width in enumerate(self.widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = width
        for row, text in enumerate((title, caption), 1):
            ws.merge_cells(start_row=row, end_row=row, start_column=1, end_column=len(columns))
            self.cell(row, 1, text, "15334B" if row == 1 else "E6EFF4", header=row == 1)
            ws.row_dimensions[row].height = 30
        for j, (label, _) in enumerate(columns, 1):
            self.cell(3, j, label, "225F61", header=True)
        ws.row_dimensions[3].height = 38
        self.row = 4

    def cell(self, i, j, value, fill, *, header=False, target=None):
        c = self.sheet.cell(i, j)
        if value:
            c.value = value
            c.data_type = "s"  # Включая =..., #N/A и похожие на дату номера.
        c.font = Font(name=self.family, italic=self.italic, size=14 if header else 12,
                      color="FFFFFF" if header else "005F86" if target else "152C3A",
                      underline="single" if target else None)
        c.fill = PatternFill("solid", fgColor=fill)
        c.alignment = Alignment(vertical="center", wrap_text=True, indent=1)
        if target:
            c.hyperlink = Hyperlink(ref=c.coordinate, location=target, display=value)

    def append(self, values, *, target=None, highlight=None, repeat=()):
        if len(values) != len(self.widths):
            raise ValueError(f"{self.sheet.title}. Проверь число граф")
        start = self.row
        parts = [_chunks(v, width) for v, width in zip(values, self.widths)]
        for chunk in zip_longest(*parts, fillvalue=("", 1)):
            for j, (text, _) in enumerate(chunk, 1):
                if not text and j in repeat:
                    text = values[j-1]
                color = "F0F6F8" if start % 2 == 0 else "FFFFFF"
                if highlight and highlight[0] == j:
                    color = highlight[1]
                self.cell(self.row, j, text, color, target=target if j == 1 and text else None)
            self.sheet.row_dimensions[self.row].height = 12 + 19*max(n for _, n in chunk)
            self.row += 1
        return start

    def finish(self):
        ws = self.sheet
        ws.auto_filter.ref = f"A3:{get_column_letter(len(self.widths))}{self.row-1}"
        ws.print_area = f"A1:{get_column_letter(len(self.widths))}{self.row-1}"


def _ref(row, kind, section):
    location = row["references"][kind][section]
    pages = location["pages"]
    span = str(pages[0]) if pages[0] == pages[-1] else f"{pages[0]}–{pages[-1]}"
    return f"{location['clause']} / л. {span}"


def _details(req, test, testing, pm):
    req_path, test_path = prefixes(req, test)
    yield "Требование", req.get("requirement", MISSING), req_path+".requirement"
    if "source" in req:
        yield "Источник", req["source"], req_path+".source"
    if "limits" in req or (pm and test and "criterion_limits" in test):
        yield "Пределы ТУ", limits_text(req.get("limits", {})), req_path+".limits"
    if not testing:
        return
    if not test:
        yield "Проверка", MISSING, test_path
        return
    for field in (CHECK_FIELDS if pm else METHOD_FIELDS):
        yield TEST[field], test.get(field, MISSING), test_path+"."+field
        if field == "criterion" and ("criterion_limits" in test or "limits" in req):
            yield "Пределы ПМ", limits_text(test.get("criterion_limits", {})), test_path+".criterion_limits"


def register(destination, report, requirements, family, italic):
    trace = report["trace"]
    docs = report["documents"]
    book = Workbook()
    book.remove(book.active)
    book.properties.creator = ""
    book.properties.title = "Реестр требований и проверок"
    refs = [(k, section, label) for k, section, label in [
        ("ТУ", "requirements", "ТУ, требование"), ("ТУ", "methods", "ТУ, метод"),
        ("ПМ", "checks", "ПМ"), ("РЭ", "requirements", "РЭ"), ("ПС", "requirements", "ПС")
    ] if k in docs]
    testing = "ТУ" in docs or "ПМ" in docs
    pm = "ПМ" in docs
    total = sum(len(doc["gaps"])+len(doc["conflicts"]) for doc in docs.values())
    main = RegisterSheet(book, "Связи",
                         f"ЧЕРНОВИК   /   Требований {trace['requirements']}   /   Проверок {trace['tests']}   /   Замечаний {total}",
                         "Нажми на код требования для перехода к данным. Пункты и листы относятся к PDF.",
                         [("Требование", 18), ("Проверка", 16), ("Поля связи", 20)] +
                         [(label, 17) for _, _, label in refs] + [("Пределы ТУ и ПМ", 22)], family, italic)
    details = RegisterSheet(book, "Содержание", "Исходные данные для связей",
                            "Исправления вноси в JSON. Нажми на код требования для возврата к связи.",
                            [("Требование", 18), ("Проверка", 16), ("Поле", 25), ("Значение", 75),
                             ("Путь в JSON", 37)], family, italic)
    issues = RegisterSheet(book, "Замечания", "Пробелы и расхождения по документам",
                           "Проверка касается заполнения полей и явно заданных пределов. Результаты испытаний не подтверждены.",
                           [("Документ", 16), ("Замечание", 23), ("Путь в JSON", 42),
                            ("Что проверить", 83)], family, italic)
    titles = {"product": "Изделие", "designation": "Обозначение", "variant": "Исполнение", "revision": "Ревизия"}
    for key, title in titles.items():
        details.append(["", "", title, report[key] or MISSING, "product."+("name" if key == "product" else key)])
    for kind, doc in docs.items():
        for key, label in (("code", "Обозначение"), ("version", "Версия")):
            details.append(["", "", kind+" / "+label, doc[key] or MISSING, kind+"."+key])
        for path in doc["gaps"]:
            issues.append([kind, "Пробел", path, "Уточнить значение по источнику."], highlight=(2, "FFF0D0"))
        for issue in doc["conflicts"]:
            issues.append([kind, "Расхождение", issue["path"], issue["message"]], highlight=(2, "FBD8D1"))
    if issues.row == 4:
        issues.append(["", "", "", "В выбранных полях пробелы и расхождения не обнаружены."])
    bounds = {"not_selected": "ПМ не выбрана", "text": "Только текст",
              "review": "Сверить", "equal": "Совпадают"}
    pairs = links(requirements) if testing else ((req, None) for req in requirements.values())
    for row, (req, test) in zip(trace["rows"], pairs):
        ids = [row["requirement_id"], row["test_id"] or ""]
        status, fill = "Заполнены", "D9F0E7"
        if row["conflicts"]:
            status, fill = "Расхождение", "FBD8D1"
        elif testing and not row["test_id"]:
            status, fill = "Нет проверки", "FFF0D0"
        elif row["gaps"]:
            status, fill = "Уточнить", "FFF0D0"
        locations = [_ref(row, k, section) for k, section, _ in refs]
        address = main.append([*ids, status, *locations, bounds[row["bounds"]]],
                              target=f"'Содержание'!A{details.row}", highlight=(3, fill))
        for label, value, path in _details(req, test, testing, pm):
            details.append([*ids, label, value, path], target=f"'Связи'!A{address}", repeat=(1, 2, 3, 5))
    if not trace["rows"]:
        main.append([MISSING, "", "Нет требований"] + [""]*(len(refs)+1), highlight=(3, "FFF0D0"))
    for sheet in (main, details, issues):
        sheet.finish()
    book.save(destination)
    book.close()
    # Проверить фактическое содержимое, в том числе типы пользовательских значений.
    check = load_workbook(destination)
    try:
        if book.sheetnames != check.sheetnames:
            raise ValueError("Изменился состав листов реестра")
        for original, saved in zip(book, check):
            if original.dimensions != saved.dimensions:
                raise ValueError(f"{saved.title}. Изменилась область данных реестра")
            for a, b in zip(original.rows, saved.rows):
                if any(c.value and (c.font.name != family or c.font.italic != italic) for c in b):
                    raise ValueError(f"{saved.title}. Изменилось начертание в Excel")
                if [c.value for c in a] != [c.value for c in b] or any(c.data_type in ("f", "e") for c in b):
                    raise ValueError(f"{saved.title}. Изменены данные при записи Excel")
    finally:
        check.close()
