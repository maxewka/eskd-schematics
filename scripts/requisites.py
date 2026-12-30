"""Проверка нормализованной выгрузки реквизитов одного ДЭ и сверка с основной надписью.

The JSON keys are an example exchange profile, not a prescribed serialization.
Only compare evidence provided by the caller. Never insert an approval, signature,
registration, decision or letter. Do not copy metadata values into diagnostics.
"""
import argparse
import csv
from datetime import datetime
import json
from pathlib import Path, PureWindowsPath
import re

import docset
import norms

# Cardinality within a group is relative to the presence of its parent.
# Canonical field names follow the corrected recommended descriptors.
STRING, DATE, COUNT, SIZE = "text", "date", "count", "size"
PERSON = {
    "person_name": ("1", STRING),
    "person_role": ("?", STRING),
    "person_department": ("?", STRING),
    "person_organization": ("?", STRING),
}
ORG = {
    "organization_name": ("1", STRING),
    "organization_code": ("?", STRING),
    "organization_full_name": ("?", STRING),
}
FILE = {k: ("?", STRING) for k in (
    "file_name", "file_format", "scale", "unit_of_measure", "projection_method",
    "sheet_size", "creating_system", "hash", "hash_alg")}
FILE.update(file_size=("?", SIZE), sheet_number=("?", COUNT))
SOURCE = {k: ("?", STRING) for k in ("doc_form", "doc_format", "doc_creating_system", "doc_location")}
SOURCE.update(doc_designator=("1", STRING), doc_version=("1", STRING))
FIELDS = {
    # Table 1, rows 1–16
    "designator": ("1", STRING, "Meta-ID"),
    "title": ("1", STRING, "Meta-Title"),
    "legal_owner": ("1", ORG, "Meta-Owner"),
    "author": ("?", PERSON, "Meta-Author"),
    "doc_description": ("*", STRING, "Meta-Describe"),
    "doc_type": ("*", STRING, "Meta-Type"),
    "language": ("+", STRING, "Meta-Language"),
    "version": ("?", {"version_id": ("1", STRING), "version_date": ("?", DATE)}, "Meta-Version"),
    "revision": ("?", {"revision_id": ("1", STRING), "revision_date": ("?", DATE)}, "Meta-Revision"),
    "directive_ref": ("?", STRING, "Meta-Directive"),
    "replaced_doc": ("*", STRING, "Meta-Replaced"),
    "source_doc": ("*", SOURCE, "Meta-Source"),
    "first_doc": ("?", {"doc_designator": ("1", STRING), "doc_title": ("?", STRING)}, "Meta-First"),
    "customer_code": ("?", STRING, "Meta-Customer"),
    "product_designator": ("*", STRING, "Meta-Product"),
    "doc_content": ("*", FILE, "Meta-Files"),
    # Table 2, rows 20–26, including the correction in ИУС 7-2024.
    "doc_handling": ("+", {
        "handling_type": ("1", STRING), "handling_person": ("?", PERSON),
        "person_signature_type": ("?", STRING), "person_signature": ("?", STRING),
        "handling_date": ("1", DATE)}, "Meta-Action"),
    "status": ("+", {"status_type": ("1", STRING), "status_date": ("1", DATE),
                     "status_doc": ("?", STRING)}, "Meta-State"),
    "applicability": ("*", {"appl_value": ("1", STRING), "appl_date": ("1", DATE),
                            "appl_doc": ("?", STRING)}, "Meta-Applies"),
    "litera": ("?", {"litera_value": ("1", STRING), "litera_date": ("1", DATE),
                     "litera_doc": ("1", STRING)}, "Meta-Letter"),
    "restriction": ("?", {"restriction_value": ("1", STRING), "restriction_date": ("1", DATE),
                          "restriction_doc": ("1", STRING)}, "Meta-Restrict"),
    "registration": ("+", {"reg_number": ("1", STRING), "reg_date": ("1", DATE),
                           "reg_organization": ("?", STRING)}, "Meta-Register"),
    "valid_with": ("*", {"doc_designator": ("1", STRING), "doc_end_date": ("?", DATE)}, "Meta-Notice"),
}
# The table applies to the actual milestone for this document. It is not a
# recipe for assigning a letter to every document in a product or every drawing.
STAGES = {
    "proposal": ("П", "St-Proposal"),
    "sketch": ("Э", "St-Sketch"),
    "technical": ("Т", "St-Technical"),
    "prototype": ("", "St-Blank"),
    "preliminary": ("О", "St-Preliminary"),
    "acceptance": ("О1", "St-Acceptance"),
    "repeat": (None, "St-Repeat"),
    "series": ("А", "St-Series"),
    "control": ("Б", "St-Control"),
    "single": ("И", "St-Single"),
}
DIGITS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
SCOPE = ("Рабочий профиль для одного электронного документа. Требуется сверка с ТЗ и стандартом "
         "организации. Подлинность, содержание, действительность решений и подписей не проверены.")


def unique(keys):
    data = {}
    for key, value in keys:
        if key in data:
            raise ValueError("Повтор поля JSON")
        data[key] = value
    return data


def load(path):
    def invalid(_):
        raise ValueError("Число вне формата JSON")
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique, parse_constant=invalid)


def _line(value):
    return isinstance(value, str) and value.isprintable() and value.strip() == value and bool(value)


def _date(value):
    if not _line(value):
        return False
    # The normalized file may contain the calendar date and, if needed, a time.
    parts = re.fullmatch(r"(\d{4}-\d\d-\d\d|\d\d\.\d\d\.\d{4})([T ]\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)?)?", value)
    if not parts:
        return False
    day, suffix = parts.groups()
    if "." in day:
        day = "-".join(reversed(day.split(".")))
    try:
        if suffix and re.search(r"[+-]\d\d:[6-9]\d$", suffix):
            return False
        datetime.fromisoformat(day + (suffix or "").replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def _read(group, name):
    return group.get(name) if isinstance(group, dict) else None


def _records(group):
    return group if isinstance(group, list) else []


def fields(obj, spec, add, path="document", parent=None):
    if not isinstance(obj, dict):
        add("profile", path, "Ожидается объект JSON в принятом профиле.", parent or "Meta-Types")
        return
    for extra in sorted(set(obj)-set(spec)):
        if extra == "role" and path == "document":
            add("profile", path+".role", "ИУС 7-2024 изменил строку 25. Проверь registration.", "Meta-Register")
        elif path == "document.restriction" and extra in {"litera_doc", "litera_value", "litera_date"}:
            add("profile", path+"."+extra, "ИУС 7-2024. В этой группе используются поля restriction_*.", "Meta-Restrict")
        else:
            add("review", path, "Есть поле вне словаря. Сопоставь его со стандартом организации.", "Meta-Extend")
    for key, props in spec.items():
        qty, rule, *source = props
        cite = source[0] if source else parent
        label = path+"."+key
        if key not in obj:
            if qty in ("1", "+"):
                add("missing", label, "Нет обязательного значения в этой группе.", cite)
            continue
        value = obj[key]
        many = qty in ("+", "*")
        if many and not isinstance(value, list):
            add("profile", label, "Для повторяемого реквизита нужен массив.", cite)
            continue
        if qty == "+" and not value:
            add("missing", label, "Нужна хотя бы одна запись.", cite)
        for i, v in enumerate(value if many else [value], 1):
            location = f"{label}[{i}]" if many else label
            if isinstance(rule, dict):
                if not v and key == "doc_content":
                    add("review", location, "Пустая запись сведений о содержательной части.", cite)
                fields(v, rule, add, location, cite)
            elif rule == STRING and not _line(v):
                add("profile", location, "Нужна непустая строка без крайних пробелов и управляющих символов.", cite)
            elif rule == DATE and not _date(v):
                add("profile", location, "Проверь календарную дату и время по формату выгрузки.", cite)
            elif rule in (SIZE, COUNT) and (type(v) is not int or v < int(rule == COUNT)):
                add("profile", location, "Проверь целое число байтов или положительное количество листов.", cite)


def _letter(value):
    return value.translate(DIGITS) if isinstance(value, str) else None


def _valid(value):
    return bool(value and re.fullmatch(r"П|Э|Т|О(?:[1-9][0-9]*)?|А|Б|И", value))


def check_stage(doc, context, add):
    stage, customer = context.get("stage"), context.get("customer")
    if customer is not None and customer not in ("general", "state", "defence"):
        add("profile", "customer", "Уточни тип заказчика.", "St-Proposal")
    if not isinstance(stage, str) or stage not in STAGES:
        add("review" if stage is None else "profile", "stage",
            "Нет распознанного этапа для сопоставления литеры.", "St-Letter")
        target, cite = None, "St-Letter"
    else:
        target, cite = STAGES[stage]
        if stage == "control" and customer != "defence":
            add("review" if customer is None else "conflict", "stage",
                "Строка для головной серии связана с заказом Министерства обороны.", cite)
        if stage == "proposal" and customer == "defence":
            add("conflict", "stage", "Сноска 1 к таблице исключает эту стадию при таком заказе.", cite)
        elif stage == "proposal" and customer is None:
            add("review", "customer", "Уточни применимость сноски 1 к техническому предложению.", cite)
    provided = context.get("title_block")
    if provided is not None and not isinstance(provided, dict):
        add("profile", "title_block", "Нужен объект с номерами граф.", "F-Cell")
        provided = None
    if isinstance(provided, dict):
        if set(provided)-{"field2", "field4", "field35"}:
            add("review", "title_block", "Вне проверяемых граф есть другие данные.", "F-Cell")
        for key, ref, expected in (("field2", "Meta-ID", doc.get("designator")),
                                   ("field35", "F-EVersion", _read(doc.get("version"), "version_id"))):
            if not _line(provided.get(key)):
                add("missing", "title_block."+key, "Нужно значение графы электронной основной надписи.", ref)
            elif expected is None:
                add("review", "title_block."+key, "Нет значения в выгрузке для сравнения с графой.", ref)
            elif provided[key] != expected:
                add("conflict", "title_block."+key, "Значение графы расходится с реквизитом.", ref)
        if "field4" not in provided:
            add("review", "title_block.field4", "Данные о графе не переданы. Для пустой графы передай пустую строку.", "F-Letter")
        elif not isinstance(provided["field4"], str):
            add("profile", "title_block.field4", "Нужна строка, допустима пустая.", "F-Letter")
    meta = _letter(_read(doc.get("litera"), "litera_value"))
    cell = _letter(_read(provided, "field4"))
    for source, value in (("document.litera.litera_value", meta), ("title_block.field4", cell)):
        if value is None or value == "":
            continue
        if not _valid(value):
            add("conflict", source, "Проверь кириллическую литеру и числовой индекс. Ревизии платы здесь нет.", "St-Letter")
        elif isinstance(stage, str) and stage in STAGES:
            consistent = (bool(re.fullmatch(r"О(?:[2-9]|[1-9][0-9]+)", value)) if stage == "repeat" else value == target)
            if not consistent:
                reason = "На этапе первой КД опытного образца литеру ещё не присваивают." if target == "" else "Литера расходится с заявленным этапом корректировки или разработки КД."
                add("conflict", source, reason, cite)
    if cell and meta and cell != meta:
        add("conflict", "title_block.field4", "Графа 4 расходится с реквизитной частью.", "F-Letter")
    elif cell and not meta:
        add("review", "document.litera", "Графа заполнена. Найди основание в реквизитной части или системе учёта.", "Meta-Letter")
    if customer in ("state", "defence"):
        add("review", "customer", "Сверь согласованный перечень КД, решение заказчика, графы 4 и 28 и приложение Г.", "F-Decision")
    if not cell and not meta and isinstance(stage, str) and stage in STAGES and stage != "prototype":
        add("review", "document.litera", "Проверь решение о присвоении и применимость допуска к составу рабочей КД.", "F-LetterOption")
    return cite


def check_files(doc, root, add):
    """Match only named files confined to the declared delivery directory."""
    if root is None:
        return 0
    base = Path(root).resolve(strict=True)
    if not base.is_dir():
        raise ValueError("Для сверки файлов нужен каталог поставки")
    count = 0
    seen = set()
    for i, record in enumerate(_records(doc.get("doc_content")), 1):
        field = f"document.doc_content[{i}]"
        name = _read(record, "file_name")
        if not _line(name):
            add("review", field, "Нельзя сверить файл без его относительного имени.", "Meta-Files")
            continue
        if (PureWindowsPath(name).drive or "\\" in name or name.startswith("/") or
                any(chunk in ("", ".", "..") for chunk in name.split("/"))):
            add("profile", field+".file_name", "Нужен относительный путь в каталоге поставки.", "Meta-Files")
            continue
        try:
            candidate = (base/name).resolve(strict=True)
            if not candidate.is_relative_to(base) or not candidate.is_file():
                raise ValueError
            size = candidate.stat().st_size
        except (ValueError, RuntimeError, OSError):
            add("conflict", field+".file_name", "Не найден обычный файл в границах поставки.", "Meta-Files")
            continue
        if candidate in seen:
            add("review", field+".file_name", "Файл указан повторно.", "Meta-Files")
        seen.add(candidate)
        if not size:
            add("review", field+".file_name", "Файл пуст.", "Meta-Files")
        if "file_size" in record and size != record["file_size"]:
            add("conflict", field+".file_size", "Количество байтов расходится с фактическим.", "Meta-Files")
        count += 1
    if not count:
        add("review", "document.doc_content", "Нет доступных файлов для запрошенной сверки.", "Meta-Files")
    return count


def check(data, *, root=None, plan=None, title=None):
    if not isinstance(data, dict) or not isinstance(data.get("document"), dict):
        raise ValueError("Нужен объект с полем document")
    if set(data)-{"document", "title_block", "stage", "customer"}:
        raise ValueError("Проверь поля верхнего уровня по примеру")
    doc = data["document"]
    cards = norms.database()[1]
    issues = []
    cited = {"Meta-Notes", "Meta-Extend", "Meta-Register", "Meta-Restrict", "F-Registration"}
    def add(code, field, reason, rule):
        issues.append(dict(category=code, field=field, problem=reason, rule=rule))
        cited.add(rule)
    fields(doc, FIELDS, add)
    cited.add(check_stage(doc, data, add))
    files = check_files(doc, root, add)
    version = _read(doc.get("version"), "version_id")
    if plan is not None:
        numbers = {v[0] for k, v in docset.load(plan, False).items() if k[3] == doc.get("designator")}
        if not numbers:
            add("conflict", "plan", "Обозначения нет в переданном плане.", "Meta-ID")
        elif len(numbers) > 1:
            add("review", "plan", "В плане есть разные версии. Выбери одно исполнение.", "Meta-Version")
        elif not _line(version) or version not in numbers:
            add("conflict", "plan", "Версия в плане не подтверждается данными документа.", "Meta-Version")
    if title is not None:
        from issueframe import read
        printed = read(title)
        for key, value, cite in (("code", doc.get("designator"), "Meta-ID"),
                                 ("version", version, "F-EVersion")):
            if not printed[key] or printed[key] != value:
                add("conflict", "title."+key, "Расхождение с заданием на вывод Э3.", cite)
        if printed["organization"] and printed["organization"] not in (
                _read(doc.get("legal_owner"), "organization_name"),
                _read(doc.get("legal_owner"), "organization_code"),
                _read(doc.get("legal_owner"), "organization_full_name")):
            add("review", "title.organization", "Сопоставь подпись организации на листе с реквизитом.", "Meta-Owner")
    citations = {}
    for key in sorted(cited):
        row = cards[key]
        citations[key] = {"edition":row["standard"], "clause":row["clause"],
                          "pdf_pages":[int(n) for n in row["pages"].split()]}
    return dict(scope=SCOPE, groups=len(set(doc) & set(FIELDS)), checked_files=files,
                plan_checked=plan is not None, title_checked=title is not None,
                issues=issues, citations=citations)


def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__.splitlines()[0])
    cli.add_argument("input",type=Path)
    cli.add_argument("--root",type=Path,help="Корень поставки для сверки имён и размеров файлов")
    cli.add_argument("--plan",type=Path,help="План CSV от docset для сверки обозначения и версии")
    cli.add_argument("--title",type=Path,help="Задание на основную надпись Э3 от issue")
    cli.add_argument("--json",action="store_true")
    args=cli.parse_args(argv)
    try:
        result=check(load(args.input), root=args.root, plan=args.plan, title=args.title)
    except (ValueError, KeyError, OSError, csv.Error, RuntimeError) as err:
        cli.error(str(err))
    if args.json:
        print(json.dumps(result,ensure_ascii=False,indent=2))
    else:
        print(result["scope"])
        print("Групп",result["groups"],"· Файлов",result["checked_files"],"· Замечаний",len(result["issues"]))
        for issue in result["issues"]:
            rule=result["citations"][issue["rule"]]
            print(issue["field"],issue["problem"],rule["edition"],rule["clause"],sep=" · ")
    return int(bool(result["issues"]))


if __name__=="__main__":
    raise SystemExit(main())
