"""Сверить план ВЭ с ИМ и предъявленными макетами. Подготовить бланк контроля укладки."""
import argparse
import csv
from pathlib import Path
import sys

from cable_checks import set_id
from drawing_print import print_arguments
import instruction
from instruction_model import PROFILE
from shopdata import fingerprints, load, markdown_cell, mdrow, publish, write_csv, write_json
import ved_evidence as evidence
import ved_model as model
import ved_folders
import ved_records as records_model


def review(v):
    lines=[f'# {v["designation"]} · версия {v["revision"]}',"",v["profile"]+".","",
           "**Комплектность не подтверждена.** Проверка относится к плану и предъявленным макетам. "
           "Наличие подлинников, укладку и передачу экземпляров подтверждают отдельно.",""]
    if v["issues"]:
        lines += ["**Печать остановлена.** Исправь исходные данные или проверь наблюдения.","",
                  mdrow("Код","Где","Дано","Сверить"),"|---|---|---|---|"]
        for issue in v["issues"]:
            lines.append(mdrow(issue["code"],issue["at"],issue.get("actual",issue.get("available")),
                               issue.get("expected",issue.get("required"))))
        lines.append("")
    if v["sources"]:
        lines += ["## Состав по заданию","",
                  "Отдельные ЭД для изделия — РЭ, ИМ и ПС. "+markdown_cell(v["selection"]),
                  "Отдельную ИМ выбрали по составу бригады. "+markdown_cell(v["separate_reason"]),"",
                  "Сборочный чертёж внешнего кабеля нужен монтажнику. Кабель обеспечивает участок. "
                  "По условию примера к позиции 2 предусмотрен отдельный паспорт покупного модуля. "
                  "Сверь это условие с поставщиком и составом изделия.","",
                  mdrow("Документ","Экз. по плану","Макет","Листов в макете"),"|---|---:|---|---:|"]
        for row in v["sources"]:
            lines.append(mdrow(row["document"],row["copies"],row["status"],row.get("pages","—")))
        lines+=["",f'Проверено внешних макетов — {v["verified_drafts"]}. '
                f'Не предъявлено документов — {len(v["missing"])}. '
                'Названия и ссылки в исходных данных не подтверждают наличия этих документов. '
                'ВЭ показана как собственная запись. Сверка печати её двух листов выполнена '
                'только при наличии `VE.pdf`. Поле кода продукции оставлено пустым до получения основания. '
                'Подписи и даты отсутствуют.',"",
                "## Контроль укладки","",
                f'Запланировано экземпляров документов — {v["copies"]}, папок и футляров — {v["containers"]}. '
                'Для бригады предусмотрена папка № 1. Для оператора и паспортов выделена папка № 2. '
                'До установки сверь паспорта в папке № 2. Проверь обе папки, их футляр и его размещение в коробке.',"",
                "Сохрани исходный бланк. При изменении редакции, состава или предъявленных макетов получи новую таблицу. "
                f'Код состава `{v["source_id"]}`.',""]
        if "folders" in v:
            lines += [mdrow("Папка","Листов по макетам и ВЭ","Документов без объёма","Не менее","Всего по записи"),
                      "|---|---:|---:|---:|---:|"]
            for x in v["folders"]:
                lines.append(mdrow(x["name"],x["planned_pages"],len(x["unknown"]),x["minimum"],x["actual"] or "—"))
            lines+=["","При односторонней печати в расчёт входят два листа плановой ВЭ, "
                   "проверенные макеты и два служебных листа каждой папки. Для каждого документа без данных "
                   "об объёме и каждого непредъявленного листа регистрации учтено минимум по одному листу. "
                   "Фактическое число устанавливают пересчётом. Предел для одной папки — 500 листов. "
                   "До передачи проверь удобство работы с комплектом.",""]
        if "comparison" in v:
            c=v["comparison"]
            lines += [f'Наблюдения приведены для {c["observed"]} из {v["packing_rows"]} строк. '
                      f'Совпадений с планом — {c["matching"]}. '
                      'Наличие папки не подтверждает наличие её содержимого и наоборот.',""]
    return "\n".join(lines)


def build(source,destination,*,cable,im=None,mount=None,e5=None,sb=None,measured=None,records=None,
          check_only=False,font_path=None,draft_osifont=False):
    data,m=instruction.read_inputs(source,cable)
    files,hashes=map(dict,data[:2])
    extra={"ved.json":Path(source)/"ved.json"}
    files.update(extra)
    hashes.update(fingerprints(extra))
    ved=load(extra["ved.json"])
    options=dict(manual=im,mount=mount,diagram=e5,assembly=sb)
    packs=evidence.inputs(files,hashes,source,options,measured)
    issues=list(instruction.assess(data,m)["issues"])
    if not issues:
        issues,docs,boxes=model.audit(data,m,ved)
    v=dict(profile=PROFILE,title=model.TITLE,designation=data[2]["designation"]+"ВЭ",
           revision=data[2]["version"],check_only=check_only or records is not None,complete=False,
           issues=issues,input_sha256=hashes,source_id=set_id(hashes),sources=[],missing=[],verified_drafts=0)
    if records is not None:
        added={"packing.csv":Path(records)}
        files.update(added)
        hashes.update(fingerprints(added))
    with publish(Path(destination),files,hashes) as folder:
        if not issues:
            errors,sources=evidence.evaluate(docs,packs,data,m,files,hashes,font_path,draft_osifont)
            issues.extend(errors)
            v.update(designation=ved["designation"],revision=ved["revision"],sources=sources,
                     copies=sum(d["count"] for d in docs),containers=len(boxes),
                     verified_drafts=sum(p["verified"] for p in sources),
                     missing=[x["document"] for x in sources if x["status"]==evidence.MISSING],
                     selection=ved["selection"]["reason"],separate_reason=m["separate_reason"],
                     pending=["Код продукции","Подлинники и оформление","Наличие экземпляров и передача"])
        if not issues:
            errors,v["folders"]=ved_folders.prepare(ved,docs,boxes,sources)
            issues.extend(errors)
        if not issues:
            expected=records_model.plan(docs,boxes,ved["outside"],sources,v["source_id"])
            v["packing_rows"]=len(expected)
            if records is not None:
                errors,v["comparison"]=records_model.compare(Path(records),expected,v["folders"])
                issues.extend(errors)
                write_csv(folder/"comparison.csv",("Код","Наименование","Сверка"),
                          ([k,row[4],v["comparison"]["outcomes"][k]] for k,row in expected.items()))
            else:
                rows=list(model.register(docs,boxes,ved["outside"]))
                write_csv(folder/"register.csv",model.HEADER,rows)
                records_model.blank(folder/"packing.csv",expected)
                if not check_only:
                    from ved_print import checklist, inserts, issue
                    v["printing"]=issue(folder,ved,rows,font_path,draft_osifont)
                    v["printing"]["packing"]=checklist(folder,ved,expected,v["source_id"],font_path,draft_osifont)
                    v["printing"]["folders"]=inserts(folder,ved,v["folders"],v["source_id"],font_path,draft_osifont)
        v["ok"]=not issues
        (folder/"REVIEW.md").write_text(review(v),encoding="utf-8")
        v["sha256"]=fingerprints({f.name:f for f in sorted(folder.iterdir())})
        write_json(folder/"checks.json",v)
    return v


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path,help="Исходный каталог с ved.json, ИМ, МЧ и Э5")
    cli.add_argument("destination",type=Path,help="Новый каталог результата")
    cli.add_argument("--cable",type=Path,required=True,help="Каталог кабеля со спецификацией")
    cli.add_argument("--im",type=Path,help="Результат instruction.py с IM.pdf")
    cli.add_argument("--mount",type=Path,help="Результат installation.py с MC.pdf")
    cli.add_argument("--e5",type=Path,help="Результат e5.py с E5.pdf")
    cli.add_argument("--sb",type=Path,help="Результат cable.py с SB.pdf")
    cli.add_argument("--measured",type=Path,help="Протокол измерений для предъявленных МЧ или ИМ при его использовании")
    cli.add_argument("--records",type=Path,help="Сопоставить копию packing.csv с наблюдениями без печати")
    cli.add_argument("--check-only",action="store_true",help="Сопоставление без печати новой ВЭ")
    print_arguments(cli,svg=False)
    try:
        v=build(**vars(cli.parse_args()))
    except (ValueError,OSError,csv.Error) as err:
        print("Проверь данные и средства вывода. "+str(err),file=sys.stderr)
        return 2
    for row in v["issues"][:16]:
        print(row["code"],row["at"],file=sys.stderr)
    print(v["designation"],"· сверено макетов",v["verified_drafts"],"· замечаний",len(v["issues"]),
          "· комплектность не подтверждена")
    return int(not v["ok"])


if __name__=="__main__":
    sys.exit(main())
