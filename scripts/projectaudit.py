"""Сверка схемы KiCad с платой и производственным BOM перед оформлением Э3 и ПЭ3."""
import argparse
from collections import Counter, defaultdict
import csv
from decimal import Decimal
import hashlib
from html import escape
import json
from pathlib import Path
import re
import sys
import tempfile

from inventory import parse, children, field, props

ALIASES = {
    "reference": ("reference", "references", "designator", "обозначения"),
    "quantity": ("quantity", "qty", "количество на плату"),
    "value": ("value", "номинал / функция"),
    "mpn": ("mpn", "manufacturer part number"),
    "lcsc": ("lcsc", "lcsc part number", "lcsc part #"),
    "footprint": ("footprint", "посадочное место kicad"),
    "dnp": ("dnp", "монтаж"),
    "note": ("примечание", "notes"),
}
NAMES = {"value": "Номинал или функция", "mpn": "MPN", "lcsc": "LCSC",
         "footprint": "Посадочное место", "dnp": "DNP", "in_bom": "Включение в BOM"}
LEVELS = {"conflict": "Расхождения", "review": "Требуют проверки", "info": "Особенности состава"}
LIMITS = [
    "Учитываются только явно переданные таблица и плата. Ревизии взяты из полей rev, версии формата и генератора показаны отдельно.",
    "DNP относится к установке. Исключение из BOM само по себе не исключает позицию из ПЭ3.",
    "Наличие номера контакта не подтверждает его функцию или электрическую связь. Нужны документация изготовителя, экспорт цепей, ERC и DRC совместимой версии KiCad.",
    "Поля прочитаны как записано в файлах. Текстовые переменные, исполнения и разрешение замен требуют отдельной сверки.",
]


def natural(ref):
    return [int(s) if i % 2 else s for i, s in enumerate(re.split(r"([0-9]+)", ref))]


def compact(values):
    """Compress only long, consecutive numeric lists in the human-readable report."""
    values = list(values)
    if len(values) <= 12:
        return ", ".join(values)
    intervals = []
    previous = None
    for value in values:
        match = re.fullmatch(r"([A-Za-z_]*)([1-9][0-9]*)", value)
        if (match and previous and match[1] == previous[1] and
                int(match[2]) == int(previous[2]) + 1):
            intervals[-1].append(value)
        else:
            intervals.append([value])
        previous = match
    return ", ".join(f"{r[0]}–{r[-1]}" if len(r) >= 3 else ", ".join(r) for r in intervals)


def value_si(ref, text):
    """Only one unqualified R/C/L rating. Reject ambiguous units and extra text."""
    kind = re.fullmatch(r"([RCL])[0-9]+", ref)
    if not kind:
        return None
    match = re.fullmatch(r"([0-9]+(?:[.,][0-9]+)?)\s*(мк|[пнмкpnuµμmkKMМ]?)(Ω|Ohm|Ом|F|Ф|H|Гн)?", text)
    if not match:
        return None
    number, prefix, unit = match.groups()
    if unit and unit not in {"R": ("Ω", "Ohm", "Ом"), "C": ("F", "Ф"), "L": ("H", "Гн")}[kind[1]]:
        return None
    if not unit and not prefix and kind[1] != "R":
        return None
    scale = {"": 0, "p": -12, "п": -12, "n": -9, "н": -9, "u": -6, "µ": -6, "μ": -6, "мк": -6,
             "m": -3, "м": -3, "k": 3, "K": 3, "к": 3, "M": 6, "М": 6}
    return Decimal(number.replace(",", ".")).scaleb(scale[prefix])


MAX_RANGE_SIZE = 10_000
MAX_EXPANDED_REFS = 100_000


def bom_refs(text, where, remaining):
    """Expand explicit ranges in one decoded CSV field, keeping original order."""
    normalized = re.sub(r"[-–—…]|\.\.\.", "–", text)
    # Strip whitespace around range separators only. Blanks between names still
    # separate individual references, as in the original flat BOM format.
    normalized = "–".join(s.strip() for s in normalized.split("–"))
    refs = []
    expanded = 0
    for token in re.split(r"[,;\s]+", normalized):
        if "–" not in token:
            refs.append(token)
            continue
        match = re.fullmatch(r"([A-Za-z_]+)([0-9]+)–([A-Za-z_]+)([0-9]+)", token)
        if not match or match[1] != match[3]:
            raise ValueError(f"{where}. Требуются две позиции одной группы в диапазоне {token!r}")
        prefix, left, _, right = match.groups()
        if len(prefix) + max(len(left), len(right)) > 128:
            raise ValueError(f"{where}. Слишком длинное обозначение в диапазоне")
        padded = any(len(n) > 1 and n.startswith("0") for n in (left, right))
        if padded and len(left) != len(right):
            raise ValueError(f"{where}. Несогласованные ведущие нули в диапазоне {token!r}")
        start, stop = int(left), int(right)
        if stop <= start:
            raise ValueError(f"{where}. Номера должны возрастать в диапазоне {token!r}")
        count = stop - start + 1
        if count > MAX_RANGE_SIZE or expanded + count > remaining:
            raise ValueError(f"{where}. Превышен предел раскрытия диапазонов в BOM")
        expanded += count
        width = len(left) if padded else 0
        refs.extend(prefix + str(n).zfill(width) for n in range(start, stop + 1))
    return refs, expanded


def bom_rows(path, comment_mpn=False):
    """One revision of one board. Keep the quantity and line of every original group."""
    remaining = MAX_EXPANDED_REFS
    records = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        first = stream.readline()
        stream.seek(0)
        unquoted = "".join(first.split('"')[::2])
        reader = csv.reader(stream, delimiter=max((",", ";", "\t"), key=unquoted.count), strict=True)
        headers = [x.strip().casefold() for x in next(reader, [])]
        fields = {}
        for key, names in ALIASES.items():
            if key == "mpn" and comment_mpn:
                names += ("comment",)
            indexes = [i for i, h in enumerate(headers) if h in names]
            if len(indexes) > 1:
                raise ValueError(f"{path.name}. Несколько вариантов колонки {key}")
            if indexes:
                fields[key] = indexes[0]
        if "reference" not in fields:
            raise ValueError(f"{path.name}. Нужна графа Reference, Designator или Обозначения")
        if comment_mpn and "comment" not in headers:
            raise ValueError("--comment-mpn требует столбец Comment")
        for raw in reader:
            if not any(x.strip() for x in raw):
                continue
            if len(raw) != len(headers):
                raise ValueError(f"{path.name}, строка {reader.line_num}. Число граф отличается")
            row = {k:raw[i].strip() for k, i in fields.items()}
            refs, expanded = bom_refs(row.pop("reference"), f"{path.name}, строка {reader.line_num}", remaining)
            remaining -= expanded
            for ref in refs:
                if not re.fullmatch(r"[A-Za-z_]+[0-9]+", ref) or ref in records:
                    raise ValueError(f"{path.name}, строка {reader.line_num}. Повтор или неверная позиция {ref!r}")
                records[ref] = row
            row.update(line=reader.line_num, group_size=len(refs))
            if "quantity" in row:
                if not re.fullmatch("[0-9]+", row["quantity"]):
                    raise ValueError(f"{path.name}, строка {reader.line_num}. Требуется целое количество")
                row["quantity"] = int(row["quantity"])
            if "dnp" in row:
                v = row["dnp"].casefold()
                row["dnp_raw"] = row["dnp"]
                if v in ("dnp", "yes", "y", "1", "true", "не устанавливать", "не ставить"):
                    row["dnp"] = "yes"
                elif v in ("no", "n", "0", "false", "установить"):
                    row["dnp"] = "no"
                elif not v:
                    row["dnp"] = "?"
                else:
                    raise ValueError(f"{path.name}, строка {reader.line_num}. Неизвестный признак монтажа {v!r}")
    if not records:
        raise ValueError(f"В {path.name} нет позиций")
    return records, list(fields)


def instance(node, project, path):
    branches = [(p[1], b) for inst in children(node, "instances") for p in children(inst, "project")
              for b in children(p, "path")]
    if not branches:
        return []
    exact = [b for name, b in branches if b[1] == path and name == project]
    options = exact or [b for _, b in branches if b[1] == path]
    if len(options) != 1:
        raise ValueError(f"Неоднозначная аннотация в {path}. Проверь экземпляр в KiCad")
    return options[0]


def describe(path, doc, label):
    title = next(iter(children(doc, "title_block")), [])
    return dict(file=label, version=field(doc, "version"), generator=field(doc, "generator_version"),
                revision=field(title, "rev"), title=field(title, "title"), date=field(title, "date"),
                sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def hierarchy(root):
    """Use actual instance paths. Reject recursion, out-of-project paths and ambiguous copies."""
    base = root.parent
    sheets, parts, files, paths = [], {}, {}, set()
    unbound = set()
    def visit(path, trail, root_id, page, stack, skipped, excluded, dnp):
        path = path.resolve()
        if path in stack or not path.is_relative_to(base):
            raise ValueError(f"Цикл или путь за пределами каталога проекта. {path.name}")
        if path in files and path in unbound:
            raise ValueError(f"{path.name}. Для повторного листа нужна аннотация каждого экземпляра")
        if path not in files:
            files[path] = parse(path)
        doc = files[path]
        if root_id is None:
            root_id = field(doc, "uuid")
            pages = [field(x, "page") for y in children(doc, "sheet_instances")
                   for x in children(y, "path") if x[1] == "/"]
            page = pages[0] if pages else ""
        full = "/" + root_id + trail
        if full in paths:
            raise ValueError(f"Повтор пути экземпляра {full}")
        paths.add(full)
        fn = path.relative_to(base).as_posix()
        sheet = describe(path, doc, fn)
        sheet.update(path=full, page=page, parts=[])
        sheets.append(sheet)
        for sym in children(doc, "symbol"):
            p = props(sym)
            branch = instance(sym, root.stem, full)
            ref = field(branch, "reference", p.get("reference", ""))
            if ref.startswith("#"):
                continue
            if not branch:
                unbound.add(path)
            if not re.fullmatch(r"[A-Za-z_]+[0-9]+", ref):
                raise ValueError(f"{fn}. Проверь позицию {ref!r}")
            unit = field(branch, "unit", field(sym, "unit", "1"))
            flags = {"in_bom": "no" if excluded else field(sym, "in_bom", "?"),
                   "on_board": "no" if skipped else field(sym, "on_board", "?"),
                   "dnp": "yes" if dnp else field(sym, "dnp", "?")}
            if any(v not in ("yes", "no", "?") for v in flags.values()):
                raise ValueError(f"{fn}. Некорректный признак у {ref}")
            attrs = {k:p.get(k, "").strip() for k in ("value", "footprint")}
            attrs.update(identifiers(p, ref))
            attrs.update(flags, library=field(sym, "lib_id"))
            item = parts.setdefault(ref, dict(attrs, units={}, pins=[]))
            if unit in item["units"] or any(item[k] != v for k, v in attrs.items()):
                raise ValueError(f"{fn}. Дубль {ref}.{unit} или расходятся данные секций")
            uuid = field(sym, "uuid")
            item["units"][unit] = dict(file=fn, sheet_path=full, page=page,
                                      path=trail + "/" + uuid if uuid else "")
            item["pins"] = sorted(set(item["pins"]) | {pin[1] for pin in children(sym, "pin") if pin[1]}, key=natural)
            sheet["parts"].append(ref)
        sheet["parts"] = sorted(set(sheet["parts"]), key=natural)
        for child in children(doc, "sheet"):
            filename = props(child).get("sheetfile")
            uid = field(child, "uuid")
            if not filename or not uid:
                raise ValueError(f"{fn}. У подлиста нет имени файла или UUID")
            branch = instance(child, root.stem, full)
            visit(path.parent / filename, trail + "/" + uid, root_id, field(branch, "page"), stack | {path},
                  skipped or field(child, "on_board") == "no", excluded or field(child, "in_bom") == "no",
                  dnp or field(child, "dnp") == "yes")
    visit(root, "", None, "", set(), False, False, False)
    if not parts:
        raise ValueError("Нет элементов для проверки")
    return sheets, parts


def identifiers(properties, ref):
    """Keep manufacturer and distributor codes separate, reject conflicting aliases."""
    result = {}
    for key in ("mpn", "lcsc"):
        codes = {properties[k].strip() for k in ALIASES[key] if properties.get(k, "").strip()}
        if len(codes) > 1:
            raise ValueError(f"{ref}. Разные значения {key.upper()} в полях одного объекта")
        result[key] = next(iter(codes), "")
    return result


def board_data(path):
    doc = parse(path, "kicad_pcb")
    title = describe(path, doc, path.name)
    footprints = {}
    for fp in children(doc, "footprint"):
        p = props(fp)
        ref = p.get("reference", "")
        if not ref or ref in footprints:
            raise ValueError(f"{path.name}. Дубль или пустая позиция {ref!r} на плате")
        flags = set(v for a in children(fp, "attr") for v in a[1:] if isinstance(v, str))
        footprints[ref] = dict(value=p.get("value", "").strip(), **identifiers(p, ref),
                             footprint=fp[1], path=field(fp, "path"),
                             dnp="yes" if "dnp" in flags else "no", board_only="board_only" in flags,
                             in_bom="no" if "exclude_from_bom" in flags else "yes",
                             pins=sorted({x[1] for x in children(fp, "pad") if x[1]}, key=natural))
    return title, footprints


def audit(root, board=None, bom=None, revision=None, fitted=False, comment_mpn=False):
    if (fitted or comment_mpn) and not bom:
        raise ValueError("Для выбранных параметров нужен --bom")
    sheets, parts = hierarchy(root.resolve())
    pcb, footprints = board_data(board) if board else (None, {})
    table, columns = bom_rows(bom, comment_mpn) if bom else ({}, [])
    findings = defaultdict(list)
    checks = Counter()
    def add(level, code, ref, message):
        findings[(level, code, message)].append(ref)
    def compare(ref, part, other, source):
        substitution = False
        note = other.get("note", "")
        if (source == "BOM" and re.search(r"вариант закупки|разреш[её]нная замена|допустимая замена", note, re.I)
                and not re.search(r"запре|не разреш|не допус|недопус|не соглас", note, re.I)):
            substitution = True
        for key in NAMES:
            if key not in other:
                continue
            left, right = part[key], other[key]
            if key in ("in_bom", "dnp"):
                if left == "?":
                    continue
                if right == "?":
                    if left == "yes" and key == "dnp":
                        add("review", "dnp_blank", ref, "В схеме DNP, в BOM графа монтажа пуста")
                    continue
            if left and right:
                checks[source + "." + key] += 1
            if left == right:
                continue
            label = f"{NAMES[key]}, {source}. Схема «{left or '—'}», {source} «{right or '—'}»"
            level, code = "conflict", key
            if not left or not right:
                level, code = "review", "missing_" + key
            elif key == "value":
                a, b = value_si(ref, left), value_si(ref, right)
                if a is not None and a == b:
                    add("info", "value_format", ref, label + ". Совпадает после пересчёта единиц")
                    continue
                if source == "BOM" and other["group_size"] > 1:
                    explicit = rf"(?:^|\.\s+){re.escape(ref)}\s+[—–-]\s+{re.escape(left)}\.(?=\s|$)"
                    if re.search(explicit, right):
                        add("info", "value_named", ref, "Функция явно указана для каждой позиции в общей строке BOM")
                        continue
                    if f" / {left} / " in f" / {right} / ":
                        add("review", "value_group", ref,
                            f"Строка BOM {other['line']}. Значение входит в общую запись «{right}». Сверь исполнение каждой позиции")
                        continue
                if a is None or b is None:
                    level, code = "review", "value_text"
            elif key == "footprint" and source == "BOM" and left.split(":")[-1] == right.split(":")[-1] and ":" not in right:
                add("info", "short_footprint", ref, "В BOM дано краткое имя посадочного места без имени библиотеки")
                continue
            if key in ("mpn", "lcsc") and substitution:
                level, code = "review", "variant_" + key
                label += f". Проверь допустимость варианта. Примечание BOM «{note}»"
            if level == "conflict":
                if key in ("mpn", "lcsc"):
                    label += ". Сверь исполнение и документы о замене"
                elif key == "footprint":
                    label += ". Сверь корпус, шаг и нумерацию выводов"
                elif key in ("in_bom", "dnp"):
                    label += ". Уточни состав сборки до выпуска перечня"
                else:
                    label += ". Сверь номинал с исходной ревизией"
            add(level, code, ref, label)
    root_rev = sheets[0]["revision"]
    if not root_rev:
        add("review", "no_revision", root.name, "Не заполнена ревизия корневого листа")
    if revision and root_rev and revision != root_rev:
        add("conflict", "expected_rev", root.name, f"Ожидалась ревизия {revision}, прочитана {root_rev}")
    for sheet in sheets[1:]:
        if sheet["revision"] != root_rev:
            add("review", "sheet_revision", sheet["file"], f"Ревизия листа «{sheet['revision'] or '—'}», корневого «{root_rev or '—'}». Уточни независимость ревизий")
    if pcb:
        if not pcb["revision"]:
            add("review", "no_board_revision", pcb["file"], "Не заполнена ревизия платы")
        elif (revision or root_rev) and pcb["revision"] != (revision or root_rev):
            add("conflict", "board_rev", pcb["file"], f"Ревизия платы «{pcb['revision']}» расходится с «{revision or root_rev}»")
    if bom and "quantity" not in columns:
        add("info", "no_quantity", bom.name, "Количество в строках не задано. Состав сверен по перечисленным позициям")
    if bom and not set(columns).intersection(NAMES):
        add("review", "no_details", bom.name, "Сверен только состав. В таблице нет распознанных граф для проверки параметров")
    for page, count in Counter(s["page"] for s in sheets).items():
        if not page or count > 1:
            for sheet in sheets:
                if sheet["page"] == page:
                    add("review", "page", sheet["file"], "Проверь номер листа, пропущен или повторяется")
    for ref, part in parts.items():
        if part["dnp"] == "yes":
            add("info", "dnp", ref, "DNP в схеме. Не включай в количество к установке без выбора исполнения")
        elif part["dnp"] == "?":
            add("review", "dnp_unknown", ref, "В схеме нет отдельного признака dnp. Проверь исполнение и статус монтажа")
        if part["in_bom"] == "no":
            add("info", "out_bom", ref, "Исключено из BOM схемы. Сверь отражение в ПЭ3")
        if part["on_board"] == "no":
            add("info", "off_board", ref, "В схеме задано отсутствие на плате")
        if not part["value"]:
            add("review", "no_value", ref, "Не заполнено значение элемента в схеме")
        if part["on_board"] == "yes" and not part["footprint"]:
            add("review", "no_footprint", ref, "В схеме не назначено посадочное место")
        if part["in_bom"] == "yes" and not part["mpn"]:
            add("review", "no_mpn", ref, "В схеме нет MPN. Проверь возможность однозначно определить исполнение")
        if part["in_bom"] == "?" and bom:
            add("review", "unknown_in_bom", ref, "В схеме не указан in_bom")
        if board:
            fp = footprints.get(ref)
            if part["on_board"] == "?":
                add("review", "unknown_on_board", ref, "В схеме не указан on_board")
            if fp is not None and part["on_board"] == "no":
                add("conflict", "unexpected_board", ref, "Элемент с on_board no найден на плате")
            elif fp is None and part["on_board"] == "yes":
                add("conflict", "absent_board", ref, "Нет соответствующей позиции на плате")
            if fp is not None:
                if fp["board_only"]:
                    add("review", "board_only_collision", ref, "Совпала позиция платы с признаком board_only. Проверь принадлежность к схеме")
                compare(ref, part, fp, "Плата")
                paths = {unit["path"] for unit in part["units"].values() if unit["path"]}
                if fp["path"] and paths:
                    checks["Плата.path"] += 1
                    if fp["path"] not in paths:
                        add("review", "instance_path", ref, "У позиции на плате другой путь UUID. Проверь повторяемые узлы и синхронизацию")
                elif not fp["board_only"]:
                    add("review", "no_path", ref, "Связь по UUID не подтверждена, доступно сравнение по позиции")
                ps, bs = set(part["pins"]), set(fp["pins"])
                if ps:
                    checks["Плата.pins"] += 1
                    if ps != bs:
                        add("review", "pins", ref, f"Сверь номера выводов. Только в схеме {sorted(ps - bs)}, только на плате {sorted(bs - ps)}")
                elif bs:
                    add("review", "no_pins", ref, "Нет номеров выводов экземпляра для сопоставления с площадками")
        if bom:
            row = table.get(ref)
            wanted = part["in_bom"] == "yes" and not (fitted and part["dnp"] == "yes")
            if wanted and row is None:
                level = "review" if fitted and part["dnp"] == "?" else "conflict"
                add(level, "absent_bom", ref, "Отсутствует в выбранном BOM. Сверь границы и исполнение")
            elif not wanted and row is not None and part["in_bom"] != "?":
                add("conflict", "unexpected_bom", ref, "Присутствует в BOM вопреки выбранному составу или исполнению")
            if row:
                compare(ref, part, row, "BOM")
    for ref in footprints.keys()-parts.keys():
        if footprints[ref]["board_only"]:
            add("info", "board_only", ref, "Самостоятельный объект платы с board_only. Сверь механическую часть")
        else:
            add("conflict", "extra_board", ref, "Есть на плате, отсутствует в схеме")
    for ref in table.keys()-parts.keys():
        if footprints.get(ref, {}).get("board_only"):
            add("review", "board_only_bom", ref, "В BOM есть самостоятельный объект платы. Сверь состав механической части")
        else:
            add("conflict", "extra_bom", ref, "Есть в BOM, отсутствует в схеме")
    for ref, row in table.items():
        if row.get("quantity") == 0 and row.get("dnp") == "yes":
            add("info", "dnp_zero", ref, "В строке BOM с DNP указано ноль к установке")
        elif "quantity" in row and row["quantity"] != row["group_size"]:
            add("conflict", "quantity", ref, f"Строка BOM {row['line']}. Количество {row['quantity']}, позиций {row['group_size']}")
    issues = [dict(level=level, code=code, message=msg, refs=sorted(set(refs), key=natural))
            for (level, code, msg), refs in findings.items()]
    issues.sort(key=lambda i:(list(LEVELS).index(i["level"]), i["code"], natural(i["refs"][0])))
    summary = dict(sheets=len(sheets), parts=len(parts), footprints=len(footprints) if board else None,
                 bom_refs=len(table) if bom else None, shared_board=len(parts.keys() & footprints.keys()) if board else None,
                 dnp=dict(Counter(x["dnp"] for x in parts.values())),
                 findings={l:sum(i["level"] == l for i in issues) for l in LEVELS},
                 checks=dict(checks))
    return dict(summary=summary, expected_revision=revision, schematic=sheets[0]["file"], sheets=sheets,
                board=pcb, bom=dict(file=bom.name, sha256=hashlib.sha256(bom.read_bytes()).hexdigest(),
                                   columns=columns, fitted=fitted, comment_mpn=comment_mpn) if bom else None,
                issues=issues, limitations=LIMITS, parts=parts, footprints=footprints, bom_rows=table)


def markdown(doc):
    def safe(x):
        return escape(str(x), quote=False).replace("\\", "&#92;").replace("[", "&#91;").replace("|", "&#124;").replace("\n", " ").replace("\r", " ").replace("`", "&#96;")
    def locations(issue):
        pages, numbers = set(), set()
        for ref in issue["refs"]:
            if ref in doc["parts"]:
                pages.update(u["page"] for u in doc["parts"][ref]["units"].values() if u["page"])
            else:
                pages.update(s["page"] for s in doc["sheets"] if s["file"] == ref and s["page"])
            if ref in doc["bom_rows"]:
                numbers.add(doc["bom_rows"][ref]["line"])
        return (compact(issue["refs"]), compact(sorted(pages, key=natural)) or "—",
                compact(map(str, sorted(numbers))) or "—", issue["message"])
    def table(headers, rows):
        lines.extend(["| " + " | ".join(headers) + " |", "|" + "---|"*len(headers)])
        lines.extend("| " + " | ".join(safe(x) for x in row) + " |" for row in rows)
        lines.append("")
    counts = doc["summary"]
    lines = ["# Сверка состава KiCad перед выпуском Э3 и ПЭ3", "",
           f"**{safe(doc['schematic'])}** · ревизия {safe(doc['sheets'][0]['revision'] or 'не задана')}. "
           f"Листов {counts['sheets']}, позиций {counts['parts']}.", ""]
    if doc["expected_revision"]:
        lines.append("Задана ревизия " + safe(doc["expected_revision"]) + ".")
    if doc["board"]:
        lines.append(f"Плата {safe(doc['board']['file'])}, ревизия {safe(doc['board']['revision'] or 'не задана')}. "
                     f"Посадочных мест {counts['footprints']}, общих со схемой позиций {counts['shared_board']}.")
    else:
        lines.append("Плата не передана, сравнение с платой не выполнялось.")
    if doc["bom"]:
        mode = "к установке" if doc["bom"]["fitted"] else "полный состав"
        labels = dict(NAMES, reference="позиция", quantity="количество", note="примечание")
        fields = ", ".join(labels[k] for k in doc["bom"]["columns"])
        lines.append(f"BOM {safe(doc['bom']['file'])}, {mode}. Позиций {counts['bom_refs']}. "
                     f"Распознаны поля {fields}.")
        if doc["bom"]["comment_mpn"]:
            lines.append("Для MPN использовано поле Comment.")
    else:
        lines.append("BOM не передан, сравнение с таблицей не выполнялось.")
    dnp = counts["dnp"]
    lines.extend(["", f"DNP по схеме · да {dnp.get('yes', 0)}, нет {dnp.get('no', 0)}, "
                  f"без отметки {dnp.get('?', 0)}.", "", "Количество групп замечаний по результатам сверки", ""])
    table(list(LEVELS.values()), [[counts["findings"][k] for k in LEVELS]])
    lines.extend(["## Листы", "", "Секции одного корпуса на разных листах относятся к одной позиции.", ""])
    table(["Лист", "Файл", "Ревизия", "Генератор", "Позиций"], [
        [s["page"] or "—", s["file"], s["revision"] or "—", s["generator"] or "—", len(s["parts"])]
        for s in sorted(doc["sheets"], key=lambda s:natural(s["page"]))])
    for key, label in LEVELS.items():
        issues = [i for i in doc["issues"] if i["level"] == key]
        if issues:
            lines.extend(["## " + label, ""])
            table(["Позиции или файлы", "Листы", "Строки BOM", "Наблюдение"], map(locations, issues))
    if counts["checks"]:
        lines.extend(["## Объём сопоставления", "", "Счётчики включают пары с непустыми полями. Расхождения перечислены выше.", ""])
        table(["Источник и поле", "Позиций"], sorted(counts["checks"].items()))
    lines.extend(["## Пределы проверки", "", *["- " + s for s in LIMITS],
                  "- Файлы, контрольные суммы SHA-256, пути экземпляров, исходные значения и строки таблицы приведены в audit.json.", ""])
    return "\n".join(lines)


def save(doc, dest):
    if dest.exists():
        raise FileExistsError(f"Выбери новый каталог вместо {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / "report"
        stage.mkdir()
        (stage / "audit.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (stage / "audit.md").write_text(markdown(doc), encoding="utf-8")
        stage.rename(dest)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path, help="Корневой файл .kicad_sch")
    cli.add_argument("out", type=Path, help="Новый каталог отчётов")
    cli.add_argument("--board", type=Path, help="Плата .kicad_pcb")
    cli.add_argument("--bom", type=Path, help="Один BOM в UTF-8 для одной платы")
    cli.add_argument("--revision", help="Ожидаемое поле rev корня и платы")
    cli.add_argument("--fitted", action="store_true", help="В BOM не ожидаются позиции с явным DNP")
    cli.add_argument("--comment-mpn", action="store_true", help="Считать графу Comment артикулом производителя")
    cli.add_argument("--strict", action="store_true", help="Код 1 также при замечаниях для ручной проверки")
    args = cli.parse_args(argv)
    try:
        report = audit(args.root, args.board, args.bom, args.revision, args.fitted, args.comment_mpn)
        save(report, args.out)
    except (OSError, ValueError, csv.Error, KeyError, IndexError, TypeError, AttributeError, RecursionError) as err:
        cli.error(str(err))
    groups = report["summary"]["findings"]
    print(f"Групп расхождений {groups['conflict']}, для ручной проверки {groups['review']}. Отчёты в {args.out}")
    return int(bool(groups["conflict"] or args.strict and groups["review"]))


if __name__ == "__main__":
    sys.exit(main())
