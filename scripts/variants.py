"""Working applicability matrix for a family of electronic enclosures, not a released specification."""
import argparse
import csv
from pathlib import Path
import re

PARTS = "Обозначение;Наименование;Рис.;L, мм;Вырез А;Интерфейс"
USE = "Исполнение;СБ;Э3;ПЭ3;Поз.;Наименование;Компонент;Кол."
ROLES = ("Узел печатный", "Корпус", "Крышка")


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
            yield row


def compile_family(folder):
    parts, groups, docs, roles = {}, {}, {}, {}
    for key, name, fig, length, cut, port in load(folder/"parts.csv", PARTS):
        if key in parts or name not in ROLES or not re.fullmatch("[1-9][0-9]*", fig):
            raise ValueError(f"{key}. Повтор, неизвестная роль или неверный рисунок")
        if name == ROLES[0]:
            if (length, cut) != ("—", "—"):
                raise ValueError(f"{key}. Для узла укажи интерфейс")
        elif cut not in ("Есть", "Нет") or length == "—" or (cut == "Есть") != (port != "—"):
            raise ValueError(f"{key}. Проверь длину, вырез и интерфейс")
        parts[key] = (name, fig, length, cut, port)
    for code, sb, e3, pe, pos, name, part, qty in load(folder/"use.csv", USE):
        if not all(v.endswith(k) and v != k for v,k in zip((sb,e3,pe), ("СБ","Э3","ПЭ3"))):
            raise ValueError(f"{code}. Проверь коды КД")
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
            raise ValueError(f"{code}. Различается L корпуса и крышки")
        if [v for v in (case[4],lid[4]) if v!="—"] != ([] if board[4]=="—" else [board[4]]):
            raise ValueError(f"{code}. Вырез не соответствует интерфейсу узла")
    return parts, groups, docs, roles


def export(folder, destination):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    parts, groups, docs, roles = compile_family(folder)
    book = Workbook()
    book.remove(book.active)

    def table(title, header, rows, widths):
        sheet = book.create_sheet(title)
        sheet.append(header)
        for row in rows:
            sheet.append(row)
        for i,width in enumerate(widths,1):
            sheet.column_dimensions[get_column_letter(i)].width = width
        for i,row in enumerate(sheet.rows,1):
            sheet.row_dimensions[i].height = 42
            for cell in row:
                cell.font = Font(name="Liberation Sans",size=11,bold=i==1,color="FFFFFF" if i==1 else "183449")
                cell.fill = PatternFill("solid",fgColor="125661" if i==1 else ("E6F3F4" if i%2==0 else "FFFFFF"))
                cell.alignment = Alignment(vertical="center", horizontal="center",wrap_text=True)
        sheet.freeze_panes = "B2"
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
          [[int(pos), roles[pos], "Постоянные" if len({g[pos] for g in groups.values()})==1 else "Переменные",
            *[f"{g[pos][0]}\n{g[pos][1]} шт." if g[pos][1]!="0" else "Не входит" for g in groups.values()]]
           for pos in sorted(roles,key=int)], [8,22,18]+[27]*len(groups))
    table("Параметры", PARTS.split(";"), [[key,*values] for key,values in parts.items()], [30,25,10,19,15,18])
    with destination.open("xb") as stream:
        book.save(stream)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description="Сверка исполнений электронного блока с корпусом и крышкой")
    cli.add_argument("folder", type=Path)
    cli.add_argument("destination", type=Path)
    args=cli.parse_args()
    try:
        export(args.folder, args.destination)
    except (ValueError, OSError, csv.Error) as err:
        cli.error(str(err))
