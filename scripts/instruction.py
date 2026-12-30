"""Сверить и подготовить учебную ИМ щитового индикатора и пустой протокол монтажа."""
import argparse
import csv
from pathlib import Path
import sys

from cable_checks import set_id
from drawing_print import print_arguments
import e5
import installation
from instruction_content import HEADINGS, TITLE, aids, compose
from instruction_model import DOCS, PROFILE, audit
from instruction_record import blank, numbered, plan, reconcile
from shopdata import fingerprints, load, markdown_cell, mdrow, publish, require, write_csv, write_json


def read_inputs(source,cable,measured=None):
    data=e5.read_inputs(source,cable)
    files,hashes=data[:2]
    extra={"instruction.json":Path(source)/"instruction.json"}
    if measured is not None:
        extra["observations.json"]=Path(measured)
    files.update(extra)
    hashes.update(fingerprints(extra))
    return data,load(extra["instruction.json"])


def assess(data,m):
    """The manual follows the same drawing, harness and interface gates as E5."""
    external=e5.assess(*data)
    issues=list(external["issues"])
    if not issues:
        issues.extend(audit(data,m))
    hashes=dict(data[1])
    v=dict(profile=PROFILE,title=TITLE,designation=data[2]["designation"]+"ИМ",revision=data[2]["version"],
           input_sha256=hashes,source_id=set_id(hashes),ok=not issues,issues=issues,form_rows=0,
           mechanical_checks=external["mechanical_checks"],full_pairs=external["full_pairs"],
           field_pairs=external["field_pairs"],lines=external["lines"])
    if v["ok"]:
        mount=installation.assess(*data[:-1])
        if mount["observations"]:
            v["panel_check"]=dict(view=mount["observations"]["view"],
                                  dimensions=len(mount["observations"]["dimensions"]))
        v.update(designation=m["designation"],revision=m["revision"],basis=m["ve"],
                 separate_reason=m["separate_reason"],depths=mount["routing"]["phases"])
    return v


def prepare(data,m,v):
    """Every requested observation has a unique ID and an actual clause in the draft."""
    pages=compose(data,m,v)
    tables=aids(data,m,v)
    groups=plan(data,m)
    points=numbered(groups)
    clauses={b.clause:i for i,(_,items) in enumerate(pages,1) for b in items if b.clause}
    require(len(points)==sum(len(pts) for _,_,pts in groups),"Повтор кода строки протокола")
    require(all(pt.clause in clauses for pt in points.values()),"Протокол ссылается на отсутствующий пункт")
    v.update(form_rows=len(points),clauses=clauses,sections=list(HEADINGS),
             forms=[dict(code=k,heading=title,rows=len(items)) for k,title,items in groups])
    return pages,tables,groups


def review(v):
    lines=[f'# {v["designation"]} · версия {v["revision"]}',"",v["profile"]+".","",
           f'Состав исходных данных `{v["source_id"]}`.',""]
    if v["issues"]:
        lines += ["**Сверка выявила расхождения или неполные данные.** Печатные документы не выпущены.","",
                  mdrow("Код","Где","Дано","Сверить"),"|---|---|---|---|"]
        for issue in v["issues"]:
            lines.append(mdrow(issue["code"],issue["at"],issue.get("actual",issue.get("available")),
                               issue.get("expected",issue.get("required"))))
        lines.append("")
    if v["form_rows"]:
        lines += ["## Условия отдельной ИМ","",markdown_cell(v["separate_reason"]),"",
                  "Основание — выписка из "+markdown_cell(v["basis"]["basis"])+". "
                  "Подлинность, полноту ВЭ и наличие подлинников проверяют отдельно.","",
                  mdrow("Для чего","Ссылка из выписки"),"|---|---|"]
        for role,name in DOCS.items():
            lines.append(mdrow(name,v["basis"][role]))
        lines+=["","## Участок монтажа","",
                f'Сверено расчётных границ МЧ — {v["mechanical_checks"]}. '
                f'Сквозных цепей по Э5 — {len(v["lines"])}. '
                f'Матрица кабеля до закрытия включает {v["full_pairs"]} пар. '
                f'Для снятого кабеля доступны {v["field_pairs"]} пар. '
                'Проверку внутренней точки экрана и четвёртой жилы подтверждают цеховые записи.',"",
                "Разделы 7 и 9 оставлены с обоснованием по заданию. "
                "Регулировку на месте и обкатку в этом исполнении не выполняют.","",
                mdrow("Лист","Этап","Строки"),"|---|---|---:|"]
        for form in v["forms"]:
            lines.append(mdrow(form["code"],form["heading"],form["rows"]))
        lines+=["",f'Всего строк — {v["form_rows"]}. '
                'Допуск к опробованию и передаче изделия оформляют отдельно.',""]
        if "panel_check" in v:
            check=v["panel_check"]
            lines += [f'Сверка с отдельным протоколом панели выполнена. Вид {check["view"]}. '
                      f'Проверено размеров — {check["dimensions"]}. '
                      'Показания из него не перенесены в протокол монтажа.',""]
        else:
            lines += ["Отдельный протокол панели не предъявлен. Фактические размеры не сверялись.",""]
    if "comparison" in v:
        r=v["comparison"]
        lines+=["## Сопоставление записей","",
                f'Из {r["total"]} строк есть наблюдения по {r["observed"]}. '
                f'Целиком в пределах или совпадают с критерием — {r["matching"]}. '
                'Сводка приведена в `comparison.csv`. Пропуски не восстановлены по другим строкам.',""]
        route=r["geometry"]["route"]
        if route["checked"]:
            state=("Для всех измерений трассы нашлось общее положение оси."
                   if route["compatible"] else "По модели МЧ эти показания несовместимы.")
        else:
            state="Для общей проверки нужны пригодные показания по строкам "+", ".join(route["pending"])+"."
        lines += ["**Совместность измерений.** "+state+" Для шпилек отдельно сопоставляют "
                  "каждый измеренный выступ с размерами крепежа и панели. "
                  "Совместность интервалов не удостоверяет реальную укладку и отсутствие натяга.",""]
        if "contact_series" in r:
            lines += ["**Сопротивления D07–D09.** Задана сверка одной серии при обеих нажатых кнопках. "
                      "Условия применимости — неизменная компенсация, устойчивые контакты "
                      "и отключение всех внешних цепей. Результат сверки — "+r["contact_series"]["status"]+". "
                      "Программа не удостоверяет условия измерений.",""]
    elif "printing" in v:
        p=v["printing"]
        lines += [f'Для проверки печати подготовлены `IM.pdf` ({len(p["pages"])} л.) и '
                  f'`protocol.pdf` ({len(p["form"])} л.). '
                  'В DOCX сохранены редактируемые абзацы и таблицы. '
                  'Проверь переносы и шрифты при повторной печати из редактора.',""]
    elif v["ok"]:
        lines+=["Проверены данные и сформирован незаполненный CSV. Печать не проверялась.",""]
    lines+=["Состояние реального изделия, квалификация исполнителей и безопасность работ не оценивались. "
            "Пределы и условия взяты из учебного задания. Сверка не заменяет измерения, "
            "разрешение на пуск и решение о приёмке.",""]
    return "\n".join(lines)


def build(source,destination,*,cable,check_only=False,records=None,measured=None,font_path=None,
          draft_osifont=False,contact_series=False):
    require(type(contact_series) is bool and (not contact_series or records is not None),
            "Для --contact-series нужен протокол --records")
    data,m=read_inputs(source,cable,measured)
    v=assess(data,m)
    v["check_only"]=check_only or records is not None
    files=dict(data[0])
    if records is not None:
        extra={"records.csv":Path(records)}
        files.update(extra)
        # Compare with the hash of the design, independent of the later observation file.
        v["input_sha256"].update(fingerprints(extra))
    with publish(Path(destination),files,v["input_sha256"]) as folder:
        if v["ok"]:
            pages,tables,groups=prepare(data,m,v)
            if records is not None:
                result=reconcile(Path(records),groups,m,v["source_id"],data=data,contact_series=contact_series)
                v["issues"].extend(result.pop("issues"))
                v.update(comparison=result,ok=not v["issues"])
                points=numbered(groups)
                joint=result["geometry"]["outcomes"]
                headings=["Код","Пункт ИМ","Что проверить","Отдельно","По модели МЧ"]
                rows=[[k,pt.clause,pt.where,result["outcomes"][k],joint.get(k,"")] for k,pt in points.items()]
                if contact_series:
                    headings.append("При двух нажатых кнопках")
                    series=result["contact_series"]
                    for row in rows:
                        row.append(series["status"] if row[0] in series["rows"] else "")
                write_csv(folder/"comparison.csv",headings,rows)
            else:
                blank(folder/"protocol.csv",groups,m,v["source_id"])
                if not check_only:
                    from instruction_print import issue
                    v["printing"]=issue(folder,data,m,pages,tables,groups,v["source_id"],
                                        font_path,draft_osifont)
        (folder/"REVIEW.md").write_text(review(v),encoding="utf-8")
        v["sha256"]=fingerprints({f.name:f for f in sorted(folder.iterdir())})
        write_json(folder/"checks.json",v)
    return v


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path,help="Исходный каталог с instruction.json, МЧ и Э5")
    cli.add_argument("destination",type=Path,help="Новый каталог результата")
    cli.add_argument("--cable",type=Path,required=True,help="Каталог кабеля со спецификацией")
    cli.add_argument("--check-only",action="store_true",help="Сверка и таблица без печати")
    cli.add_argument("--measured",type=Path,help="Отдельный протокол разметки щита для проверки МЧ")
    cli.add_argument("--records",type=Path,help="Сопоставить копию protocol.csv с записями без печати")
    cli.add_argument("--contact-series",action="store_true",
                     help="Для D07–D09 подтверждаю одну серию на отключённом датчике "
                          "без нагрузки с устойчивыми контактами и неизменной компенсацией проводов")
    print_arguments(cli,svg=False)
    try:
        v=build(**vars(cli.parse_args()))
    except (ValueError,OSError,csv.Error) as err:
        print("Проверь исходные данные и средства вывода. "+str(err),file=sys.stderr)
        return 2
    for row in v["issues"][:16]:
        print(row["code"],row["at"],file=sys.stderr)
    print(v["designation"],"· строк",v["form_rows"],"· замечаний",len(v["issues"]))
    return int(not v["ok"])


if __name__=="__main__":
    sys.exit(main())
