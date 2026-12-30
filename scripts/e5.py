"""Схема подключения Э5. Индикатор, отдельный кабель и датчик с двумя сухими контактами."""
import argparse
import csv
from pathlib import Path
import subprocess
import sys

import installation
from cable_checks import field_matrix, matrix
from drawing_print import print_arguments
from fitmodel import Audit
from shopdata import (array, fields, fingerprints, load, mdrow, number, publish, require,
                      scalar, text, token, write_csv, write_json)

# The legend is the colour system of the training catalogue КАТ.012 only.
COLORS={"Б":"белая","К":"красная","С":"синяя","З":"зелёная"}
MODE={"mode":"сухие контакты","channels":["А","Б"],"normal":"разомкнуты","common":"Общий",
      "supply":"встроенный отключаемый изолированный источник","external_voltage":False,
      "poll_max_V":3,"poll_max_mA":1}
TERMINAL="basis reference mark part contact location pins mate screen"
HEADER=("Участок","Сигнал","На приборе","Кабель сверху","Жила","Код цвета","Изоляция",
        "Кабель снизу","На датчике")
COLUMNS=("number","name","unit","top","core","color","insulation","bottom","sensor")


def read_inputs(source,cable):
    base=installation.inputs(source,cable)
    files,hashes=base[:2]
    extra={"external.json":Path(source)/"external.json"}
    files.update(extra)
    hashes.update(fingerprints(extra))
    return (*base,load(extra["external.json"]))


def identity(d,p,r,c,e,a):
    fields(e,"designation revision mount manual cable service screen_policy terminals lines stock","Источники Э5")
    for key in ("designation","revision","mount","manual","cable"):
        text(e[key],"Документ "+key,3 if key=="revision" else 60)
    a.match("E5_CODE","Прибор",e["designation"],d["designation"]+"Э5")
    a.match("E5_VERSION","Основание трассы",e["designation"]+" ред. "+e["revision"],r["basis"])
    for key,suffix in (("mount","МЧ"),("manual","ИМ")):
        a.match("E5_DOC",key,e[key],d["designation"]+suffix+" ред. "+d["version"])
    a.match("E5_ASSEMBLY","Кабель",e["cable"],c["designation"]+"СБ ред. "+c["revision"])
    service=fields(e["service"],MODE.keys(),"Условия опроса")
    for k,v in MODE.items():
        # Reject e.g. false represented by 0, or a sensor with its own power supply.
        require(type(service[k]) is type(v),"Проверь вид параметра "+k)
        a.match("E5_MODE",k,service[k],v)
    policy=fields(e["screen_policy"],"basis bond insulate signal_common protective_conductor","Схема экрана")
    conditions=dict(basis=p["code"]+" ред. "+p["revision"],bond=r["ends"][1]["opposite"],
                    insulate=r["ends"][0]["opposite"],signal_common=False,protective_conductor=False)
    for k,target in conditions.items():
        require(type(policy[k]) is type(target),"Проверь вид параметра экрана "+k)
        if isinstance(target,str):
            text(policy[k],k,50)
        a.match("E5_BOND",k,policy[k],target)
    for i,rec in enumerate(array(e["terminals"],"Выписки из схем",2)):
        fields(rec,TERMINAL,"Вводы и выводы")
        for key in TERMINAL.split():
            if key!="pins":
                text(rec[key],key,48)
        end=r["ends"][i]
        ref=end["reference"]
        fields(rec["pins"],list("1234"),ref)
        for pin,value in rec["pins"].items():
            if value is not None:
                text(value,ref+":"+pin,18)
        product,version=((d["designation"],d["version"]),(p["sensor"],p["sensor_revision"]))[i]
        expected=dict(basis=product+"Э3 ред. "+version,reference=ref,part=end["part"],mate=end["opposite"],
                      screen=("изолировать","корпус")[i],contact=("штырь","гнездо")[i],
                      location=("центр задней стенки","центр крышки")[i],pins=end["nets"])
        for key,value in expected.items():
            a.match("E5_END",ref+" · "+key,rec[key],value)
        a.match("E5_SCREEN",ref,rec["screen"],end["shield"])
        # The exposed markings must remain legible on a monochrome field print.
        require("«" not in rec["mark"] and "»" not in rec["mark"] and "  " not in rec["mark"],
                ref+". Маркировку дай без внешних кавычек и двойных пробелов")
        require(len(end["face"])==2 and all(len(row)==2 for row in end["face"]),ref+". Нужен вид 2×2")
        a.match("E5_SPARE",ref,[pin for pin,v in rec["pins"].items() if v is None],["4"])
        a.match("E5_USE",ref,sorted(v for v in rec["pins"].values() if v is not None),sorted(["А","Б","Общий"]))


def material(c,parts,e,a):
    target=fields(e["stock"],"code section colors legend","Кабельный материал")
    item=parts[c["cable"]["pos"]]
    stock=item["part"]
    text(target["code"],"Марка",20)
    scalar(target["section"],"Сечение",.001,100)
    number(target["section"])
    fields(target["colors"],list("1234"),"Цвета жил")
    fields(target["legend"],COLORS.keys(),"Условные обозначения цветов")
    for k,v in target["colors"].items():
        text(v,"Жила "+k,1)
    for k,v in target["legend"].items():
        text(v,"Цвет "+k,18)
    a.match("E5_STOCK","Марка",target["code"],item["code"])
    a.match("E5_STOCK","Сечение",target["section"],stock["section"])
    a.match("E5_STOCK","Легенда",target["legend"],COLORS)
    a.match("E5_STOCK","Жилы",target["colors"],stock["colors"])
    a.match("E5_STOCK","Принятая система цветов",sorted(target["colors"].values()),sorted(COLORS))
    a.match("E5_RESERVED","Изолировать с двух концов",list(c["cable"]["spares"]),["4"])


def paths(r,c,e,a):
    """Trace real pin numbers through both mating pairs, not through drawing coordinates."""
    unit,sensor=r["ends"]
    top,bot=unit["opposite"],sensor["opposite"]
    by_pin={}
    for wire in c["wires"]:
        plugs=dict(q.split(":") for q in (wire["a"],wire["b"]))
        require(set(plugs)=={top,bot},"Каждая жила проходит между двумя концами")
        by_pin[plugs[top]]=(wire,plugs[bot])
    require(len(by_pin)==len(c["wires"])==3,"Три рабочие жилы")
    active={k for k,v in unit["nets"].items() if v is not None}
    a.match("E5_COVER","XP1",sorted(by_pin),sorted(active))
    seen=set()
    rows=[]
    for line in array(e["lines"],"Участки цепи",3):
        fields(line,"number name unit sensor","Участок")
        n=token(line["number"],r"[1-9][0-9]{0,4}","Номер участка")
        text(line["name"],"Имя сигнала",16)
        token(line["sensor"],r"XS1:[1-4]","Конец у датчика")
        u=token(line["unit"],r"XP1:[1-4]","Конец у прибора")[-1]
        for k,v in line.items():
            require((k,v) not in seen,f"Повтор поля {k} у участка {n}")
            seen.add((k,v))
        if u not in by_pin:
            a.match("E5_FREE","Контакт "+u,u,sorted(by_pin))
            continue
        wire,s=by_pin[u]
        a.match("E5_ADDRESS",n,line["sensor"],sensor["reference"]+":"+s)
        for endpoint,pin in ((unit,u),(sensor,s)):
            a.match("E5_SIGNAL",endpoint["reference"]+":"+pin,line["name"],endpoint["nets"].get(pin))
        rows.append(dict(**line,top=top+":"+u,bottom=bot+":"+s,core=wire["core"],
                         color=wire["color"],insulation=COLORS.get(wire["color"],"")))
    return sorted(rows,key=lambda w:int(w["core"]))


def assess(files,hashes,d,f,p,r,c,control,parts,checked,e):
    base=installation.assess(files,hashes,d,f,p,r,c,control,parts,checked)
    a=Audit()
    a.issues.extend(base["issues"])
    identity(d,p,r,c,e,a)
    material(c,parts,e,a)
    rows=paths(r,c,e,a)
    evidence=[v["basis"] for v in e["terminals"]]+[e["mount"],e["manual"],e["cable"],
              c["catalog"]+" ред. "+c["catalog_revision"],p["code"]+" ред. "+p["revision"]]
    return dict(designation=e["designation"],revision=e["revision"],name=d["product"],input_sha256=hashes,
                ok=not a.issues,issues=a.issues,lines=[] if a.issues else rows,evidence=evidence,
                mechanical_checks=len(base["capacity"]),full_pairs=len(matrix(control)),
                field_pairs=len(field_matrix(control)))


def review(v):
    lines=[f'# {v["designation"]} · версия {v["revision"]}',""]
    if v["issues"]:
        lines += ["**Печать остановлена.** Уточни расхождения до подключения.","",
                  mdrow("Код","Где","Дано","Сверить"),"|---|---|---|---|"]
        for issue in v["issues"]:
            lines.append(mdrow(issue["code"],issue["at"],issue.get("actual",issue.get("available")),
                               issue.get("expected",issue.get("required"))))
    else:
        lines += [mdrow(*HEADER),"|"+len(HEADER)*"---|",*(mdrow(*(r[k] for k in COLUMNS)) for r in v["lines"]),
                  "",f'Сверено расчётных границ МЧ — {v["mechanical_checks"]}. '
                  'Отличай контакты разъёмов от нумерации участков и отдельных жил. '
                  'На Э5 все четыре вида даны со стороны сочленения. В СБ кабеля показана сторона монтажа.',
                  "",f'Полная матрица изготовления содержит {v["full_pairs"]} пар. '
                  f'У снятого готового кабеля доступны {v["field_pairs"]} пар. '
                  'Отдельный вывод экрана под кожухом подтверждают записью о проверке до закрытия. '
                  'Сверь изоляцию четвёртой жилы визуально до закрытия.']
    return "\n".join([*lines,"","## Основания","",*("- "+item for item in v["evidence"]),"",
         "Учебный пример. Источники Э3 и маркировка представлены выписками. "
         "Полные Э3, фактическое состояние и электрическая безопасность не проверялись.",""])


def build(source,destination,*,cable,check_only=False,font_path=None,draft_osifont=False,print_svg=False):
    data=read_inputs(source,cable)
    v=assess(*data)
    v["check_only"]=check_only
    with publish(Path(destination),*data[:2]) as folder:
        (folder/"REVIEW.md").write_text(review(v),encoding="utf-8")
        if v["ok"]:
            write_csv(folder/"connections.csv",HEADER,([r[k] for k in COLUMNS] for r in v["lines"]))
            e=data[-1]
            policy=e["screen_policy"]
            spare=e["stock"]["colors"]["4"]
            write_csv(folder/"special.csv",("Что","У прибора","У датчика","Основание"),(
                ("Жила 4, "+e["stock"]["legend"][spare],"Изолировать","Изолировать",e["cable"]),
                ("Место 4","Не подключать","Не подключать",e["designation"]+" ред. "+e["revision"]),
                ("Экран","Изолировать у "+policy["insulate"],"Корпус "+policy["bond"],policy["basis"])))
            if not check_only:
                from e5print import draw
                v["drawing"]=draw(folder,data,v,font_path,draft_osifont,print_svg)
        v["sha256"]=fingerprints({f.name:f for f in sorted(folder.iterdir())})
        write_json(folder/"checks.json",v)
    return v


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path,help="Исходный каталог прибора с external.json")
    cli.add_argument("destination",type=Path,help="Новый каталог результата")
    cli.add_argument("--cable",type=Path,required=True,help="Каталог кабеля со спецификацией")
    cli.add_argument("--check-only",action="store_true",help="Сверка и таблица без печати")
    print_arguments(cli)
    try:
        v=build(**vars(cli.parse_args()))
    except (ValueError,OSError,csv.Error,subprocess.CalledProcessError) as err:
        print("Проверь исходные данные и средства вывода. "+str(err),file=sys.stderr)
        return 2
    for row in v["issues"][:16]:
        print(row["code"],row["at"],file=sys.stderr)
    print(v["designation"],"· участков",len(v["lines"]),"· замечаний",len(v["issues"]))
    return int(not v["ok"])


if __name__=="__main__":
    sys.exit(main())
