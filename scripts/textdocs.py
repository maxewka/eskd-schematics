"""Черновики ТУ, ПМ, РЭ и ПС из единого описания изделия."""
import argparse
import json
from pathlib import Path
import tempfile

import fitz
from docx import Document
from docx.shared import Mm, Pt, RGBColor
from fontTools.ttLib import TTFont, TTLibError
from reportlab.lib.units import mm
from reportlab.pdfbase.ttfonts import TTFError
from reportlab.pdfgen.canvas import Canvas

from fontpaths import drawing_font
from pe3pdf import Lettering, Sheet
from printfont import check_face


# Состав рабочих разделов уточняют по ТЗ. Поля с точкой берутся из общей части.
TITLES = {
    "ТУ": ("TU", "Технические условия"),
    "ПМ": ("PM", "Программа и методика испытаний"),
    "РЭ": ("RE", "Руководство по эксплуатации"),
    "ПС": ("PS", "Паспорт"),
}
SECTIONS = {
    "ТУ": [
        ("Область применения", "product.purpose"),
        ("Технические требования", "requirements"),
        ("Комплектность", "product.contents"),
        ("Маркировка и упаковка", "packaging"),
        ("Требования безопасности", "product.safety"),
        ("Требования охраны окружающей среды", "environment"),
        ("Правила приёмки", "acceptance"),
        ("Методы контроля", "methods"),
        ("Транспортирование и хранение", "product.storage"),
        ("Указания по эксплуатации", "product.conditions"),
        ("Гарантии изготовителя", "product.warranty"),
    ],
    "ПМ": [
        ("Объект испытаний и отбор образцов", "samples"),
        ("Цель испытаний", "goal"),
        ("Общие положения", "basis"),
        ("Объём и последовательность испытаний", "scope"),
        ("Условия и порядок проведения", "conditions"),
        ("Требования безопасности при испытаниях", "safety"),
        ("Материально-техническое обеспечение", "equipment"),
        ("Метрологическое обеспечение", "metrology"),
        ("Показатели, методы и критерии оценки", "checks"),
        ("Отчётность", "reporting"),
    ],
    "РЭ": [
        ("Назначение", "product.purpose"),
        ("Технические характеристики", "requirements"),
        ("Состав изделия", "product.contents"),
        ("Устройство и работа", "operation"),
        ("Меры безопасности", "product.safety"),
        ("Эксплуатационные ограничения", "product.conditions"),
        ("Подготовка к использованию", "preparation"),
        ("Использование по назначению", "usage"),
        ("Возможные неисправности и действия оператора", "faults"),
        ("Техническое обслуживание", "maintenance"),
        ("Текущий ремонт", "repair"),
        ("Хранение и транспортирование", "product.storage"),
        ("Утилизация", "product.disposal"),
    ],
    "ПС": [
        ("Изготовитель", "manufacturer"),
        ("Заводской номер", "serial"),
        ("Дата изготовления", "manufactured"),
        ("Основные технические данные", "requirements"),
        ("Комплектность", "product.contents"),
        ("Ресурсы и сроки службы", "lifetime"),
        ("Гарантии изготовителя", "product.warranty"),
        ("Консервация", "preservation"),
        ("Свидетельство об упаковывании", "packing_record"),
        ("Свидетельство о приёмке", "acceptance_record"),
        ("Сведения об утилизации", "product.disposal"),
    ],
}
IDENTITY = {
    "designation": "Обозначение изделия", "variant": "Исполнение",
    "revision": "Ревизия изделия", "organization": "Разработчик",
    "source": "Основание и редакция исходных данных",
}
TEST = {
    "requirement": "Требование", "mode": "Режим", "method": "Метод",
    "accuracy": "Точность измерения", "criterion": "Критерий",
    "record": "Запись в протоколе",
}
SPECIAL = {"checks", "methods", "requirements"}
MISSING = "[Уточнить]"


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Повтор ключа {key!r}")
        result[key] = value
    return result


def _fields(obj, keys, path):
    if not isinstance(obj, dict):
        raise ValueError(f"{path}. Ожидается объект JSON")
    unknown = obj.keys() - keys
    if unknown:
        raise ValueError(f"{path}. Неизвестные поля {sorted(unknown)}")
    result = {}
    for key, value in obj.items():
        if value is None:
            continue
        if not isinstance(value, str) or any(not c.isprintable() and c not in "\r\n\t\xa0\u202f" for c in value):
            raise ValueError(f"{path}.{key}. Нужна строка или null")
        text = value.strip()
        if text and text != MISSING:
            result[key] = text
    return result


def load(source):
    raw = json.loads(source.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
    if not isinstance(raw, dict) or raw.keys() - {"product", "requirements", *TITLES}:
        raise ValueError("Ожидаются product, requirements и документы ТУ, ПМ, РЭ, ПС")
    common = {key.split(".")[1] for sections in SECTIONS.values()
              for _, key in sections if key.startswith("product.")}
    product = _fields(raw.get("product"), common | {"name", *IDENTITY}, "product")
    if not product.get("name") or MISSING in product["name"]:
        raise ValueError("Нужно наименование изделия product.name")
    docs, codes = {}, set()
    for kind, sections in SECTIONS.items():
        fields = {key for _, key in sections if "." not in key} - SPECIAL
        doc = _fields(raw.get(kind, {}), fields | {"code", "version"}, kind)
        if doc.get("code"):
            if doc["code"] in codes:
                raise ValueError(f"{kind}. Повтор обозначения документа")
            codes.add(doc["code"])
        docs[kind] = doc
    records = raw.get("requirements", [])
    if not isinstance(records, list):
        raise ValueError("requirements должен быть списком")
    tests = {}
    for i, record in enumerate(records):
        row = _fields(record, {"id", *TEST}, f"requirements[{i}]")
        ident = row.get("id")
        if not ident or len(ident.split()) != 1 or ident in tests:
            raise ValueError(f"requirements[{i}]. Нужен уникальный id без пробелов")
        tests[ident] = row
    return product, docs, tests


def compose(kind, product, doc, tests):
    """Единая последовательность заголовков и абзацев для обоих носителей."""
    gaps = []

    def value(obj, key, prefix):
        if key in obj and MISSING not in obj[key]:
            return obj[key]
        path = f"{prefix}.{key}"
        if path not in gaps:
            gaps.append(path)
        return obj.get(key, MISSING)

    code = value(doc, "code", kind)
    version = value(doc, "version", kind)
    blocks = [("title", TITLES[kind][1]), ("text", product["name"]),
              ("text", f"Обозначение документа — {code}. Версия — {version}")]
    for key, title in IDENTITY.items():
        blocks.append(("text", f"{title} — {value(product, key, 'product')}"))
    for number, (title, key) in enumerate(SECTIONS[kind], 1):
        blocks.append(("heading", f"{number}  {title}"))
        if key not in SPECIAL:
            text = (value(product, key.split(".")[1], "product")
                    if key.startswith("product.") else value(doc, key, kind))
            blocks.append(("text", text))
            continue
        if not tests:
            if "requirements" not in gaps:
                gaps.append("requirements")
            blocks.append(("text", MISSING))
        for ident, test in tests.items():
            fields = {"requirements": ["requirement"], "methods": ["mode", "method"],
                      "checks": list(TEST)}[key]
            for field in fields:
                text = value(test, field, f"requirements[{ident}]")
                blocks.append(("text", f"{ident}  {TEST[field]} — {text}"))
    return blocks, gaps


def word(destination, blocks, family, italic, ratio):
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.left_margin, section.right_margin = Mm(25), Mm(10)
    section.top_margin, section.bottom_margin = Mm(20), Mm(15)
    section.header_distance = Mm(9)
    section.header.paragraphs[0].text = "ЧЕРНОВИК"
    doc.core_properties.title = blocks[0][1]
    doc.core_properties.author = ""
    for style, height in [("Normal", 3.5), ("Title", 5), ("Heading 1", 5), ("Header", 2.5)]:
        font = doc.styles[style].font
        font.name, font.size, font.italic = family, Pt(height * mm * ratio), italic
        font.bold, font.color.rgb = False, RGBColor(0, 0, 0)
    for role, text in blocks:
        para = doc.add_paragraph(style={"title": "Title", "heading": "Heading 1", "text": "Normal"}[role])
        run = para.add_run(text)
        run.font.name = family
        para.paragraph_format.keep_with_next = role != "text"
        para.paragraph_format.space_after = Mm(2)
    doc.save(destination)
    saved = Document(destination)
    expected = [text.replace("\r", "\n") for _, text in blocks]
    if [p.text for p in saved.paragraphs] != expected:
        raise ValueError(f"{destination.name}. Не удалось подтвердить текст DOCX")


def paginate(blocks, font):
    pages = [[]]
    y = 21
    for role, text in blocks:
        h = 3.5 if role == "text" else 5
        try:
            lines = font.wrap(text, 174, h)
        except ValueError as exc:
            raise ValueError(str(exc).replace("исходном CSV", "исходном JSON")) from exc
        step = 7 if role == "text" else 9
        if role == "heading":
            y += 3
        for line in lines:
            # Не оставляем заголовок без первой строки раздела.
            reserve = step + (3 if role == "title" else 1) if role != "text" else 0
            if y + reserve > (243 if len(pages) == 1 else 268):
                pages.append([])
                y = 21
            pages[-1].append((y, line, h))
            y += step
        y += 3 if role == "title" else 1
    return pages


def pdf(destination, blocks, kind, product, doc, font, postscript):
    pages = paginate(blocks, font)
    canvas = Canvas(str(destination), pagesize=(210*mm, 297*mm), initialFontName=font.key, invariant=1)
    canvas.setTitle(f"Черновик. {blocks[0][1]}. {product['name']}")
    canvas.setAuthor(product.get("organization", ""))
    sheet = Sheet(canvas, font)
    for i, page in enumerate(pages, 1):
        canvas.scale(mm, mm)
        canvas.setLineWidth(.6)
        canvas.rect(20, 5, 185, 287)
        sheet.label(25, 11, 175, f"ЧЕРНОВИК   /   {kind}", (2.5,), left=True)
        for y, line, h in page:
            sheet.label(25, y, 175, line, (h,), left=True, room=9 if h == 5 else 6.5)
        top = 252 if i == 1 else 277
        sheet.line(20, top, 205, top)
        sheet.stamp(i, len(pages), product["name"], doc.get("code", ""),
                    product.get("organization", ""), doc.get("version", ""), TITLES[kind][1])
        canvas.showPage()
    canvas.save()
    with fitz.open(destination) as saved:
        check_face(saved, postscript)
        if len(saved) != len(pages):
            raise ValueError(f"{kind}. Изменилось число страниц")
        for page, lines in zip(saved, pages):
            # Сверяем только текстовую область внутри рамки, без штампа.
            clip = fitz.Rect(22*mm, 14*mm, 204*mm, (251 if page.number == 0 else 276)*mm)
            actual = page.get_text(clip=clip)
            expected = "".join(line for _, line, _ in lines)
            if "".join(actual.split()) != "".join(expected.split()):
                raise ValueError(f"{kind}. Не удалось подтвердить текст PDF на листе {page.number+1}")
    return len(pages)


def generate(source, destination, *, only=None, strict=False, font_path=None):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"Нужен новый каталог {destination}")
    if only is not None and only not in TITLES:
        raise ValueError(f"Неизвестный вид документа {only}")
    product, docs, tests = load(source)
    chosen = [only] if only else TITLES
    drafts = {k: compose(k, product, docs[k], tests) for k in chosen}
    missing = {k: gaps for k, (_, gaps) in drafts.items() if gaps}
    if strict and missing:
        raise ValueError(f"Не заполнены поля {missing}")
    path = drawing_font(font_path)
    with TTFont(path) as face:
        if "fvar" in face or "glyf" not in face or ("OS/2" in face and face["OS/2"].fsType & 0x302):
            raise ValueError("Требуется статический TTF с разрешённым встраиванием")
        family = face["name"].getDebugName(1)
        postscript = face["name"].getDebugName(6)
        italic = bool(face["head"].macStyle & 2)
    font = Lettering(path)
    report = {"draft": True, "product": product["name"], "font": postscript,
              "designation": product.get("designation"), "revision": product.get("revision"),
              "variant": product.get("variant"), "documents": {}}
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        folder = Path(tmp)
        for kind, (blocks, gaps) in drafts.items():
            stem = TITLES[kind][0]
            count = pdf(folder/f"{stem}.pdf", blocks, kind, product, docs[kind], font, postscript)
            word(folder/f"{stem}.docx", blocks, family, italic, font.em/font.cap)
            report["documents"][kind] = dict(pages=count, gaps=gaps, file=stem,
                                             code=docs[kind].get("code"), version=docs[kind].get("version"),
                                             requirements=list(tests))
        (folder/"checks.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n",
                                          encoding="utf-8")
        destination.mkdir()
        for file in folder.iterdir():
            file.rename(destination/file.name)
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("destination", type=Path)
    cli.add_argument("--only", choices=TITLES, help="Сформировать только выбранный документ")
    cli.add_argument("--strict", action="store_true", help="Остановиться при незаполненных полях")
    cli.add_argument("--font", type=Path, help="Чертёжный TTF с кириллицей")
    args = cli.parse_args()
    try:
        report = generate(args.source, args.destination, only=args.only, strict=args.strict,
                          font_path=args.font)
    except (ValueError, OSError, TTLibError, TTFError) as exc:
        cli.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2))
