"""Раскрой одиночных проводов и целых кабелей по остаткам без сращивания."""
import argparse
from collections import Counter
import csv
from pathlib import Path
import sys

from cable_checks import set_id
from drawing_print import print_arguments
from reel_model import band, inputs, mm
from reel_plan import REASONS, OK, check_plan, group, optimise, required_lots, reserve
from reel_records import RECORDS, TRACE, forms, reconcile, trace_rows
from reel_snapshot import continue_order, project
from shopdata import fingerprints, integer, mdrow, publish, require, write_csv, write_json

MATERIAL = ("Каталог","Ред. каталога","Марка")
IDENTITY = ("Изделие","Ред.","Экз.","Поз.","Проводник")
LIMITS = (
    "Рабочая ведомость. Длины заготовок приняты по данным учебных сборок.",
    "Одна строка складского среза означает цельный непрерывный отрезок. Перемычки и сращивания не допускаются в этом задании.",
    "Потери с двух торцов вычитаются один раз. В них включена подготовка торцов. На каждую заготовку учтена отдельная потеря при резе.",
    "Раскрой рассчитан по нижней границе запаса и верхней границе расхода. Заготовки режут на номинал в пределах допуска.",
    "Склад, заготовки, фактическое состояние материала и разрешение партий сверяют до работы. Изменения в складские данные не вносятся."
)


def material(k):
    return k.catalog,k.revision,k.code


def detail(p):
    return p.designation,p.revision,p.unit,p.pos,p.mark


def summary(choices, pieces, reels, runs, rules, plan, extras):
    rows = []
    issues = []
    for a in choices:
        k = a.material
        missing,number,risk,reel_count,capacity = a.score
        rows.append(dict(catalog=k.catalog,revision=k.revision,code=k.code,label=a.allocation[0][0].label,
                         blanks=len(a.allocation),nominal_mm=mm(sum(p.nominal for p,r in a.allocation)),
                         available_mm=mm(a.available),required_mm=mm(a.required),unplaced=number,
                         unplaced_mm=mm(missing),states=a.states,scope=rules[k].scope,
                         status=a.status,loss_score_mm=mm(risk),opened=reel_count,touched_mm=mm(capacity)))
        if a.status!=OK:
            issues.append(dict(code=a.status,at=k.code,detail=REASONS[a.status]))
    return dict(order=plan["id"],revision=plan["revision"],snapshot=plan["snapshot"],
                process=plan["process"],process_revision=plan["process_revision"],
                pieces=len(pieces),units=len({p.unit for p in pieces}),reels=len(reels),
                excluded=sum(bool(r.excluded(rules)) for r in reels),materials=rows,issues=issues,
                ancillary=extras,opened=None if issues else len(runs),
                returns=None if issues else dict(Counter(run.fate for run in runs)),limits=LIMITS)


def blank_rows(runs, rules):
    for run in runs:
        r = run.reel
        k = r.material
        rule = rules[k]
        amount = 0
        for n,p in enumerate(run.cuts,1):
            amount += reserve(p,rule)
            yield (r.reel,*material(k),r.lot,n,*detail(p),mm(p.nominal),mm(p.dev),
                   band(rule.kerf,rule.error),mm(amount),mm(r.available(1)-amount))


def write_data(folder, choices, runs, rules, reels, pieces, report):
    write_csv(folder/"demand.csv",(*IDENTITY,*MATERIAL,"Наименование","Длина, мм","Допуск ±, мм"),
              [(*detail(p),*material(p.material),p.label,mm(p.nominal),mm(p.dev))
               for p in sorted(pieces,key=lambda p:p.key)])
    write_csv(folder/"other.csv",("Изделие","Ред.","Поз.","Марка","Вне раскроя проводников","Всего, мм"),
              report["ancillary"])
    write_csv(folder/"supply.csv",("Бухта",*MATERIAL,"Партия","Длина, мм","Начало, мм","Конец, мм",
              "Доступно мин., мм","Доступно макс., мм","Причина исключения"),
              [(r.reel,*material(r.material),r.lot,band(r.length,r.error),mm(r.head),mm(r.tail),
                mm(r.available(1)),mm(r.available(-1)),r.excluded(rules)) for r in reels])
    write_csv(folder/"summary.csv",(*MATERIAL,"Одна партия на","Заготовок","По СП, мм",
              "Доступно мин., мм","Потребность макс., мм","Не размещено, шт.","Не размещено, мм","Итог"),
              [(v["catalog"],v["revision"],v["code"],v["scope"],v["blanks"],v["nominal_mm"],v["available_mm"],
                v["required_mm"],v["unplaced"],v["unplaced_mm"],REASONS[v["status"]]) for v in report["materials"]])
    if report["records"] is not None:
        if report["ok"]:
            write_csv(folder/"trace.csv",TRACE,trace_rows(report["records"]["measurements"]))
        write_csv(folder/"balance.csv",("Бухта","Партия","Марка","Замер, мм","Невязка, мм",
                  "Граница ±, мм","Оценка длины"),
                  [(v["reel"],v["lot"],v["code"],v["reading_mm"],v["residual_mm"],v["bound_mm"],v["action"])
                   for v in report["records"]["returns"]])
    elif report["issues"]:
        rows = []
        for a in choices:
            key,rule = a.material,rules[a.material]
            lots = required_lots(a,rule)
            for p,r in a.allocation:
                if not r:
                    rows.append((*material(key),*detail(p),mm(reserve(p,rule)),
                                 lots.get(group(p,rule.scope),", ".join(rule.lots)),REASONS[a.status]))
        write_csv(folder/"shortage.csv",(*MATERIAL,*IDENTITY,"Цельный запас с резом, мм",
                  "Партия с учётом уже распределённых заготовок","Причина"),rows)
    elif report["mode"]=="plan":
        write_csv(folder/"cuts.csv",("Бухта",*MATERIAL,"Партия","Порядок",*IDENTITY,
                  "Резать, мм","Допуск ±, мм","Потеря, мм","Зарезервировано всего, мм","Останется мин., мм"),
                  blank_rows(runs,rules))
        write_csv(folder/"returns.csv",("Бухта",*MATERIAL,"Партия","Заготовок","Остаток мин., мм",
                  "Остаток макс., мм","Порог, мм","Прогноз"),
                  [(v.reel.reel,*material(v.reel.material),v.reel.lot,len(v.cuts),mm(v.low),mm(v.high),
                    mm(rules[v.reel.material].keep),v.fate) for v in runs])
        forms(folder,report["identity"],runs,rules)


def review(v):
    if v["mode"]=="records":
        status = "Замеры согласуются с планом и длинами бухт." if v["ok"] else "Сверка записей выявила замечания."
    else:
        status = "Задание полностью размещено." if v["ok"] else "Раскрой к исполнению не выдан."
    lines = [f'# Раскрой · {v["order"]} · версия {v["revision"]}',"",status,"",
             f'Заказано экземпляров {v["units"]}, заготовок {v["pieces"]}. Срез {v["snapshot"]} '
             f'содержит отрезков {v["reels"]}, исключено {v["excluded"]}.',
             f'Условия {v["process"]}, версия {v["process_revision"]}.',"",
             mdrow("Каталог / ред.","Марка","Шт.","Номинал, мм","Нужно до, мм","В наличии от, мм","Не размещено, шт.","Оценка"),
             mdrow(*(["---"]*8))]
    for item in v["materials"]:
        lines.append(mdrow(item["catalog"]+" / "+item["revision"],item["code"],item["blanks"],
                           item["nominal_mm"],item["required_mm"],
                           item["available_mm"],item["unplaced"],REASONS[item["status"]]))
    if v["records"] is not None:
        r = v["records"]
        lines += ["","## Фактические записи","",
                  f'Проверено записей реза {len(r["measurements"])} и остатков {len(r["returns"])}. '
                  "Повторного задания на раскрой нет."]
        if v["ok"]:
            lines += ["В trace.csv сохранены номер реза, партия и замер каждой заготовки для сверки при установке."]
        lines.extend(f'- {i["code"]} · {i["at"]} · {i["detail"]}' for i in v["issues"])
    elif v["issues"]:
        lines += ["","В shortage.csv даны цельные отрезки для дополнения рассчитанного варианта. "
                  "К ним нужно добавить подготовку торцов и погрешность новой бухты. "
                  "Не уменьшай номинал для устранения дефицита. При смене партии пересчитай весь заказ."]
    elif v["mode"]=="plan":
        lines += ["",f'Использовано бухт по плану {v["opened"]}. Разметку веди по номиналам cuts.csv. '
                  "Прогноз returns.csv перепроверь по фактическим остаткам.",
                  "Замеры не представлены. Приёмка, списание и возврат не подтверждены."]
    else:
        lines += ["","Выполнена расчётная проверка без выдачи рабочего плана."]
    if len(v["history"])>1:
        lines += ["",f'Предыдущий заказ {v["history"][-2]["order"]}. '
                  f'Проверено разрешений на использование остатков {len(v["released"])}.']
    if v["next"] is not None:
        lines += ["","## Проект передачи остатков","",
                  f'Срез {v["next"]["snapshot"]} в next-stock.csv. Подготовлено к осмотру '
                  f'{len(v["next"]["pending"])} отрезков в release.csv. Сводка расхода по бухтам в movement.csv.',
                  "Все новые остатки на карантине. Для дальнейшего раскроя заполни копию release.csv "
                  "по разрешённым после осмотра отрезкам. Значения торцевых потерь в проекте до осмотра условно нулевые."]
    if v["ancillary"]:
        lines += ["","Лента учтена отдельно в other.csv. Она не распределялась по бухтам проводников."]
    lines += ["","## Границы расчёта","",*("- "+item for item in LIMITS),"","Идентификатор расчёта","",v["identity"],""]
    return "\n".join(lines)


def build(source, destination, *, loom=None, cable=None, panel=None, order=None, stock=None,
          records=None, check_only=False, font_path=None, draft_osifont=False, states=50_000,
          next_snapshot=None, previous=None, release=None):
    require(next_snapshot is None or records,"Для следующего среза укажи --records")
    require(not release or previous,"Для допуска остатков укажи --previous")
    if previous:
        require(stock is None,"С --previous остатки берутся только из предыдущей сверки")
        stock = Path(previous)/"next-stock.csv"
    integer(states,"Предел состояний",1,500_000)
    require(not (check_only or records) or not (font_path or draft_osifont),
            "Для сверки без печати шрифт не нужен")
    files,hashes,plan,rules,reels,pieces,extras = inputs(source,loom=loom,cable=cable,panel_dir=panel,
                                                       order=order,stock=stock)
    reels,chain,pending,released = continue_order(previous,release,files,hashes,reels,plan,pieces,next_snapshot)
    choices = optimise(pieces,reels,rules,states)
    runs = check_plan(choices,pieces,reels,rules)
    report = summary(choices,pieces,reels,runs,rules,plan,extras)
    report["identity"] = set_id({"files":hashes,"cuts":list(blank_rows(runs,rules))})
    report["mode"] = "records" if records else ("check" if check_only else "plan")
    report.update(history=chain,released=released,records=None,next=None)
    if records:
        require(not report["issues"],"Нужен исходный полный план и тот же срез склада")
        observations = {"records/"+n:Path(records)/n for n in RECORDS}
        files.update(observations)
        hashes.update(fingerprints(observations))
        actual = reconcile(report["identity"],runs,rules,list(observations.values()))
        report["records"] = actual
        report["issues"].extend(actual["issues"])
    report["ok"] = not report["issues"]
    report["input_sha256"] = hashes
    with publish(Path(destination),files,hashes) as folder:
        if next_snapshot and report["ok"]:
            report["next"] = project(folder,next_snapshot,reels,pending,report)
        write_data(folder,choices,runs,rules,reels,pieces,report)
        (folder/"REVIEW.md").write_text(review(report),encoding="utf-8")
        if report["mode"]=="plan":
            from reel_print import draw
            report["printing"] = draw(folder,report,runs,rules,font_path,draft_osifont)
        report["sha256"] = fingerprints({p.name:p for p in sorted(folder.iterdir())})
        write_json(folder/"checks.json",report)
    return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path,help="Каталог order.json, process.json, stock.csv")
    cli.add_argument("destination",type=Path,help="Новый каталог результатов")
    for option,label in (("loom","жгута"),("cable","кабеля"),("panel","панели МЭ")):
        cli.add_argument("--"+option,type=Path,help="Каталог исходников "+label)
    cli.add_argument("--order",type=Path,help="Другое задание вместо order.json")
    cli.add_argument("--stock",type=Path,help="Складская выписка вместо stock.csv")
    cli.add_argument("--records",type=Path,help="Каталог замеров по ранее выданному плану")
    cli.add_argument("--next-snapshot",help="Имя нового среза для проекта остатков после сверки")
    cli.add_argument("--previous",type=Path,help="Сверка предыдущего заказа с проектом остатков")
    cli.add_argument("--release",type=Path,help="Заполненная копия release.csv после осмотра")
    cli.add_argument("--check-only",action="store_true",help="Расчёт без выдачи задания и PDF")
    cli.add_argument("--states",type=int,default=50_000,help="Предел состояний на один точный поиск")
    print_arguments(cli,svg=False)
    try:
        v = build(**vars(cli.parse_args()))
    except (ValueError,OSError,csv.Error,RuntimeError) as err:
        print("Проверь данные и средства вывода. "+str(err),file=sys.stderr)
        return 2
    for issue in v["issues"][:16]:
        print(issue["at"],issue["detail"],file=sys.stderr)
    print(v["order"],"· отрезков требуется",v["pieces"],"· замечаний",len(v["issues"]))
    return int(not v["ok"])


if __name__=="__main__":
    sys.exit(main())
