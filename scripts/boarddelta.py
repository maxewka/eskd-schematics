"""Сравнение журналов boardreview без автоматического закрытия замечаний."""
import argparse
from collections import Counter, defaultdict, deque
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import tempfile

FIELDS = ("level", "source", "code", "location", "message", "action")
LEVELS = ("conflict", "review", "info")
STATUS = ("частично", "нет данных", "проверено", "есть замечания")


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Повтор поля JSON {key}")
        result[key] = value
    return result


def read(path):
    data = path.read_bytes()
    doc = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique)
    if not isinstance(doc, dict) or doc.get("format") != "eskd-boardreview/1":
        raise ValueError("Ожидается review.json формата eskd-boardreview/1")
    board = doc["board"]
    if not all(isinstance(board[k], str) for k in ("file", "revision", "sha256")) or not re.fullmatch(
            "[0-9a-f]{64}", board["sha256"]):
        raise ValueError("Неверные реквизиты платы")
    if not isinstance(doc["issues"], list) or not isinstance(doc["checks"], list) or not doc["checks"]:
        raise ValueError("Нужны списки замечаний и проверок")
    counts = dict.fromkeys(LEVELS, 0)
    for n, row in enumerate(doc["issues"], 1):
        if (type(row["number"]) is not int or row["number"] != n or row["level"] not in LEVELS
                or not all(isinstance(row[k], str) for k in FIELDS)):
            raise ValueError(f"Ошибка записи {n}")
        counts[row["level"]] += 1
    if counts != doc["summary"] or any(type(v) is not int for v in doc["summary"].values()):
        raise ValueError("Сводка не совпадает с записями")
    checks = Counter()
    for c in doc["checks"]:
        if not isinstance(c["name"], str) or c["status"] not in STATUS:
            raise ValueError("Неверный раздел проверки")
        checks[c["name"], c["status"]] += 1
    details = doc["details"]
    export = details.get("export", {})
    mount = details["mount"]
    assembly = {k: (mount.get(k) or {}).get("sha256") for k in ("fit", "plan", "bom")}
    assembly.update(fitted=(mount.get("bom") or {}).get("fitted"), dnp=sorted(doc["dnp"]))
    rules = {}
    for kind, r in details["rules"].items():
        ignored, levels = r["ignored_checks"], r["included_severities"]
        rules[kind] = dict(version=r["kicad_version"], units=r["coordinate_units"],
                           sheets=r["sheets"], levels=None if levels is None else sorted(levels),
                           ignored=None if ignored is None else sorted(x["key"] for x in ignored))
    scheme = details.get("scheme") or {}
    sheet_paths = sorted(s["path"] for s in scheme.get("sheets", []))
    paste = sorted((p["layer"],p.get("complete")) for p in details["paste"])
    via_check = "vias" in details["tracks"]["summary"]
    scope = dict(kicad=doc["kicad_version"], parity=export.get("parity"), refill=export.get("refill"),
                 checks=sorted([name, status, count] for (name, status), count in checks.items()),
                 limits=sorted(doc["limitations"]), rules=rules, assembly=assembly, vias=via_check,
                 scheme=[scheme.get("expected_revision"), sheet_paths], paste=paste)
    return dict(board=board, report_sha256=hashlib.sha256(data).hexdigest(), scope=scope), doc["issues"]


def key(row):
    points = row.get("points_mm", [])
    if not isinstance(points, list) or not all(
            isinstance(p, list) and len(p) == 2 and
            all(type(v) in (float, int) and math.isfinite(v) for v in p) for p in points):
        raise ValueError("Некорректные координаты замечания")
    return tuple(row[k] for k in FIELDS) + (tuple(map(tuple, points)),)


def compare(before, after):
    left, old = read(before)
    right, new = read(after)
    queues = defaultdict(deque)
    for item in old:
        queues[key(item)].append(item["number"])
    matched, added = [], []
    for item in new:
        candidates = queues[key(item)]
        if candidates:
            matched.append([candidates.popleft(), item["number"]])
        else:
            added.append(item)
    used = {a for a, _ in matched}
    absent = [i for i in old if i["number"] not in used]
    changed = [k for k in left["scope"] if left["scope"][k] != right["scope"][k]]
    return dict(format="eskd-boarddelta/1", before=left, after=right, matched=matched,
                added=added, absent=absent, changed_context=changed)


def clean(value):
    return " ".join(str(value).split())


def report(delta):
    lines = ["Сравнение проверок платы", ""]
    for side, title in [("before", "Было"), ("after", "Стало")]:
        b = delta[side]["board"]
        lines.append(f'{title}  {clean(b["file"])}  •  {clean(b["revision"])}  •  {b["sha256"]}')
    lines.extend(["", "Сверь принадлежность обеих плат одному изделию и условия запуска.",
                  "Отсутствие записи во втором отчёте не подтверждает исправление.",
                  "Переименование, перенос или изменение формулировки дают две записи."])
    names = dict(kicad="версия KiCad", parity="сверка со схемой", refill="перезаливка зон",
                 checks="состав или состояние проверок", limits="ограничения проверки",
                 rules="параметры отчётов ERC/DRC", assembly="данные монтажа, BOM или DNP",
                 scheme="состав листов или ожидаемая ревизия", paste="слои пасты или их охват",
                 vias="проверка идентификаторов переходных отверстий")
    for field in delta["changed_context"]:
        lines.append("Изменения • " + names[field])
    for side, title in [("added","Только во втором отчёте"), ("absent","Только в первом отчёте")]:
        lines.extend(["", f"{title}  •  {len(delta[side])}"])
        for i in delta[side]:
            lines.append(f'№{i["number"]}  ' + "  ·  ".join(clean(i[k]) for k in FIELDS))
            if i.get("points_mm"):
                lines.append("    Координаты, мм  " + str(i["points_mm"]))
    lines.extend(["", f'Совпадения  •  {len(delta["matched"])}  •  номера до → после'])
    lines.extend(f"{a} → {b}" for a,b in delta["matched"])
    return "\n".join(lines)+"\n"


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("before", type=Path)
    cli.add_argument("after", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--strict", action="store_true", help="Код 1 при любом отличии записей или контекста")
    args = cli.parse_args(argv)
    try:
        if args.out.exists() or args.out.is_symlink():
            raise ValueError("Выбери новый каталог")
        delta = compare(args.before, args.after)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
            stage = Path(tmp)/"result"
            stage.mkdir()
            (stage/"delta.txt").write_text(report(delta), encoding="utf-8-sig")
            (stage/"delta.json").write_text(json.dumps(delta, ensure_ascii=False, indent=2,
                                                       allow_nan=False)+"\n", encoding="utf-8")
            stage.rename(args.out)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, OSError) as exc:
        print("Проверь отчёты и каталог вывода.", exc, file=sys.stderr)
        return 2
    print(f'Новых {len(delta["added"])}, отсутствуют {len(delta["absent"])}, совпало {len(delta["matched"])}.')
    return int(any(i["level"] == "conflict" for i in delta["added"]) or
               (args.strict and any(delta[k] for k in ("added","absent","changed_context"))))


if __name__ == "__main__":
    sys.exit(main())
