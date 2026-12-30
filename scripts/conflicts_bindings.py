"""Compare documented defaults with literal declarations, without importing a checked copy."""
import ast
import csv
import json
import re

from conflicts_rules import CAP_HEIGHTS, GROUND_LEGEND
from conflicts_text import Source


def literals(root, filename, *keys):
    """Missing scripts are normal for a reduced, documentation-only review."""
    path = root / filename
    if not path.is_file():
        return {}
    body = path.read_text(encoding="utf-8-sig")
    try:
        tree = ast.parse(body, filename=filename)
    except SyntaxError as exc:
        raise ValueError(f"{filename}:{exc.lineno}. Проверь синтаксис файла") from exc
    entries = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id in keys:
                source = Source(filename, node.lineno, ast.get_source_segment(body, node), target.id)
                try:
                    value = ast.literal_eval(node.value)
                except (ValueError, TypeError):
                    value = None
                entries[target.id] = (value, source)
    for key in keys:
        entries.setdefault(key, (None, Source(filename, 1, f"Не найдено объявление {key}", key)))
    return entries


def font_bindings(root, sources):
    """Check only the documented download, not independently selected project faces."""
    fields = literals(root, "scripts/ensure_gost.py", "URL", "SIZE", "DIGEST")
    if not fields:
        return
    url, url_line = fields["URL"]
    size, size_line = fields["SIZE"]
    digest, digest_line = fields["DIGEST"]
    match = re.search(r"/download/(v\d+\.\d+\.\d+)/([^/]+\.ttf)$", url) if isinstance(url, str) else None
    if not match:
        yield url_line, "font-source", "Нельзя сверить адрес и версию загрузки TTF"
        return
    version, name = match.groups()
    release = url.rsplit("/download/", 1)[0] + "/tag/" + version
    for src in sources:
        if src.file not in {"SKILL.md", "references/printfont.md"} or "ensure_gost.py" not in src.raw:
            continue
        if src.file == "SKILL.md":
            label = re.search(r"\bgost 2\.304-81 type [ab] (?:slanted|regular) \d+\.\d+\.\d+", src.text)
            if label and re.sub(r"[ -]", "", label[0]) != re.sub(
                    r"[ -]", "", name[:-4].lower() + version[1:]):
                yield src, "font-source", f"Сверь название и версию TTF с {name} {version}", url_line
        elif "источник" in src.text and ("sha-256" in src.text or ".ttf" in src.text):
            if f"[{name}]({url})" not in src.raw or f"]({release})" not in src.raw:
                yield src, "font-source", f"Сверь ссылки на релиз и файл {name} {version}", url_line
            if type(size) is not int or not re.search(rf"\b{size} байт", src.text):
                yield src, "font-source", "Сверь размер файла TTF", size_line
            if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest) or not re.search(
                    rf"\bsha-256 {digest}\b", src.text):
                yield src, "font-source", "Сверь SHA-256 файла TTF", digest_line


def transition_bindings(root, sources):
    """Audit the documented RF transition table against the reviewed snapshot only."""
    guide = "references/transitions.md"
    snapshot = "references/official.json"
    if not (root / snapshot).is_file() or not (root / guide).is_file():
        return
    text = (root / snapshot).read_text(encoding="utf-8-sig")
    cards = json.loads(text)
    if not isinstance(cards, dict) or not all(isinstance(c, dict) for c in cards.values()):
        raise ValueError(f"{snapshot}. Нужен справочник карточек")
    expected = {name for name in cards if re.fullmatch(r"ГОСТ Р 2\.\d+-2026", name)}
    second = "references/eskd-index.csv"
    records = {}
    if (root / second).is_file():
        with (root / second).open(encoding="utf-8-sig", newline="") as stream:
            for i, row in enumerate(csv.DictReader(stream), 2):
                if row["name"] in records:
                    yield Source(second, i, row["name"]), "transition", "Повтор редакции в указателе"
                records[row["name"]] = (i, row)
    seen = set()
    pattern = re.compile(r"\[(ГОСТ (?:Р )?2\.\d+-\d+)\]\(([^)]+)\)")

    def number(name):
        return name.rsplit("-", 1)[0].split()[-1]

    def evidence(name, key):
        if name not in cards:
            i, row = records[name]
            return Source(second, i, f"{name} · {key} = {row.get(key)}", key)
        start = text.find(json.dumps(name, ensure_ascii=False) + ":")
        n = text.count("\n", 0, max(0, start)) + 1
        return Source(snapshot, n, f"{name} · {key} = {cards[name].get(key)}", key)

    sources = [src for src in sources if src.file == guide]
    if expected and not any("01.10.2027 с правом досрочного применения" in src.text for src in sources):
        yield Source(guide, 1, "Дата перехода"), "transition-date", "Сверь дату введения и право досрочного применения"
    for src in sources:
        if src.file != guide or not src.raw.startswith("|") or "[ГОСТ" not in src.raw:
            continue
        cells = [x.strip() for x in src.raw.strip("|").split("|")]
        left, right = pattern.fullmatch(cells[0]), pattern.match(cells[1]) if len(cells) >= 2 else None
        if (len(cells) != 4 or not right or not cells[2] or (not left and cells[0] != "—")
                or (left and left[1] not in cards and left[1] not in records)):
            yield src, "transition", "Проверь обе редакции и структуру строки перехода"
            continue
        a = left[1] if left else ""
        b = right[1]
        if b not in expected or b in seen or (a and number(a) != number(b)):
            yield src, "transition", "Проверь номер стандарта, год и повтор пары редакций"
            continue
        seen.add(b)
        new = cards[b]
        for field, value in (("status", "Принят"), ("effective", "2027-10-01"),
                             ("note", "с правом досрочного применения")):
            if new.get(field) != value:
                yield src, "transition-date", f"Проверь {field} у {b}", evidence(b, field)
        if right[2] != new.get("url"):
            yield src, "transition-url", f"Ссылка ведёт не к {b}", evidence(b, "url")
        if not a:
            linked = any(name != b and (number(name) == number(b) or record.get("rf") == b
                         or record.get("replacement") == b) for entries in
                         (cards, {k: v for k, (_, v) in records.items()}) for name, record in entries.items())
            if linked or new.get("supersedes") != "-" or cells[-1] != "Без пары в выборке":
                yield src, "transition-kind", f"Проверь наличие предшественника у {b}", evidence(b, "supersedes")
            continue
        other = records.get(a, (0, {}))[1]
        old = cards.get(a, other)
        if left[2] != old.get("url"):
            yield src, "transition-url", f"Ссылка ведёт не к {a}", evidence(a, "url")
        if old.get("status") != "Действует":
            yield src, "transition", f"Проверь статус прежней редакции {a}", evidence(a, "status")
        if other.get("detail") == "карточка" and a in cards and other.get("rf", "") != old.get("rf", "-").strip("-"):
            yield src, "transition-kind", f"Расходятся указания по РФ у {a}", evidence(a, "rf")
        # Contradictory or incomplete cross-references cannot be downgraded
        # to a harmless same-number pair.
        key, kind = "replacement", None
        if a not in cards:
            key = "rf"
            if (other.get("detail") == "карточка" and other.get("rf") == b
                    and other.get("until") == new.get("effective") and new.get("supersedes") == "-"
                    and re.fullmatch(r"https://nd\.gostinfo\.ru/document/\d+\.aspx", left[2])):
                kind = "Указание по РФ в каталоге института"
        elif old.get("replacement") == b and new.get("supersedes") == a and old.get("rf") == "-":
            kind = "Прямая замена"
        elif old.get("replacement") == new.get("supersedes") == "-":
            key = "rf"
            if old.get("rf") == b:
                kind = "Применение в РФ"
            elif old.get("rf") == "-":
                kind = "Совпадение номера"
        if kind is None or cells[-1] != kind:
            message = f"По карточкам {a} и {b} проверь поля замены и указание по РФ"
            if kind:
                message += f". Ожидается «{kind}»"
            yield src, "transition-kind", message, evidence(a, key)
    for name in sorted(expected - seen):
        yield Source(guide, 1, name), "transition", f"В таблице нет {name}", evidence(name, "url")


def bindings(root, sources):
    signs = literals(root, "scripts/grounds.py", "SIGNS")
    if signs:
        table, src = signs["SIGNS"]
        if table != dict(GROUND_LEGEND.values()):
            yield src, "grounds", "Сверь роли проводов и имена УГО в SIGNS с таблицей заземления"
    heights = literals(root, "scripts/gostcheck.py", "HEIGHTS")
    if heights:
        values, src = heights["HEIGHTS"]
        if not isinstance(values, (tuple, list)) or tuple(values) != CAP_HEIGHTS:
            yield src, "F-Size", "Сверь базовый ряд высот печатного текста в HEIGHTS"
    yield from font_bindings(root, sources)
    yield from transition_bindings(root, sources)
