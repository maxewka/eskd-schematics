"""Amendments to the reviewed text-document clauses. Keep scans separate from the base PDF."""
import hashlib
import json
from pathlib import Path

STANDARD = "ГОСТ Р 2.105-2019"
FILE = Path(__file__).resolve().parents[1] / "references/text-revisions.json"
HASH = "dcf9611201d2449dda995bcdb92377f400061c9d16a49c1f5188074f4e6bc1c4"


def index(path=None):
    """Pin each image, clause link, order and publication to the reviewed record."""
    raw = (path or FILE).read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != HASH:
        raise ValueError("Изменились источники для ГОСТ Р 2.105-2019. Сверь изменения и номера страниц")
    return json.loads(raw)


def for_clause(standard, clause, digest, *, source=None):
    if standard != STANDARD:
        return []
    info = source or index()
    if digest != info["base_sha256"]:
        raise ValueError("ГОСТ Р 2.105-2019. Индекс изменений относится к другой копии")
    if clause.startswith("3.1.") and clause[4:] in {str(n) for n in range(1, 13)}:
        clause = "3.1"
    return [dict(label=s["label"], effective=s["effective"], reviewed=info["reviewed"],
                 page=p["page"], url=p["url"], sha256=p["sha256"])
            for s in info["sources"] for p in s["pages"] if clause in p["clauses"]]


def caption(item):
    return f'{item["label"]}, с. {item["page"]} публикации'


def validate(cards):
    obj = index()
    anchors = {r["clause"] for r in cards.values() if r["standard"] == STANDARD}
    cited = {q for s in obj["sources"] for p in s["pages"] for q in p["clauses"]}
    if cited - anchors != {"8.13"}:
        raise ValueError("Проверь связи карточек с поправками. Пункт 8.13 добавлен отдельно")
    for row in cards.values():
        for_clause(row["standard"], row["clause"], row["sha256"], source=obj)
