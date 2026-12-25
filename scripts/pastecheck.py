#!/usr/bin/env python3
"""Read-only KiCad Gerber X2 paste object attribution. No geometric inference."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import sys


def _counts():
    return dict(flashes=0, draws=0, regions=0)


def _attribute(raw):
    """Decode X2 escapes only after splitting fields. Never interpret Python escapes."""
    def decode(match):
        if not match[1]:
            raise ValueError("Некорректное экранирование X2")
        return chr(int(match[1][1:], 16))

    try:
        value = re.sub(r"\\(u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8})?", decode, raw)
    except (ValueError, OverflowError):
        return None
    if not value or value != value.strip() or not value.isprintable():
        return None
    return value


def _commands(text):
    """Treat extended commands and aperture macros as whole blocks."""
    i = 0
    while i < len(text):
        if text[i].isspace():
            i += 1
            continue
        extended = text[i] == "%"
        i += int(extended)
        j = text.find("%" if extended else "*", i)
        if j < 0:
            raise ValueError("Оборванная команда Gerber")
        value = text[i:j].strip()
        if extended:
            if not value.endswith("*"):
                raise ValueError("Оборванная расширенная команда")
            value = value[:-1]
        yield extended, value
        i = j + 1


def inspect_paste(path, dnp):
    """Return a JSON-safe attribution summary for one file and explicit DNP set."""
    if not isinstance(dnp, (set, frozenset)) or any(
        not isinstance(s, str) or not s or s.strip() != s or not s.isprintable() for s in dnp
    ):
        raise ValueError("Передай DNP как множество непустых позиционных обозначений")
    path = Path(path)
    data = path.read_bytes()
    warnings = []
    counts = defaultdict(_counts)
    layers, projects = [], []
    ref = pin_ref = None
    aperture_ids = set()
    aperture = None
    polarity_seen = False
    region = contour = None
    xy = (0, 0)
    ended = False
    seen = False

    def warn(msg):
        if msg not in warnings:
            warnings.append(msg)

    def record(owner, kind):
        if pin_ref and owner and owner != pin_ref:
            warn("Обозначения компонента TO.C и вывода TO.P расходятся")
        if kind != "regions" and aperture_ids and aperture not in aperture_ids:
            warn("Нет подходящей выбранной апертуры среди объявленных ADD")
        counts[owner][kind] += 1

    try:
        for extended, cmd in _commands(data.decode("utf-8-sig")):
            if ended:
                warn("После M02 обнаружены дополнительные данные")
                break
            if extended:
                if cmd.startswith("AM"):  # Macro primitives are not plotted D-codes.
                    continue
                field = cmd.partition(",")[0]
                if "*" in cmd:
                    warn("Не разобран составной блок атрибутов")
                    ref = pin_ref = None
                elif field == "TF.ProjectId":
                    fields = [_attribute(f) for f in cmd.split(",")[1:]]
                    if len(fields) != 3 or not all(fields):
                        warn("Уточни имя, идентификатор и ревизию TF.ProjectId")
                        fields = None
                    projects.append(fields)
                    if counts:
                        warn("Реквизиты проекта заданы после начала нанесения")
                elif field == "TF.FileFunction":
                    layers.append({"TF.FileFunction,Paste,Top": "F.Paste",
                                   "TF.FileFunction,Paste,Bot": "B.Paste"}.get(cmd))
                    if counts:
                        warn("Назначение слоя задано после начала нанесения")
                elif field in ("TD", "TD.C", "TO.C"):
                    if region is not None:
                        warn("Атрибут компонента меняется внутри региона")
                    ref = None
                    if field == "TD":
                        pin_ref = None
                    if field in ("TD", "TD.C") and cmd != field:
                        warn("Неоднозначный сброс атрибута компонента")
                    if field == "TO.C":
                        value = _attribute(cmd.partition(",")[2]) if cmd.count(",") == 1 else None
                        if not value:
                            warn("Пустое или неоднозначное обозначение TO.C")
                        else:
                            ref = value
                            seen = True
                elif field in ("TD.P", "TO.P"):
                    if region is not None:
                        warn("Атрибут вывода меняется внутри региона")
                    pin_ref = None
                    if field == "TO.P":
                        fields = cmd.split(",")[1:]
                        pin_ref = _attribute(fields[0]) if len(fields) in (2, 3) else None
                        if not pin_ref:
                            warn("Неполная или неоднозначная привязка вывода TO.P")
                    elif cmd != "TD.P":
                        warn("Неоднозначный сброс атрибута вывода")
                elif field == "TF.FilePolarity":
                    if polarity_seen or cmd != "TF.FilePolarity,Positive":
                        warn("Инверсная, повторная или неизвестная полярность файла")
                    polarity_seen = True
                elif cmd.startswith("AD"):
                    match = re.match(r"ADD(\d{2,9})(?=[^0-9])", cmd)
                    if not match or int(match[1]) < 10 or int(match[1]) in aperture_ids:
                        warn("Неоднозначное объявление апертуры ADD")
                    else:
                        aperture_ids.add(int(match[1]))
                elif cmd.startswith("FS") and not cmd.startswith("FSLA"):
                    warn("Для проверки контуров нужен абсолютный формат KiCad с подавлением ведущих нулей")
                elif cmd == "LPC":
                    warn("Есть вычитание объектов. Требуется просмотр итогового рисунка")
                elif cmd == "LPD" or cmd.startswith(("TF", "TA", "TO", "TD", "AD", "FS", "MO")):
                    pass
                else:
                    warn("Есть неподдерживаемые расширенные команды, например блоки или повторы")
                continue

            if cmd == "M02":
                ended = True
            elif re.match(r"G0?4\s*#@!", cmd):
                warn("Атрибуты внутри комментариев Gerber требуют отдельной сверки")
                ref = pin_ref = None
            elif cmd.startswith("G04") or cmd in ("G01", "G02", "G03", "G74", "G75"):
                continue
            elif cmd == "G36":
                if region is not None:
                    warn("Вложенный регион")
                region = (ref, False)
                contour = None
            elif cmd == "G37":
                if contour is not None and contour != xy:
                    warn("Незамкнутый контур региона")
                if region is None or not region[1]:
                    warn("Закрытие пустого или неоткрытого региона")
                else:
                    record(region[0], "regions")
                region = contour = None
            elif selection := re.fullmatch(r"(?:G54)?D0*([1-9]\d{1,8})", cmd):
                aperture = int(selection[1])
            else:
                op = re.fullmatch(r"(?:G0?[123])?(?:[XYIJ][+-]?\d+)*D0?([123])", cmd)
                if not op:
                    warn("Есть нераспознанные команды или координаты без явного кода операции")
                elif any(cmd.count(letter) > 1 for letter in "XYIJ"):
                    warn("Координата повторяется в одной команде")
                else:
                    # Only compare the raw end points of each KiCad contour.
                    # Retain modal coordinates for moves that omit one axis.
                    coords = {axis: int(n) for axis, n in re.findall(r"([XY])([+-]?\d+)", cmd)}
                    target = (coords.get("X", xy[0]), coords.get("Y", xy[1]))
                    if op[1] == "3":
                        if region is not None:
                            warn("Команда D03 внутри региона")
                        record(ref, "flashes")
                    elif op[1] == "1":
                        if region is None:
                            record(ref, "draws")
                        else:
                            if contour is None:
                                warn("У контура региона нет начальной команды D02")
                            region = (region[0], True)
                    elif region is not None:
                        if contour is not None and contour != xy:
                            warn("Незамкнутый контур региона")
                        contour = target
                    xy = target
    except UnicodeDecodeError:
        warn("Нужен текстовый Gerber в UTF-8 или ASCII")
    except ValueError as exc:
        warn(str(exc))

    if not ended:
        warn("Нет признака конца файла M02")
    if region is not None:
        warn("Не закрыт регион G36")
    layer = layers[0] if len(layers) == 1 else None
    if not layer:
        warn("Требуется единственный атрибут TF.FileFunction для Paste,Top или Paste,Bot")
    if not counts:
        warn("Нет команд нанесения пасты. Проверь сторону и полноту экспорта")
    if not seen:
        warn("Не найдены атрибуты компонентов TO.C")
    if None in counts:
        warn("Часть объектов не привязана к компонентам через TO.C")

    if len(projects) > 1:
        warn("Повтор атрибута TF.ProjectId")
    project_id = projects[0] if len(projects) == 1 else None
    dnp_folded = {r.casefold() for r in dnp}
    if any(r not in dnp and r and r.casefold() in dnp_folded for r in counts):
        warn("Регистр обозначения компонента отличается от списка DNP")

    totals = {k: sum(c[k] for c in counts.values()) for k in _counts()}
    unknown = counts.pop(None, _counts())
    by_ref = dict(sorted(counts.items()))
    hits = {key: val for key, val in by_ref.items() if key in dnp}
    return dict(file=path.name, sha256=hashlib.sha256(data).hexdigest(),
                layer=layer, project_id=project_id, complete=not warnings, warnings=warnings,
                by_ref=by_ref, dnp=sorted(dnp), dnp_hits=hits,
                **totals, **{"unattributed_" + k: v for k, v in unknown.items()},
                **{"dnp_" + k: sum(c[k] for c in hits.values()) for k in totals})


def main(argv=None):
    cli = argparse.ArgumentParser(description="Сверить команды Gerber X2 слоя пасты с позициями DNP")
    cli.add_argument("gerber", type=Path)
    cli.add_argument("--dnp", nargs="+", action="extend", default=[], metavar="REF",
                     help="Позиции через пробел или запятую. Указывай каждую отдельно")
    cli.add_argument("--json", type=Path, help="Сохранить отчёт в новом файле")
    cli.add_argument("--strict", action="store_true", help="Код 1 при совпадении DNP или неполном анализе")
    args = cli.parse_args(argv)
    try:
        refs = {_attribute(part.strip()) for item in args.dnp for part in item.split(",")}
        doc = inspect_paste(args.gerber, refs)
        if args.json:
            with args.json.open("x", encoding="utf-8") as out:
                json.dump(doc, out, ensure_ascii=False, indent=2)
                out.write("\n")
    except (OSError, ValueError) as exc:
        print(f"Проверка не завершена. {exc}", file=sys.stderr)
        return 2
    print(doc["file"], doc["layer"] or "слой не подтверждён",
          f'· D03 {doc["flashes"]} · D01 вне регионов {doc["draws"]} · регионов {doc["regions"]}')
    if not refs:
        print("Позиции DNP для сравнения не заданы")
    for ref, row in doc["dnp_hits"].items():
        print(f'DNP {ref} · D03 {row["flashes"]} · D01 {row["draws"]} · регионов {row["regions"]}')
    for warning in doc["warnings"]:
        print("Проверь.", warning, file=sys.stderr)
    return int(args.strict and (not refs or not doc["complete"] or bool(doc["dnp_hits"])))


if __name__ == "__main__":
    sys.exit(main())
