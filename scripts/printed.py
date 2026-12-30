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
# Check the reviewed edition/clause/page/force/scope bindings independently of
# editable wording. Update on deliberate review, never from the input at runtime.
BINDINGS = "84182b0edbf33d5d3dafef9a34b7b62edd38a98bb1c0c26322595c61860ad331"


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
            if any(r["clause"] in corr["clauses"] for corr in source["amendments"].values()):
                raise ValueError("Сверь изменение пункта и заново подтверди карточку "+code)
            bindings[code] = [r[k] for k in HEADER[1:6]]
            cards[code] = dict(r, page_sources={n:source["pages"][n] for n in numbers},
                               source=source["source"], copy_note=source["note"],
                               reviewed=source["reviewed"], evidence_type="printed_pages")
    digest = hashlib.sha256(json.dumps(bindings, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if digest != BINDINGS:
        raise ValueError("Изменились привязки карточек к печатным страницам, проверь редакцию, пункт и область")
    return cards


def locate(cards, doc, locator=None):
    if not locator:
        return {}
    kind, term = locator
    if kind not in ("clause", "table") or (kind == "clause" and term.lower().startswith("табл.")):
        return {}
    target = ("табл." if kind == "table" else "") + term.strip().lower()
    return {key:[int(p) for p in row["print_pages"].split()] for key, row in cards.items()
            if row["standard"] == doc and row["clause"] == target}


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
