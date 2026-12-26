"""Данные требований, проверок и границ. Только явные связи из исходного JSON."""
from decimal import Decimal
import re


TEST = {
    "requirement": "Требование", "mode": "Режим", "method": "Метод",
    "accuracy": "Точность измерения", "criterion": "Критерий",
    "record": "Запись в протоколе",
}
MISSING = "[Уточнить]"
_NUMBER = re.compile(r"[+−-]?[0-9]+(?:[.,][0-9]+)?")
CHECK_FIELDS = tuple(field for field in TEST if field != "requirement")
METHOD_FIELDS = ("mode", "method")


def gap(text):
    return not text or re.search(r"\[\s*уточнить\s*\]", text, re.I) is not None


def fields(obj, keys, path):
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
        text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
        if text and text != MISSING:
            result[key] = text
    return result


def _limits(raw, path):
    """Отсутствующая сторона интервала открыта. Явный null требует уточнения."""
    if raw is None:
        raw = {}
    numbers = fields(raw, {"min", "max", "unit"}, path)
    for side in ("min", "max"):
        if side in raw:
            value = numbers.setdefault(side, MISSING)
            if not gap(value) and not _NUMBER.fullmatch(value):
                raise ValueError(f"{path}.{side}. Укажи десятичное число строкой без единицы")
    if any(c in numbers.get("unit", "") for c in "\t\n"):
        raise ValueError(f"{path}.unit. Единица должна занимать одну строку")
    return numbers


def _record(obj, keys, path, seen):
    if not isinstance(obj, dict):
        raise ValueError(f"{path}. Ожидается объект JSON")
    intervals = {"limits", "criterion_limits"} & keys
    parsed = fields({k: v for k, v in obj.items() if k not in intervals}, keys, path)
    ident = parsed.get("id")
    if gap(ident) or len(ident.split()) != 1 or ident in seen:
        raise ValueError(f"{path}. Нужен уникальный id без пробелов")
    for key in intervals & obj.keys():
        parsed[key] = _limits(obj[key], f"{path}.{key}")
    return parsed


def read_requirements(raw):
    """Старый формат хранит одну проверку в требовании. Новый позволяет несколько."""
    records = raw.get("requirements", [])
    if not isinstance(records, list):
        raise ValueError("requirements должен быть списком")
    allowed = {"id", "requirement", "source", "limits"}
    if "tests" not in raw:
        allowed |= {*CHECK_FIELDS, "criterion_limits"}
    result = {}
    for i, record in enumerate(records):
        if "tests" in raw and isinstance(record, dict) and record.keys() & {*CHECK_FIELDS, "criterion_limits"}:
            raise ValueError(f"requirements[{i}]. При общем списке tests перенеси в него поля проверки")
        row = _record(record, allowed, f"requirements[{i}]", result)
        if "source" in record:
            row.setdefault("source", MISSING)
        if "tests" in raw:
            row["tests"] = []
        result[row["id"]] = row
    if "tests" in raw:
        if not isinstance(raw["tests"], list):
            raise ValueError("tests должен быть списком")
        seen = set()
        for i, record in enumerate(raw["tests"]):
            allowed = {"id", "requirement_id", "criterion_limits", *CHECK_FIELDS}
            test = _record(record, allowed, f"tests[{i}]", seen)
            seen.add(test["id"])
            key = test.get("requirement_id")
            if key not in result:
                raise ValueError(f"tests[{i}].requirement_id. Не найдено требование {key!r} для {test['id']}")
            result[key]["tests"].append(test)
    return result


def links(requirements):
    """Порядок требований в ТУ и связанных с ними проверок в ПМ."""
    for req in requirements.values():
        for test in req.get("tests", [req]) or [None]:
            yield req, test


def prefixes(req, test):
    parent = f"requirements[{req['id']}]"
    if test is None:
        return parent, f"{parent}.tests"
    return parent, f"tests[{test['id']}]" if "tests" in req else parent


def limits_text(limits):
    parts = []
    for side, label in (("min", "не менее"), ("max", "не более")):
        if side in limits:
            parts.append(f"{label} {limits[side]} {limits.get('unit', MISSING)}")
    return ", ".join(parts) or (MISSING+" "+limits.get("unit", "")).strip()


def limits_gaps(limits, prefix):
    if not limits or not ("min" in limits or "max" in limits):
        return [prefix]
    return [f"{prefix}.{k}" for k in ("min", "max", "unit")
            if (k == "unit" or k in limits) and gap(limits.get(k))]


def _bounds(limits):
    return tuple(Decimal(limits[k].replace(",", ".").replace("−", "-")) if k in limits else None
                 for k in ("min", "max"))


def _reversed(limits):
    if any(gap(limits.get(k)) for k in ("min", "max")):
        return False
    low, high = _bounds(limits)
    return low > high


def _compare(required, criterion):
    if required["unit"] != criterion["unit"]:
        return f"Единицы ТУ и ПМ различаются ({required['unit']} и {criterion['unit']}). Приведи к одной единице"
    if _bounds(required) != _bounds(criterion):
        return f"Пределы отличаются. ТУ — {limits_text(required)}. ПМ — {limits_text(criterion)}"
    return None


def conflicts(kind, docs, requirements):
    """Отличия, которые нельзя автоматически признать допустимыми, даже в черновике."""
    found = []

    def add(path, message):
        found.append(dict(path=path, message=message))

    code = docs[kind].get("code", "")
    match = re.search(r"(?:^|[ .-])(ТУ|ПМ|РЭ|ПС)$", code)
    if match and match[1] != kind:
        add(f"{kind}.code", f"Обозначение {kind} заканчивается кодом {match[1]}. Проверь вид документа")
    if kind == "ПМ":
        for key in ("code", "version"):
            reference = docs[kind].get(f"tu_{key}")
            original = docs["ТУ"].get(key)
            if not gap(reference) and not gap(original) and " ".join(reference.split()) != " ".join(original.split()):
                add(f"ПМ.tu_{key}", f"Ссылка ПМ на ТУ содержит «{reference}», в ТУ указано «{original}»")
    for req in requirements.values():
        path = f"requirements[{req['id']}].limits"
        if "limits" in req and _reversed(req["limits"]):
            add(path, "Нижняя граница требования выше верхней")
    if kind == "ПМ":
        for req, test in links(requirements):
            if test is None or "criterion_limits" not in test:
                continue
            path = prefixes(req, test)[1] + ".criterion_limits"
            actual = test["criterion_limits"]
            if _reversed(actual):
                add(path, "Нижняя граница критерия выше верхней")
                continue
            expected = req.get("limits")
            if limits_gaps(actual, path) or limits_gaps(expected, "") or _reversed(expected):
                continue
            message = _compare(expected, actual)
            if message:
                add(path, message)
    return found


def _by_identifier(paths):
    """Отделяет общие реквизиты связи от полей конкретной проверки."""
    groups = {}
    for path in dict.fromkeys(paths):
        parent, sep, _ = path.rpartition("].")
        if sep:
            groups.setdefault(parent+"]", []).append(path)
        elif path.endswith((".code", ".version", ".tu_code", ".tu_version")):
            groups.setdefault("", []).append(path)
    return groups


def trace_rows(requirements, documents, anchors):
    """Связать записи с фактическими листами. Один пункт ТУ может иметь несколько проверок."""
    by_key = {}
    for kind, entries in anchors.items():
        for clause, entry in entries.items():
            key = entry["requirement"], entry["test"], kind, entry["section"]
            by_key[key] = dict(clause=clause, pages=entry["pages"])
    missing = _by_identifier(key for doc in documents.values() for key in doc["gaps"])
    differences = _by_identifier(issue["path"] for doc in documents.values() for issue in doc["conflicts"])
    testing = bool({"ТУ", "ПМ"} & documents.keys())
    pairs = links(requirements) if testing else ((req, None) for req in requirements.values())
    rows = []
    for req, test in pairs:
        req_id, test_id = req["id"], test["id"] if test else None
        refs = {}
        for kind in documents:
            values = {}
            for section in ("requirements", "methods", "checks"):
                key = (req_id, None if section == "requirements" else test_id, kind, section)
                if key in by_key:
                    values[section] = by_key[key]
            refs[kind] = values
        bases = dict.fromkeys(("", *prefixes(req, test)))
        gaps = [p for b in bases for p in missing.get(b, ())]
        problems = [p for b in bases for p in differences.get(b, ())]
        if testing and "tests" not in req and not req.keys() & {*CHECK_FIELDS, "criterion_limits"}:
            # В старой записи могло остаться одно требование без полей проверки.
            test_id = None
        bounds = "text"
        if "ПМ" not in documents:
            bounds = "not_selected"
        elif "limits" in req or (test and "criterion_limits" in test):
            bounds = "equal"
            if not test or any(p.rpartition("].")[2].startswith(("limits", "criterion_limits"))
                               for p in gaps + problems):
                bounds = "review"
        rows.append(dict(requirement_id=req_id, test_id=test_id, references=refs, gaps=gaps,
                         conflicts=problems, bounds=bounds))
    return dict(requirements=len(requirements), tests=sum(int(r["test_id"] is not None) for r in rows),
                rows=rows)
