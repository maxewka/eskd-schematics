"""Жгут или кабельная сборка. СБ, раскрой, заделка и контроль независимой таблицей."""
import argparse
import csv
from pathlib import Path
import subprocess
import sys

import continuity
import continuity_view
from cable_checks import forms, reconcile, set_id
from cable_drawing import Assembly
from cable_model import audit, object_input
from drawing_print import print_arguments
from shopdata import (digest, dimension, fingerprints, mdrow, number, publish, require,
                      write_csv, write_json)
from shopproof import issue_sheet
from wiring import natural

LIMITS=[
    "Учебный профиль для прямых соединений без спаек, ответвителей и электронной начинки.",
    "Сверены данные файлов. Независимость контрольного документа и соответствие каталога реальным частям проверяет конструктор.",
    "Трасса развёрнута на плоскости. Длины заданы по оси между торцами вводов и развилками.",
    "Концевые участки включают длину до контакта и зачистку. Наихудшие отклонения участков складываются.",
    "Раскрой даёт чистый номинальный расход. Потери производства и закупочный запас сюда не входят.",
    "До выпуска проверь спецификацию, способ маркирования, технологию обжима, доступ, крепление и изгиб в изделии.",
    "Сведения о фактических испытаниях, сопротивлении изоляции и приёмке из результата проверки файлов не следуют."
]


def workshop_files(folder,d,parts,report):
    def length(x):
        return dimension((x["nominal_mm"],x["deviation_mm"]))
    write_csv(folder/"cut.csv",("Проводник","Поз.","Код материала","Путь","По оси, мм","Заготовка, мм",
              "Запас до нижней границы, мм","Запас до верхней границы, мм","Факт, мм","Запись"),
              [(c["mark"],c["pos"],parts[c["pos"]]["code"]," — ".join(c["route"]["points"]),
                length(c["route"]),length(c),number(c["remaining_short_mm"]),number(c["remaining_long_mm"]),
                "","") for c in report["cuts"]])
    write_csv(folder/"sections.csv",("Начало","Конец","Длина, мм","Рабочих проводников","Факт, мм"),
              [(r["a"],r["b"],dimension(r["length"]),r["conductors"],"") for r in report["sections"]])
    write_csv(folder/"materials.csv",("Поз.","Код","Наименование","По составу","Расчёт","Ед."),
              [(pos,p["code"],p["label"],number(p["quantity"]),number(report["consumption"][pos]),p["unit"])
               for pos,p in sorted(parts.items())])
    write_csv(folder/"terminal.csv",("Контакт","Второй конец","Цепь","Проводник","Жила","Цвет","Сечение, мм²",
              "Поз. контакта","Код контакта","Зачистка, мм","Инструмент","Состояние"),
              [(e["addr"],e["peer"],e["net"],e["mark"],e["core"],e["color"],number(e["section"]),
                e["contact"],parts[e["contact"]]["code"],dimension(e["strip"]),e["tool"],"")
               for e in sorted(report["ends"],key=lambda e:natural(e["addr"]))])
    rows=[]
    for ref,port in d["ports"].items():
        body=parts[port["pos"]]
        for view,key,name in ((body["part"]["face"],body["part"]["key"],"стыковка"),
                              (port["view"],port["key"],"монтаж")):
            for i,line in enumerate(view,1):
                for j,pin in enumerate(line,1):
                    rows.append((ref,body["code"],name,key,body["part"]["turn"],i,j,pin,
                                 "свободно" if pin in port["spare_pins"] else "занято"))
    write_csv(folder/"pinout.csv",("Обозначение","Корпус","Сторона","Ключ","Ось поворота",
              "Ряд сверху","Место слева","Контакт","Назначение"),rows)
    if d["cable"]:
        cable=d["cable"]
        write_csv(folder/"ends.csv",("Разъём","Снятие оболочки, мм","Экран","Поз. заделки",
                  "Резервные жилы и позиции изоляции","Запись"),
                  [(ref,dimension(cable["jackets"][ref]),cable["shield"].get(ref,{}).get("action","нет"),
                    cable["shield"].get(ref,{}).get("pos",""),
                    ", ".join(f"{n} (поз. {points[ref]})" for n,points in cable["spares"].items()),"")
                   for ref in d["layout"]])


def review(d,control,report):
    ok=not report["issues"]
    doc=f'{d["designation"]} · ред. {d["revision"]}'
    state="Расхождений в проверенных данных не выявлено." if ok else "Выпуск остановлен."
    lines=[f'# {d["name"]} · {doc}',"",state,"",
           "Основание для обозначений — "+d["source"]+", ред. "+d["source_revision"]+". "
           "Контроль цепей по "+control["basis"]+", ред. "+control["basis_revision"]+". "
           "Данные комплектующих по "+d["catalog"]+", ред. "+d["catalog_revision"]+".",""]
    if report["issues"]:
        lines.extend(["## Что исправить","",mdrow("Код","Где","Что сверить"),"|---|---|---|"])
        lines.extend(mdrow(i["code"],i["at"],i["detail"]) for i in report["issues"])
        lines.append("")
    if report.get("records"):
        rec=report["records"]
        sample=(rec["specimen"] or "Не указан").replace("[","&#91;").replace("]","&#93;")
        lines.extend(["## Сверка представленных записей","",mdrow("Образец","Ожидалось","Записано","Совпало"),
                      "|---|---:|---:|---:|",mdrow(sample,rec["expected"],
                      rec["recorded"],rec["matching"]),""])
        lines.extend(["Матрица с переходами к расхождениям — continuity.html.","",*continuity.review(rec["analysis"])])
        if rec["missing"]:
            lines.extend(["Нет наблюдений по следующим парам.","",
                          *["- "+a+" — "+b for a,b in rec["missing"]],""])
    if ok:
        lines.extend(["## Раскрой, мм","",
            mdrow("Позиция","Проводник","Путь","По оси","Заготовка","До минимума","До максимума"),
            "|---|---|---|---:|---:|---:|---:|"])
        for c in report["cuts"]:
            route=c["route"]
            lines.append(mdrow(c["pos"],c["mark"]," — ".join(route["points"]),
                dimension((route["nominal_mm"],route["deviation_mm"])),
                dimension((c["nominal_mm"],c["deviation_mm"])),number(c["remaining_short_mm"]),
                number(c["remaining_long_mm"])))
        lines.extend(["","Значение в последних двух графах показывает наименьший остаток после учёта "
                      "допусков трассы, заготовки и допустимой длины обоих концов.",
                      "Зачистку повторно к заготовке не добавлять.",""])
        if report.get("forms"):
            form=report["forms"]
            lines.extend(["## Работа с файлами","",
                "1. Сверить материалы и корпуса по materials.csv, ключи по pinout.csv. Взять вид со стороны монтажа.",
                "2. Заготовки отмерить по cut.csv. Длины участков сверить с sections.csv и СБ.",
                "3. Обработать концы по terminal.csv и СБ."+
                (" Снятие оболочки, резерв и экран сверить по ends.csv." if d["cable"] else ""),
                "4. До закрытия кожухов проверить сборку по inspection.csv. Не вскрывать изоляцию резервных жил ради прозвонки.",
                "5. Проверять только отдельно снятую и обесточенную сборку по применимой методике. "
                "До установки кожухов обеспечить доступ к экрану, если он предусмотрен. "
                "Сверить связь с обоими корпусами. Испытательный режим здесь не назначен.",
                f'6. В continuity.csv запланировано {form["pairs"]} пар. Ожидается связь по {form["closed"]}, '
                f'отсутствие связи по {form["open"]}. Записывать только фактические наблюдения в копию бланка.',""])
        else:
            lines.extend(["Выполнена проверка исходных файлов без построения листа.",""])
    lines.extend(["## Границы проверки","",*["- "+s for s in LIMITS],""])
    return "\n".join(lines)


def build(source,destination,*,check_only=False,records=None,font_path=None,draft_osifont=False,print_svg=False):
    files,stamp,d,control,parts,rows=object_input(source)
    report=audit(d,control,parts,rows)
    report.update(kind=d["kind"],designation=d["designation"],revision=d["revision"],set_sha256=set_id(stamp),
                  check_only=check_only,limits=LIMITS)
    if records:
        require(not report["issues"],"Сначала устрани расхождения исходной документации")
        files["records"]=Path(records)
        stamp["records"]=digest(files["records"])
        original={k:v for k,v in stamp.items() if k!="records"}
        result=report["records"]=reconcile(files["records"],d,control,original)
        report["issues"].extend(result["issues"])
    report.update(input_sha256=stamp,ok=not report["issues"])
    with publish(Path(destination),files,stamp) as folder:
        if records:
            continuity_view.write(folder,d,report["set_sha256"],control,result)
        if report["ok"] and not check_only:
            report["drawing"]=issue_sheet(folder,"SB",lambda f:Assembly(d,parts,f),font_path,
                                          draft_osifont,print_svg)
            workshop_files(folder,d,parts,report)
            report["forms"]=forms(folder,d,control,{k:v for k,v in stamp.items() if k!="records"})
        (folder/"REVIEW.md").write_text(review(d,control,report),encoding="utf-8")
        report["sha256"]=fingerprints({f.name:f for f in sorted(folder.iterdir())})
        write_json(folder/"checks.json",report)
    return report


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path,help="Исходный каталог из пяти файлов")
    cli.add_argument("destination",type=Path,help="Новый каталог результата")
    cli.add_argument("--check-only",action="store_true",help="Только проверка данных")
    cli.add_argument("--records",type=Path,help="Копия заполненного бланка continuity.csv")
    print_arguments(cli)
    try:
        result=build(**vars(cli.parse_args()))
    except (ValueError,OSError,csv.Error,subprocess.CalledProcessError) as err:
        print("Проверь данные и средства вывода. "+str(err),file=sys.stderr)
        return 2
    if not result["ok"]:
        for item in result["issues"][:12]:
            print(item["code"],item["at"],item["detail"],file=sys.stderr)
        return 1
    print(result["designation"],"· заготовок",len(result["cuts"]),"· рабочих концов",len(result["ends"]))
    return 0


if __name__=="__main__":
    sys.exit(main())
