"""Прибор в щите. Проверка посадки, подключения, обслуживания и выпуска МЧ."""
import argparse
import csv
from math import ceil, floor
from pathlib import Path
import subprocess
import sys

from cable_model import object_input
from drawing_print import print_arguments
from fitfield import observations
from fitmodel import Audit, audit_mount
from fitroute import audit_route
from shopdata import (fingerprints, load, mdrow, number, publish, require, table, text,
                      token, write_csv, write_json)
from specmodel import check_assembly, validate

BASE=("unit.json","interface.json","panel.json","routing.json","provision.csv")
SUPPLY=("МЧ","Вер.","Поз.","Вид","Обозначение","Наименование","Кол.","Поставка","Основание")
LIMITS=[
    "Учебная модель. Все численные ограничения заданы исходниками, их применимость к реальному изделию требует подтверждения.",
    "Панель плоская, шпильки перпендикулярны ей. Установка без поворота и упругой деформации. Учтены независимые предельные размеры.",
    "Учитываются габариты, ход разъёма и геометрия крепления. Усилия, прочность, вибрация, электрическая безопасность, ресурс и нагрев требуют своих расчётов.",
    "По кабелю проверен один плоский маршрут с двумя поворотами на 90°. Снятие только по одному концу после освобождения обеих скоб. Работа с подвижной дверцей не моделируется.",
    "Проверка местных препятствий консервативна. Выход за расчётную границу требует уточнения места, формы или допусков.",
    "Привязка отверстий индивидуальная от общей базы. Погрешности координат заданы предельными величинами. Вращение группы в расчёт не входит.",
    "Внешний вид и тип ответной части, комплектность, марки и маркировку сверь с подлинными документами. Сравнение файлов не заменяет контроль изделия."
]


def inputs(source,cable,measured=None):
    files={name:Path(source)/name for name in BASE}
    if measured:
        files["observations.json"]=Path(measured)
    files["cable/spec.json"]=Path(cable)/"spec.json"
    hashes=fingerprints(files)
    d,f,p,r=[load(files[key]) for key in BASE[:4]]
    more,other,c,control,parts,rows=object_input(cable)
    files.update({"cable/"+k:v for k,v in more.items()})
    hashes.update({"cable/"+k:v for k,v in other.items()})
    spec=load(files["cable/spec.json"])
    checked=check_assembly(spec,validate(spec),c,control,parts,rows)
    return files,hashes,d,f,p,r,c,control,parts,checked


def supply(path,d,f,p,r,c,a):
    hardware="Да" if d["fixings_included"] else "Нет"
    expected=[
        ("Прибор",d["designation"],d["product"],1,"Да",d["designation"]+" ред. "+d["version"]),
        ("Шайба",f["washer_code"],"Шайба "+"×".join(map(number,d["washer_mm"])),4,hardware,f["hardware_basis"]),
        ("Гайка",f["nut_code"],"Гайка М4×0,7",4,hardware,f["hardware_basis"]),
        ("Кабель",c["designation"],c["name"],1,"Нет",c["designation"]+" ред. "+c["revision"]),
        ("Скоба",r["guide_code"],"Скоба кабельная",len(p["guides"]),"Нет",r["guide_basis"])
    ]
    seen={}
    for line,row in table(path,SUPPLY):
        where="provision.csv, строка "+str(line)
        for cell in row:
            text(cell,where)
        code,version,pos,kind,part,label,qty,included,basis=row
        require(code==d["designation"]+"МЧ" and version==d["version"],where+". Чужой МЧ")
        n=int(token(pos,"[1-5]",where))
        require(n not in seen,where+". Повтор позиции")
        count=int(token(qty,"[1-9][0-9]{0,3}",where))
        require(included in ("Да","Нет"),where+". Укажи принадлежность поставке")
        for field,x,y in zip(SUPPLY[3:],(kind,part,label,count,included,basis),expected[n-1]):
            a.match("SUPPLY",f"Позиция {n}, {field}",x,y)
        seen[n]=dict(pos=n,kind=kind,code=part,label=label,count=count,included=included=="Да",basis=basis)
    a.match("SUPPLY_SET","Перечень МЧ",sorted(seen),list(range(1,6)))
    return [seen[k] for k in sorted(seen)]


def assess(files,hashes,d,f,p,r,c,control,parts,checked):
    a=Audit()
    mount=audit_mount(d,f,p,a)
    route=audit_route(d,f,p,r,c,control,parts,a)
    lines=supply(files["provision.csv"],d,f,p,r,c,a)
    obs=None
    if "observations.json" in files:
        obs=observations(load(files["observations.json"]),d,f,p,c,a)
    evidence=[f["basis"],f["hardware_basis"],r["basis"],r["guide_basis"],r["handling_basis"],
              f'{p["code"]} ред. {p["revision"]}',f'{c["designation"]}СБ ред. {c["revision"]}']
    return dict(ok=not a.issues,issues=a.issues,capacity=a.rows,installation=mount,routing=route,
                designation=d["designation"]+"МЧ",name=d["product"],revision=d["version"],
                assumptions=LIMITS,observations=obs,items=lines,checked_spec=checked,
                input_sha256=hashes,evidence=list(dict.fromkeys(evidence)))


def decimal(x,n=3):
    return f"{x:.{n}f}".replace(".",",")


def range_text(seq):
    return decimal(floor(seq[0]*1000+1e-8)/1000)+" … "+decimal(ceil(seq[1]*1000-1e-8)/1000)


def review(v):
    mount=v["installation"]
    route=v["routing"]
    title=f'# {v["designation"]} · версия {v["revision"]}'
    docs=mdrow("Что","Позиция","Обозначение","Количество","В поставке прибора","Основание")
    lines=[title,""]
    if v["issues"]:
        lines += ["**Печать остановлена.** Остались расхождения или неподтверждённые поля.", "",
                  mdrow("Код","Где","Имеется","Требуется","Остаток"),"|---|---|---|---|---|"]
        for it in v["issues"]:
            if "margin" in it:
                lines.append(mdrow(it["code"],it["at"],decimal(it["available"]),decimal(it["required"]),
                                   decimal(it["margin"],5)))
            else:
                lines.append(mdrow(it["code"],it["at"],it["actual"],it["expected"],"—"))
        lines += ["","Остальные расчёты ниже даны для разбора исходников. Для установки они не согласованы.",""]
    else:
        lines += ["**Расхождений в пределах модели не найдено.** Сверь исходные документы и осмотри место установки.",""]
    lines += ["## Установка на панели","",
              "Размеры в миллиметрах. Границы диапазонов в этом отчёте округлены наружу до 0,001 мм. Сравнение выполнено до округления.",
              "",mdrow("№","X","Y","Смещение осей до","Радиальный запас","Остаток сверх опорного пояска"),
              "|---:|---:|---:|---:|---:|---:|"]
    for row in mount["holes"]:
        lines.append(mdrow(row["number"],*map(number,row["centre"]),decimal(row["offset_max"]),
                           decimal(row["radial_margin"]),decimal(row["support_margin"])))
    lines.extend(["",f'Пакет панели, шайбы и гайки {range_text(mount["stack_mm"])} мм. '
                  f'Выход шпильки {range_text(mount["overhang_mm"])} мм. '
                  f'Зацепление винтов М3 {range_text(mount["engagement_mm"])} мм.',""])
    tight=sorted([row for row in v["capacity"] if not row["code"].startswith("PANEL_") and row["ok"]],
                 key=lambda row:row["margin"])
    if tight:
        row=tight[0]
        lines.extend([f'Наименьший подтверждённый запас по геометрии у проверки {row["code"]} '
                      f'«{row["at"]}», {decimal(row["margin"],5)} мм. Сверь точность исходных данных.',""])
    lines += ["## Кабель и обслуживание","",
              f'Между вводами {range_text(route["route_mm"])} мм. Наружный диаметр кабеля '
              f'{range_text(route["diameter_mm"])} мм. Глубины отсчитаны от лицевой плоскости щита.',
              "",mdrow("Режим","Глубина оси","Прямой выход сверху","Снизу","Между дугами","Нужная глубина с зазором"),
              "|---|---|---|---|---|---|"]
    for item in route["phases"]:
        lines.append(mdrow(item["phase"],*[range_text(item[key]) for key in
                          ("spine_mm","upper_mm","lower_mm","straight_mm")],
                          decimal(ceil(item["min_wall_mm"]*1000)/1000)))
    lines.extend(["","Сопоставь карту с фактическим положением зажимов. На обслуживании обе скобы сняты. "
                  "Схема допускает технологическую перестановку по одному концу.","","## Состав для установки","",
                  docs,"|---|---:|---|---:|---|---|"])
    for part in v["items"]:
        lines.append(mdrow(part["label"],part["pos"],part["code"],part["count"],
                           "Да" if part["included"] else "Нет",part["basis"]))
    lines.extend(["","## Исходные данные и границы","",*("- "+s for s in v["evidence"]),""])
    obs=v["observations"]
    if obs:
        lines.extend([f'Источник замеров «{obs["source"]}». Проверено размеров {len(obs["dimensions"])}. '
                      f'Лучший общий запас группы при допустимом переносе {decimal(obs["best_residual_mm"],5)} мм.',
                      "",obs["status"],""])
    else:
        lines.extend(["Фактические размеры панели и кабеля не представлены.",""])
    return "\n".join([*lines,*("- "+s for s in LIMITS),""])


def worksheets(folder,report):
    write_csv(folder/"margins.csv",("Проверка","Объект","Имеется, мм","Требуется, мм","Условие","Запас, мм","Результат"),
              [(t["code"],t["at"],decimal(t["available"],7),decimal(t["required"],7),">" if t["strict"] else "≥",
                decimal(t["margin"],7),"Есть" if t["ok"] else "Проверить") for t in report["capacity"]])
    if report["observations"]:
        write_csv(folder/"field.csv",("Размер","Номинал","Допуск ±","По записи","Погрешность ±","Запас","Оценка"),
                  [(x["at"],*(decimal(x[k],6) for k in ("nominal","tolerance","value","uncertainty","margin")),
                    x["status"]) for x in report["observations"]["dimensions"]])
    if report["ok"]:
        write_csv(folder/"needed.csv",("Поз.","Обозначение","Наименование","Кол.","Основание"),
                  [(x["pos"],x["code"],x["label"],x["count"],x["basis"]) for x in report["items"] if not x["included"]])


def build(source,destination,*,cable,measured=None,check_only=False,font_path=None,draft_osifont=False,print_svg=False):
    data=inputs(source,cable,measured)
    report=assess(*data)
    report["check_only"]=check_only
    with publish(Path(destination),*data[:2]) as folder:
        worksheets(folder,report)
        (folder/"REVIEW.md").write_text(review(report),encoding="utf-8")
        if report["ok"] and not check_only:
            from installprint import draw
            report["drawing"]=draw(folder,data,report,font_path,draft_osifont,print_svg)
        report["sha256"]=fingerprints({f.name:f for f in sorted(folder.iterdir())})
        write_json(folder/"checks.json",report)
    return report


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path,help="Исходный каталог щита и прибора")
    cli.add_argument("destination",type=Path,help="Новый каталог результата")
    cli.add_argument("--cable",type=Path,required=True,help="Кабель, поставляемый отдельно, со спецификацией")
    cli.add_argument("--measured",type=Path,help="Запись независимых измерений")
    cli.add_argument("--check-only",action="store_true",help="Выполнить расчёт без выпуска листов")
    print_arguments(cli)
    try:
        report=build(**vars(cli.parse_args()))
    except (ValueError,OSError,csv.Error,subprocess.CalledProcessError) as err:
        print("Проверь данные и средства вывода. "+str(err),file=sys.stderr)
        return 2
    for row in report["issues"][:16]:
        print(row["code"],row["at"],file=sys.stderr)
    print(report["designation"],"· расчётных границ",len(report["capacity"]),"· замечаний",len(report["issues"]))
    return int(not report["ok"])


if __name__=="__main__":
    sys.exit(main())
