"""Read the public edition index separately from the curated ESKD handbook.

Only exact designations join these catalogues. No project files, network access,
PDF text or conclusions about conformity are required.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
import csv
import hashlib
import io
import json
import re

import norms

BASE = norms.REF / "atlas"
SITE = "https://nd.gostinfo.ru"
EARLY = "Принят"
CURRENT = {"Действует", "Действует только в РФ"}
HISTORY = {"Отменен", "Заменен", "Утратил силу в РФ", "Срок действия истек"}
UNKNOWN = "Не подтверждён"
DISPUTED = "Расхождение"
STATES = CURRENT | HISTORY | {EARLY}
SERIES = re.compile(r"ГОСТ (Р )?2[.]\d+-\d+")
NUMBER = re.compile(r"[0-9]{2}(?:[.][0-9]{3}(?:[.][0-9]{2})?)?")
RF_URL = re.compile(r"https://protect[.]gost[.]ru/(?:gost|rst)/details/[0-9a-fA-F-]{36}")
COLUMNS = {
    "editions.csv": ["name", "title", "status", "page", "oks", "series"],
    "groups.csv": ["oks", "title", "count", "page"],
    "eskd-index.csv": ["name", "status", "effective", "until", "rf", "url", "checked", "detail"],
    "subjects.csv": ["name", "effective", "until", "status", "url", "topic", "checked"],
    "topics.csv": ["key", "title", "purpose", "related"],
    "routes.csv": ["profile", "topic", "condition", "review", "editions"],
}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def tabular(path, digest=None):
    """Reject missing or shifted columns, hidden spreadsheet formulae and corrupt copies."""
    data = path.read_bytes()
    if digest is not None:
        check(hashlib.sha256(data).hexdigest() == digest, f"{path.name} · SHA-256 отличается от снимка")
    rows = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    check(rows.fieldnames == COLUMNS[path.name], f"{path.name} · неверные заголовки")
    for row in rows:
        err = f"{path.name}, строка {rows.line_num}"
        check(None not in row and all(v is not None and v.strip() == v
                                      and not v.startswith(("=", "+", "-", "@"))
                                      and not any(ord(ch) < 32 for ch in v) for v in row.values()),
              f"{err} · проверь поля")
        yield row, err


def positive(text):
    return re.fullmatch(r"[1-9][0-9]*", text) is not None


@dataclass(frozen=True)
class Group:
    title: str
    count: int
    url: str


@dataclass
class Entry:
    name: str
    title: str
    institute: str = ""
    url: str = ""
    groups: tuple = ()
    series: str = ""
    source_date: str = ""
    detail: dict = field(default_factory=dict)
    official: dict = field(default_factory=dict)
    section: str = ""
    basis: str = ""
    rules: tuple = ()
    printed: tuple = ()
    symbols: tuple = ()
    parallel: tuple = ()

    @property
    def status(self):
        rf = self.official.get("status")
        if rf and self.institute and rf != self.institute:
            return DISPUTED
        return rf or self.institute or UNKNOWN

    @property
    def effective(self):
        return self.official.get("effective") or self.detail.get("effective", "")

    @property
    def verified_text(self):
        return bool(self.rules or self.printed)

    @property
    def preliminary(self):
        return self.name.startswith("ПНСТ ")

    def as_dict(self):
        return dict(name=self.name, title=self.title, status=self.status, oks=list(self.groups),
                    series=self.series, section=self.section, basis=self.basis, effective=self.effective,
                    rules=list(self.rules), printed=list(self.printed), symbols=list(self.symbols),
                    source=self.url, checked=self.source_date, institute=self.institute,
                    detail=self.detail, official=self.official, parallel=list(self.parallel))


@dataclass
class Atlas:
    snapshot: dict
    groups: dict
    entries: dict
    topics: dict = field(default_factory=dict)
    routes: dict = field(default_factory=dict)

    def audit(self):
        rows = list(self.entries.values())
        return dict(date=self.snapshot["date"], groups=len(self.groups),
                    profiles=len(self.topics), questions=sum(map(len, self.routes.values())),
                    selected=len({n for profile in self.routes.values() for step in profile for n in step["editions"]}),
                    oks=sum(bool(x.groups) for x in rows), names=len(rows),
                    registered=sum(bool(x.basis) for x in rows),
                    edition_cards=sum(bool(x.official) for x in rows),
                    indexed_pdf=sum(x.basis == "Копия" for x in rows),
                    reviewed=sum(x.verified_text for x in rows),
                    rules=sum(len(x.rules) for x in rows), print_rules=sum(len(x.printed) for x in rows),
                    symbols=sum(len(x.symbols) for x in rows),
                    simultaneous=len({x.name.rsplit("-", 1)[0] for x in rows if x.parallel}),
                    conflicts=[x.name for x in rows if x.status == DISPUTED],
                    unconfirmed=[x.name for x in rows if x.status == UNKNOWN])


def read_index(root=BASE):
    root = Path(root)
    meta = json.loads((root / "snapshot.json").read_text(encoding="utf-8"))
    day = date.fromisoformat(meta["date"]).isoformat()
    check(meta["source"] == SITE and set(meta["headings"]) == {"29", "31", "33"}, "Проверь источник и разделы")
    check(set(meta["hashes"]) == {"editions.csv", "groups.csv"} and
          all(re.fullmatch(r"[0-9a-f]{64}", digest) for digest in meta["hashes"].values()),
          "Проверь SHA-256 двух указателей")
    groups, entries, pages = {}, {}, set()
    for r, err in tabular(root / "groups.csv", meta["hashes"]["groups.csv"]):
        k, page = r["oks"], r["page"]
        check(k not in groups and NUMBER.fullmatch(k) and "." in k and r["title"] and positive(r["count"])
              and positive(page) and page not in pages, f"{err} · группа ОКС")
        pages.add(page)
        groups[k] = Group(r["title"], int(r["count"]), f"{SITE}/gost/folder/{page}.aspx")
    check(len(groups) == meta["groups"], "Неполный список групп ОКС")
    tally, headers = Counter(), Counter()
    pages.clear()
    for r, err in tabular(root / "editions.csv", meta["hashes"]["editions.csv"]):
        n, page, mark = r["name"], r["page"], r["series"]
        codes = tuple(r["oks"].split())
        check(n not in entries and n.startswith(("ГОСТ ", "ПНСТ ")) and r["title"]
              and positive(page) and page not in pages and r["status"] in STATES, f"{err} · редакция {n}")
        check(mark in ("", "ЕСКД", "2") and bool(mark) == bool(SERIES.fullmatch(n)),
              f"{err} · серия 2")
        check((codes or mark) and sorted(set(codes)) == list(codes) and set(codes).issubset(groups),
              f"{err} · коды ОКС")
        tally.update(codes)
        headers.update({code[:2] for code in codes})
        pages.add(page)
        entries[n] = Entry(n, r["title"], r["status"], f"{SITE}/document/{page}.aspx",
                           codes, mark, day)
    check(tally == {k: g.count for k, g in groups.items()}, "Не совпали итоги групп ОКС")
    for k, value in meta["headings"].items():
        check(headers[k] == value, f"Неполный раздел ОКС {k}")
    check((len(entries), sum(bool(r.groups) for r in entries.values()),
           sum(bool(r.series) for r in entries.values()), sum(r.series == "ЕСКД" for r in entries.values()))
          == (meta["editions"], meta["records"], meta["series"], meta["eskd"]),
          "Итоги среза ОКС и серии 2 разошлись")
    return Atlas(meta, groups, entries)


def add_details(atlas, path):
    expected = {r.name for r in atlas.entries.values() if r.series == "ЕСКД"
                and r.institute in CURRENT | {EARLY}}
    seen = set()
    for row, err in tabular(path):
        n = row["name"]
        check(n in expected and n not in seen, f"{err} · лишняя редакция {n}")
        seen.add(n)
        record = atlas.entries[n]
        check((row["url"], row["status"], row["checked"])
              == (record.url, record.institute, record.source_date), f"{err} · другой источник {n}")
        for key in ("effective", "until"):
            if row[key]:
                date.fromisoformat(row[key])
        check((row["detail"] == "карточка" and row["effective"]) or
              (row["detail"] == "выдача" and not any(row[k] for k in ("effective", "until", "rf"))),
              f"{err} · источник даты {n}")
        record.detail = row
    check(seen == expected, "Нет подтверждения нескольких редакций ЕСКД")


def add_routes(atlas, root):
    """Keep editorial guidance, scope abstracts and clause evidence separate."""
    for row, err in tabular(root / "topics.csv"):
        key = row["key"]
        check(key not in atlas.topics and re.fullmatch(r"[a-z]+", key) and row["title"] and row["purpose"],
              f"{err} · код или заголовок профиля")
        adjacent = row["related"].split()
        check(key not in adjacent and len(adjacent) == len(set(adjacent)), f"{err} · связанные профили")
        atlas.topics[key] = dict(row, related=adjacent)
        atlas.routes[key] = []
    for row in atlas.topics.values():
        check(set(row["related"]).issubset(atlas.topics), "Неизвестный смежный профиль " + row["key"])
    detailed = set()
    for row, err in tabular(root / "subjects.csv"):
        n = row["name"]
        check(n not in detailed and n in atlas.entries and atlas.entries[n].series != "ЕСКД",
              f"{err} · проверь обозначение")
        detailed.add(n)
        x = atlas.entries[n]
        check(x.url == row["url"] and x.institute == row["status"] and row["checked"] == x.source_date,
              f"{err} · проверь источник {n}")
        date.fromisoformat(row["effective"])
        if row["until"]:
            check(date.fromisoformat(row["until"]) > date.fromisoformat(row["effective"]),
                  f"{err} · проверь срок")
        x.detail = dict(row, detail="карточка")
    seen = defaultdict(set)
    for row, err in tabular(root / "routes.csv"):
        k = row["profile"]
        names = row["editions"].split("|")
        check(k in atlas.topics and all(row.values()) and len(set(names)) == len(names)
              and all(n in atlas.entries and atlas.entries[n].detail for n in names)
              and not seen[k].intersection(names), f"{err} · непроверенная редакция или повтор в профиле")
        check(row["topic"] not in (v["topic"] for v in atlas.routes[k]), f"{err} · повтор вопроса")
        seen[k].update(names)
        atlas.routes[k].append(dict(row, editions=names))
    check(atlas.routes and all(atlas.routes.values()), "Нет вопросов для профиля")
    check(detailed <= set().union(*seen.values()), "Лишние реквизиты в проверенной выборке")


def load(root=BASE):
    atlas = read_index(root)
    add_details(atlas, Path(root).parent / "eskd-index.csv")
    add_routes(atlas, Path(root))
    docs, cards = norms.search_database()
    official = norms.snapshot()
    check(set(official).issubset(docs), "Лишняя карточка в снимке Росстандарта")
    pdf, printed, symbols = defaultdict(list), defaultdict(list), defaultdict(list)
    for card in cards.values():
        dest = printed if "print_pages" in card else pdf
        dest[card["standard"]].append(card["id"])
    for row in norms.rows("ugo-links.csv"):
        n = row["standard"]
        check(n in docs, "УГО вне реестра " + n)
        symbols[n].append(row["symbol"])
    for n, doc in docs.items():
        rec = atlas.entries.setdefault(n, Entry(n, doc["Наименование"]))
        rec.section, rec.basis = doc["Группа"], doc["Основание"]
        rec.rules, rec.printed, rec.symbols = tuple(pdf[n]), tuple(printed[n]), tuple(symbols[n])
        if n in official:
            obs = official[n]
            check(obs["status"] in STATES and RF_URL.fullmatch(obs["url"]),
                  "Проверь карточку Росстандарта " + n)
            check(not rec.detail.get("effective") or rec.detail["effective"] == obs["effective"],
                  "Даты введения из двух источников расходятся у " + n)
            rec.official = obs
    active = defaultdict(list)
    for r in atlas.entries.values():
        if r.status in CURRENT and re.search(r"-(?:[0-9]{4}|[0-9]{2})$", r.name):
            active[r.name.rsplit("-", 1)[0]].append(r.name)
    for names in active.values():
        if len(names) > 1:
            for name in names:
                atlas.entries[name].parallel = tuple(other for other in names if other != name)
    return atlas
