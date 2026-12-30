"""МЭ варианта В и СП. Гибкие провода в открытых пазах между пружинными колодками."""
import argparse
from collections import Counter
import csv
from pathlib import Path
import subprocess
import sys

import continuity
import continuity_view
from cable_checks import CLOSED, matrix, set_id
from drawing_print import print_arguments
from electromount import HEADER
from electromount_inputs import FILES, read_panel
from electromount_path import audit_layout
from electromount_print import print_documents, table_rows
from electromount_records import RECORDS, decimal, dimensions, forms, observations, reconcile
import electromount_trace as trace
from fitmodel import Audit
from shopdata import (dimension, fingerprints, load, mdrow, markdown_cell, number, publish, require,
                      tolerance, write_csv, write_json)


LIMITS = (
    "Учебный пример. Размеры, инструмент и ограничения взяты из вымышленных исходников.",
    "Выписки СБ, Э3 и Э4 не подтверждают фактическую ревизию, правильность исходной конструкции или сборку.",
    "Фиксация файлов проверяет их согласованность с выбранной контрольной копией. Подпись и полномочия не проверены.",
    "Расчёт плоский, четыре четверти окружности, прямые участки, неподвижная основа и открытый доступ сверху.",
    "Проверка зазоров консервативна. Отрицательный запас требует уточнить траекторию и допуски.",
    "Усилия, упругость, ресурс защёлок, доступ при формовке, нагрев и электрическая безопасность требуют своих проверок.",
    "Формы контроля относятся к изолированной пассивной панели без питания. Прозвонка не проверяет прочность изоляции.",
    "Производственную приёмку, методику измерений, подписи и разрешение на изготовление комплект не заменяет."
)


def inputs(source, baseline=None, records=None, verify=None, cuts=None):
    require(not cuts or records,"Для сверки заготовок нужны записи МЭ через --records")
    files = {f: Path(source)/f for f in FILES}
    files["control.json"] = Path(baseline) if baseline else Path(source)/"control.json"
    if records:
        files.update({"records/"+f:Path(records)/f for f in RECORDS})
        labels = Path(records)/trace.LABELS
        if cuts or labels.exists():
            files["records/"+trace.LABELS] = labels
        if cuts:
            files.update({"cuts/"+f:Path(cuts)/f for f in ("checks.json","trace.csv")})
    if verify:
        files.update({"verify/"+f:Path(verify)/f for f in ("ME.pdf","SP.pdf")})
    stamp = fingerprints(files)
    data = {k:load(files[k]) for k in FILES}
    control = load(files["control.json"])
    return files,stamp,data,control


def analyse(files, stamp, data, control):
    audit = Audit()
    panel = read_panel(data,control,audit)
    info,paths = audit_layout(panel,audit)
    identities = {k:set_id(value) for k,value in data.items()}
    identities["control.json"] = set_id(control)
    pairs = matrix(panel.matrix_source)
    counts = dict(pairs=len(pairs),closed=sum(v==CLOSED for v in pairs.values()),
                  visual=sum(1 for _ in observations(panel)),
                  dimensions=sum(1 for _ in dimensions(panel)))
    issues = list(audit.issues)
    field = None
    if "records/"+RECORDS[0] in files and not issues:
        field = reconcile({k:files["records/"+k] for k in RECORDS},panel,identities)
        labels = None
        if "records/"+trace.LABELS in files:
            labels = trace.reconcile(files,stamp,panel,data["catalog.json"],identities,field)
            if labels:
                field["issues"].extend(labels["issues"])
        field["labels"] = labels
        issues.extend(field["issues"])
    report = dict(designation=panel.job["designation"]+"МЭ",revision=panel.job["revision"],
                  basis=control["basis"],identity=set_id(identities),input_sha256=stamp,
                  actual_versions={k:d["revision"] for k,d in data.items()},
                  wires=info,spares=panel.spares,capacity=audit.rows,issues=issues,
                  planned=counts,records=field,limits=LIMITS,ok=not issues)
    return report,panel,identities,paths


def operations(panel, report):
    d,b,t = panel.job,panel.base,panel.terminal
    yield ("Основание", "Исключить питание и внешние соединения",
           "Основание "+b["plate"]["code"]+", сторона и исполнение совпали с СБ")
    for block in panel.blocks:
        pins = ", ".join(map(str,block["pins"]))
        yield (block["ref"],"Сверить маркировку "+block["code"]+" и поворот колодки",
               "Выводы сверху вниз "+pins)
    yield ("Резерв","Выделить свободные зажимы",", ".join(panel.spares))
    for w in report["wires"]:
        mark = "Провод "+w["mark"]
        yield (mark,"Отрезать "+w["part"]+", поз. "+str(w["pos"]),
               "До зачистки "+dimension(d["cut"])+" мм")
        yield (mark,"Зачистить оба конца","Зачистка "+dimension(d["strip"])+" мм, все проволоки целы")
        for key in ("a","b"):
            yield (mark+", "+w[key],"Открыть зажим ключом "+t["tool_key"]+
                   ", ввести жилу до упора, отпустить кнопку",
                   "Ввод "+dimension(t["depth"])+" мм, проволоки захвачены, выступающей меди нет")
        yield (mark,"Уложить в оба паза "+w["slot"]+", изгибы вести по оси",
               "Радиусы "+dimension(d["bend_axis"])+" мм, смещения "+dimension(d["offset"])+" мм")
    yield ("Панель","Сверить присоединения, посадку и отсутствие повреждений",
           "Осмотр и замеры по листам контроля")
    yield ("Панель","Проверить пары без питания по принятой методике",
           "Все пары сверены с Э3, проверены и свободные выводы")


def worksheets(folder, panel, identity, report):
    write_csv(folder/"margins.csv",
              ("Код","Объект","Ед.","Имеется","Условие","Требуется","Запас","Результат"),
              [(v["code"],v["at"],v["unit"],decimal(v["available"]),">" if v["strict"] else "≥",
                decimal(v["required"]),decimal(v["margin"]),"Есть" if v["ok"] else "Проверить")
               for v in report["capacity"]])
    field = report["records"]
    if field:
        continuity_view.write(folder,panel.job,report["identity"],panel.matrix_source,field["continuity"])
        if field["labels"]:
            trace.write_results(folder,field["labels"])
        write_csv(folder/"observed.csv",
                  ("Проводник","Код","Мин., мм","Макс., мм","Замер, мм","Ошибка ±, мм","Оценка","Основание","Запись"),
                  [(v["mark"],v["code"],*(decimal(v[k]) for k in ("lo","hi","value","error")),
                    v["status"],v["basis"],v["entry"]) for v in field["measurements"]])
    if not report["ok"]:
        return
    info,d = report["wires"],panel.job
    write_csv(folder/"connections.csv",HEADER,table_rows(info))
    write_csv(folder/"routing.csv",
              ("Проводник","Цепь Э3","Откуда","Куда","Пазы","Поз.","Марка","Заготовка, мм",
               "Снаружи, мм","Смещение, мм","Мин., мм","Макс., мм","Съём изоляции на конце, мм"),
              [(w["mark"],w["net"],w["a"],w["b"],w["slot"],w["pos"],w["part"],dimension(d["cut"]),
                number(w["outside"]),decimal(w["rise"]),*(decimal(h) for h in w["rise_bounds"]),
                dimension(d["strip"])) for w in info])
    count = Counter(w["pos"] for w in info)
    write_csv(folder/"materials.csv",
              ("Поз.","Марка","Наименование","Сечение, мм²","Штук","На одну, мм",
               "По СП, мм","Макс. по допуску, мм","Проводники"),
              [(pos,p["code"],p["name"],number(p["section"]),count[pos],dimension(d["cut"]),
                number(count[pos]*d["cut"][0]),number(count[pos]*tolerance(d["cut"],"Раскрой")[1]),
                ", ".join(w["mark"] for w in info if w["pos"]==pos))
               for pos,p in sorted(panel.parts.items())])
    write_csv(folder/"operations.csv",("Порядок","Место","Действие","Критерий"),
              [(i*10,*row) for i,row in enumerate(operations(panel,report),1)])
    if not field:
        forms(folder,panel,identity)
        trace.form(folder,panel,identity)


def plain(value):
    return markdown_cell(value).replace("[", "&#91;").replace("]", "&#93;")


def review(v):
    plan = v["planned"]
    lines = ["# "+v["designation"]+" · версия "+v["revision"],""]
    if v["ok"]:
        if v["mode"]=="check":
            lines.append("Исходные данные сверены. Печать не проверялась.")
        elif v["mode"]=="verify":
            lines.append("Представленные PDF МЭ и спецификации сверены с текущими исходниками.")
        else:
            lines.append("Учебные МЭ и спецификация выпущены. Печатные листы проверены.")
    else:
        lines.extend(["Проверка выявила расхождения. Выпуск листов не выполнялся.",""])
    for row in v["issues"]:
        detail = row.get("detail")
        if "margin" in row:
            detail = "запас "+decimal(row["margin"])+" "+row["unit"]
        elif "expected" in row:
            detail = f'получено {row["actual"]}, ожидалось {row["expected"]}'
        lines.append(f'- {row["code"]} · {row["at"]} · {detail}')
    lines.extend(["","## Исходные данные","",plain(v["basis"]),"",v["identity"],"",
                  mdrow("Источник","Версия"),mdrow("---","---")])
    for key,revision in v["actual_versions"].items():
        lines.append(mdrow(key,revision))
    lines.extend(["","## Расчёт проводов","",
                  mdrow("№","Пазы","Откуда","Куда","Цепь Э3","Поз.","Смещение, мм"),mdrow(*(["---"]*7))])
    for w in v["wires"]:
        lines.append(mdrow(w["mark"],w["slot"],w["a"],w["b"],w["net"],w["pos"],
                           "…".join(decimal(x) for x in w["rise_bounds"])))
    lines.extend(["","Свободны по Э3 "+", ".join(v["spares"])+".",
                  f'Проверено расчётных границ {len(v["capacity"])}. Подробности в margins.csv.',
                  "Длина по спецификации номинальная. Учти верхнюю границу при заготовке и добавь технологические потери по процессу.",
                  "","## Состояние контроля","",
                  f'По плану {plan["pairs"]} пар, в том числе {plan["closed"]} со связью. '
                  f'Замеров {plan["dimensions"]}, проверок осмотром {plan["visual"]}.'])
    f = v["records"]
    if f:
        lines.extend(["",f'Образец {plain(f["sample"] or "не указан")}. Записано пар {f["continuity"]["recorded"]}, '
                      f'замеров {len(f["measurements"])}, наблюдений {len(f["visual"])}.',"",
                      mdrow("Провод","Невязка, мм","Граница ошибки ±, мм","Согласуется"),
                      mdrow("---","---","---","---")])
        for record in f["closure"]:
            ok = record["possible"] and record["aligned"]
            lines.append(mdrow(record["mark"],decimal(record["residual"]),decimal(record["error"]),
                               "Да" if ok else "Проверить"))
        lines.extend(["","Матрица с переходами к расхождениям — continuity.html.","",
                      *continuity.review(f["continuity"]["analysis"])])
        link = f["labels"]
        if link:
            lines += ["",f'Проверена маркировка {len(link["ends"])} из {2*len(v["wires"])} концов. Результаты в ends.csv.']
            if link["cut_plan"]:
                lines += [f'Сопоставлено с замерами раскроя проводов {len(link["compared"])}. '
                          'Результаты в cut-check.csv.',"План раскроя "+link["cut_plan"]]
            else:
                lines += ["Сверка с замерами раскроя не проводилась."]
        else:
            lines += ["Маркировка концов и связь с замерами раскроя не проверялись."]
    else:
        lines.append("Наблюдения не сверены. Факт монтажа и прохождение контроля не заявлены.")
        if v["ok"]:
            lines.append("В labels.csv можно отдельно записать маркировку каждого конца по адресу зажима.")
    lines.extend(["","## Пределы проверки","",*("- "+item for item in LIMITS),""])
    return "\n".join(lines)


def build(source, destination, *, baseline=None, records=None, verify=None, check_only=False,
          font_path=None, draft_osifont=False, print_svg=False, cuts=None):
    require(not (check_only and (verify or font_path or draft_osifont or print_svg)),
            "В режиме проверки данных параметры печати не применяются")
    require(not (verify and print_svg),"Для сверки PDF параметр --print-svg не нужен")
    data = inputs(source,baseline,records,verify,cuts)
    report,panel,identity,paths = analyse(*data)
    report["mode"] = "check" if check_only else ("verify" if verify else "print")
    with publish(Path(destination),*data[:2]) as folder:
        worksheets(folder,panel,identity,report)
        if report["ok"] and not check_only:
            report["printing"] = print_documents(folder,panel,report,paths,font_path=font_path,
                                                   draft_osifont=draft_osifont,print_svg=print_svg,
                                                   verify=verify)
        (folder/"REVIEW.md").write_text(review(report),encoding="utf-8")
        report["sha256"] = fingerprints({p.name:p for p in sorted(folder.iterdir())})
        write_json(folder/"checks.json",report)
    return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path,help="Исходный каталог панели")
    cli.add_argument("destination",type=Path,help="Новый каталог результатов")
    cli.add_argument("--baseline",type=Path,help="Отдельная контрольная копия вместо control.json")
    cli.add_argument("--records",type=Path,help="Каталог continuity.csv, survey.csv, inspection.csv и при наличии labels.csv")
    cli.add_argument("--cuts",type=Path,help="Сверка замеров раскроя. Вместе с --records и labels.csv")
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--check-only",action="store_true",help="Сверка и расчёт без печати")
    mode.add_argument("--verify",type=Path,help="Сверка готовых ME.pdf и SP.pdf профиля")
    print_arguments(cli)
    try:
        result = build(**vars(cli.parse_args()))
    except (ValueError,OSError,csv.Error,subprocess.CalledProcessError,RuntimeError) as err:
        print("Проверь данные и средства вывода. "+str(err),file=sys.stderr)
        return 2
    for issue in result["issues"][:16]:
        print(issue["code"],issue["at"],file=sys.stderr)
    print(result["designation"],"· проводов",len(result["wires"]),"· границ",len(result["capacity"]),
          "· замечаний",len(result["issues"]))
    return int(not result["ok"])


if __name__=="__main__":
    sys.exit(main())
