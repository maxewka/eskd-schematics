"""Select candidate references for a deliverable. This is a review queue, not approval."""
import argparse
from datetime import date
import json
from pathlib import Path
import re
import tempfile

import norms
import printed
import standardwatch

# Pinned editions used by the instructions. Never let a year sort select the rules.
COMMON = "Р2.102-2023 Р2.104-2023 2.111-2013 2.301-68 2.303-68 2.304-81 Р2.201-2023"
SCHEME = "2.701-2008 2.702-2011 2.710-81 2.721-74"
DRAW = "Р2.109-2023 2.302-68 2.305-2008 2.307-2011 Р2.316-2023"
TEXT = "Р2.105-2019 Р2.106-2019"
SERVICE = TEXT+" Р2.601-2019 Р2.610-2019"
CABLING = DRAW+" "+TEXT+" "+SCHEME+" 2.709-89 2.755-87 2.413-72 2.414-75"
PROFILES = {
    **{f"Э{i}": SCHEME for i in range(1,8)},
    "Э3": SCHEME+" 2.709-89 2.747-68 Р2.105-2019 Р2.316-2023",
    "Э4": SCHEME+" 2.709-89 2.755-87 2.414-75",
    "Э5": SCHEME+" 2.709-89 2.755-87",
    "Э6": SCHEME+" 2.709-89 2.755-87",
    "Э7": SCHEME+" 2.755-87",
    "ТЭ4": SCHEME+" "+TEXT+" 2.709-89",
    "ПЭ3": "2.701-2008 2.702-2011 2.710-81 "+TEXT,
    "СП": TEXT+" Р2.101-2023", "ПЗ": TEXT,
    "ТУ": TEXT+" 2.114-2016 8.417-2024",
    "ПМ": TEXT+" 8.417-2024",
    "ПС": SERVICE, "РЭ":SERVICE, "ИМ":SERVICE, "ВЭ":SERVICE+" Р2.102-2023", "ИС":SERVICE,
    "ПП": DRAW+" 2.417-91 2.123-93", "СБ":DRAW+" Р2.106-2019",
    "ПЕЧАТНЫЙ УЗЕЛ": DRAW+" "+TEXT+" 2.413-72 29137-91",
    "ВО": DRAW, "ГЧ": DRAW, "ТТ": "Р2.316-2023 Р2.105-2019",
    "ПОКУПНЫЕ": "2.124-2014", "РЕМОНТ": TEXT+" 2.602-2013",
    "ДЕТАЛЬ": DRAW, "МЧ":DRAW+" "+TEXT,
    **dict.fromkeys(("ЖГУТ","КАБЕЛЬ","ПРОВОД","МЭ"), CABLING),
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
    **dict.fromkeys(("P","PA","PC","PF","PI","PK","PR","PS","PT","PV","PW"),"2.729-68"),
    **dict.fromkeys(("BA","BF","BM"),"2.741-68"),
    **dict.fromkeys(("WE","WK","WS","WT","WU"),"2.734-68"),
    "LL":"2.723-68","FV":"2.727-68","VL":"2.731-81","EL":"2.732-68","EK":"2.745-68",
    "XW":"2.755-87","XA":"2.726-68 2.755-87","WA":"2.735-68","BB":"2.736-68",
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
    if "СП" in profiles and "ЭЛЕКТРОННЫЙ" in profiles:
        add("ГОСТ 2.055-2014","Проверить вид электронной спецификации")
        add("ГОСТ Р 2.053-2023","Сверить с электронной структурой изделия")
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


def _relations(known):
    """Keep both ends of a live transition, even when only the old card names the new one."""
    links={n:{} for n in known}
    live=("Принят","Действует","Действует только в РФ")
    reverse={"replacement":"from_replacement","rf":"from_rf","later":"earlier"}
    previous=[]
    def add(source,target,via):
        origins=links[source].setdefault(target,[])
        if via not in origins:
            origins.append(via)
    for source,row in known.items():
        card=row["card"]
        for field in ("replacement","rf","partial","withdrawn","later","supersedes"):
            text=(row.get("later") or "") if field=="later" else card.get(field,"")
            delta=(row.get("changes") or {}).get(field)
            if delta and delta[0] and field in ("replacement","rf","partial","withdrawn"):
                for edition in standardwatch.EDITION.finditer(standardwatch.normalized(delta[0])):
                    if edition[0] in known and edition[0]!=source:
                        previous.append((source,edition[0],field))
            for edition in standardwatch.EDITION.finditer(standardwatch.normalized(text)):
                target=edition[0]
                if target==source:
                    continue
                other=known.get(target,{}).get("card",{})
                changed=row.get("changes") or known.get(target,{}).get("changes")
                # Do not request the entire history of superseded standards.
                if field=="supersedes" and (target not in known or
                      (not changed and card.get("status")!="Принят" and other.get("status") not in live)):
                    continue
                add(source,target,field)
                if field in reverse and target in known and (
                        changed or card.get("status") in live or other.get("status")=="Принят"):
                    add(target,source,reverse[field])
                if field=="supersedes" and other:
                    add(target,source,"from_supersedes")
    # A removed or redirected pointer is evidence of a change, not a current link.
    for source,target,field in previous:
        if field not in links[source].get(target,[]):
            add(source,target,"previous")
            if field in reverse:
                add(target,source,"previous")
    return links


def _links(row, known, relations=None):
    """First-order links only. Keep the evidence for each edition separate."""
    if relations is None:
        relations=_relations(known)
    target={n:{"via":via} for n,via in relations[row["name"]].items()}
    for label,info in target.items():
        other=known.get(label,{})
        linked=other.get("card",{})
        info.update({k:linked.get(k) for k in ("status","checked","effective","note","url","rf",
                                               "replacement","supersedes","partial","withdrawn","sources")})
        info.update(error=other.get("error"),empty=other.get("empty"),
                    future=other.get("future"),matched=other.get("matched",False),
                    changes=other.get("changes",{}),transition_due=other.get("transition_due",False),
                    search=other.get("search",{}),candidates=other.get("candidates",{}))
    return target


def _search_review(search, today):
    """A recent card and a search for other editions are independent observations."""
    if search.get("error"):
        yield "Сбой поиска новых редакций по номеру без года"
    if search.get("empty"):
        yield "По номеру без года найдено 0 результатов · "+search["empty"]
    elif not search.get("checked") and not search.get("error"):
        yield "Нет наблюдения по номеру без года"
    if search.get("listed") is False:
        yield "В сохранённой выдаче по номеру нет этой редакции"
    if search.get("url_match") is False:
        yield "Адрес в выдаче по номеру не совпадает с адресом карточки"
    if search.get("future"):
        yield "Дата поиска по номеру без года в будущем"
    if search.get("header_checked") is False:
        yield "Повтори поиск. Нет подтверждения формы запроса и всех счётчиков"
    if search.get("checked") and standardwatch._expired(search["checked"],today):
        yield "Обнови поиск новых редакций по номеру без года"


def filter_report(report,selected,review_date=None):
    """Use a snapshot of reference data, without treating it as historical evidence."""
    index={r["name"]:r for r in report["standards"]}
    relations=_relations(index)
    predecessors=standardwatch.predecessor_mentions(index.values())
    docs,_=norms.database()
    scans=printed.sources()
    today=report["date"]
    observed=date.fromisoformat(today)
    day=review_date.isoformat() if review_date else today
    rows=[]
    for n,why in selected.items():
        row=index[n]
        card=row["card"]
        links=_links(row,index,relations)
        required=[]
        status=card.get("status")
        indexed=bool(docs[n]["Копия PDF"])
        paper=None
        if n in scans:
            evidence=scans[n]
            paper=dict(source=evidence["source"],reviewed=evidence["reviewed"],note=evidence["note"],
                       print_pages=sorted(map(int,evidence["pages"])))
        if not indexed:
            required.append("В реестре нет полной копии текста PDF. Сверены только отдельные печатные страницы"
                            if paper else "В реестре нет копии текста. Сверь пункт, исключения и поправки по первоисточнику")
        if not card:
            required.append("Нет подтверждения статуса по собственной карточке")
        if row.get("error"):
            required.append("Сбой при сверке карточки")
        if row.get("future"):
            required.append("Дата сверки карточки в будущем. Проверь календарь и источник")
        if row.get("empty"):
            required.append("По точному обозначению найдено 0 результатов · "+row["empty"])
        if row.get("indirect"):
            required.append("Есть упоминание в другой карточке. Сверь область применения и документы о замене")
        if row["changes"]:
            required.append("Изменения относительно рецензированной копии не приняты автоматически")
        if card and (status not in ("Действует","Действует только в РФ") or not card.get("effective")):
            required.append("Проверь статус и дату введения")
        if card.get("effective","")>day:
            required.append("На дату контроля срок введения ещё не наступил")
        if card and standardwatch._expired(card.get("checked"),observed):
            required.append("Обнови карточку или проверь датировку")
        if card.get("note","-")!="-" and status!="Принят":
            required.append("Сверь примечание к сроку действия")
        if any(card.get(k,"-")!="-" for k in ("partial","withdrawn")):
            required.append("Сверь применяемые позиции с границами частичной замены или отмены")
        if row.get("later") and card.get("rf")==card.get("replacement")=="-":
            required.append("Проверь связь с "+row["later"]+" по тексту и приказу")
        if row.get("candidates"):
            required.append("Сверь возможные новые редакции")
        if row.get("transition_due"):
            required.append("Наступил срок введения. Перепроверь статус этой и связанной редакции")
        if any(s.endswith("ИУС не указан") for s in card.get("amendments",[])):
            required.append("Уточни запись об изменении без номера ИУС")
        search=row.get("search",{})
        required.extend(_search_review(search,observed))
        for label,detail in links.items():
            if "previous" in detail["via"]:
                required.append("Изменилась ссылка из рецензированного снимка. Сверь обе карточки и приказ · "+label)
            if not detail["checked"] or not detail["url"]:
                required.append("Нет подтверждённой связанной карточки "+label)
                # The intermediate edition may be outside the catalog. Show one explicit lead
                # without changing the coverage, dates, status or addresses of the original link.
                evidence=predecessors.get(standardwatch.key(label))
                if evidence:
                    detail["indirect"]=evidence
                    required.append(f"{label} указан в поле «Обозначение заменяемого(ых)» у "
                                    +", ".join(evidence)+". Проверь переход и границы замены по текстам")
                    for successor,source in evidence.items():
                        if (source["error"] or source["empty"] or source["changes"] or source["transition_due"]
                                or standardwatch._expired(source["checked"],observed)):
                            required.append("Перепроверь источник косвенной ссылки "+successor)
                continue
            if (detail["error"] or detail["changes"] or detail["transition_due"] or detail["future"] or
                  standardwatch._expired(detail["checked"],observed)):
                required.append("Повтори сверку связанной редакции "+label)
            if detail["empty"]:
                required.append(f"{label} · по точному обозначению найдено 0 результатов · {detail['empty']}")
            if (not detail["effective"] or detail["status"] not in ("Действует","Действует только в РФ","Принят")
                    or (detail["status"]=="Принят") != (detail["effective"]>today)):
                required.append("Уточни статус и дату введения связанной редакции "+label)
            if detail["via"]==["earlier"]:
                required.append("Проверь связь с "+label+" по тексту и приказу")
            if any(s.endswith("ИУС не указан") for s in (detail["sources"] or {}).values()):
                required.append(label+" · уточни запись об изменении без номера ИУС")
            # Same-number editions usually share one lookup. A missing label is edition-specific.
            if (dict(detail["search"],url=None)!=dict(search,url=None)
                    or detail["search"].get("listed") is False or detail["search"].get("url_match") is False):
                for message in _search_review(detail["search"],observed):
                    required.append(label+" · "+message)
            if detail["candidates"] and detail["candidates"]!=row.get("candidates"):
                required.append(label+" · сверь редакции вне реестра "+", ".join(detail["candidates"]))
        for label in (card.get("replacement"),card.get("rf")):
            if label and label!="-" and (not links.get(label,{}).get("effective") or links[label]["effective"]<=day):
                required.append("Проверь переход на "+label)
        if review_date and day!=today:
            required.append("Состояние на выбранную дату требует отдельного подтверждения")
        rows.append(dict(row,reasons=why,title=docs[n]["Наименование"],linked=links,
                         basis=docs[n]["Основание"],text_indexed=indexed,print_review=paper,
                         attention=list(dict.fromkeys(required))))
    return dict(date=today,as_of=day,standards=rows,conflicts=report["conflicts"],
                summary=dict(selected=len(rows),attention=sum(bool(r['attention']) for r in rows),
                             card_fresh=sum(bool(r.get("card_fresh")) for r in rows),
                             search_fresh=sum(bool(r.get("search",{}).get("fresh")) for r in rows),
                             matched=sum(bool(r.get("matched")) for r in rows),
                             search_url_mismatch=sum(r.get("search",{}).get("url_match") is False for r in rows),
                             search_missing=sum(not r.get("search",{}).get("checked") and
                                                not r.get("search",{}).get("empty") for r in rows),
                             search_empty=sum(bool(r.get("search",{}).get("empty")) for r in rows),
                             search_unlisted=sum(r.get("search",{}).get("listed") is False for r in rows),
                             search_unverified=sum(r.get("search",{}).get("header_checked") is False for r in rows),
                             text_missing=sum(not r["text_indexed"] for r in rows),
                             print_reviewed=sum(bool(r["print_review"]) for r in rows),
                             alerts=sum(bool(r['alerts']) for r in rows),
                             conflicts=len(report['conflicts'])))


def run(selected, store=None, refresh=False, review_date=None):
    # No project names, data, reference designators, paths or profiles sent over the network.
    cache=Path(store) if store else Path.home()/'.cache'/'eskd-schematics'/'rf'
    catalog=norms.database()[0].keys()
    if not selected or set(selected)-catalog:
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
        def related(snapshot):
            known={row["name"]:row for row in snapshot["standards"]}
            links=_relations(known)
            targets={link for n in selected for link in links[n]}
            targets.update(link for n in selected for link in known[n].get("indirect",{}))
            return targets & catalog & known.keys()
        requested=list(selected)+sorted(related(report)-set(selected))
        report=standardwatch.run(cache,"local",names=requested)
        # A newly posted link can point to an existing catalog entry whose
        # cached card is still recent. Refresh that card once, without recursion.
        extra=sorted(related(report)-set(requested))
        if extra:
            report=standardwatch.run(cache,"local",names=extra)
            requested.extend(extra)
    result=filter_report(report,selected,review_date)
    result["refresh_requested"]=refresh
    result["requested_editions"]=requested
    return result


def line(text):
    return " ".join(str(text).replace("|"," / ").split())


def _changes(name, changes):
    """Make lost references visible even though they are absent from the latest card."""
    for key,label in (("status","статус"),("effective","дата введения"),("note","примечание"),
                      ("rf","указание по РФ"),("replacement","заменяющий документ"),
                      ("supersedes","заменяемый документ"),("partial","частичная замена"),
                      ("withdrawn","частичная отмена"),("url","адрес карточки")):
        if key in changes and changes[key][0] is not None:
            old,new=changes[key]
            yield f"- {name} · {label} · {line(old or 'не указано')} → {line(new or 'не указано')}"
    if "sources" in changes:
        old,new=changes["sources"]
        for url,label in (old or {}).items():
            if (new or {}).get(url)!=label:
                yield f"- {name} · в снимке была другая запись · [{line(label)}]({url})"


def markdown(scope):
    parts=["# Основания для проверки по ЕСКД РФ","",
        f"Дата контроля {scope['as_of']} · отчёт {scope['date']}. Даты наблюдения приведены для каждой редакции.",
        "Это список для сверки. Применимость по ТЗ, полный текст, поправки и выбор редакции проверяются отдельно.",
        "Связанные редакции не выбираются автоматически. Досрочное применение требует обоснования.",""]
    summary=scope["summary"]
    if "matched" in summary:
        total=summary["selected"]
        parts.append(f'Свежие карточки · {summary["card_fresh"]}/{total}. '
                     f'Свежая непустая выдача по номеру · {summary["search_fresh"]}/{total}. '
                     f'Совпадение обозначения и адреса в обеих сверках · {summary["matched"]}/{total}.')
        if summary["search_missing"]:
            parts.append(f'Нет данных о поиске по номеру без года · {summary["search_missing"]}/{total}. '
                         'Если доступ к порталу разрешён, повтори проверку с --refresh.')
    elif scope["summary"].get("search_missing"):
        # Preserve byte-for-byte regeneration of previously issued reports.
        parts.append(f'Нет данных о поиске по номеру без года для {scope["summary"]["search_missing"]} редакций. '
                     'Если доступ к порталу разрешён, повтори проверку с --refresh.')
    if scope["conflicts"]:
        parts+=["## Расхождения в инструкциях навыка",""]
        for issue in scope["conflicts"]:
            parts.append(f"- {issue['file']} · {issue['line']} · {line(issue['message'])}")
    for row in sorted(scope["standards"],key=lambda r:not r["attention"]):
        c=row["card"]
        parts+=["", "## "+row["name"],"",line(row["title"]),"",", ".join(row["reasons"])]
        if c:
            parts.extend(["", f"[Карточка Росстандарта]({c['url']}) · {c['status']} на {c['checked']}. Введение {c.get('effective') or 'не указано'}."])
        if row.get("basis"):
            parts.append("- Основание в реестре · "+line(row["basis"]))
        if paper:=row.get("print_review"):
            pages=", ".join(map(str,paper["print_pages"]))
            parts.append(f'- [Отдельные сканы]({paper["source"]}) · с. {pages} · {paper["reviewed"]}. '+line(paper["note"]))
        if row.get("error"):
            parts.append("- Сбой проверки карточки · "+line(row["error"]))
        if "matched" in summary:
            parts.extend(_changes(row["name"],row.get("changes",{})))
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
        if search.get("url_match") is False:
            parts.append("- [Другой адрес в выдаче]("+search["url"]+") · проверь обе карточки")
        for label,key in [("Примечание","note"),("В РФ","rf"),("Заменяющий","replacement"),
                          ("Частичная замена","partial"),("Отменён в части","withdrawn")]:
            value=c.get(key)
            if value and value!="-":
                parts.append("- "+label+" · "+line(value))
        for target,detail in row['linked'].items():
            if detail['url']:
                note=' · '+line(detail['note']) if detail['note'] and detail['note']!='-' else ''
                parts.append(f"- [{target}]({detail['url']}) · {detail['status']} на {detail['checked']} · введение {detail['effective'] or 'уточнить'}{note}")
            via=detail.get("via",[])
            if "from_rf" in via:
                parts.append(f"- В карточке {target} есть указание для территории РФ · {line(detail['rf'])}")
            if "from_replacement" in via:
                parts.append(f"- В карточке {target} указан заменяющий документ · {line(detail['replacement'])}")
            if "from_supersedes" in via:
                parts.append(f"- В карточке {target} указан заменяемый документ · {line(detail['supersedes'])}")
            if "supersedes" in via:
                parts.append(f"- {target} указан среди заменяемых документов выбранной редакции.")
            if via==["earlier"]:
                parts.append(f"- У {target} совпадает номер. Прямая связь по карточкам не подтверждена.")
            if detail.get("error"):
                parts.append(f"- {target} · сбой проверки карточки · "+line(detail["error"]))
            if "matched" in summary:
                parts.extend(_changes(target,detail.get("changes",{})))
            if detail.get("search",{}).get("url_match") is False:
                parts.append(f"- {target} · [другой адрес в выдаче]({detail['search']['url']})")
            for url,label in (detail.get("sources") or {}).items():
                parts.append(f"  - {target} · [{line(label)}]({url})")
            for name,source in detail.get("indirect",{}).items():
                parts.append(f"- Косвенная ссылка на {line(target)} в карточке [{line(name)}]({source['url']}) "
                             f"· наблюдение {source['checked']} · «{line(source['supersedes'])}». "
                             "Статус и дата введения этой карточки относятся к другому документу.")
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
