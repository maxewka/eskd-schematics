"""Посадка и контроль отдельных параметров паяных соединений THT и THR."""
import argparse
from collections import Counter
from decimal import Decimal
import json
from pathlib import Path
import sys

import mountcheck
import printed
from shopdata import array, digest, fields, load, require, text, write_json

STANDARD = "ГОСТ Р МЭК 61191-3-2019"
SCOPE = ("Проверены указанные параметры металлизированных сквозных отверстий с выводом. "
         "Результат не удостоверяет качество соединения. Проверь форму галтелей, допустимые "
         "зазоры, применимость редакции, класс, требования КД и остальные критерии.")
# Letters in the first column are criterion IDs. Columns of the tuple are product classes.
CRITERIA = (
    ("A", "exit_deg", "Смачивание на выходе", "°", (None,180,270), "TH-Exit"),
    ("B", "fill_pct", "Вертикальное заполнение", "%", (None,75,75), "TH-Fill"),
    ("C", "feed_deg", "Смачивание на входе", "°", (270,270,330), "TH-Feed"),
    ("D", "exit_land_pct", "Покрытие площадки на выходе", "%", (0,0,0), "TH-ExitLand"),
    ("E", "feed_land_pct", "Покрытие площадки на входе", "%", (75,75,75), "TH-FeedLand"))
PROTRUSION = (2.5,2.5,1.5)
SOURCES = ("TH-Gate","TH-Straight","TH-Special","TH-PlateBend","TH-ClinchVisible",
           "TH-Trim","TH-Visible","TH-Via","TH-Pth","TH-Rework","TH-Defects",
           "TH-Stand","TH-Bend",*(c[-1] for c in CRITERIA))
BIND = "ref position pin net process component_side"
READINGS = "feed_side shape dimensional_basis visible projection_mm record " + " ".join(r[1] for r in CRITERIA)
IDENTITY = "standard board_sha256 plan_sha256 board_revision"
LABELS = dict(within="В пределах проверки",outside="Расхождение",
              review="Уточнить",unrated="Численный минимум не задан")


def dec(value, caption, high=1000):
    require(type(value) in (float,int) and 0<=value<=high,caption+". Проверь значение и единицу")
    n=Decimal(str(value))
    require(n.as_tuple().exponent>=-6,caption+". Допустимо не более шести знаков после запятой")
    return n


def bounds(raw, label, high):
    if raw is None:
        return None
    if isinstance(raw,list):
        require(len(raw)==2,label+". Укажи нижнюю и верхнюю границы")
        low,top=[dec(n,label,high) for n in raw]
        require(low<=top,label+". Переставлены границы измерения")
        return low,top
    n=dec(raw,label,high)
    return n,n


def forming(diameter):
    """Minimum dimensions at the largest allowed wire diameter/thickness, Fig. 1."""
    d=dec(diameter,"Диаметр или толщина")
    require(d>0,"Нужен положительный диаметр или толщина")
    factor=1 if d<Decimal(".8") else Decimal("1.5") if d<=Decimal("1.2") else 2
    return dict(lead_mm=diameter,straight_min_mm=float(max(d,Decimal(".8"))),
                radius_min_mm=float(d*factor),rule="TH-Bend",straight_rule="TH-Stand")


def threshold(interval,limit,maximum=False):
    if limit is None:
        return "unrated"
    # D = 0 imposes no positive area requirement. It says nothing about A or B.
    if interval is None:
        return "within" if limit==0 and not maximum else "review"
    a,b=interval
    v=Decimal(str(limit))
    if maximum:
        return "within" if b<=v else "outside" if a>v else "review"
    return "within" if a>=v else "outside" if b<v else "review"


def blank(board,plan):
    """Bind all plated component pins from the assembly plan without assuming measured values."""
    before=digest(board),digest(plan)
    review=mountcheck.audit(board,plan)
    require(before==(review["board"]["sha256"],review["plan"]["sha256"])==(digest(board),digest(plan)),
            "При чтении изменились плата или план")
    conflict=next((x for x in review["issues"] if x["level"]=="conflict"),None)
    if conflict:
        raise ValueError(f'Плата и план расходятся. {conflict["message"]} {", ".join(conflict["refs"])}')
    rev=text(review["board"]["revision"],"Ревизия платы")
    require(rev==review["plan"]["revision"],"Задай общую ревизию платы в плане и файле KiCad")
    contacts=[]
    seen=set()
    for ref,unit in review["positions"].items():
        if unit["process"] not in ("THT","THR"):
            continue
        exceptional=[x["code"] for x in review["issues"]
                     if ref in x["refs"] and x["code"] in
                     {"shared_drill","mixed","special_pad","unnumbered","npth","pth_copper"}]
        require(unit["geometry"]=="PTH" and not exceptional,
                ref+". Уточни назначение сквозных и специальных площадок")
        for pad in unit["pads"]:
            if pad["kind"]!="thru_hole":
                continue
            pin=text(pad["pin"],ref+". Номер вывода")
            require((ref,pin) not in seen,ref+". Повтор номера. Для составных площадок нужна ручная проверка")
            seen.add((ref,pin))
            contacts.append(dict(ref=ref,position=unit["position"],pin=pin,net=pad["net"],
                                 process=unit["process"],component_side=unit["side"],
                                 **dict.fromkeys(READINGS.split())))
    require(contacts,"Устанавливаемые детали THT и THR с выводами не найдены")
    return dict(standard=STANDARD,board_sha256=before[0],plan_sha256=before[1],
                board_revision=rev,product_class=None,basis=None,sample=None,joints=contacts),review["issues"]


def check(row,category):
    """Direction of solder flow is evidence, not a consequence of component placement."""
    fields(row,BIND+" "+READINGS,"Соединение")
    key=f'{row["position"]}.{row["pin"]}'
    feed=row["feed_side"]
    shape=row["shape"]
    require(feed in (None,"F","B"),key+". Укажи сторону подачи припоя F или B")
    require(shape in (None,"straight","bent"),key+". Проверь форму конца вывода")
    require(row["dimensional_basis"] in (None,"default","special"),key+". Уточни требования СБ")
    visible=row["visible"]
    require(visible is None or type(visible) is bool,key+". Видимость должна быть подтверждена отдельно")
    if row["record"] is not None:
        text(row["record"],key+". Основание измерений",240)
    require(category in ("A","B","C",None),"Сверь класс изделия A, B или C")
    col=None if category is None else "ABC".index(category)
    checks=[]
    def add(rule,status,title,**detail):
        checks.append(dict(rule=rule,status=status,title=title,**detail))

    if not row["record"]:
        add("TH-Pth","review","Нужна запись об источнике измерений")
    if feed is None:
        add("TH-Pth","review","Не указана сторона подачи припоя")
    if category is None:
        add("TH-Core","review","Не выбран класс изделия")
    for letter,name,title,unit,values,rule in CRITERIA:
        interval=bounds(row[name],key+". "+title,360 if unit=="°" else 100)
        limit=values[col] if col is not None else None
        status=threshold(interval,limit) if col is not None else "review"
        if feed is None and name!="fill_pct" and status!="unrated":
            status="review"
        add(rule,status,title,criterion=letter,unit=unit,minimum=limit,reading=row[name])
    span=bounds(row["projection_mm"],key+". Выступ",1000)
    if shape=="straight":
        if row["dimensional_basis"]=="default" and col is not None:
            high=PROTRUSION[col]
            add("TH-Straight",threshold(span,high,True),"Выступ прямого вывода",
                maximum=high,unit="мм",reading=row["projection_mm"])
        else:
            add("TH-Special","review","Проверь требуемый выступ по утверждённому СБ")
        add("TH-Straight","review" if visible is None else "within" if visible else "outside",
            "Видимость прямого вывода после пайки",reading=visible)
    elif shape=="bent":
        add("TH-PlateBend","review","Загнутый конец требует проверки формы по рисунку 5")
        add("TH-ClinchVisible","review" if visible is None else "within" if visible else "outside",
            "Видимость очертания загнутого вывода в галтели",reading=visible)
    else:
        add("TH-Retain","review","Не установлена форма конца вывода")
    status=next((s for s in ("outside","review") if any(c["status"]==s for c in checks)),"within")
    return dict(**{k:row[k] for k in BIND.split()},feed_side=feed,exit_side={"F":"B","B":"F",None:None}[feed],
                record=row["record"],shape=shape,status=status,checks=checks)


def audit(job,board,plan):
    base,issues=blank(board,plan)
    fields(job,base.keys(),"Паспорт проверки")
    for name in IDENTITY.split():
        require(job[name]==base[name],"Сверь бланк и исходные файлы. Отличается "+name)
    for k in ("basis","sample"):
        if job[k] is not None:
            text(job[k],k,240)
    needed={(p["ref"],p["pin"]):p for p in base["joints"]}
    results=[]
    for row in array(job["joints"],"Паяные соединения",1,50000):
        fields(row,BIND+" "+READINGS,"Строка контроля")
        site=text(row["ref"],"Позиция"),text(row["pin"],"Вывод")
        expected=needed.pop(site,None)
        require(expected is not None,"Лишний или повторный вывод "+".".join(site))
        require(all(row[k]==expected[k] for k in BIND.split()),"Изменены данные подключения "+".".join(site))
        results.append(check(row,job["product_class"]))
    require(not needed,"В бланке пропущены выводы "+", ".join(".".join(s) for s in needed))
    cards=printed.database()
    sources={}
    used=set(SOURCES)|{row["rule"] for r in results for row in r["checks"]}
    for k in sorted(used):
        card=cards[k]
        require(card["standard"]==STANDARD,"Сверь редакцию "+k)
        sources[k]={n:card[n] for n in ("clause","print_pages","kind","source")}
    missing=[k for k in ("basis","sample","product_class") if not job[k]]
    counts=Counter(r["status"] for r in results)
    status="outside" if counts["outside"] else "review" if missing or counts["review"] else "within"
    return dict(**{k:v for k,v in job.items() if k!="joints"},joints=results,scope=SCOPE,
                status=status,missing=missing,counts=dict(counts),mounting_notes=issues,sources=sources)


def report(d):
    yield (STANDARD+" · ревизия "+d["board_revision"]+" · класс "+(d["product_class"] or "?")+
           " · "+LABELS[d["status"]])
    yield (d["sample"] or "Экземпляр не указан")+" · "+(d["basis"] or "Основание не указано")
    yield SCOPE
    if d["missing"]:
        yield "Заполни "+", ".join(d["missing"])
    for row in d["joints"]:
        yield (f'{row["position"]}.{row["pin"]} · {row["ref"]} · {row["process"]} · '+
               f'{row["net"]} · подача {row["feed_side"] or "?"}, выход {row["exit_side"] or "?"} · '+
               LABELS[row["status"]])
        for item in row["checks"]:
            if item["status"]!="within":
                detail=""
                for name,sign in (("minimum","≥"),("maximum","≤")):
                    if item.get(name) is not None:
                        val=item["reading"] if item["reading"] is not None else "?"
                        detail=f' · {val} {item["unit"]}, нужно {sign} {item[name]} {item["unit"]}'
                yield "  "+LABELS[item["status"]]+" · "+item["title"]+detail+" · "+item["rule"]
    for entry in d["mounting_notes"]:
        yield "Отдельная проверка монтажа · "+entry["message"]+" "+", ".join(entry["refs"])


def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("board",type=Path)
    cli.add_argument("plan",type=Path)
    group=cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--blank",type=Path,help="Новый файл JSON без результатов контроля")
    group.add_argument("--check",type=Path,help="Заполненный бланк JSON")
    cli.add_argument("--json",action="store_true")
    args=cli.parse_args(argv)
    try:
        if args.blank:
            template,notes=blank(args.board,args.plan)
            write_json(args.blank,template)
            print(f'В бланке {len(template["joints"])} выв. Замечаний по плану {len(notes)}.')
            return 0
        data=audit(load(args.check),args.board,args.plan)
        print(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)
              if args.json else "\n".join(report(data)))
        return int(data["status"]!="within")
    except (OSError,ValueError,TypeError,KeyError,IndexError,ArithmeticError) as err:
        cli.error(str(err))


if __name__=="__main__":
    sys.exit(main())
