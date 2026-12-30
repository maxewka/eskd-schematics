"""Find a standard and candidate PDF pages offline. No network or original texts needed."""
import argparse
import textrevisions
import hashlib
import printed
import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "references"
ALIASES = {
    "пэ3": ["перечень элементов", "2.701-2008", "2.702-2011"],
    "э3": ["принципиальная схема", "2.702-2011", "2.701-2008"],
    "э1": ["структурная схема", "2.702-2011"],
    "э2": ["функциональная схема", "2.702-2011"],
    "э4": ["схема соединений", "таблица соединений", "2.702-2011"],
    "э5": ["схема подключения", "2.702-2011"],
    "э6": ["2.702-2011", "2.701-2008"],
    "э7": ["2.702-2011", "2.701-2008"],
    "тэ4": ["таблица соединений", "2.702-2011", "2.701-2008"],
    "проводник": ["проводник","2.709-89","2.702-2011"],
    "контакты": ["выводы контакты","2.755-87","2.702-2011"],
    "конденсатор": ["конденсатор","2.728-74","2.702-2011"],
    "резистор": ["резистор","2.728-74","2.702-2011"],
    "дроссель": ["индуктивность дроссель","2.723-68"],
    "трансформатор": ["трансформатор","2.723-68"],
    "транзистор": ["транзистор","2.730-73"],
    "диод": ["диод","2.730-73"],
    "предохранитель": ["предохранитель","2.727-68"],
    "микросхема": ["микросхема","2.743-91","2.759-82"],
    "оу": ["2.759-82", "2.743-91"],
    "кабель": ["жгуты и кабели","2.414-75","2.702-2011","2.413-72","2.709-89"],
    "кабельная сборка": ["2.414-75","2.413-72","2.702-2011"],
    "жгут": ["жгуты и кабели","2.414-75","2.413-72","2.702-2011"],
    "таблица присоединений": ["2.414-75"],
    "таблица соединений": ["2.702-2011","2.413-72"],
    "мч": ["2.109-2023","2.102-2023","2.106-2019","2.307-2011"],
    "мэ": ["2.413-72","2.414-75","2.102-2023","2.702-2011"],
    "монтажный чертеж": ["2.109-2023","2.102-2023"],
    "электромонтаж": ["2.413-72","2.414-75","2.702-2011"],
    "вэ": ["2.610-2019","2.601-2019","2.105-2019"],
    "им": ["2.610-2019","2.601-2019"],
    "реле": ["реле","2.756-76","2.755-87"],
    "штамп": ["основная надпись", "2.104-2023"],
    "рамка": ["основная надпись", "2.104-2023", "2.301-68"],
    "график": ["график диаграмма", "50-77-88", "8.417-2024"],
    "диаграмма": ["график диаграмма", "50-77-88", "8.417-2024"],
    "ачх": ["логарифмическая шкала", "50-77-88", "60027-3-2016"],
    "осциллограмма": ["частота импульс время", "50-77-88", "2.702-2011"],
    "уго": ["размеры УГО", "2.721-74", "2.701-2008"],
    "разъем": ["соединители", "2.755-87", "2.702-2011", "2.710-81"],
    "mosfet": ["транзистор", "2.730-73"],
    "светодиод": ["диод", "2.730-73", "2.710-81"],
    "провод": ["проводник", "2.414-75", "2.709-89", "2.702-2011", "2.413-72"],
    "единицы": ["единицы величин", "8.417-2024"],
    "обозначение": ["позиционное обозначение", "2.710-81"],
    "литера": ["2.103-2013", "2.104-2023", "2.058-2023"],
    "реквизиты": ["2.058-2023", "2.104-2023", "2.051-2023"],
    "плата": ["печатная плата", "2.417-91"],
    "шрифт": ["2.304-81"],
    "зазор": ["расстояние и зазоры", "2.701-2008"],
}


def normalize(s):
    return " ".join(s.casefold().replace("ё","е").replace("—","-").replace("–","-").split())


def reviewed_pages(locator):
    """Add the physical pages cited by cards only for this exact locator and PDF."""
    if not locator or locator[0] not in ("clause", "table", "position", "annex"):
        return {}
    from norms import at_locator, database
    cards = database()[1]
    found = at_locator(cards, locator)
    by_doc = {}
    for card in found:
        by_doc.setdefault((card["standard"],card["sha256"]), {})[card["id"]] = [
            int(n) for n in card["pages"].split()]
    return by_doc


def search(query, only="", copies=False, locator=None, pdf=None):
    needle = normalize(query)
    digest = hashlib.sha256(pdf.read_bytes()).hexdigest() if pdf else ""
    if not needle and not only and not locator and not pdf:
        raise ValueError("Укажи номер, тему или --standard")
    anchors = ALIASES.get(needle, [])
    index = json.loads((ROOT / "page-index.json").read_text(encoding="utf-8"))
    reviewed = reviewed_pages(locator)
    scans = printed.sources() if not (copies or pdf) else {}
    paper_cards = printed.database() if scans and locator else {}
    paper_refs = printed.reviewed_pages(paper_cards, locator) if paper_cards else {}
    results = []
    with (ROOT / "catalog.csv").open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            doc = row["Обозначение"]
            if normalize(only) not in normalize(doc) or (copies and not row["Копия PDF"]):
                continue
            entry = index.get(doc,{})
            if entry and entry["sha256"] != row["SHA-256 PDF"]:
                raise ValueError(f"{doc}: индекс относится к другой копии")
            if digest and digest != entry.get("sha256"):
                continue
            topics = entry.get("topics",{})
            hits = {k:v for k,v in topics.items() if (needle and needle in normalize(k)) or k in anchors}
            score = 0
            # Mnemonics such as МЭ name the document, not the prefix МЭК.
            if not needle or (needle not in ALIASES and needle in normalize(doc)):
                score = 100
            elif any(normalize(doc).endswith(a) for a in anchors):
                score = 90 - next(i for i,a in enumerate(anchors) if normalize(doc).endswith(a))
            elif needle in normalize(row["Наименование"]):
                score = 65
            elif needle in normalize(row["Группа"]):
                score = 40
            elif hits:
                score = 10
            if not score:
                continue
            pages = sorted({i for group in hits.values() for i in group})
            provenance = {}
            paper = paper_refs.get(doc, {})
            if doc in scans and (paper or not locator):
                src = scans[doc]
                provenance.update(print_review=src["source"], print_note=src["note"])
                if paper:
                    page_set = sorted({n for numbers in paper.values() for n in numbers})
                    provenance.update(print_rule_pages=paper, print_pages=page_set,
                                      page_sources={str(n):src["pages"][str(n)] for n in page_set})
                    corrections = {k:v for code in paper for k,v in
                                   paper_cards[code].get("amendment_sources", {}).items()}
                    if corrections:
                        provenance["amendment_sources"] = corrections
            if locator:
                kind, value = locator
                indexed = entry.get(kind,{}).get(normalize(value),[])
                cards = reviewed.get((doc,entry.get("sha256")), {})
                pages = sorted(set(indexed).union(*cards.values()))
                changes = (textrevisions.for_clause(doc, normalize(value), entry.get("sha256"))
                           if kind == "clause" else [])
                if changes:
                    provenance["revisions"] = changes
                if not pages and not paper and (not changes or digest):
                    continue
                provenance.update(index_pages=indexed, rule_pages=cards)
            results.append((score, dict(**provenance, document=doc, title=row["Наименование"], evidence=row["Основание"],
                                        note=row["Замечание"], pages=pages, topics=list(hits),
                                        source=row["Копия PDF"] or provenance.get("print_review") or row["Каталог 06.08.2024"] or row["Relaton"] or
                                        (row["Замечание"].split()[-1] if row["Основание"]=="Указатель" else ""),
                                        sha256=row["SHA-256 PDF"])))
    return [result for _,result in sorted(results, key=lambda x:-x[0])]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("query",nargs="*",help="Номер, фрагмент названия или тема, например «резистор»")
    cli.add_argument("--standard",default="",help="Ограничить поиск по обозначению")
    cli.add_argument("--copies", action="store_true",help="Только с известной копией PDF")
    cli.add_argument("--limit",type=int,default=5)
    cli.add_argument("--json",action="store_true")
    cli.add_argument("--links",action="store_true")
    cli.add_argument("--pdf", type=Path, help="Сверить точную копию по SHA-256 и искать только в ней")
    selector = cli.add_mutually_exclusive_group()
    selector.add_argument("--clause", help="Пункт, например 5.3.28")
    selector.add_argument("--table", help="Таблица, например 6в или 4, поз. 2а")
    selector.add_argument("--position", help="Позиция в таблице без номера, например 1а")
    selector.add_argument("--annex", help="Приложение с позицией, например 2, поз. 1а или поз. 1")
    selector.add_argument("--figure", help="Номер рисунка или чертежа")
    selector.add_argument("--cites", help="Упоминание ГОСТ, например 2.709, без года")
    args = cli.parse_args()
    locator = next(((k,getattr(args,k)) for k in ("clause","table","position","annex","figure","cites")
                    if getattr(args,k)),None)
    if args.limit < 1:
        cli.error("--limit должен быть положительным")
    try:
        results = search(" ".join(args.query),args.standard,args.copies,locator,args.pdf)[:args.limit]
    except (ValueError, OSError) as exc:
        cli.error(str(exc))
    from norms import snapshot, snapshot_label
    official=snapshot()
    for row in results:
        row['rf_snapshot']=official.get(row['document'])
    if args.json:
        print(json.dumps(results,ensure_ascii=False,indent=2))
    else:
        print("Различай страницы файла PDF и печатные номера в сканах. Сверь пункт и действующую редакцию.")
        if not results:
            print("Совпадений нет. Проверь обозначение, копию и исходный PDF вручную.")
        for row in results:
            print(row["document"],row["title"],row["evidence"],sep=" · ")
            print(" ",snapshot_label(row["rf_snapshot"]))
            if row["pages"]:
                print("  Страницы PDF",", ".join(map(str,row["pages"])))
            if row.get("rule_pages"):
                print("  По карточкам", " · ".join(f"{key} — PDF {', '.join(map(str, pages))}"
                                                    for key, pages in row["rule_pages"].items()))
            for change in row.get("revisions", []):
                print(" ", textrevisions.caption(change))
                if args.links:
                    print(" ", change["url"])
            if row.get("print_pages"):
                print("  С. по изданию", ", ".join(map(str, row["print_pages"])))
            for label, change in row.get("amendment_sources", {}).items():
                print("  Поправка", label)
                if args.links:
                    print(" ", change["source"])
            if row.get("print_note"):
                print(" ", row["print_note"])
            if row["note"]:
                print(" ",row["note"])
            if args.links:
                print(" ",row["source"])
    raise SystemExit(0 if results else 1)
