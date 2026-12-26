"""Select candidate references for a deliverable. This is a review queue, not approval."""
import argparse
from datetime import date
import json
from pathlib import Path
import re
import tempfile

import norms
import standardwatch

# Pinned editions used by the instructions. Never let a year sort select the rules.
COMMON = "Р2.102-2023 Р2.104-2023 2.111-2013 2.301-68 2.303-68 2.304-81 Р2.201-2023"
SCHEME = "2.701-2008 2.702-2011 2.710-81 2.721-74"
DRAW = "Р2.109-2023 2.302-68 2.305-2008 2.307-2011 Р2.316-2023"
TEXT = "Р2.105-2019 Р2.106-2019"
SERVICE = TEXT+" Р2.601-2019 Р2.610-2019"
PROFILES = {
    **{f"Э{i}": SCHEME for i in range(1,8)},
    "Э3": SCHEME+" 2.709-89 2.747-68 Р2.105-2019 Р2.316-2023",
    "Э4": SCHEME+" 2.709-89 2.414-75",
    "Э5": SCHEME+" 2.709-89",
    "ТЭ4": SCHEME+" "+TEXT+" 2.709-89",
    "ПЭ3": "2.701-2008 2.702-2011 2.710-81 "+TEXT,
    "СП": TEXT+" Р2.101-2023",
    "ТУ": TEXT+" 2.114-2016",
    "ПМ": TEXT+" 8.417-2024",
    "ПС": SERVICE, "РЭ":SERVICE,
    "ПП": DRAW+" 2.417-91", "СБ":DRAW+" Р2.106-2019",
    "ДЕТАЛЬ": DRAW, "МЧ":DRAW, "МЭ":DRAW+" 2.413-72", "ЖГУТ":DRAW+" 2.414-75",
    "ИСПОЛНЕНИЯ":"2.113-75 Р2.106-2019 Р2.201-2023",
    "ЭЛЕКТРОННЫЙ":"Р2.051-2023 Р2.058-2023 Р2.504-2021 2.511-2011 2.512-2011",
    "ИЗМЕНЕНИЯ":"Р2.503-2023 Р2.504-2021",
    "ГРАФИК":"8.417-2024", "ПЛАКАТ":"2.605-68",
}
ELEMENTS = {
    "R":"2.728-74","C":"2.728-74","L":"2.723-68","T":"2.723-68","TV":"2.723-68",
    "VD":"2.730-73","VT":"2.730-73","VS":"2.730-73","DA":"2.759-82 2.743-91","DD":"2.743-91",
    "K":"2.755-87 2.756-76","KH":"2.755-87 2.756-76","KT":"2.755-87 2.756-76",
    "KA":"2.755-87 2.756-76 2.767-89","HL":"2.730-73 2.732-68","HG":"2.764-86",
    "HA":"2.741-68","GB":"2.768-90","BQ":"2.736-68","DS":"2.765-87 2.743-91",
    "FU":"2.727-68","X":"2.755-87","XS":"2.755-87","XP":"2.755-87","XT":"2.755-87",
    **dict.fromkeys(("SA","SB","SF","S","Q","QF","QS","SL","SP","SQ","SR","SK"),"2.755-87"),
    **dict.fromkeys(("KK","KM","KV"),"2.755-87 2.756-76"),
    **dict.fromkeys(("RK","RP","RS","RU"),"2.728-74"),
    "TA":"2.723-68","M":"2.722-68",
}


def name(token):
    return "ГОСТ Р "+token[1:] if token.startswith("Р") else "ГОСТ "+token


def selection(profiles, refs=(), extra=()):
    docs,_=norms.database()
    selected={}
    def add(standard, reason):
        if standard not in docs:
            raise ValueError(f"{standard}. Нет точной редакции в реестре")
        choices=selected.setdefault(standard,[])
        if reason not in choices:
            choices.append(reason)
    profiles=[p.strip().upper() for p in profiles]
    if profiles:
        for value in COMMON.split():
            add(name(value),"Общее оформление и контроль")
    for profile in profiles:
        if profile not in PROFILES:
            raise ValueError("Неизвестный вид документа "+profile)
        for value in PROFILES[profile].split():
            add(name(value),profile)
        if profile=="ГРАФИК":
            add("Р 50-77-88","Рекомендации по диаграммам")
    if "Э3" in profiles:
        for ref in sorted(refs):
            part=re.fullmatch(r"([A-Z]+)[1-9]\d*(?:[.][1-9]\d*|[A-Z])?[*]?",ref)
            if not part:
                continue
            code=part[1]
            if code in ELEMENTS:
                for token in ELEMENTS[code].split():
                    add(name(token),"Проверить функцию "+code)
    for standard in extra:
        add(standard,"Дополнительно по заданию")
    if not selected:
        raise ValueError("Укажи виды документов или --standard")
    return selected


def _links(row, known):
    """First-order links from official metadata only, kept separate from applied editions."""
    card=row["card"]
    target={}
    for key in ("replacement","rf","partial","withdrawn"):
        text=card.get(key,"")
        for edition in standardwatch.EDITION.finditer(text):
            label=edition[0]
            other=known.get(label,{}).get("card",{})
            target[label]={key:other.get(key) for key in ("status","checked","effective","note","url")}
    if row.get("later") and row["later"] not in target:
        later=known.get(row["later"],{}).get("card",{})
        target[row["later"]]={k:later.get(k) for k in ("status","checked","effective","note","url")}
    for label,info in target.items():
        row=known.get(label,{})
        info["error"]=row.get("error")
        info["changes"]=row.get("changes",{})
        info["transition_due"]=row.get("transition_due",False)
    return target


def filter_report(report,selected,review_date=None):
    """Use a snapshot of reference data, without treating it as historical evidence."""
    index={r["name"]:r for r in report["standards"]}
    docs,_=norms.database()
    today=report["date"]
    day=review_date.isoformat() if review_date else today
    rows=[]
    for n,why in selected.items():
        row=index[n]
        card=row["card"]
        links=_links(row,index)
        required=[]
        status=card.get("status")
        if not card:
            required.append("Нет подтверждения статуса по собственной карточке")
        if row.get("error"):
            required.append("Сбой при сверке карточки")
        if row.get("empty") or row.get("search",{}).get("empty"):
            required.append("Проверь отсутствие результатов на портале. Статус документа по нему не определяется")
        if row.get("indirect"):
            required.append("Есть упоминание в другой карточке. Сверь область применения и документы о замене")
        if row["changes"]:
            required.append("Изменения относительно рецензированной копии не приняты автоматически")
        if card and (status not in ("Действует","Действует только в РФ") or not card.get("effective")):
            required.append("Проверь статус и дату введения")
        if card.get("effective","")>day:
            required.append("На дату контроля срок введения ещё не наступил")
        if card:
            age=(date.fromisoformat(today)-date.fromisoformat(card["checked"])).days
            if age<0 or age>=7:
                required.append("Обнови карточку или проверь датировку")
        if any(card.get(k,"-")!="-" for k in ("partial","withdrawn")):
            required.append("Сверь применяемые позиции с границами частичной замены или отмены")
        if row.get("later") and card.get("rf")==card.get("replacement")=="-":
            required.append("Проверь связь с "+row["later"]+" по тексту и приказу")
        if row.get("candidates") or row.get("search",{}).get("error"):
            required.append("Сверь возможные новые редакции")
        if row.get("transition_due"):
            required.append("Наступил срок введения. Перепроверь статус этой и связанной редакции")
        if any(s.endswith("ИУС не указан") for s in card.get("amendments",[])):
            required.append("Уточни запись об изменении без номера ИУС")
        last=row.get("search",{}).get("checked")
        if last and standardwatch._expired(last,date.fromisoformat(today)):
            required.append("Обнови поиск новых редакций по номеру без года")
        for label,detail in links.items():
            if not detail["checked"] or not detail["url"]:
                required.append("Нет подтверждённой связанной карточки "+label)
            elif (detail["error"] or detail["changes"] or detail["transition_due"] or
                  standardwatch._expired(detail["checked"],date.fromisoformat(today))):
                required.append("Повтори сверку связанной редакции "+label)
        for label in (card.get("replacement"),card.get("rf")):
            if label and label!="-" and (not links.get(label,{}).get("effective") or links[label]["effective"]<=day):
                required.append("Проверь переход на "+label)
        if review_date and day!=today:
            required.append("Состояние на выбранную дату требует отдельного подтверждения")
        rows.append(dict(row,reasons=why,title=docs[n]["Наименование"],linked=links,
                         attention=list(dict.fromkeys(required))))
    return dict(date=today,as_of=day,standards=rows,conflicts=report["conflicts"],
                summary=dict(selected=len(rows),attention=sum(bool(r['attention']) for r in rows),
                             search_missing=sum(not r.get("search",{}).get("checked") and
                                                not r.get("search",{}).get("empty") for r in rows),
                             search_empty=sum(bool(r.get("search",{}).get("empty")) for r in rows),
                             alerts=sum(bool(r['alerts']) for r in rows),
                             conflicts=len(report['conflicts'])))


def run(selected, store=None, refresh=False, review_date=None):
    # No project names, data, reference designators, paths or profiles sent over the network.
    cache=store or Path.home()/'.cache'/'eskd-schematics'/'rf'
    if set(selected)-norms.database()[0].keys():
        raise ValueError("Укажи только точные обозначения из каталога")
    # Parallel drafts must not overwrite one another's reports or lock the online cache.
    # The monitor writes state.json atomically. Read a complete snapshot once.
    with tempfile.TemporaryDirectory() as work:
        snapshot=Path(work)
        state=cache/"state.json"
        if state.exists():
            (snapshot/"state.json").write_bytes(state.read_bytes())
        report=standardwatch.run(snapshot,"local")
    requested=[]
    if refresh:
        known={row["name"]:row for row in report["standards"]}
        related={link for n in selected for link in _links(known[n],known) if link in known}
        related.update(link for n in selected for link in known[n].get("indirect",{}) if link in known)
        requested=list(selected)+sorted(related-set(selected))
        report=standardwatch.run(cache,"local",names=requested)
    result=filter_report(report,selected,review_date)
    result["refresh_requested"]=refresh
    result["requested_editions"]=requested
    return result


def line(text):
    return " ".join(str(text).replace("|"," / ").split())


def markdown(scope):
    parts=["# Основания для проверки по ЕСКД РФ","",
        f"Дата контроля {scope['as_of']} · отчёт {scope['date']}. Даты наблюдения приведены для каждой редакции.",
        "Это список для сверки. Применимость по ТЗ, полный текст, поправки и выбор редакции проверяются отдельно.",
        "Связанные редакции не выбираются автоматически. Досрочное применение требует обоснования.",""]
    if scope["summary"].get("search_missing"):
        parts.append(f'Нет данных о поиске по номеру без года для {scope["summary"]["search_missing"]} редакций. Повтори проверку с --refresh.')
    if scope["conflicts"]:
        parts+=["## Расхождения в инструкциях навыка",""]
        for issue in scope["conflicts"]:
            parts.append(f"- {issue['file']} · {issue['line']} · {line(issue['message'])}")
    for row in sorted(scope["standards"],key=lambda r:not r["attention"]):
        c=row["card"]
        parts+=["", "## "+row["name"],"",line(row["title"]),"",", ".join(row["reasons"])]
        if c:
            parts.extend(["", f"[Карточка Росстандарта]({c['url']}) · {c['status']} на {c['checked']}. Введение {c.get('effective') or 'не указано'}."])
        search=row.get("search",{})
        for name,source in row.get("indirect",{}).items():
            parts.append(f"- Косвенное свидетельство · [{line(name)}]({source['url']}) · на {source['checked']} "
                         f"в поле «Обозначение заменяемого(ых)» указано «{line(source['supersedes'])}». "
                         "Карточка относится к другому документу.")
        if search.get("checked"):
            parts.append("- Поиск по номеру без года · "+line(search["query"])+" · "+line(search["checked"]))
        if search.get("empty") and search.get("checked"):
            parts.append("- Предыдущие результаты поиска сохранены для повторной сверки.")
        if search.get("error"):
            parts.append("- Сбой поиска · "+line(search["error"]))
        for label,key in [("Примечание","note"),("В РФ","rf"),("Заменяющий","replacement"),
                          ("Частичная замена","partial"),("Отменён в части","withdrawn")]:
            value=c.get(key)
            if value and value!="-":
                parts.append("- "+label+" · "+line(value))
        for target,detail in row['linked'].items():
            if detail['url']:
                note=' · '+line(detail['note']) if detail['note'] and detail['note']!='-' else ''
                parts.append(f"- [{target}]({detail['url']}) · {detail['status']} на {detail['checked']} · введение {detail['effective'] or 'уточнить'}{note}")
        for msg in dict.fromkeys(row["attention"]+row["alerts"]):
            parts.append("- "+line(msg))
        for label in row.get("candidates",{}):
            parts.append("- Найдена редакция для разбора · "+line(label))
        if row["rules"]:
            parts.append("- Карточки правил · "+", ".join(row["rules"]))
        for url,label in c.get("sources",{}).items():
            parts.append(f"- [{line(label)}]({url})")
    return "\n".join(parts)+"\n"


def save(scope,folder):
    (folder/"NORM.md").write_text(markdown(scope),encoding="utf8")
    (folder/"NORM.json").write_text(json.dumps(scope,ensure_ascii=False,indent=2)+"\n",encoding="utf8")


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out",type=Path)
    cli.add_argument("profiles",nargs="*",help="Виды документов. "+", ".join(PROFILES))
    cli.add_argument("--standard",action="append",default=[])
    cli.add_argument("--store",type=Path)
    cli.add_argument("--refresh",action="store_true",help="Сверить выбранный список с Росстандартом")
    cli.add_argument("--at",type=date.fromisoformat,help="Дата контроля ГГГГ-ММ-ДД")
    args=cli.parse_args()
    try:
        if args.out.exists() or args.out.is_symlink():
            raise FileExistsError(args.out)
        scope=run(selection(args.profiles,extra=args.standard),args.store,args.refresh,args.at)
        with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
            stage=Path(tmp)/"scope"
            stage.mkdir()
            save(scope,stage)
            stage.rename(args.out)
        print(scope["summary"])
        return int(bool(scope["summary"]["attention"] or scope["conflicts"]))
    except (ValueError,TypeError,OSError,KeyError) as err:
        cli.error(str(err))


if __name__=="__main__":
    raise SystemExit(main())
