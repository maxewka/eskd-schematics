"""Общий текст черновиков, печатные страницы и редактируемые абзацы."""
from dataclasses import dataclass
import re

import pymupdf as fitz
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas

from pe3pdf import Sheet
from printfont import check_face
from textdocs_trace import gap


# Обычный пробел в числе с единицей заменяется неразрывным в обоих носителях.
_UNIT = re.compile(
    r"(?<=\d) +(?=(?:°[CС]|%|(?:мк|[пнмкМГТpuµμnmkMG])?"
    r"(?:Ом|Вт|Гн|Гц|Ф|В|А|с|м|F|Ω|V|A|W|H|Hz|s|m))(?=$|[\s,.:;!?)/]))"
)
_HEIGHT = {"title": 5, "heading": 5, "entry": 3.5, "text": 3.5}
_STEP = {"title": 11, "heading": 10, "entry": 8, "text": 7}
_BEFORE = {"title": 0, "heading": 4, "entry": 2, "text": 1}


def _prepare(text):
    return _UNIT.sub("\u00a0", text.replace("\r\n", "\n").replace("\r", "\n"))


def _indent(blocks):
    in_entry = False
    for role, _ in blocks:
        if role != "text":
            in_entry = role == "entry"
        yield 5 if in_entry and role == "text" else 0


def word(destination, blocks, family, italic, ratio):
    doc = Document()
    # A manual break ends a paragraph line in the input, including in Word.
    compat = doc.settings.element.find(qn("w:compat"))
    if compat is None:
        compat = OxmlElement("w:compat")
        doc.settings.element.append(compat)
    if compat.find(qn("w:doNotExpandShiftReturn")) is None:
        compat.append(OxmlElement("w:doNotExpandShiftReturn"))
    section = doc.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.left_margin, section.right_margin = Mm(25), Mm(10)
    section.top_margin, section.bottom_margin = Mm(20), Mm(18)
    section.header_distance, section.footer_distance = Mm(9), Mm(8)
    doc.core_properties.title = blocks[0][1]
    doc.core_properties.author = ""

    def format_font(run, height):
        run.font.name, run.font.size = family, Pt(height * mm * ratio)
        run.font.italic, run.font.bold = italic, False
        run.font.color.rgb = RGBColor(0, 0, 0)

    format_font(section.header.paragraphs[0].add_run("ЧЕРНОВИК"), 2.5)
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    format_font(footer.add_run("Лист "), 2.5)
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    footer._p.append(field)
    format_font(doc.styles["Footer"], 2.5)
    format_font(doc.styles["Normal"], 3.5)
    expected = []
    for (role, text), indent in zip(blocks, _indent(blocks)):
        para = doc.add_paragraph(style={"heading": "Heading 1", "entry": "Heading 2"}.get(role, "Normal"))
        if role == "text":
            para.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        expected.append(_prepare(text))
        format_font(para.add_run(expected[-1]), _HEIGHT[role])
        layout = para.paragraph_format
        layout.keep_with_next = role != "text"
        layout.keep_together = role != "text"
        layout.widow_control = True
        layout.space_before, layout.space_after = Mm(_BEFORE[role]), Mm(0)
        layout.left_indent = Mm(indent)
        layout.line_spacing = Mm(_STEP[role])
    doc.save(destination)
    saved = Document(destination)
    if [p.text for p in saved.paragraphs] != expected:
        raise ValueError(f"{destination.name}. Не удалось подтвердить текст DOCX")
    section = saved.sections[0]
    for para in [*saved.paragraphs, *section.header.paragraphs, *section.footer.paragraphs]:
        for run in para.runs:
            if run.text and (run.font.name != family or run.font.italic != italic):
                raise ValueError(f"{destination.name}. Изменилось начертание в DOCX")


@dataclass(frozen=True)
class Line:
    block: int
    x: int
    y: int
    text: str
    height: float
    extra_space: float = 0


def _paragraph(part, font, width, height):
    """Minimise excessive spacing. Keep hard spaces inside a word on reflow."""
    greedy = font.wrap(part, width, height)
    if len(greedy) < 2:
        return [(line, 0) for line in greedy]
    tokens = re.findall(r"[^ \t]+", part.strip())
    words = [word.replace("\u00a0"," ").replace("\u202f"," ") for word in tokens]
    # The final line never needs justification. Penalise avoidable lone words
    # and large gaps, without scaling the font to fit a column.
    best = [None] * (len(words)+1)
    best[-1] = (0,0,"",0)
    widths = {}
    for i in reversed(range(len(words))):
        for j in range(i+1, len(words)+1):
            line = " ".join(words[i:j])
            if line not in widths:
                a,_,c,_ = font.bounds(line,height)
                widths[line] = c-a
            free = width-widths[line]
            if free < 0:
                break
            final = j == len(words)
            space = free/max(1,line.count(" "))
            cost = 1 + best[j][0]
            if final:
                cost += 2 if j-i == 1 else 0
            else:
                cost += space**2
            if best[i] is None or cost < best[i][0]:
                best[i] = (cost,j,line,0 if final or j-i==1 or space>height else space)
    result = []
    i = 0
    while i < len(words):
        _,i,line,space = best[i]
        result.append((line,space))
    return result


def _layout(blocks, font):
    indents = list(_indent(blocks))
    wrapped = []
    for (role, text), indent in zip(blocks, indents):
        try:
            lines = []
            for part in _prepare(text).split("\n"):
                if part.strip():
                    if role == "text":
                        lines.extend(_paragraph(part, font, 174-indent, _HEIGHT[role]))
                    else:
                        lines.extend((s,0) for s in font.wrap(part, 174-indent, _HEIGHT[role]))
                elif lines and lines[-1][0]:
                    # Сохраняем отбивку абзацев без пустых листов.
                    lines.append(("",0))
        except ValueError as exc:
            raise ValueError(str(exc).replace("исходном CSV", "исходном JSON")) from exc
        if not lines:
            raise ValueError("Пустой абзац")
        wrapped.append(lines)

    def reserve(i):
        """От центра первой строки до последней из связанных строк."""
        role = blocks[i][0]
        if role == "text":
            n = len(wrapped[i])
            if n == 3:
                return 2*_STEP[role]
            return _STEP[role] if n > 1 else 0
        height = _STEP[role] * len(wrapped[i])
        if i+1 == len(blocks):
            return height - _STEP[role]
        if role == "entry":
            # Короткую запись оставляем целиком. Длинную разрешаем разбить.
            total = height
            for j in range(i+1, len(blocks)):
                if blocks[j][0] != "text":
                    break
                total += _BEFORE["text"] + _STEP["text"] * len(wrapped[j])
                if total > 90:
                    break
            if total <= 90:
                return total - _STEP["text"]
        return height + _BEFORE[blocks[i+1][0]] + reserve(i+1)

    pages = [[]]
    y = 21
    bottom = 243
    for i, (role, _) in enumerate(blocks):
        if pages[-1]:
            y += _BEFORE[role]
        if pages[-1] and y + reserve(i) > bottom:
            pages.append([])
            y, bottom = 21, 268
        offset = 0
        step = _STEP[role]
        while offset < len(wrapped[i]):
            left = len(wrapped[i]) - offset
            count = min(left, (bottom-y)//step + 1)
            if left-count == 1 and count >= 2:
                count -= 1
            for line, extra in wrapped[i][offset:offset+count]:
                if not line and not pages[-1]:
                    continue
                pages[-1].append(Line(i, 25+indents[i], y, line, _HEIGHT[role], extra))
                y += step
            offset += count
            if offset < len(wrapped[i]):
                pages.append([])
                y, bottom = 21, 268
    return pages


def paginate(blocks, font):
    """Совместимый вид списка страниц для внешней проверки макета."""
    return [[(row.y, row.text, row.height) for row in page] for page in _layout(blocks, font)]


def _stamp_value(obj, key):
    value = obj.get(key)
    return "" if gap(value) else " ".join(value.split())


def render_pdf(destination, blocks, kind, product, doc, font, postscript, anchors):
    pages = _layout(blocks, font)
    if (" ".join(line.text for page in pages for line in page).split()
            != " ".join(text for _, text in blocks).split()):
        raise ValueError(f"{kind}. При переносе строк изменился текст")
    canvas = Canvas(str(destination), pagesize=(210*mm, 297*mm), initialFontName=font.key, invariant=1)
    canvas.setTitle(f"Черновик. {blocks[0][1]}. {product['name']}")
    canvas.setAuthor(_stamp_value(product, "organization"))
    sheet = Sheet(canvas, font)
    by_block = {i: ref for ref in anchors.values() for i in range(ref["start"], ref["stop"])}
    last_block = None
    current = ""
    for i, page in enumerate(pages, 1):
        canvas.scale(mm, mm)
        canvas.setLineWidth(.6)
        canvas.rect(20, 5, 185, 287)
        header = f"ЧЕРНОВИК   /   {kind}"
        if current and blocks[page[0].block][0] == "text":
            header += f"   /   Продолжение п. {current}"
        sheet.label(25, 11, 175, header, (2.5,), left=True)
        for row in page:
            if row.block in by_block:
                targets = by_block[row.block]["pages"]
                if not targets or targets[-1] != i:
                    targets.append(i)
            role, text = blocks[row.block]
            if row.block != last_block and role in ("heading", "entry"):
                current = text.split()[0]
                key = f"p{row.block}"
                canvas.bookmarkPage(key, fit="XYZ", left=0, top=(297-row.y+7)*mm, zoom=0)
                canvas.addOutlineEntry(text, key, level=int(role == "entry"))
            last_block = row.block
            sheet.label(row.x, row.y, 200-row.x, row.text, (row.height,), left=True,
                        room=9 if row.height == 5 else 6.5, word_space=row.extra_space)
        top = 252 if i == 1 else 277
        sheet.line(20, top, 205, top)
        name = product.get("stamp_name") or product["name"]
        org = _stamp_value(product, "stamp_organization") or _stamp_value(product, "organization")
        sheet.stamp(i, len(pages), name, _stamp_value(doc, "code"), org,
                    _stamp_value(doc, "version"), blocks[0][1])
        canvas.showPage()
    canvas.save()
    with fitz.open(destination) as saved:
        check_face(saved, postscript)
        if len(saved) != len(pages):
            raise ValueError(f"{kind}. Изменилось число страниц")
        for page, lines in zip(saved, pages):
            # Сверяем границы слов и порядок строк отдельно от реквизитов штампа.
            clip = fitz.Rect(22*mm, 14*mm, 204*mm, (251 if page.number == 0 else 276)*mm)
            actual = page.get_text(clip=clip)
            expected = " ".join(row.text for row in lines)
            if actual.split() != expected.split():
                raise ValueError(f"{kind}. Не удалось подтвердить текст PDF на листе {page.number+1}")
    return len(pages)
