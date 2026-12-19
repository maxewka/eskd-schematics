"""Look up kinds in ГОСТ 2.710-81, appendix 1. Never silently change CAD references."""
import argparse
import csv
from pathlib import Path
import re

DB = Path(__file__).resolve().parents[1]/"references/codes.csv"
FUNCTION = dict(zip("ABCDFGHIKMNPQRSTVWXYZ",[
    "вспомогательный","направление движения","счёт","дифференцирование","защита",
    "испытания","сигнализация","интегрирование","толкание","главный","измерение",
    "пропорциональный","состояние","возврат или сброс","запоминание или запись",
    "синхронизация или задержка","скорость","сложение","умножение","аналоговый","цифровой"]))
PATTERN = re.compile(r"([A-Z]+)([1-9][0-9]*)(?:[.]([1-9][0-9]*))?([A-Z]+[0-9]*)?([*]?)")


def catalog():
    with DB.open(encoding="utf-8-sig",newline="") as stream:
        return {r["Код"]:r["Вид"] for r in csv.DictReader(stream)}


def explain(ref, known):
    m = PATTERN.fullmatch(ref)
    if not m:
        return ["Вне простого формата. Проверь латиницу, регистр, номер и структуру обозначения."],False
    prefix,number,part,func,star = m.groups()
    notes = []
    ok = True
    if prefix == "PE":
        notes.append("PE запрещено как сочетание для прибора по примечанию к таблице 2. Проверь защитный проводник.")
        ok = False
    elif prefix in known:
        notes.append(f"{prefix}{number} — {known[prefix]}")
    elif prefix[0] in known:
        notes.append(f"{prefix[0]} — {known[prefix[0]]}. Уточнение {prefix} требует пояснения в КД")
        ok = False
    else:
        notes.append(f"Группа {prefix[0]} не найдена в таблице 1. Проверь функцию и таблицу соответствий")
        ok = False
    if part:
        notes.append(f"Часть {part} той же позиции")
    if func:
        if func not in FUNCTION:
            ok = False
        notes.append("Функция — "+FUNCTION.get(func,"проверь расшифровку в КД"))
    if star:
        notes.append("Есть знак подбора. Проверь пояснение и пределы по 2.702, п. 5.3.27")
    return notes,ok


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("terms",nargs="*",help="Коды, названия или позиции, например VT транзистор C4I DA1.2")
    cli.add_argument("--pe3",type=Path,help="Исходный CSV с одной позицией на строку")
    args = cli.parse_args()
    known = catalog()
    status = 0
    if args.pe3:
        with args.pe3.open(encoding="utf-8-sig",newline="") as f:
            for r in csv.DictReader(f):
                pos = r["Поз. обозначение"].strip()
                if not pos:
                    continue
                notes,ok = explain(pos,known)
                print(pos,*notes,sep=" · ")
                status |= int(not ok)
    for term in args.terms:
        if re.search("[0-9]",term):
            notes,ok = explain(term,known)
            print(term,*notes,sep=" · ")
            status |= int(not ok)
        else:
            needle = term.lower().replace("ё","е")
            matches = [(k,v) for k,v in known.items() if k.startswith(term.upper()) or needle in v.lower().replace("ё","е")]
            if not matches:
                print(f"{term} — проверь по приложению 1")
                status = 1
            for k,v in matches:
                print(k,v,sep=" · ")
    if not args.pe3 and not args.terms:
        cli.error("Укажи название, код, позицию или --pe3")
    raise SystemExit(status)
