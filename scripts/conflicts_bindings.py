"""Compare documented defaults with literal declarations, without importing a checked copy."""
import ast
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
