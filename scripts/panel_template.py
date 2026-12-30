"""Полноразмерное наложение для примерки. Проверка 1:1, вида, геометрии и масштаба печати."""
import argparse
import csv
from math import hypot
from pathlib import Path
import sys
import installation
import panel_dxf
from cable_checks import set_id
from drawing_print import print_arguments, print_settings
from shopdata import (digest, fields, fingerprints, load, number, publish, require, scalar,
                      text, write_csv, write_json)


MEASURES = {"X":100, "Y":100, "XY":hypot(100,100)}
DRAFTS = ("overlay.pdf","panel.dxf","coordinates.csv","print-check.json","REVIEW.md")
COLUMNS = ("Панель","Ред.","База","Деталь","Параметр","Номинал, мм","Отклонение ±, мм","Мин., мм","Макс., мм")
DIM = dict(x="X", y="Y", diameter="Диаметр", width="Ширина", height="Высота",
           left="X левой кромки", bottom="Y нижней кромки", corner="Радиус")


def dimensions(p):
    def row(obj,k,v):
        x,t = v
        return (p["code"],p["revision"],p["datum"],obj,k,*[number(y) for y in (x,t,x-t,x+t)])
    for k,v in zip(("Ширина","Высота","Толщина"),p["size"]):
        yield row("Панель",k,v)
    for k in ("left","bottom","width","height","corner"):
        yield row("Окно",DIM[k],p["window"][k])
    for h in p["holes"]:
        for k in ("x","y","diameter"):
            yield row("Отверстие "+str(h["number"]),DIM[k],h[k])


def form(v,sha):
    return dict(source_id=v["source_id"],pdf_sha256=sha,record="",basis="",limit_mm=None,
                uncertainty_mm=None,measured_mm=dict.fromkeys(MEASURES))


def compare(record,blank):
    fields(record,blank.keys(),"Контроль распечатки")
    for key in ("source_id","pdf_sha256"):
        require(record[key]==blank[key],"Контроль относится к другому шаблону или другой редакции")
    for k in ("record","basis"):
        text(record[k],k,150)
    values=fields(record["measured_mm"],MEASURES.keys(),"Три измерения на одной копии")
    cap=scalar(record["limit_mm"],"Заданный предел отклонения",1e-6,10)
    u=scalar(record["uncertainty_mm"],"Предельная погрешность измерений",0,10)
    checks=[]
    for axis,nom in MEASURES.items():
        val=scalar(values[axis],axis,1,300)
        worst=abs(val-nom)+u
        checks.append(dict(axis=axis,nominal_mm=nom,measured_mm=val,worst_mm=round(worst,9),
                           limit_mm=cap,ok=worst<=cap+1e-10))
    return dict(record=record["record"],basis=record["basis"],uncertainty_mm=u,checks=checks,
                ok=all(row["ok"] for row in checks))


def review(v):
    lines=["# Проверка шаблона для примерки","",
           f'{v["panel"]} ред. {v["panel_revision"]} · {v["designation"]} ред. {v["revision"]}',
           "", "Вид спереди. Координаты в миллиметрах от нижнего левого угла лицевой панели.",
           "Клавиши снизу. Одинаковая ориентация в PDF, DXF и таблице.",""]
    if v["issues"]:
        lines += ["**Проверка остановлена.** Уточни исходные данные или масштаб. См. `checks.json`.",""]
        for item in v["issues"]:
            lines.append(f'- {item["code"]} · {item["at"]}')
    elif v["verified"]:
        lines += ["Заново сверены исходники, координаты, контуры, надписи и бланк контроля."]
    else:
        lines += ["- `overlay.pdf` — вспомогательное наложение на А4. Отключи подгонку. Печатай при 100 %.",
                  "- `coordinates.csv` — размеры, допуски и пределы. Сохрани значащие нули обозначений.",
                  "- `panel.dxf` — в модели только окно WINDOW и четыре отверстия BORES без контура панели. Масштаб 1:1.",
                  "- `print-check.json` — пустая запись для одной распечатки. Заполняй копию, оставив оригинал здесь."]
    lines += ["","На одной копии измерь между центрами рисок X и Y по 100 мм от общего начала,",
              "затем расстояние между их дальними концами, номинально 141,42136 мм.",
              "Для всех трёх размеров проверь модуль отклонения с прибавлением предельной погрешности измерения.",
              "Предел задай по основанию для конкретной задачи. Результат относится только к этим трём размерам."]
    if v["paper"] is not None:
        lines += ["","**Контрольные расстояния**",""]
        for row in v["paper"]["checks"]:
            status="в пределах" if row["ok"] else "вне пределов"
            lines.append(f'- {row["axis"]} · {row["measured_mm"]} мм · {status}')
    else:
        lines += ["","Измерения бумажной копии не предъявлены."]
    lines += ["","Учебный пример. Перед изготовлением нужны подлинный чертёж панели, допуски и технологический процесс.",
              "DXF содержит номинальные замкнутые контуры без учёта ширины реза, инструмента, кернения и припусков.",
              "При наложении сверяй базовые кромки. Не переноси геометрию прямо с бумаги в производство.",
              "", "Основание `"+v["source_id"]+"`.",""]
    return "\n".join(lines)


def validate_existing(root,files,hashes,v):
    require(root.is_dir() and not root.is_symlink(),"Нужен исходный каталог шаблона")
    paths={name:root/name for name in (*DRAFTS,"checks.json")}
    require(all(p.is_file() and not p.is_symlink() for p in paths.values()),"Неполный комплект шаблона")
    initial=fingerprints(paths)
    c=load(paths["checks.json"])
    require(isinstance(c,dict) and c.get("ok") is True and c.get("verified") is False
            and c.get("input_sha256")==v["input_sha256"] and c.get("source_id")==v["source_id"],
            "Проверь комплект, основание и редакцию шаблона")
    require(c.get("sha256")=={k:initial[k] for k in DRAFTS},"Содержимое комплекта шаблона изменилось")
    files.update({"template/"+k:p for k,p in paths.items()})
    hashes.update({"template/"+k:h for k,h in initial.items()})
    return c


def build(source,destination,*,cable,verify=None,reading=None,font_path=None,draft_osifont=False):
    import panel_paper
    require(not reading or verify,"Замеры принимаются только вместе с исходным шаблоном --verify")
    data=installation.inputs(source,cable)
    fit=installation.assess(*data)
    p=data[4]
    files,hashes=map(dict,data[:2])
    v=dict(ok=fit["ok"],issues=fit["issues"],panel=p["code"],panel_revision=p["revision"],
           designation=fit["designation"],revision=fit["revision"],verified=bool(verify),
           input_sha256=fit["input_sha256"],source_id=set_id(fit["input_sha256"]),
           fit_checks=len(fit["capacity"]),paper=None)
    if verify:
        old=validate_existing(Path(verify),files,hashes,v)
    if reading:
        files["measurement.json"]=Path(reading)
        hashes["measurement.json"]=digest(Path(reading))
        v["reading_sha256"]=hashes["measurement.json"]
    with publish(Path(destination),files,hashes) as out:
        if v["ok"]:
            font,v["font"]=print_settings(font_path,draft_osifont)
            expected=panel_paper.draw(p,v,font)
            root=Path(verify) if verify else out
            if verify:
                require(v["font"]==old.get("font"),"Для сверки выбери шрифт исходного макета")
            else:
                (root/"overlay.pdf").write_bytes(expected[0])
                (root/"panel.dxf").write_bytes(panel_dxf.encode(p))
            v["dxf"]=panel_dxf.verify((root/"panel.dxf").read_bytes(),p)
            v["print"]=panel_paper.verify((root/"overlay.pdf").read_bytes(),p,expected,font,v["font"])
            blank=form(v,digest(root/"overlay.pdf"))
            write_csv(out/"coordinates.csv",COLUMNS,dimensions(p))
            if verify:
                require(digest(out/"coordinates.csv")==digest(root/"coordinates.csv"),
                        "Проверь координаты и допуски")
                require(load(root/"print-check.json")==blank,"Нужен неизменённый исходный бланк")
                require((root/"REVIEW.md").read_text(encoding="utf-8")==review(dict(v,verified=False)),
                        "Проверь указания к шаблону")
                if reading:
                    v["paper"]=compare(load(Path(reading)),blank)
                    for row in v["paper"]["checks"]:
                        if not row["ok"]:
                            v["issues"].append(dict(code="PAPER",at=row["axis"]))
                    v["ok"]=not v["issues"]
            else:
                write_json(root/"print-check.json",blank)
        (out/"REVIEW.md").write_text(review(v),encoding="utf-8")
        v["sha256"]=fingerprints({f.name:f for f in sorted(out.iterdir())})
        write_json(out/"checks.json",v)
    return v


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("destination",type=Path)
    cli.add_argument("--cable",type=Path,required=True)
    cli.add_argument("--verify",type=Path,help="Исходный каталог макета для повторной проверки")
    cli.add_argument("--reading",type=Path,help="Заполненная копия print-check.json")
    print_arguments(cli,svg=False)
    try:
        v=build(**vars(cli.parse_args()))
    except (ValueError,OSError,csv.Error,RuntimeError) as err:
        print("Проверь данные и средства вывода. "+str(err),file=sys.stderr)
        return 2
    print(("Сверено" if v["ok"] else "Есть расхождения")+" · "+v["panel"])
    return 0 if v["ok"] else 1


if __name__=="__main__":
    raise SystemExit(main())
