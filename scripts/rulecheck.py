#!/usr/bin/env python3
"""Read KiCad 9/10 ERC/DRC v1 JSON offline. No CAD or network operations."""
import argparse
from collections import Counter, defaultdict, deque
import datetime
import hashlib
import json
import math
from pathlib import Path
import re
import sys


SCHEMAS = {f"https://schemas.kicad.org/{k}.v1.json": k for k in ("erc", "drc")}
DRC_SCOPE = "По JSON нельзя подтвердить запуск --schematic-parity и перезаливку зон."
LEVELS = ("error", "warning", "exclusion")
SECTIONS = ("violations", "unconnected_items", "schematic_parity")
UUID = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"


def _check(ok, field):
    if not ok:
        raise ValueError(f"Проверь формат и наличие поля {field}")


def _mapping(pairs):
    obj = {}
    for key, value in pairs:
        _check(key not in obj, f"{key} (повтор)")
        obj[key] = value
    return obj


def _text(obj, name):
    s = obj.get(name)
    _check(isinstance(s, str) and s.strip() and s.isprintable(), name)
    return s


def _list(obj, name):
    rows = obj.get(name)
    _check(isinstance(rows, list), name)
    return rows


def _position(pos):
    _check(isinstance(pos, dict) and set(pos) == {"x", "y"} and all(
        type(n) in (float, int) and math.isfinite(n) for n in pos.values()), "pos.x/y")


def _violation(v, section, sheet, included):
    _check(isinstance(v, dict) and set(v) <= {
        "type", "description", "items", "severity", "excluded", "layer", "pos", "comment"
    }, section)
    _text(v, "type")
    for key in ("description", "layer", "comment"):
        if key == "description" or key in v:
            _check(isinstance(v.get(key), str), key)
    if "pos" in v:
        _position(v["pos"])
    level = _text(v, "severity")
    _check(level in LEVELS and isinstance(v.get("excluded", False), bool), "severity/excluded")
    _check(level != "exclusion" or v.get("excluded", True), "severity/excluded")
    excluded = v.get("excluded", False) or level == "exclusion"
    effective = "exclusion" if excluded else level
    _check(included is None or effective in included, "included_severities / severity")
    for item in _list(v, "items"):
        _check(isinstance(item, dict) and set(item) == {"uuid", "description", "pos"}
               and isinstance(item["description"], str), "items")
        _check(re.fullmatch(UUID, _text(item, "uuid")), "items.uuid")
        _position(item["pos"])
    return dict(v, section=section, severity=level, excluded=excluded, category=effective,
                sheet=sheet.get("path"), uuid_path=sheet.get("uuid_path"))


def inspect_report(path):
    """Validate a KiCad report and return a JSON-compatible, lossless finding inventory."""
    raw = Path(path).read_bytes()
    try:
        doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_mapping)
        # Reject non-finite numbers, invalid UTF-8 surrogates and unsupported nesting.
        json.dumps(doc, allow_nan=False, ensure_ascii=False).encode("utf-8")
        return _inspect(doc, hashlib.sha256(raw).hexdigest())
    except (RecursionError, OverflowError) as exc:
        raise ValueError("Недопустимая вложенность JSON или число") from exc


def _inspect(doc, digest):
    _check(isinstance(doc, dict), "JSON")
    kind = SCHEMAS.get(_text(doc, "$schema"))
    _check(kind, "$schema (ERC или DRC версии 1)")
    sections = ("sheets",) if kind == "erc" else SECTIONS
    allowed = {"$schema", "source", "date", "coordinate_units", "kicad_version",
               "included_severities", "ignored_checks", *sections}
    _check(not (set(doc) - allowed), "корневые разделы отчёта")
    source = _text(doc, "source")
    suffix = ".kicad_sch" if kind == "erc" else ".kicad_pcb"
    _check(source.lower().endswith(suffix) and len(re.split(r"[/\\]", source)[-1]) > len(suffix),
           "source")
    ver = _text(doc, "kicad_version")
    _check(re.fullmatch(r"(?:9|10)(?:\.[0-9]{1,2}){0,2}", ver), "kicad_version")
    date = _text(doc, "date")
    _check("T" in date, "date")
    datetime.datetime.fromisoformat(re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", date.replace("Z", "+00:00")))
    units = _text(doc, "coordinate_units")
    _check(units in ("mm", "mils", "in"), "coordinate_units")

    limits = []
    included = ignored = None
    if "included_severities" in doc:
        included = _list(doc, "included_severities")
        _check(included and all(i in LEVELS for i in included)
               and len(set(included)) == len(included), "included_severities")
        missing = sorted(set(LEVELS) - set(included))
        if missing:
            limits.append("За пределами отчёта — " + ", ".join(missing))
    else:
        limits.append("Нет included_severities. Полнота уровней не подтверждена.")
    if "ignored_checks" in doc:
        ignored = _list(doc, "ignored_checks")
        keys = set()
        for row in ignored:
            _check(isinstance(row, dict), "ignored_checks")
            key = _text(row, "key")
            _text(row, "description")
            _check(key not in keys, "ignored_checks.key (повтор)")
            keys.add(key)
    else:
        limits.append("Нет ignored_checks. Число отключённых проверок неизвестно.")

    findings, sheets = [], {}
    if kind == "erc":
        for sheet in _list(doc, "sheets"):
            _check(isinstance(sheet, dict) and set(sheet) == {"path", "uuid_path", "violations"},
                   "sheets[]")
            uid = _text(sheet, "uuid_path")
            _check(re.fullmatch(f"(?:/{UUID})+", uid) and uid not in sheets, "uuid_path")
            sheets[uid] = _text(sheet, "path")
            findings.extend(_violation(v, "violations", sheet, included)
                            for v in _list(sheet, "violations"))
        _check(sheets, "sheets (пусто)")
        paths = {path.lower() for path in sheets}
        _check(len(paths) == len(sheets), "uuid_path (повтор)")
        _check(sum(path.count("/") == 1 for path in paths) == 1, "uuid_path (корневой лист)")
        _check(all(path.count("/") == 1 or path.rsplit("/", 1)[0] in paths
                   for path in paths), "uuid_path (нет родительского листа)")
    else:
        for section in SECTIONS:
            findings.extend(_violation(v, section, {}, included) for v in _list(doc, section))
        limits.append(DRC_SCOPE)

    counts = Counter(v["category"] for v in findings)
    sections = Counter(v["section"] for v in findings)
    summary = dict(total=len(findings), errors=counts["error"], warnings=counts["warning"],
                   exclusions=counts["exclusion"], sheets=len(sheets),
                   ignored_checks=len(ignored) if ignored is not None else None,
                   **{key: sections[key] for key in SECTIONS})
    return dict(kind=kind, source=source, date=date, kicad_version=ver, sha256=digest,
                coordinate_units=units, summary=summary, sheets=sheets,
                counts_by_type=dict(sorted(Counter(v["type"] for v in findings).items())),
                findings=findings, ignored_checks=ignored, included_severities=included,
                limitations=limits)


def _key(row, *, without_uuid=False):
    # KiCad may reorder affected objects. Preserve duplicates and changed severity.
    def normalized(obj):
        if "pos" not in obj:
            return obj
        # JSON may serialize the same numeric coordinate as 1, 1.0 or 1e0.
        return dict(obj, pos={k: int(x) if isinstance(x, float) and x.is_integer() else x
                              for k, x in obj["pos"].items()})

    items = [normalized(obj) for obj in row["items"]]
    if without_uuid:
        items = [{k: v for k, v in obj.items() if k != "uuid"} for obj in items]
    canonical = dict(normalized(row), items=sorted(items, key=lambda x: json.dumps(x, sort_keys=True)))
    return json.dumps(canonical, sort_keys=True)


def _diff(left, right):
    counts = Counter(_key(r) for r in right)
    extra = []
    for row in left:
        k = _key(row)
        if counts[k]:
            counts[k] -= 1
        else:
            extra.append(row)
    return extra


def compare_reports(base, diagnostic):
    """Compare two inspect_report() results. The caller must establish source identity."""
    for key in ("kind", "source", "kicad_version", "coordinate_units", "sheets"):
        if base[key] != diagnostic[key]:
            raise ValueError(f"Несопоставимые отчёты. Различается {key}")
    a, b = base["findings"], diagnostic["findings"]
    # Match exact records first. Some board objects lack UUIDs and receive a
    # fresh identifier when loaded by KiCad. Keep both full records for review.
    previous = _diff(a, b)
    pending = defaultdict(deque)
    for index, row in enumerate(previous):
        pending[_key(row, without_uuid=True)].append(index)
    paired, added, uuid_only = set(), [], []
    for row in _diff(b, a):
        candidates = pending.get(_key(row, without_uuid=True))
        if candidates:
            index = candidates.popleft()
            paired.add(index)
            uuid_only.append(dict(base=previous[index], diagnostic=row))
        else:
            added.append(row)
    removed = [row for index, row in enumerate(previous) if index not in paired]
    enabled = disabled = None
    limits = ["Одинаковое имя не подтверждает одну ревизию. Сверь исходники обоих запусков."]
    if uuid_only:
        limits.append("Часть замечаний различается только UUID объектов. Проверь исходные идентификаторы. "
                      "Сходство записей не доказывает тождество физических объектов.")
    if any(r["included_severities"] is None for r in (base, diagnostic)):
        limits.append("Нет сведений обо всех фильтрах. Сопоставимость уровней не подтверждена.")
    elif set(base["included_severities"]) != set(diagnostic["included_severities"]):
        limits.append("Разный отбор уровней. Разница может быть связана с фильтрацией.")
    if base["ignored_checks"] is not None and diagnostic["ignored_checks"] is not None:
        x, y = ({c["key"] for c in r["ignored_checks"]} for r in (base, diagnostic))
        enabled, disabled = sorted(x - y), sorted(y - x)
    else:
        limits.append("Состав отключённых проверок неизвестен хотя бы для одного запуска.")
    return dict(added=added, removed=removed, unchanged=len(b) - len(added) - len(uuid_only), uuid_only=uuid_only,
                enabled_checks=enabled, disabled_checks=disabled, limitations=limits)


def _show(doc):
    s = doc["summary"]
    ignored = "неизвестно" if s["ignored_checks"] is None else s["ignored_checks"]
    print(f'{doc["kind"].upper()} · {doc["source"]} · ошибок {s["errors"]} · предупреждений '
          f'{s["warnings"]} · исключений {s["exclusions"]} · отключено проверок {ignored}')
    if doc["kind"] == "drc":
        print(f'Неподключённых групп {s["unconnected_items"]} · замечаний сверки {s["schematic_parity"]}')
    else:
        print("Листов", s["sheets"])
    for kind, count in doc["counts_by_type"].items():
        print(kind, count)
    for check in doc["ignored_checks"] or []:
        print("Отключено", check["key"])
    for note in doc["limitations"]:
        print(note)


def main(argv=None):
    cli = argparse.ArgumentParser(description="Сверить JSON-отчёты KiCad ERC или DRC")
    cli.add_argument("report", type=Path)
    cli.add_argument("--diagnostic", type=Path, help="Дополнительный отчёт того же исходника")
    cli.add_argument("--json", type=Path, help="Создать новый файл с деталями")
    cli.add_argument("--strict", action="store_true", help="Код 1 при замечаниях или неполном охвате правил")
    args = cli.parse_args(argv)
    try:
        docs = [inspect_report(args.report)]
        result = docs[0]
        if args.diagnostic:
            docs.append(inspect_report(args.diagnostic))
            diff = compare_reports(*docs)
            result = dict(base=docs[0], diagnostic=docs[1], comparison=diff)
        if args.json:
            with args.json.open("x", encoding="utf-8") as out:
                json.dump(result, out, ensure_ascii=False, indent=2, allow_nan=False)
                out.write("\n")
        for doc in docs:
            _show(doc)
        if args.diagnostic:
            print(f'Дополнительно {len(diff["added"])} · отсутствует {len(diff["removed"])}'
                  f' · совпало {diff["unchanged"]} · только UUID {len(diff["uuid_only"])}')
            for kind, count in sorted(Counter(v["type"] for v in diff["added"]).items()):
                print("+", kind, count)
            for note in diff["limitations"]:
                print(note)
        if args.strict and any(d["findings"] or d["ignored_checks"] != []
                               or set(d["included_severities"] or []) != set(LEVELS) for d in docs):
            return 1
    except (ValueError, OSError) as exc:
        print(f"Проверка не завершена. {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
