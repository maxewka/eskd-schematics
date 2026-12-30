"""Проверь происхождение УГО, роли и геометрию размеченных исходных SVG."""
import argparse
import csv
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import norms
import symbols
import ugo_shape

ROOT = Path(__file__).resolve().parents[1]
HEADER = ("symbol","basis","standard","cards","roles","connections","numbers")
BASES = ("обозначение","пример","построение","корпус","таблица")
NOTE = "Результат относится к библиотеке и выбранным проверкам. Применимость, паспорт и печатный лист сверь отдельно."


def read_links(path=None):
    rows = {}
    with (path or ROOT/"references/ugo-links.csv").open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if tuple(reader.fieldnames or ()) != HEADER:
            raise ValueError("Проверь заголовок таблицы УГО")
        for r in reader:
            if (None in r or any(not v or v.strip()!=v for v in r.values())
                    or r["symbol"] in rows or r["basis"] not in BASES):
                raise ValueError(f"Строка {reader.line_num}. Проверь поля и повтор ключа УГО")
            rows[r["symbol"]] = r
    return rows


def validate(key, row, library, cards):
    if key not in library or row["symbol"] != key:
        raise ValueError(f"{key}. Неизвестный ключ УГО")
    item = library[key]
    codes = row["cards"].split()
    if not codes or len(codes)!=len(set(codes)) or set(codes)-cards.keys():
        raise ValueError(f"{key}. Пропуск, повтор или неизвестный номер карточки")
    if row["standard"] != "ГОСТ "+item.standard or cards[codes[0]]["standard"] != row["standard"]:
        raise ValueError(f"{key}. Проверь основную редакцию и первую карточку")
    if ((row["basis"]=="корпус") != bool(item.package)
            or (row["basis"]=="таблица") != bool(item.port_side)
            or (row["basis"]=="пример" and cards[codes[0]]["kind"]!=">")):
        raise ValueError(f"{key}. Уточни тип примера или исполнения")
    if row["roles"].split() != list(item.leads):
        raise ValueError(f"{key}. Проверь состав и порядок ролей")
    joins = " ".join("+".join(v) for v in item.joins) or "-"
    if row["connections"]!=joins:
        raise ValueError(f"{key}. Изменены прямые соединения в исходном состоянии")
    numbers = {}
    for pair in ([] if row["numbers"]=="-" else row["numbers"].split()):
        role,eq,nums = pair.partition("=")
        if not eq or role in numbers:
            raise ValueError(f"{key}. Некорректная запись роли или номера")
        numbers[role] = nums.split("+")
    if numbers!=item.pin_numbers or (numbers and not item.source):
        raise ValueError(f"{key}. Сверь исполнение и номера физических выводов")
    return codes


def audit():
    docs,cards = norms.database()
    links = read_links()
    library = symbols.catalog()
    root = ROOT/"assets/symbols"
    manifest = json.loads((root/"manifest.json").read_text(encoding="utf-8"))
    expected = set(library)
    if (expected!=set(links) or expected!=set(manifest["symbols"]) or
            expected!={p.stem for p in (root/"svg").glob("*.svg")}):
        raise ValueError("Ключи библиотеки, списка оснований и каталога SVG расходятся")
    reviewed, count, rotations = set(), 0, 0
    for key,item in library.items():
        codes = validate(key, links[key], library, cards)
        reviewed.update(codes)
        count += len(codes)
        if manifest["symbols"][key] != json.loads(json.dumps(item.metadata())):
            raise ValueError(f"{key}. Описание УГО устарело")
        path = root/"svg"/(key+".svg")
        ugo_shape.inspect(path, library=library)
        if path.read_text(encoding="utf-8") != item.svg():
            raise ValueError(f"{key}. Пересобери исходный SVG")
        rotations += len(item.metadata()["angles_deg"])
    return dict(symbols=len(library), links=count, cards=len(reviewed),
                editions=sorted({cards[c]["standard"] for c in reviewed}),
                variants_with_rotations=rotations, note=NOTE)


def describe(key):
    docs,cards = norms.database()
    library, links = symbols.catalog(), read_links()
    if key not in links:
        raise ValueError(f"Неизвестный ключ {key}. Список есть в symbols.py list")
    row = links[key]
    ids = validate(key,row,library,cards)
    snapshot = norms.snapshot()
    return dict(key=key, basis=row["basis"], **library[key].metadata(),
                cards=[norms.payload(cards[code], docs, snapshot) for code in ids], note=NOTE)


# The same short string may name a function, a physical terminal or a role.
# A vendor's unconnected / do-not-connect instructions still take priority.
MARKS = {
    "NC": [("Цифровой элемент", "Свободный вывод без внутреннего соединения", "U-Free"),
           ("Аналоговый элемент", "Балансировка, коррекция нуля", "U-Offset"),
           ("Реле", "Роль размыкающего контакта в библиотеке. Надпись NC сверяй по паспорту", "U-Switch")],
    "EN": [("Управление", "Разрешение", "U-Enable"),
           ("Буфер", "Управление третьим состоянием. Сверь указатель инверсии", "U-EnableZ")],
    "0V": [("Цифровой элемент", "Допустимый вариант метки общего вывода", "U-GND"),
           ("Аналоговый элемент", "Общий вывод", "U-AnalogCommon")],
    "1": [("Инвертор или повторитель", "Сверь инверсию на выходе", "U-Repeat"),
          ("Логическое ИЛИ", "Один из вариантов обозначения функции", "U-LogicMark")],
    "I": [("Цифровой элемент", "Ввод информации", "U-I"),
          ("Релейная защита", "Ток. Проверь соседние символы, например I> у реле максимального тока", "U-RelayMax")],
    "G": [("Электрическая машина", "Генератор, обозначение внутри окружности", "U-MachineGeneric"),
          ("Устройство связи", "Электронный генератор, обозначение в квадрате", "U-LinkGenerator"),
          ("Квантовый генератор", "Признак генерации в поле лазера", "U-LaserGen"),
          ("Индикатор 7S", "Средний горизонтальный сегмент", "U-IndicatorSeven")],
    "C": [("Импульсно-кодовая модуляция", "Тактирование или хронирование", "U-PcmClock"),
          ("Тракт связи", "Вход несущей в примечании к модулятору", "U-LinkModulator"),
          ("Индикатор 7S", "Правый нижний сегмент", "U-IndicatorSeven"),
          ("Матричное знакоместо", "Столбцы изображения", "U-IndicatorRows")],
    "Z": [("Цифровой элемент", "Вариант для выхода с тремя состояниями при выводе с помощью ЭВМ",
           "U-ThreeState")],
}


def meanings(mark):
    docs,cards = norms.database()
    if mark not in MARKS:
        raise ValueError("Известные метки — "+", ".join(MARKS))
    return dict(mark=mark, variants=[
        dict(context=ctx, meaning=text, **{k:cards[code][k] for k in ("id","standard","clause","pages")})
        for ctx,text,code in MARKS[mark]], note=NOTE)


def human(data):
    if "key" in data:
        yield f"{data['title']}  ·  {data['key']}  ·  {data['basis']}"
        yield "Роли  " + ", ".join(data["pins_mm"])
        if data["direct_connections"]:
            yield "Исходное состояние  "+"  /  ".join(" ↔ ".join(j) for j in data["direct_connections"])
        if data["pin_numbers"]:
            yield "Контакты  "+", ".join(f"{r} = {', '.join(p)}" for r,p in data["pin_numbers"].items())
            yield "Цоколёвка  "+data["pin_source"]
        for c in data["cards"]:
            yield f"\n{c['standard']}, {c['clause']} · PDF {c['pages']} · {c['modality']} · {c['id']}"
            yield c["rule"] + " " + c["check"]
    elif "variants" in data:
        for v in data["variants"]:
            yield f"{v['context']}  ·  {v['meaning']}. {v['standard']}, {v['clause']} · PDF {v['pages']}"
        yield "Сверь роль вывода и указания изготовителя конкретного исполнения."
    elif "checked" in data:
        for r in data["checked"]:
            yield f"{r['ref']}  ·  {r['symbol']}  ·  {r['angle']}°  ·  "+", ".join(r["roles"])
        if data["outside_library"]:
            yield "Вне библиотечной проверки  "+", ".join(data["outside_library"])
        if data["needs_pin_map"]:
            yield "Нужна независимая карта номеров  "+", ".join(data["needs_pin_map"])
    else:
        yield (f"УГО {data['symbols']}  ·  связей с карточками {data['links']}  ·  "
               f"карточек {data['cards']}  ·  редакций {len(data['editions'])}")
    yield data["note"]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    choose = p.add_mutually_exclusive_group(required=True)
    choose.add_argument("--audit", action="store_true", help="Сверить список, источники и SVG библиотеки")
    choose.add_argument("--symbol", help="Ключ УГО из symbols.py list")
    choose.add_argument("--svg", type=Path, help="Редактируемый SVG из symbols.py --draft или Circuit")
    choose.add_argument("--mark", choices=MARKS, help="Смысл метки с учётом вида элемента")
    p.add_argument("--map", type=Path, help="Независимая карта контактов всех позиций на листе Circuit")
    p.add_argument("--json", action="store_true")
    args = p.parse_args()
    if args.map and not args.svg:
        p.error("--map применяется вместе с --svg")
    try:
        if args.audit:
            result = audit()
        elif args.svg:
            expected = ugo_shape.plan(args.map) if args.map else None
            result = dict(ugo_shape.inspect(args.svg,expected), note=NOTE)
        elif args.mark:
            result = meanings(args.mark)
        else:
            result = describe(args.symbol)
    except (ValueError, KeyError, TypeError, ET.ParseError, OSError, csv.Error, OverflowError) as err:
        if args.json:
            print(json.dumps({"error":str(err)},ensure_ascii=False))
        else:
            print(err, file=sys.stderr)
        return 1
    print(json.dumps(result,ensure_ascii=False,indent=2) if args.json else "\n".join(human(result)))
    return 0


if __name__=="__main__":
    sys.exit(main())
