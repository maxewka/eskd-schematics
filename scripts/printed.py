"""Checked print pagination from public scans. No network or copies in the skill."""
import argparse
import csv
from datetime import date
import hashlib
import json
from pathlib import Path
import re

REF = Path(__file__).resolve().parents[1] / "references"
HEADER = "id standard clause print_pages kind scope subject rule check".split()
# Bind a re-reviewed card to the exact wording AND the actual erratum.
# A new card touching the same clause must go through its own review.
AMENDED = {
    "AS-Class": (
        "ГОСТ Р МЭК 61191-1-2017", "4.3",
        {"ИУС 10-2025": "a56063f5ce1810383e62b30c15667774fcd01c751f78a56284b5847c617cae6c"},
        "1dacd53b6bc0ba14e7a07ce2eb1ee894f97be953501bb383000c01b2f47e4e24"),
}
# Check the reviewed edition/clause/page/force/scope bindings independently of
# editable wording. Update on deliberate review, never from the input at runtime.
BINDINGS = "a402dca14b8cff1a20eea68ac03e445b0f7055e609991d01d135eb7f35e5e9bb"
ANCHORS = "4f295d4d8beff0f1409ad6814b3283af8e4a48666e4afa692a84762530924f81"


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Дублируется поле {key} в указателе сканов")
        result[key] = value
    return result


def entries(source):
    for group in ("identity", "pages", "amendments"):
        for key, item in source[group].items():
            yield group, key, item


def sources(ref=REF):
    index = json.loads((ref / "printed-sources.json").read_text(encoding="utf-8"),
                       object_pairs_hook=unique)
    seen = set()
    for doc, source in index.items():
        if (not re.fullmatch(r"https://rags\.ru/gosts/gost/\d+/", source["source"])
                or not source["note"] or "cover" not in source["identity"] or not source["pages"]):
            raise ValueError("Нет проверенной копии страниц "+doc)
        date.fromisoformat(source["reviewed"])
        for group, key, item in entries(source):
            if (not re.fullmatch(r"https://rags\.ru/gosts/Data/\d+/\d+/\d+\.png", item["source"])
                    or not re.fullmatch(r"[a-f0-9]{64}", item["sha256"])
                    or item["source"] in seen or item["sha256"] in seen):
                raise ValueError(f"Проверь идентификатор скана {doc} {key}")
            seen.update((item["source"], item["sha256"]))
            if group == "pages" and not re.fullmatch("[1-9][0-9]*", key):
                raise ValueError("Проверь печатную страницу "+key)
    # A syntactically valid, unique SHA-256 or URL can still belong to a
    # different page. Protect the whole reviewed manifest, including errata.
    digest = hashlib.sha256(json.dumps(index, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if digest != ANCHORS:
        raise ValueError("Изменился указатель сканов. Проверь каждую привязку номера к странице и поправки")
    return index


def database(ref=REF):
    scans = sources(ref)
    cards, bindings = {}, {}
    with (ref / "printed-cards.csv").open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file, strict=True)
        if reader.fieldnames != HEADER:
            raise ValueError("Проверь заголовок printed-cards.csv")
        for r in reader:
            if None in r or not all(v and v.strip() for v in r.values()):
                raise ValueError(f"Проверь строку {reader.line_num} printed-cards.csv")
            code, doc = r["id"], r["standard"]
            source = scans.get(doc)
            if code in cards or not source or r["kind"] not in ("!", "+", "~", ">"):
                raise ValueError("Проверь реквизиты карточки "+code)
            numbers = r["print_pages"].split()
            if len(numbers) != len(set(numbers)) or not set(numbers) <= source["pages"].keys():
                raise ValueError("Нет однозначной страницы для "+code)
            changes = {k:v for k,v in source["amendments"].items() if r["clause"] in v["clauses"]}
            if changes or code in AMENDED:
                wording = hashlib.sha256(json.dumps(r, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
                if (doc, r["clause"], {k:v["sha256"] for k,v in changes.items()}, wording) != AMENDED.get(code):
                    raise ValueError("Сверь изменение пункта и заново подтверди карточку "+code)
            bindings[code] = [r[k] for k in HEADER[1:6]]
            cards[code] = dict(r, page_sources={n:source["pages"][n] for n in numbers},
                               source=source["source"], copy_note=source["note"],
                               reviewed=source["reviewed"], evidence_type="printed_pages")
            if changes:
                cards[code]["amendment_sources"] = changes
    if not AMENDED.keys() <= cards.keys():
        raise ValueError("Не найдена карточка с проверенной поправкой")
    digest = hashlib.sha256(json.dumps(bindings, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if digest != BINDINGS:
        raise ValueError("Изменились привязки карточек к печатным страницам, проверь редакцию, пункт и область")
    return cards


def reviewed_pages(cards, locator):
    from norms import at_locator
    result = {}
    for row in at_locator(cards, locator):
        result.setdefault(row["standard"], {})[row["id"]] = list(map(int, row["print_pages"].split()))
    return result


def locate(cards, doc, locator=None):
    return reviewed_pages(cards, locator).get(doc, {})


def identify(path):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    for doc, source in sources().items():
        for group, key, page in entries(source):
            if digest == page["sha256"]:
                return dict(standard=doc, group=group, label=key, **page)
    return None


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="Сверить файл отдельной страницы по SHA-256 без сети.")
    cli.add_argument("page", type=Path)
    try:
        result = identify(cli.parse_args().page)
    except (OSError, ValueError) as exc:
        cli.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2) if result else "Точного совпадения страницы нет.")
    raise SystemExit(0 if result else 1)
