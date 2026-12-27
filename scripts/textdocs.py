"""Черновики ТУ, ПМ, РЭ и ПС из единого описания изделия."""
import argparse
import json
from hashlib import sha256
from pathlib import Path
import tempfile

import pymupdf as fitz
from fontTools.ttLib import TTFont, TTLibError
from reportlab.pdfbase.ttfonts import TTFError

from drawing_print import check_print, print_arguments, print_settings
from pe3pdf import Lettering
from textdocs_register import register
from textdocs_layout import paginate, render_pdf, word
from textdocs_trace import (CHECK_FIELDS, METHOD_FIELDS, MISSING, TEST, conflicts, fields, gap,
                            limits_gaps, limits_text, links, prefixes, read_requirements, trace_rows)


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
SPECIAL = {"checks", "methods", "requirements"}


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Повтор ключа {key!r}")
        result[key] = value
    return result


def load(source):
    return _load(source.read_bytes())


def _load(data):
    raw = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique)
    if not isinstance(raw, dict) or raw.keys() - {"product", "requirements", "tests", *TITLES}:
        raise ValueError("Ожидаются product, requirements, tests и документы ТУ, ПМ, РЭ, ПС")
    common = {key.split(".")[1] for sections in SECTIONS.values()
              for _, key in sections if key.startswith("product.")}
    product = fields(raw.get("product"), common | {"name", "stamp_name", "stamp_organization", *IDENTITY}, "product")
    if gap(product.get("name")):
        raise ValueError("Нужно наименование изделия product.name")
    for key in ("stamp_name", "stamp_organization"):
        if key in product and gap(product[key]):
            raise ValueError(f"product.{key}. Для штампа требуется согласованное краткое наименование")
    docs, codes = {}, set()
    for kind, sections in SECTIONS.items():
        keys = {key for _, key in sections if "." not in key} - SPECIAL
        if kind == "ПМ":
            keys |= {"tu_code", "tu_version"}
        record = raw.get(kind, {})
        doc = fields(record, keys | {"code", "version"}, kind)
        if kind == "ПМ" and ("tu_code" in record or "tu_version" in record):
            for key in ("tu_code", "tu_version"):
                doc.setdefault(key, MISSING)
        for key in ("code", "version"):
            if "\n" in doc.get(key, "") or "\t" in doc.get(key, ""):
                raise ValueError(f"{kind}.{key}. Укажи реквизит одной строкой")
        if not gap(doc.get("code")):
            code = " ".join(doc["code"].split())
            if code in codes:
                raise ValueError(f"{kind}. Повтор обозначения документа")
            codes.add(code)
        docs[kind] = doc
    return product, docs, read_requirements(raw)


def compose(kind, product, doc, tests, *, anchors=None, alerts=(), tu=None):
    """Единая последовательность заголовков и абзацев для обоих носителей."""
    gaps = []
    anchors = {} if anchors is None else anchors

    def value(obj, key, prefix):
        if gap(obj.get(key)):
            gaps.append(f"{prefix}.{key}")
        return obj.get(key, MISSING)

    def interval(obj, field, prefix, label):
        limits = obj.get(field, {})
        path = f"{prefix}.{field}"
        gaps.extend(limits_gaps(limits, path))
        blocks.append(("text", f"{label} — {limits_text(limits)}"))
        if path in warnings:
            blocks.append(("text", "Требуется сверка. "+warnings[path]))

    code = value(doc, "code", kind)
    version = value(doc, "version", kind)
    blocks = [("title", TITLES[kind][1]), ("text", product["name"]),
              ("text", f"Обозначение документа — {code}. Версия — {version}")]
    for key, title in IDENTITY.items():
        blocks.append(("text", f"{title} — {value(product, key, 'product')}"))
    if kind == "ПМ" and "tu_code" in doc:
        ref = value(doc, "tu_code", kind)
        rev = value(doc, "tu_version", kind)
        blocks.append(("text", f"Ссылка на ТУ — {ref}. Версия — {rev}"))
        for key, label in (("code", "обозначение"), ("version", "версию")):
            if tu is not None and gap(tu.get(key)):
                gaps.append(f"ТУ.{key}")
                blocks.append(("text", f"Сверить {label} ТУ — {MISSING}"))
    warnings = {alert["path"]: alert["message"] for alert in alerts}
    for path, message in warnings.items():
        if path.startswith(kind+"."):
            blocks.append(("text", f"Требуется сверка. {message}"))

    for number, (title, key) in enumerate(SECTIONS[kind], 1):
        blocks.append(("heading", f"{number}  {title}"))
        if key not in SPECIAL:
            text = (value(product, key.split(".")[1], "product")
                    if key.startswith("product.") else value(doc, key, kind))
            blocks.append(("text", text))
            continue
        if not tests:
            gaps.append("requirements")
            blocks.append(("text", MISSING))
            continue
        rows = ((req, None) for req in tests.values()) if key == "requirements" else links(tests)
        for index, (req, test) in enumerate(rows, 1):
            clause = f"{number}.{index}"
            req_prefix, test_prefix = prefixes(req, test)
            label = req["id"]
            if test and "tests" in req:
                label += f" / {test['id']}"
            anchors[clause] = dict(start=len(blocks), section=key, requirement=req["id"],
                                   test=test["id"] if test else None, pages=[])
            blocks.append(("entry", f"{clause}  {label}"))
            if key != "methods":
                text = value(req, "requirement", req_prefix)
                blocks.append(("text", f"Требование — {text}"))
                if "source" in req:
                    blocks.append(("text", f"Источник — {value(req, 'source', req_prefix)}"))
                if "limits" in req or (key == "checks" and test and "criterion_limits" in test):
                    interval(req, "limits", req_prefix, "Пределы ТУ")
            if key != "requirements":
                if test is None:
                    gaps.append(test_prefix)
                    blocks.append(("text", f"Проверка — {MISSING}"))
                else:
                    for field in (METHOD_FIELDS if key == "methods" else CHECK_FIELDS):
                        text = value(test, field, test_prefix)
                        blocks.append(("text", f"{TEST[field]} — {text}"))
                        if field == "criterion" and ("limits" in req or "criterion_limits" in test):
                            interval(test, "criterion_limits", test_prefix, "Пределы ПМ")
            anchors[clause]["stop"] = len(blocks)
    return blocks, list(dict.fromkeys(gaps))


def pdf(destination, blocks, kind, product, doc, font, postscript, *, anchors=None):
    return render_pdf(destination, blocks, kind, product, doc, font, postscript, anchors or {})


def _plan(source, only):
    if only is not None and only not in TITLES:
        raise ValueError(f"Неизвестный вид документа {only}")
    data = source.read_bytes()
    product, docs, requirements = _load(data)
    chosen = [only] if only else TITLES
    report = {"draft": True, "source_sha256": sha256(data).hexdigest(),
              "product": product["name"], "designation": product.get("designation"),
              "revision": product.get("revision"), "variant": product.get("variant"), "documents": {}}
    drafts, anchors = {}, {}
    for kind in chosen:
        alerts = conflicts(kind, docs, requirements)
        anchors[kind] = {}
        blocks, gaps = compose(kind, product, docs[kind], requirements, alerts=alerts,
                               anchors=anchors[kind], tu=docs["ТУ"])
        drafts[kind] = blocks
        report["documents"][kind] = dict(gaps=gaps, conflicts=alerts,
                                         code=docs[kind].get("code"), version=docs[kind].get("version"),
                                         requirements=list(requirements))
    report["complete"] = not any(d["gaps"] or d["conflicts"] for d in report["documents"].values())
    return report, drafts, anchors, product, docs, requirements


def check(source, *, only=None):
    """Проверка исходных данных без рендера и загрузки шрифта."""
    report, _, anchors, _, _, requirements = _plan(source, only)
    report["trace"] = trace_rows(requirements, report["documents"], anchors)
    return report


def generate(source, destination, *, only=None, strict=False, font_path=None, draft_osifont=False):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"Нужен новый каталог {destination}")
    report, drafts, anchors, product, docs, requirements = _plan(source, only)
    if strict and not report["complete"]:
        messages = []
        for kind, doc in report["documents"].items():
            if doc["gaps"]:
                messages.append(f"{kind}. Не заполнены поля {doc['gaps']}")
            for item in doc["conflicts"]:
                messages.append(f"{kind}. {item['path']}. {item['message']}")
        raise ValueError("\n".join(messages))
    path, settings = print_settings(font_path, draft_osifont)
    with TTFont(path) as face:
        family = face["name"].getDebugName(1)
        italic = bool(face["head"].macStyle & 2)
    if not family:
        raise ValueError("Укажи шрифт с именем семейства для DOCX и XLSX")
    font = Lettering(path)
    postscript = settings["print_font"]["postscript"]
    report.update(settings, font=postscript, office_family=family)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        folder = Path(tmp)/"draft"
        folder.mkdir()
        for kind, blocks in drafts.items():
            stem = TITLES[kind][0]
            count = pdf(folder/f"{stem}.pdf", blocks, kind, product, docs[kind], font, postscript,
                        anchors=anchors[kind])
            word(folder/f"{stem}.docx", blocks, family, italic, font.em/font.cap)
            report["documents"][kind].update(pages=count, file=stem)
        report["trace"] = trace_rows(requirements, report["documents"], anchors)
        report["trace"]["file"] = "trace.xlsx"
        register(folder/"trace.xlsx", report, requirements, family, italic)
        for doc in report["documents"].values():
            with fitz.open(folder/(doc["file"]+".pdf")) as saved:
                check_print(saved, path, settings)
        if sha256(source.read_bytes()).hexdigest() != report["source_sha256"]:
            raise ValueError("Исходные данные изменились во время сборки")
        report["sha256"] = {p.name: sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir())}
        (folder/"checks.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n",
                                          encoding="utf-8")
        folder.rename(destination)
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("destination", type=Path, nargs="?", help="Новый каталог черновиков")
    cli.add_argument("--only", choices=TITLES, help="Сформировать только выбранный документ")
    cli.add_argument("--strict", action="store_true", help="Остановиться при пробелах и расхождениях")
    cli.add_argument("--check", action="store_true", help="Только проверка данных без записи файлов")
    print_arguments(cli, svg=False)
    args = cli.parse_args()
    if args.check and args.destination is not None:
        cli.error("Для --check каталог вывода не нужен")
    if not args.check and args.destination is None:
        cli.error("Укажи новый каталог или --check")
    try:
        if args.check:
            report = check(args.source, only=args.only)
        else:
            report = generate(args.source, args.destination, only=args.only, strict=args.strict,
                              font_path=args.font_path, draft_osifont=args.draft_osifont)
    except (ValueError, OSError, TTLibError, TTFError) as exc:
        cli.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.check and not report["complete"]:
        raise SystemExit(1)
