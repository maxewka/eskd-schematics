"""Спецификация сборки. Формы 1 и 1а, независимая сверка с жгутом или кабелем."""
import argparse
import csv
from pathlib import Path
import sys

from drawing_print import print_arguments, print_settings
from shopdata import digest, fingerprints, load, publish, require, write_csv, write_json
from specmodel import HEADER, check_assembly, validate

LIMITS=(
    "Узкий профиль отдельной электронной спецификации без зон, исполнений и совмещения с СБ.",
    "Сверь применимость разделов, порядок, основание закупки, полноту комплекта КД и реквизиты до выпуска.",
    "Позиции Э3 сверяются только для соединителей при указании каталога сборки.",
    "Расход материала в учебной сборке дан на одно изделие без технологических потерь.",
    "Контроль PDF относится к выводу этой версии с тем же шрифтом. Сведения о подписях и приёмке отсутствуют.",
)


def rows(entries):
    chapter=None
    for entry in entries:
        if entry["section"]!=chapter:
            chapter=entry["section"]
            yield ("","","","",chapter,"","")
        yield entry["cells"]


def build(source,destination,*,assembly=None,verify=None,check_only=False,font_path=None,draft_osifont=False):
    require(not (check_only and verify),"Выбери один режим проверки")
    require(not check_only or not (font_path or draft_osifont),"Для проверки данных шрифт не нужен")
    files={"spec.json":Path(source)}
    if verify:
        files["reference.pdf"]=Path(verify)
    stamp=fingerprints(files)
    data=load(files["spec.json"])
    entries=validate(data)
    report=dict(designation=data["designation"],revision=data["revision"],limits=LIMITS,
                sections=[s["title"] for s in data["sections"]],lines=len(entries),
                positions=[int(e["cells"][2]) for e in entries if e["cells"][2]],
                mode="data" if check_only else ("verify" if verify else "print"))
    if assembly:
        from cable_model import object_input
        more,hashes,*params=object_input(assembly)
        files.update(more)
        stamp.update(hashes)
        report["assembly"]=check_assembly(data,entries,*params)
    report["input_sha256"]=stamp
    with publish(Path(destination),files,stamp) as folder:
        if not check_only:
            import specprint
            face,settings=print_settings(font_path,draft_osifont)
            report["font"]=settings
            if verify:
                path=files["reference.pdf"]
            else:
                path=folder/"SP.pdf"
                path.write_bytes(specprint.render(data,entries,face)[0])
                write_csv(folder/"SP.csv",HEADER,rows(entries))
            report["pages"]=specprint.verify(path,data,entries,face,settings)
            report["pdf_sha256"]=digest(path)
        report["ok"]=True
        report["sha256"]=fingerprints({f.name:f for f in sorted(folder.iterdir())})
        write_json(folder/"checks.json",report)
    return report


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path,help="Исходная спецификация в JSON")
    cli.add_argument("destination",type=Path,help="Новый каталог результата")
    cli.add_argument("--assembly",type=Path,help="Исходники cable.py для проверки всех позиций")
    mode=cli.add_mutually_exclusive_group()
    mode.add_argument("--check-only",action="store_true",help="Проверить только исходные данные")
    mode.add_argument("--verify",type=Path,help="Сверить имеющийся PDF этого профиля с исходными данными")
    print_arguments(cli,svg=False)
    try:
        result=build(**vars(cli.parse_args()))
    except (ValueError,OSError,csv.Error,RuntimeError) as err:
        print("Проверь данные и средства вывода. "+str(err),file=sys.stderr)
        return 2
    print(result["designation"],"· позиций",len(result["positions"]),"· листов проверено",len(result.get("pages",[])))
    if "assembly" not in result:
        print("Состав сборки отдельно не сверялся.")
    return 0


if __name__=="__main__":
    sys.exit(main())
