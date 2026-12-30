"""Два поста в одном комплексе. Совместный выпуск Э6 и Э7 по Э5, МЧ и данным установки."""
import argparse
import csv
from pathlib import Path
import subprocess
import sys

from drawing_print import print_arguments
import e5
from installation import supply as provision
from fitfield import REAR
from fitmodel import Audit, DATUM, bounds
from shopdata import (array, fields, fingerprints, integer, load, mdrow, number, publish,
                      require, scalar, table, text, token, tolerance, write_csv, write_json)

SITE=("designation name organization revision frame contract basis panel unit sensor mount connect manual cable "
      "sensor_name datum drawing_view size sensor_envelope margin columns site_parts")
POST="name x y indicator sensor circuits cable_no supply"
LINKS=("Комплекс","Ред.","Пост","Прибор","Вход","Кабель","Основной КД","Ред. кабеля","Верх","Низ",
       "Датчик","Выход","Назначение","Участок Э5","Участок комплекса","Жила","Поставка")
SUPPLY=("С комплексом","При монтаже")


def read_inputs(source,unit,cable):
    base=e5.read_inputs(unit,cable)
    files,hashes=base[:2]
    extra={k:Path(source)/k for k in ("site.json","links.csv")}
    files.update(extra)
    hashes.update(fingerprints(extra))
    return (*base,load(extra["site.json"]))


def validate(s,d,p,r,c,e,a):
    fields(s,SITE,"Комплекс")
    for k in SITE.split()[:-5]:
        text(s[k],k,3 if k=="revision" else 60)
    require(s["designation"] not in (d["designation"],p["code"],p["sensor"],c["designation"]),
            "Собственное обозначение комплекса")
    require(s["drawing_view"]==REAR and s["datum"]==DATUM,"Сверь стороны и базу координат")
    for k,value in dict(unit=d["designation"]+" ред. "+d["version"],cable=c["designation"]+" ред. "+c["revision"],
                        sensor=p["sensor"]+" ред. "+p["sensor_revision"],panel=p["code"]+" ред. "+p["revision"],
                        basis=s["designation"]+"Э3 ред. "+s["revision"],mount=e["mount"],manual=e["manual"],
                        connect=r["basis"]).items():
        a.match("SITE_EDITION",k,s[k],value)
    for dim in array(s["size"],"Габариты шкафа",3):
        tolerance(dim,"Габарит")
    for dim in array(s["sensor_envelope"],"Габариты датчика",2):
        tolerance(dim,"Габарит")
    a.match("SITE_REAR","Глубина",s["size"][2],p["rear_wall"])
    gap=scalar(s["margin"],"Минимальный сборочный зазор",0,200)
    posts=array(s["columns"],"Посты",2)
    positions=set()
    spans=[]
    for rec in posts:
        fields(rec,POST,"Пост")
        name=text(rec["name"],"Пост",18)
        for k in ("indicator","sensor"):
            label=token(rec[k],r"A[1-9][0-9]?","Позиция устройства")
            require(label not in positions,"Повтор позиции "+label)
            positions.add(label)
        token(rec["cable_no"],r"[1-9][0-9]?","Номер кабеля")
        require(rec["supply"] in SUPPLY,"Способ обеспечения кабелем")
        fields(rec["circuits"],["А","Б","Общий"],name+" · участки")
        for value in rec["circuits"].values():
            token(value,r"[1-9][0-9]{0,4}",name+" · номер участка")
        x0,x1=tolerance(rec["x"],name+" · X")
        y0,y1=tolerance(rec["y"],name+" · Y")
        w,h,_=s["size"]
        # The indicator subpanel and the lower sensor are distinct pieces.
        # A bay is reserved along the whole routing column, including pull-out.
        u,v=[sum(z)/2 for z in p["size"][:2]]
        m,n=[sum(z)/2 for z in s["sensor_envelope"]]
        a.margin("SITE_SENSOR_FACE",name,bounds(s["sensor_envelope"][0])[0],2*r["ends"][1]["access_half_width"])
        a.margin("SITE_SENSOR_FACE",name,bounds(s["sensor_envelope"][1])[0],2*r["ends"][1]["access_half_height"])
        deviation=p["lateral_offset_max"]
        half=max(u,m+deviation,p["tray_clear_half_width"]+deviation)
        a.margin("SITE_L",name,x0-half,gap)
        a.margin("SITE_R",name,bounds(w)[0]-x1-half,gap)
        a.margin("SITE_T",name,bounds(h)[0]-y1-v,gap)
        a.margin("SITE_B",name,y0-sum(p["drop"])-n,gap)
        a.margin("SITE_FREE",name,bounds(p["drop"])[0]-v-n,gap)
        # Rear-view ordinate includes both the width and front datum errors.
        spans.append(dict(name=name,left_mm=x0-half,right_mm=x1+half,x_front=rec["x"][0],
                          x_rear=w[0]-rec["x"][0],x_rear_dev=w[1]+rec["x"][1],
                          y=rec["y"][0],sensor_y=rec["y"][0]-p["drop"][0]))
    require(len({t["name"] for t in posts})==2,"Повтор наименования поста")
    require({t["cable_no"] for t in posts}=={"1","2"},"Сверь порядковые номера кабелей")
    require(len({n for t in posts for n in t["circuits"].values()})==6,
            "В двух независимых каналах комплекса ожидаются шесть участков без повторов")
    left,right=sorted(spans,key=lambda t:t["left_mm"])
    a.margin("SITE_COLUMNS","Между зонами постов",right["left_mm"]-left["right_mm"],gap)
    return spans


def reconcile(s,c,posts,lines,path,a):
    wanted={}
    for post in posts:
        for line in lines:
            key=post["cable_no"],line["core"]
            wanted[key]=(s["designation"],s["revision"],post["name"],post["indicator"],line["unit"],
                         post["cable_no"],c["designation"],c["revision"],line["top"],line["bottom"],
                         post["sensor"],line["sensor"],line["name"],line["number"],
                         post["circuits"][line["name"]],line["core"],post["supply"])
    seen=set()
    for no,row in table(path,LINKS):
        for k,value in zip(LINKS,row):
            text(value,f"Строка {no}, {k}")
        key=row[5],row[15]
        require(key not in seen,f"Строка {no}. Повтор жилы в пределах одного кабеля")
        seen.add(key)
        if key in wanted:
            for field,x,y in zip(LINKS,row,wanted[key]):
                a.match("SITE_LINK",f"Строка {no} · {field}",x,y)
    a.match("SITE_CORES","Комплект жил",sorted(seen),sorted(wanted))
    return [wanted[key] for key in sorted(wanted)]


def needs(s,c,supply,a):
    actual={}
    for rec in array(s["site_parts"],"Ведомость крепежа",0,20):
        fields(rec,"code count","Отдельная поставка")
        key=text(rec["code"],"Код",25)
        require(key not in actual,"Повтор кода "+key)
        actual[key]=integer(rec["count"],key)
    # The indicator and the entire complex have distinct delivery boundaries.
    # An occurrence has one cable, regardless of the number of cores and pins.
    material={}
    parts=[]
    for it in supply:
        if it["kind"]=="Кабель":
            count=sum(p["supply"]=="При монтаже" for p in s["columns"])
            a.match("SITE_CABLE",it["code"],it["count"],1)
            a.match("SITE_KIT",it["code"],it["included"],False)
            a.match("SITE_KIND",it["code"],it["code"],c["designation"])
            if count:
                parts.append(dict(code=it["code"],name=it["label"],count=count,basis=it["basis"]))
        elif not it["included"]:
            require(it["code"] not in material,"Одному покупному изделию соответствует одна позиция МЧ")
            material[it["code"]]=2*it["count"]
            parts.append(dict(code=it["code"],name=it["label"],count=2*it["count"],basis=it["basis"]))
    a.match("SITE_HARDWARE","Крепёж на два поста",actual,material)
    return parts


def assess(*data):
    *base,s=data
    files,hashes,d,f,p,r,c,_,_,_,e=base
    v=e5.assess(*base)
    a=Audit()
    a.issues.extend(v["issues"])
    spans=validate(s,d,p,r,c,e,a)
    posts=sorted(s["columns"],key=lambda t:int(t["cable_no"]))
    rows=[]
    parts=[]
    if v["ok"]:
        items=provision(files["provision.csv"],d,f,p,r,c,a)
        parts=needs(s,c,items,a)
        rows=reconcile(s,c,posts,v["lines"],files["links.csv"],a)
    return dict(ok=not a.issues,issues=a.issues,margins=a.rows,input_sha256=hashes,
                designation=s["designation"],revision=s["revision"],posts=posts,spans=spans,
                channels=v["lines"],needed=parts if not a.issues else [],links=rows if not a.issues else [],
                mounted=v["mechanical_checks"],order_back=[t["name"] for t in sorted(spans,key=lambda t:t["x_rear"])])


def review(v):
    title=f'# {v["designation"]} · версия {v["revision"]}'
    rows=[title,""]
    if v["issues"]:
        rows+=["**Выпуск обеих схем остановлен.**","",mdrow("Код","Где","Дано","Сверить"),"|---|---|---|---|"]
        for m in v["issues"]:
            rows.append(mdrow(m["code"],m["at"],m.get("actual",m.get("available")),
                              m.get("expected",m.get("required"))))
    else:
        rows+=["При взгляде сзади слева направо — "+", ".join(v["order_back"])+". Верх остаётся сверху.","",
               mdrow("Кабель","Пост","Прибор","Датчик","Обеспечение"),"|---|---|---|---|---|"]
        for p in v["posts"]:
            rows.append(mdrow(p["cable_no"],p["name"],p["indicator"],p["sensor"],p["supply"]))
    rows.extend(["","Учебный пример. Плоскость панели общая. Зоны независимых постов считаются по предельным размерам. "
                 "Вид сзади получен из координат лицевой стороны с учётом допуска ширины шкафа. "
                 "Положение кабеля вдоль глубины, помехи и снятие проверены для повторяемого узла по исходникам МЧ.",
                 "","Участки комплекса получены из выписки Э3. Код участка прибора из Э5 сохраняется отдельно. "
                 "По одному кабелю на каждый пост. Ведомость на месте относится только к непоставляемым принадлежностям "
                 "и кабелю монтажа. Корпус шкафа, панели и датчики считаются исходным оснащением постов.",
                 "","Проверка не охватывает обмер, прочность, тепловой режим, требования к токоведущим частям и электробезопасность.",
                 ""])
    return "\n".join(rows)


def build(source,destination,*,unit,cable,check_only=False,font_path=None,draft_osifont=False,print_svg=False):
    data=read_inputs(source,unit,cable)
    v=assess(*data)
    v["check_only"]=check_only
    with publish(Path(destination),*data[:2]) as folder:
        (folder/"REVIEW.md").write_text(review(v),encoding="utf-8")
        if v["ok"]:
            write_csv(folder/"connections.csv",LINKS,v["links"])
            write_csv(folder/"needed.csv",("Код","Наименование","Кол.","Основание"),
                      [(t["code"],t["name"],t["count"],t["basis"]) for t in v["needed"]])
            write_csv(folder/"placement.csv",("Пост","X спереди","X сзади","±X сзади","Y прибора","Y датчика"),
                      [(t["name"],*(number(t[k]) for k in ("x_front","x_rear","x_rear_dev","y","sensor_y")))
                       for t in v["spans"]])
            if not check_only:
                from stationprint import draw
                v["drawings"]=draw(folder,data,v,font_path,draft_osifont,print_svg)
        v["sha256"]=fingerprints({f.name:f for f in sorted(folder.iterdir())})
        write_json(folder/"checks.json",v)
    return v


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path,help="Исходные данные комплекса")
    cli.add_argument("destination",type=Path)
    cli.add_argument("--unit",type=Path,required=True,help="Источник Э5 и МЧ")
    cli.add_argument("--cable",type=Path,required=True,help="Кабель и спецификация")
    cli.add_argument("--check-only",action="store_true")
    print_arguments(cli)
    try:
        v=build(**vars(cli.parse_args()))
    except (ValueError,OSError,csv.Error,subprocess.CalledProcessError) as err:
        print("Проверь данные и средства вывода. "+str(err),file=sys.stderr)
        return 2
    for m in v["issues"][:16]:
        print(m["code"],m["at"],file=sys.stderr)
    print(v["designation"],"· связей",len(v["links"]),"· замечаний",len(v["issues"]))
    return int(not v["ok"])


if __name__=="__main__":
    sys.exit(main())
