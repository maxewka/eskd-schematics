"""Working applicability matrix for a family of electronic enclosures, not a released specification."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import re

PARTS = "Обозначение;Наименование;Рис.;L, мм;Вырез А;Интерфейс"
USE = "Исполнение;СБ;Э3;ПЭ3;Поз.;Наименование;Компонент;Кол."
ROLES = ("Узел печатный", "Корпус", "Крышка")
UNKNOWN = {"?", "-", "–", "n/a", "#n/a", "нет данных"}


def load(path, header):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream, delimiter=";", strict=True)
        if next(rows, []) != header.split(";"):
            raise ValueError(f"{path.name}. Проверь заголовок")
        for i, row in enumerate(rows, 2):
            if len(row) != len(header.split(";")) or any(
                not s or s.strip() != s or not s.isprintable() or s.startswith("=") or len(s)>100 for s in row
            ):
                raise ValueError(f"{path.name}, строка {i}. Проверь заполнение полей")
            for name, value in zip(header.split(";"), row):
                if value.casefold() in UNKNOWN:
                    raise ValueError(f"{path.name}, строка {i}. Уточни поле «{name}» вместо «{value}»")
            yield row


def compile_family(folder):
    parts, groups, docs, roles = {}, {}, {}, {}
    for key, name, fig, length, cut, port in load(folder/"parts.csv", PARTS):
        if key == "—" or key in parts or name not in ROLES or not re.fullmatch("[1-9][0-9]*", fig):
            raise ValueError(f"{key}. Повтор, неизвестная роль или неверный рисунок")
        if name == ROLES[0]:
            if (length, cut) != ("—", "—"):
                raise ValueError(f"{key}. Для узла укажи интерфейс")
        elif cut not in ("Есть", "Нет") or length == "—" or (cut == "Есть") != (port != "—"):
            raise ValueError(f"{key}. Проверь длину, вырез и интерфейс")
        parts[key] = (name, fig, length, cut, port)
    for code, sb, e3, pe, pos, name, part, qty in load(folder/"use.csv", USE):
        if code == "—" or name == "—":
            raise ValueError(f"use.csv, позиция {pos}. Укажи исполнение и наименование")
        for value, kind in zip((sb, e3, pe), ("СБ", "Э3", "ПЭ3")):
            stem = value[:-len(kind)].strip()
            if (not value.endswith(kind) or not stem or stem == "—" or stem.casefold() in UNKNOWN
                    or kind == "Э3" and value.endswith("ПЭ3")):
                raise ValueError(f"{code}, позиция {pos}. Проверь обозначение {kind} «{value}»")
        if docs.setdefault(code, (sb,e3,pe)) != (sb,e3,pe):
            raise ValueError(f"{code}. Противоречивый комплект КД")
        group = groups.setdefault(code, {})
        if not re.fullmatch("[1-9][0-9]*", pos) or pos in group or roles.setdefault(pos,name) != name:
            raise ValueError(f"{code}. Проверь позицию {pos}")
        if not re.fullmatch("0|[1-9][0-9]*", qty) or (qty=="0") != (part=="—"):
            raise ValueError(f"{code}. Проверь количество позиции {pos}")
        if name in ROLES:
            if part not in parts or parts[part][0]!=name or qty!="1":
                raise ValueError(f"{code}. Проверь составную часть «{name}»")
        elif part in parts:
            raise ValueError(f"{code}. Неверный тип составной части")
        group[pos] = (part, qty)
    if len(groups)<2 or any(list(roles.values()).count(role)!=1 for role in ROLES):
        raise ValueError("Нужны несколько исполнений и по одной позиции узла, корпуса и крышки")
    for code, group in groups.items():
        if group.keys()!=roles.keys():
            raise ValueError(f"{code}. Пропущены позиции {sorted(roles.keys()-group.keys())}")
        board, case, lid = [parts[group[next(p for p in roles if roles[p]==role)][0]] for role in ROLES]
        if case[2]!=lid[2]:
            raise ValueError(f"{code}. Различается L корпуса «{case[2]}» и крышки «{lid[2]}»")
        if [v for v in (case[4],lid[4]) if v!="—"] != ([] if board[4]=="—" else [board[4]]):
            raise ValueError(f"{code}. Вырез не соответствует интерфейсу узла «{board[4]}». "
                             f"Корпус «{case[4]}», крышка «{lid[4]}»")
    return parts, groups, docs, roles


def composition(groups, roles):
    for pos in sorted(roles, key=int):
        entries = [g[pos] for g in groups.values()]
        kind = "Переменные" if len(set(entries)) > 1 else "Постоянные"
        if all(qty == "0" for part, qty in entries):
            kind = "Не входит ни в одно"
        # Excel stores only 15 significant decimal digits in numeric cells.
        yield [int(pos) if len(pos) <= 15 else pos, roles[pos], kind,
               *[f"{part}\n{qty} шт." if qty != "0" else "Не входит" for part, qty in entries]]


SOURCES = (
    ("Схема", "parts", ("library", "value", "mpn", "lcsc", "footprint", "dnp", "on_board", "in_bom")),
    ("Плата", "footprints", ("value", "mpn", "lcsc", "footprint", "dnp", "in_bom", "board_only")),
    ("BOM", "bom_rows", ("value", "mpn", "lcsc", "footprint", "dnp")),
)
LABELS = dict(present="Наличие позиции", library="Символ", value="Номинал или функция",
              mpn="MPN", lcsc="LCSC", footprint="Посадочное место", dnp="DNP",
              on_board="На плате", in_bom="Включение в BOM", board_only="Только на плате")
FLAGS = {"dnp", "on_board", "in_bom"}


def unique_keys(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Повтор ключа «{key}»")
        result[key] = value
    return result


def read_audit(path):
    """Keep the scheme, PCB and BOM as distinct observations, including missing sources."""
    data = path.read_bytes()
    doc = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_keys)
    root = doc["sheets"][0]
    if not doc["parts"] or root["file"] != doc["schematic"]:
        raise ValueError("Проверь корневую схему")
    sources = {}
    for (name, key, fields), meta, count in zip(
            SOURCES, (root, doc["board"], doc["bom"]), ("parts", "footprints", "bom_refs")):
        records = doc[key]
        if not isinstance(records, dict) or (meta is None and records):
            raise ValueError(f"{name}. Проверь состав отчёта")
        if doc["summary"][count] != (len(records) if meta is not None else None):
            raise ValueError(f"{name}. Число позиций не совпадает со сводкой")
        sources[key] = records if meta is not None else None
        if meta is None:
            continue
        if not isinstance(meta["file"], str) or not meta["file"]:
            raise ValueError(f"{name}. Отсутствует имя файла")
        if key == "bom_rows":
            if not isinstance(meta["fitted"], bool):
                raise ValueError("Проверь режим BOM")
        elif not isinstance(meta["revision"], str):
            raise ValueError(f"{name}. Проверь поле ревизии")
        for ref, row in records.items():
            if not ref.strip() or not isinstance(row, dict):
                raise ValueError(f"{name}. Проверь позицию «{ref}»")
            for field in fields:
                if key == "bom_rows" and field not in row:
                    continue
                value = row[field]
                if field == "board_only":
                    valid = isinstance(value, bool)
                elif field in FLAGS:
                    valid = value in ("yes", "no", "?")
                else:
                    valid = isinstance(value, str)
                if not valid:
                    raise ValueError(f"{name}, {ref}. Проверь поле «{LABELS[field]}»")
    levels = Counter(issue["level"] for issue in doc["issues"])
    if (set(levels) - {"review", "conflict", "info"} or
            any(doc["summary"]["findings"][k] != levels[k] for k in ("review", "conflict", "info"))):
        raise ValueError("Замечания не совпадают со сводкой")

    def drawing(meta, key):
        if meta is None:
            return "Нет файла"
        return f"{meta['file']}\nРевизия {meta['revision'] or 'не задана'}\nПозиций {len(sources[key])}"

    bom = doc["bom"]
    mode = "К установке" if bom and bom["fitted"] else "Полный"
    info = [drawing(root, "parts"), drawing(doc["board"], "footprints"),
            f"{bom['file']}\n{mode}\nПозиций {len(sources['bom_rows'])}" if bom else "Нет файла",
            levels["conflict"], levels["review"], hashlib.sha256(data).hexdigest()]
    return sources, info, levels, bom["fitted"] if bom else None


def comparison(reports, nodes, modes):
    """Show explicit field differences without treating a missing file as an absent part."""
    from projectaudit import natural
    mixed_bom = len(set(modes.values())) > 1
    for name, key, fields in SOURCES:
        tables = {code: sources[key] for code, sources in reports.items()}
        refs = {ref for table in tables.values() if table for ref in table}
        for ref in sorted(refs, key=lambda r: (natural(r), r)):
            for field in ("present", *fields):
                values = []
                by_node = defaultdict(set)
                by_mode = defaultdict(set)
                partial = False
                for code, table in tables.items():
                    if table is None:
                        values.append("Нет файла")
                        partial = True
                        continue
                    # A filtered BOM can omit DNP. Compare presence only within each mode,
                    # while retaining evidence from two full BOMs in a mixed family.
                    mode = modes[code] if key == "bom_rows" and field == "present" else None
                    if field == "present":
                        value = "Есть" if ref in table else "Нет позиции"
                        if mode is not None and mixed_bom and ref not in table:
                            value = "Нет строки, разные режимы BOM"
                            partial = True
                    elif ref not in table:
                        values.append("Нет позиции")
                        partial = True
                        continue
                    else:
                        value = table[ref].get(field, "")
                        if field == "board_only":
                            value = "Да" if value else "Нет"
                        elif field in FLAGS:
                            value = {"yes": "Да", "no": "Нет"}.get(value, "")
                        if not value.strip() or value.strip().casefold() in UNKNOWN | {"—"}:
                            values.append("Не задано")
                            partial = True
                            continue
                    values.append(value)
                    by_node[nodes[code], mode].add(value)
                    by_mode[mode].add(value)
                if field == "lcsc" and not by_node:
                    continue
                different = any(len(seen) > 1 for seen in by_mode.values())
                result = "Различаются" if different else "Совпадают"
                if partial:
                    result = "Различия, неполно" if different else "Неполно"
                check = "\n".join(dict.fromkeys(node for (node, _), seen in by_node.items() if len(seen) > 1))
                yield [ref, name, LABELS[field], result, check, *values]


def export(folder, destination, audits=()):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    parts, groups, docs, roles = compile_family(folder)
    paths = {}
    for code, path in audits:
        if code not in groups or code in paths:
            raise ValueError(f"--audit «{code}». Неизвестное или повторное исполнение")
        paths[code] = Path(path)
    if paths and paths.keys() != groups.keys():
        raise ValueError("Нужен --audit для исполнений " + ", ".join(sorted(groups.keys()-paths.keys())))
    book = Workbook()
    book.remove(book.active)
    fonts = [Font(name="Liberation Sans", size=11, bold=h, color="FFFFFF" if h else "183449")
             for h in (False, True)]
    fills = [PatternFill("solid", fgColor=c) for c in ("FFFFFF", "E6F3F4", "125661", "FDE8C5")]
    align = Alignment(vertical="center", horizontal="center", wrap_text=True)

    def table(title, header, rows, widths, freeze="B2"):
        if len(header) > 16384:
            raise ValueError(f"{title}. Превышено число граф XLSX")
        sheet = book.create_sheet(title)
        sheet.append(header)
        for row in rows:
            if any(len(str(v)) > 32767 or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", str(v))
                   for v in row):
                raise ValueError(f"{title}. Недопустимая длина или символ для ячейки XLSX")
            sheet.append(row)
        for i,width in enumerate(widths,1):
            sheet.column_dimensions[get_column_letter(i)].width = width
        for i,row in enumerate(sheet.rows,1):
            lines = 1
            for cell, width in zip(row, widths):
                if isinstance(cell.value, str):
                    # Preserve external labels, even if they look like formulas or Excel errors.
                    cell.data_type = "s"
                    chars = max(1, int(width * 0.8))
                    lines = max(lines, sum(1 + len(line)//chars for line in cell.value.split("\n")))
                cell.font = fonts[i == 1]
                cell.fill = fills[2 if i == 1 else (i + 1) % 2]
                cell.alignment = align
            sheet.row_dimensions[i].height = min(409, max(42, lines * 17))
        sheet.freeze_panes = freeze
        sheet.auto_filter.ref = sheet.dimensions
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
        sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0
        sheet.print_title_rows = "1:1"
        sheet.oddFooter.center.text = "Рабочая сверка применяемости   /   &A   /   &P"
    table("Документы", ["Исполнение", "СБ", "Э3", "ПЭ3"],
          [[code,*values] for code,values in docs.items()], [30]*4)
    table("Состав", ["Поз.", "Наименование", "Данные", *groups],
          composition(groups, roles), [10,22,18]+[27]*len(groups))
    table("Параметры", PARTS.split(";"), [[key,*values] for key,values in parts.items()], [30,25,10,19,15,18])
    summary = Counter()
    if paths:
        reports, sources, modes = {}, [], {}
        pos = next(p for p, role in roles.items() if role == ROLES[0])
        nodes = {code: group[pos][0] for code, group in groups.items()}
        for code in groups:
            try:
                report, info, levels, fitted = read_audit(paths[code])
            except (KeyError, TypeError, IndexError, ValueError, RecursionError) as err:
                raise ValueError(f"{code}. Проверь отчёт projectaudit.py «{paths[code].name}» ({err})") from err
            reports[code] = report
            if fitted is not None:
                modes[code] = fitted
            sources.append([code, nodes[code], *info])
            summary.update(levels)
            summary["missing"] += sum(records is None for records in report.values())
        table("Источники", ["Исполнение", "Узел по СБ", "Схема", "Плата", "BOM",
                            "Расхождения", "Проверить", "SHA-256 отчёта"],
              sources, [25, 25, 27, 27, 25, 17, 15, 41])
        summary["mixed"] = len(set(modes.values())) > 1
        table("Сопоставление", ["Позиция", "Источник", "Поле", "Сравнение", "Сверить узел", *groups],
              comparison(reports, nodes, modes), [14, 14, 25, 19, 25] + [28]*len(groups), "F2")
        for row in book["Сопоставление"].iter_rows(min_row=2):
            if row[4].value:
                row[4].fill = fills[3]
                summary["node"] += 1
    with destination.open("xb") as stream:
        book.save(stream)
    if paths:
        return summary


def main(argv=None):
    cli=argparse.ArgumentParser(description="Сверка исполнений электронного блока с корпусом и крышкой")
    cli.add_argument("folder", type=Path)
    cli.add_argument("destination", type=Path)
    cli.add_argument("--audit", nargs=2, action="append", default=[], metavar=("ИСПОЛНЕНИЕ", "ОТЧЁТ"),
                     help="Повтори для каждого исполнения с его audit.json из projectaudit.py")
    cli.add_argument("--strict", action="store_true",
                     help="Код 1 также при замечаниях, неполном наборе файлов или различиях одного узла")
    args=cli.parse_args(argv)
    if args.strict and not args.audit:
        cli.error("--strict требует --audit")
    try:
        summary = export(args.folder, args.destination, args.audit)
    except (ValueError, OSError, csv.Error) as err:
        cli.error(str(err))
    if not args.audit:
        return 0
    print(f"Исполнений {len(args.audit)}. По отчётам групп расхождений {summary['conflict']}, "
          f"для проверки {summary['review']}. Файлов платы или BOM не передано {summary['missing']}. "
          f"Строк с различиями внутри одного обозначения узла {summary['node']}.")
    if summary["mixed"]:
        print("Использованы разные режимы BOM. Для сравнения отсутствующих позиций выбери один режим.")
    review = any(summary[k] for k in ("review", "missing", "node", "mixed"))
    return int(bool(summary["conflict"] or args.strict and review))


if __name__ == "__main__":
    raise SystemExit(main())
