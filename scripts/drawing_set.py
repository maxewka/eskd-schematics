"""Чертёж платы и СБ узла из одной ревизии KiCad, контроль монтажа и сверления."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tempfile

from drawing_print import check_print, print_arguments, print_settings

import pymupdf as fitz
import mountcheck
import pcba
import pcb_drawing


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    with path.open(encoding="utf-8-sig",newline="") as stream:
        return list(csv.DictReader(stream))


def require(ok, text):
    if not ok:
        raise ValueError(text)


def compare(stage, board, assembly, mounting):
    """Match facts independently emitted in three sets of working coordinates."""
    require(board["input_sha256"]==assembly["sources"]["pcb"]==mounting["board"]["sha256"]
            and assembly["sources"]["plan"]==mounting["plan"]["sha256"],
            "В документах различаются исходные файлы")
    require(all(board.get(key) == assembly.get(key) for key in ("print_font_sha256","print_font","draft_osifont")),
            "Плата и СБ напечатаны разными шрифтами")
    require(assembly["revision"]==mounting["board"]["revision"]==mounting["plan"]["revision"],
            "Расхождение ревизий")
    for a,b in [(assembly[k],board["layout"][k]) for k in ("width","height")]+[
            (assembly["thickness"],board["thickness_mm"])]:
        require(abs(a-b)<.00001,"Расхождение габаритов платы и СБ")

    items=read(stage/"Mount/placements.csv")
    wanted={r["Reference"]:r for r in items if r["Process_plan"]}
    positions=[r for r in read(stage/"PCBA/positions.csv") if r["KiCad"]]
    require(len(positions)==len(wanted)==len({r["KiCad"] for r in positions})
            and set(wanted)=={r["KiCad"] for r in positions},"Проверь состав СБ и DNP")
    keys=0
    pads=read(stage/"Mount/pads.csv")
    for r in positions:
        ref=r["KiCad"]
        m=wanted[ref]
        for a,b in (("Элемент","Position"),("Сторона","Side"),("Монтаж","Process_plan"),
                    ("Номер","KeyPin_plan"),("Цепь","KeyNet_plan"),("Маркировка","Mark_plan")):
            require(r[a]==m[b],f"{ref}. Расхождение в поле «{a}»")
        for a,b in (("X платы","X_mm"),("Y платы","Y_mm"),("Угол KiCad","KiCad_deg")):
            d=float(r[a])-float(m[b])
            if a=="Угол KiCad":
                d=(d+180)%360-180
            require(abs(d)<.0001,f"{ref}. Расхождение в поле «{a}»")
        if r["Номер"]:
            require(any(t["Reference"]==ref and t["Pin"]==r["Номер"] and t["Net"]==r["Цепь"]
                        and abs(float(t["At_X_mm"])-float(r["X вывода"]))<.0001
                        and abs(float(t["At_Y_mm"])-float(r["Y вывода"]))<.0001
                        for t in pads),f"{ref}. Проверь координаты ключа и цепь")
            keys+=1

    holes=[h for h in read(stage/"PCB/holes.csv") if h["Kind"]!="VIA"]
    matched=0
    for p in pads:
        if p["Kind"] not in ("thru_hole","np_thru_hole"):
            continue
        kind="PTH" if p["Kind"]=="thru_hole" else "NPTH"
        matches=[h for h in holes if h["Kind"]==kind and all(
            abs(float(h[a])-float(p[b]))<.0001 for a,b in
            (("KiCadX_mm","At_X_mm"),("KiCadY_mm","At_Y_mm"),("Drill_mm","Drill_mm")))]
        require(len(matches)==1,f'{p["Reference"]} вывод {p["Pin"]}. Проверь отверстие')
        holes.remove(matches[0])
        matched+=1
    require(not holes,"Есть отверстия без соответствия в данных монтажа")
    return dict(positions=len(wanted),keys=keys,footprint_holes=matched,
                vias=board["hole_counts"].get("VIA",0))


def build(board, plan, dest, *, code, version=None, bom=None, fit=None, positions=None,
          pth=None, npth=None, strict=False, font_path=None, draft_osifont=False, print_svg=False):
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(f"Нужен новый каталог вместо {dest}")
    paths=dict(board=board,plan=plan,bom=bom,fit=fit,positions=positions,pth=pth,npth=npth)
    def inputs():
        return {k:dict(file=p.name,sha256=digest(p)) for k,p in paths.items() if p}
    sources=inputs()
    config=json.loads(plan.read_text(encoding="utf-8-sig"))
    require(code.strip()!=config["code"].strip(),"У платы и СБ разные обозначения")
    audit=mountcheck.audit(board,plan,config["board_revision"],bom,False,fit)
    problems=[", ".join(i["refs"])+" · "+i["message"] for i in audit["issues"]
              if strict or i["level"]=="conflict"]
    require(not problems,"Проверь монтаж. "+" ".join(problems))
    font_path, settings = print_settings(font_path, draft_osifont)
    options = dict(font_path=None if draft_osifont else font_path, draft_osifont=draft_osifont, print_svg=print_svg)
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage=Path(tmp)/"drawings"
        stage.mkdir()
        mountcheck.save(audit,stage/"Mount")
        pcb=pcb_drawing.build(board,stage/"PCB",code=code,version=version,
                              organization=config.get("organization"),pth=pth,npth=npth,**options)
        sb=pcba.build(board,plan,stage/"PCBA",positions,**options)
        facts=compare(stage,pcb,sb,audit)
        require(all(pcb.get(key)==value for key,value in settings.items()),
                "Шрифт комплекта отличается от выбранного для сборки")
        with fitz.open() as pdf:
            toc=[]
            for name,path in [("Плата печатная",stage/"PCB/PCB.pdf"),
                              ("Сборочный чертёж узла",stage/"PCBA/SB.pdf")]:
                toc.append([1,name,len(pdf)+1])
                with fitz.open(path) as src:
                    pdf.insert_pdf(src)
            pdf.set_toc(toc)
            pdf.set_metadata(dict(title=config["name"]+" · Копия для проверки"))
            pdf.save(stage/"Review.pdf",garbage=4,deflate=True)
        with fitz.open(stage/"Review.pdf") as review:
            check_print(review, font_path, settings)
        proof=dict(**settings,revision=sb["revision"],sources=sources,matched=facts,
                   assembly=sb["installed"],dnp=sb["dnp"],holes=pcb["holes"],issues=audit["issues"],
                   checks=dict(excellon=bool(pth or npth),positions=bool(positions),bom=bool(bom),fit=bool(fit)))
        notes=[f'# {config["name"]} · ревизия {sb["revision"]}',"",
               f'Чертёж платы {code} и СБ {config["code"]} собраны из одной платы. '
               'Эскизы для проверки. Перед изготовлением проверь данные слоёв, допуски, состав и технологию.',"",
               f'Сверено позиций с учётом DNP — {facts["positions"]}. Установлено — {sb["installed"]}. '
               f'Проверено ориентиров по контактам — {facts["keys"]}.',
               f'Сверено отверстий посадочных мест — {facts["footprint_holes"]}. '
               f'Отдельно учтены переходные отверстия — {facts["vias"]}.',"",
               ("Печатный шрифт " + settings["print_font"]["postscript"] + ". "
                + settings.get("print_font_warning","")).strip(),"",
               "## Независимые входные данные",""]
        for k,name in [("excellon","Excellon"),("positions","CSV установки KiCad"),
                       ("bom","BOM"),("fit","Данные для проверки зазоров выводов")]:
            notes.append(f'- {name} — '+("переданы" if proof["checks"][k] else "не переданы"))
        notes.extend(["","## Требуют внимания",""])
        notes.extend([f'- {", ".join(i["refs"])} · {i["message"]}' for i in audit["issues"]]
                     or ["Автоматические проверки монтажа не выявили расхождений."])
        notes.extend(["","[Плата и СБ](Review.pdf) · [Проверка монтажа](Mount/mount.md)",""])
        (stage/"report.md").write_text("\n".join(notes),encoding="utf-8")
        require(inputs()==sources,"Исходники изменились во время выпуска")
        proof["sha256"]={p.relative_to(stage).as_posix():digest(p) for p in sorted(stage.rglob("*")) if p.is_file()}
        (stage/"checks.json").write_text(json.dumps(proof,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        stage.rename(dest)
    return proof


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("board",type=Path)
    cli.add_argument("plan",type=Path)
    cli.add_argument("dest",type=Path)
    cli.add_argument("--code",required=True,help="Обозначение чертежа платы")
    cli.add_argument("--version",help="Версия электронного чертежа платы")
    for key in ("bom","fit","positions","pth","npth"):
        cli.add_argument("--"+key,type=Path)
    cli.add_argument("--strict",action="store_true",help="Остановить выпуск при замечаниях mountcheck")
    print_arguments(cli)
    args=cli.parse_args()
    try:
        log=build(**vars(args))
        print(f'{args.dest}/report.md · замечаний монтажа {len(log["issues"])}')
    except (OSError,ValueError,TypeError,KeyError,IndexError,csv.Error,subprocess.SubprocessError) as err:
        cli.error(str(err))
