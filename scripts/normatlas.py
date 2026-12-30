"""Локальный поиск по сериям ЕСКД, группам ОКС и собственному реестру навыка."""
import argparse
from collections import Counter
import csv
import json
import re
import sys

import atlasdata as data
from norms import norm


SCOPES = {
    "all": lambda r: True,
    "eskd": lambda r: r.series == "ЕСКД",
    "series": lambda r: bool(r.series),
    "schemes": lambda r: r.series == "ЕСКД" and r.name.split()[-1].startswith("2.7"),
    "ugo": lambda r: r.section == "УГО электротехники",
    "registry": lambda r: bool(r.basis),
    "oks": lambda r: bool(r.groups),
    "electronics": lambda r: any(k[:2] in ("29", "31") for k in r.groups),
}
STATES = {
    "active": data.CURRENT, "future": {data.EARLY}, "history": data.HISTORY,
    "unknown": {data.UNKNOWN, data.DISPUTED}, "all": data.STATES | {data.UNKNOWN, data.DISPUTED},
}
LEVELS = {
    "all": lambda r: True, "gap": lambda r: not r.basis, "registered": lambda r: bool(r.basis),
    "pdf": lambda r: r.basis == "Копия", "rules": lambda r: r.verified_text,
    "unread": lambda r: bool(r.basis) and not r.verified_text, "symbols": lambda r: bool(r.symbols),
    "no-official": lambda r: not r.official,
    "parallel": lambda r: bool(r.parallel),
}
GUIDE = ("Виды учёта пересекаются. Одна редакция может относиться к нескольким группам. "
         "Наличие карточек подтверждает разбор отдельных пунктов. "
         "Перед применением проверь область действия, редакцию и изменения по тексту.")
LABELS = {
    "total": "Редакции", "registered": "В реестре", "gap": "Вне реестра", "official": "Росстандарт",
    "pdf": "PDF с хешем", "reviewed": "С правилами", "rules": "Карточки", "drawn": "С УГО", "symbols": "Образцы",
}


def count(items):
    rows = list(items)
    known = sum(bool(x.basis) for x in rows)
    return dict(total=len(rows), registered=known, gap=len(rows)-known, official=sum(bool(x.official) for x in rows),
                pdf=sum(x.basis == "Копия" for x in rows), reviewed=sum(x.verified_text for x in rows),
                rules=sum(len(x.rules)+len(x.printed) for x in rows), drawn=sum(bool(x.symbols) for x in rows),
                symbols=sum(len(x.symbols) for x in rows))


def in_groups(item, codes):
    return not codes or any(k == code or k.startswith(code+".") for k in item.groups for code in codes)


def by_number(name, probe):
    # A complete number must not pull in a different part or a longer designation.
    # An explicit prefix is significant. A bare part number permits several families.
    full = norm(name)
    number = full.split()[-1]
    if " " in probe:
        return probe == full or probe == full.rsplit("-", 1)[0]
    return probe in (number, number.rsplit("-", 1)[0])


def select(atlas, *, scope="all", status="active", level="all", oks=(), standard="", query="", profiles=(),
           include_pnst=False):
    candidates = set()
    for key in profiles:
        if key not in atlas.routes:
            raise ValueError(f"Неизвестный профиль {key}. См. --profiles")
        candidates.update(n for step in atlas.routes[key] for n in step["editions"])
    for k in oks:
        if not data.NUMBER.fullmatch(k) or not any(code == k or code.startswith(k+".") for code in atlas.groups):
            raise ValueError(f"Группа ОКС {k} отсутствует в срезе. См. --groups")
    words, probe = norm(query).split(), norm(standard)
    def accept(x):
        if profiles and x.name not in candidates:
            return False
        if (not include_pnst and x.preliminary) or x.status not in STATES[status]:
            return False
        if not SCOPES[scope](x) or not LEVELS[level](x) or not in_groups(x, oks):
            return False
        if probe and not by_number(x.name, probe):
            return False
        if words:
            haystack = norm(x.name+" "+x.title)
            if not all(word in haystack for word in words):
                return False
        return True
    return sorted((x for x in atlas.entries.values() if accept(x)), key=lambda r: r.name)


def matrix(atlas, rows):
    unique = count(rows)
    def result():
        yield "Итого", "Без повторов", unique
        for key, title in (("eskd", "Название ЕСКД и номер серии 2"), ("series", "Все номера серии 2"),
                           ("schemes", "Схемы и УГО серии 2.7"), ("ugo", "Электротехнические УГО в реестре"),
                           ("electronics", "ОКС 29 и 31 вместе")):
            yield key, title, count(x for x in rows if SCOPES[key](x))
        for heading, title in (("29", "Электротехника"), ("31", "Электроника"), ("33", "Связь, аудио и видео")):
            yield heading, title, count(x for x in rows if in_groups(x, [heading]))
        buckets = {k: [] for k in atlas.groups}
        for entry in rows:
            for k in entry.groups:
                buckets[k].append(entry)
        for k, members in buckets.items():
            yield k, atlas.groups[k].title, count(members)
    return [dict(code=key, title=label, **totals) for key, label, totals in result() if totals["total"] or key == "Итого"]


def summary(metrics):
    return " · ".join(f"{label} {metrics[key]}" for key, label in LABELS.items())


def describe(x):
    parts = [x.name, x.status, x.effective, " ".join(x.groups), x.basis or "вне реестра"]
    if x.verified_text:
        parts.append(f"правил {len(x.rules) + len(x.printed)}")
    if x.symbols:
        parts.append(f"УГО {len(x.symbols)}")
    lines = [" · ".join(f for f in parts if f), "  "+x.title]
    if x.parallel:
        lines.append("  Тот же номер также отмечен действующим · " + ", ".join(x.parallel)
                     + ". Проверь основание выбора года и ограничения")
    if x.official:
        rf = x.official
        lines.append(f"  Росстандарт {rf['checked']} · {rf['url']}")
        for key, label in (("note", "Условия"), ("rf", "Указание по РФ"), ("replacement", "Заменяющий документ"),
                           ("supersedes", "Заменяемый документ"), ("partial", "Частично")):
            if rf.get(key, "-") != "-":
                lines.append(f"  {label} · {rf[key]}")
        if rf.get("amendments"):
            lines.append(f"  Сверь изменения и поправки · {len(rf['amendments'])}")
    if x.url:
        lines.append(f"  Институт стандартизации {x.source_date} · {x.url}")
        if x.detail.get("until"):
            lines.append("  Дата ограничения срока действия в карточке института · " + x.detail["until"])
        if x.detail.get("rf") and not x.official:
            lines.append(f"  Указание по РФ в карточке института · {x.detail['rf']} · {x.detail['until']}")
    return "\n".join(lines)


def route(atlas, keys, rows):
    pool = {x.name for x in rows}
    out = []
    for key in dict.fromkeys(keys):
        selected = []
        for item in atlas.routes[key]:
            keep = [n for n in item["editions"] if n in pool]
            if keep:
                outside = [n for n in item["editions"] if n not in pool]
                selected.append(dict(item, editions=keep, outside=outside))
        if selected:
            out.append(dict(atlas.topics[key], questions=selected))
    return out


def guidance(plans):
    lines = ["Инженерный отбор. Применимость установи по тексту конкретной редакции."]
    for plan in plans:
        lines.extend(["", plan["title"], plan["purpose"]])
        for step in plan["questions"]:
            lines.append("  " + step["topic"]+" · "+step["condition"])
            lines.append("    " + step["review"])
            lines.append("    " + " · ".join(step["editions"]))
            if step["outside"]:
                lines.append("    Часть оснований вне фильтра. Для всей подборки оставь --profile и --status all")
        lines.append("Смежные профили · " + ", ".join(plan["related"]))
    return "\n".join(lines)


def parser():
    cli = argparse.ArgumentParser(description=__doc__, epilog=GUIDE)
    cli.add_argument("query", nargs="?", default="", help="Все слова или фрагменты в обозначении и названии")
    cli.add_argument("--scope", choices=SCOPES, default="all", help="electronics объединяет ОКС 29 и 31")
    cli.add_argument("--profile", action="append", default=[], help="Подборка по изделию или задаче, можно повторить")
    cli.add_argument("--oks", action="append", default=[], help="Код из среза. Повтор флага объединяет группы")
    cli.add_argument("--status", choices=STATES, help="Обычно active. Для --standard по умолчанию all")
    cli.add_argument("--level", choices=LEVELS, default="all", help="gap вне реестра, unread в реестре без карточек правил")
    cli.add_argument("--standard", default="", help="Обозначение с префиксом или число с частью, с годом или без")
    cli.add_argument("--include-pnst", action="store_true", help="Добавить предварительные стандарты")
    cli.add_argument("--limit", type=int, default=20, help="Строк вывода. Ноль выводит все. Итоги всегда по всей выборке")
    cli.add_argument("--json", action="store_true")
    actions = cli.add_mutually_exclusive_group()
    actions.add_argument("--groups", action="store_true", help="Перечислить группы ОКС со всеми статусами без фильтров")
    actions.add_argument("--profiles", action="store_true", help="Показать доступные подборки")
    actions.add_argument("--matrix", action="store_true", help="Сводка по группам, соответствующим выборке")
    actions.add_argument("--audit", action="store_true", help="Проверить весь указатель и связность данных")
    return cli


def main(args=None):
    cli = parser()
    opt = cli.parse_args(args)
    if opt.limit < 0:
        cli.error("Лимит должен быть неотрицательным")
    if (opt.audit or opt.groups or opt.profiles) and (opt.scope != "all" or opt.oks or opt.profile or opt.level != "all" or opt.status
                                      or opt.standard or opt.query or opt.include_pnst):
        cli.error("Для проверки всех источников и списка групп фильтры не нужны")
    try:
        atlas = data.load()
        code = 0
        if opt.audit:
            obj = atlas.audit()
            if obj["conflicts"]:
                code = 1
            if not opt.json:
                print(f"Срез на {obj['date']} · групп ОКС {obj['groups']} · в ОКС {obj['oks']} · "
                      f"всего с серией 2 и реестром {obj['names']}")
                print(summary(count(atlas.entries.values())))
                print(f"Профили {obj['profiles']} · вопросы {obj['questions']} · обозначения {obj['selected']}")
                print("Статус не подтверждён ·", ", ".join(obj["unconfirmed"]) or "нет")
                print("Номера с несколькими действующими редакциями ·", obj["simultaneous"])
                print("Источники расходятся ·", ", ".join(obj["conflicts"]) or "нет")
        elif opt.profiles:
            obj = atlas.topics
            if not opt.json:
                for key, entry in obj.items():
                    print(f"{key} · {entry['title']} · {entry['purpose']}")
        elif opt.groups:
            obj = {k: vars(v) for k, v in atlas.groups.items()}
            if not opt.json:
                print("Все статусы, включая ПНСТ ·", atlas.snapshot["date"])
                for k, g in atlas.groups.items():
                    print(f"{k} · {g.count} · {g.title} · {g.url}")
        else:
            status = opt.status or ("all" if opt.standard else "active")
            rows = select(atlas, scope=opt.scope, status=status, level=opt.level, oks=opt.oks,
                          standard=opt.standard, query=opt.query, profiles=opt.profile, include_pnst=opt.include_pnst)
            obj = dict(date=atlas.snapshot["date"], status=status, include_pnst=opt.include_pnst,
                       summary=count(rows), states=dict(Counter(x.status for x in rows)), note=GUIDE)
            if not opt.json:
                print(f"Срез на {obj['date']} · статусы {status} · " + ("включая ПНСТ" if opt.include_pnst else "без ПНСТ"))
                print(summary(obj["summary"]))
            if opt.profile and rows and not opt.matrix:
                obj["profiles"] = route(atlas, opt.profile, rows)
                if not opt.json:
                    print(guidance(obj["profiles"]))
            if opt.matrix:
                table = obj["matrix"] = matrix(atlas, rows)
                if not opt.json:
                    print("Код\t"+"\t".join(LABELS.values())+"\tГруппа")
                    for r in table:
                        print("\t".join([r["code"]]+[str(r[k]) for k in LABELS]+[r["title"]]))
            else:
                shown = rows[:opt.limit or len(rows)]
                obj["results"] = [r.as_dict() for r in shown]
                if not opt.json:
                    for row in shown:
                        print(describe(row))
                    if len(shown) < len(rows):
                        print(f"Показано {len(shown)} из {len(rows)}. Для полного вывода укажи --limit 0")
            if not rows:
                code = 1
                if not opt.json:
                    print("Совпадений в этой выборке нет. Проверь фильтры, статус, часть, префикс и год.")
            if not opt.json:
                print(GUIDE)
        if opt.json:
            print(json.dumps(obj, ensure_ascii=False, indent=2))
        return code
    except (OSError, ValueError, KeyError, TypeError, csv.Error) as err:
        print(f"Ошибка чтения указателя · {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
