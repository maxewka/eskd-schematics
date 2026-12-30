"""Closed, synthetic training portfolio. Only the listed sources and deliverables are admitted."""
from pathlib import Path
import os
import subprocess
import sys
from cable_checks import set_id
from shopdata import digest, require

ROOT=Path(__file__).resolve().parents[1]
OUT="documents"
DEMO="examples"

# Each PDF occurs once, with its native media size. The order also defines the reading copy.
GROUPS=(
    ("Схема соединений, жгут и кабель","Проверить распайку, резерв, экран и вид разъёмов.",(
        ("parent","E4","Э4","Соединения блока индикации","ПРИМЕР.010Э4","2","A3",1),
        ("parent","TE4","ТЭ4","Таблица семи соединений","ПРИМЕР.010ТЭ4","2","A4",1),
        ("loom","SB","СБ","Жгут панели с ответвлением","ПРИМЕР.011СБ","1","A3",1),
        ("loom-spec","SP","СП","Состав жгута панели","ПРИМЕР.011","1","A4",1),
        ("cable","SB","СБ","Кабель датчика с экраном","ПРИМЕР.012СБ","2","A3",1),
        ("cable-spec","SP","СП","Состав кабеля датчика","ПРИМЕР.012","2","A4",1))),
    ("Монтаж и подключение на объекте","Сверить посадку, трассу, оба конца и расположение постов.",(
        ("station","MC","МЧ","Установка индикатора и трасса","ПРИМЕР.020МЧ","1","A3",2),
        ("overlay","overlay","1:1","Шаблон примерки панели","ЩИТ.001","3","A4",1),
        ("station-e5","E5","Э5","Подключение датчика к индикатору","ПРИМЕР.020Э5","1","A3",1),
        ("stands","E6","Э6","Состав и соединения двух постов","ПРИМЕР.040Э6","1","A3",1),
        ("stands","E7","Э7","Виды спереди и сзади","ПРИМЕР.040Э7","1","A3",1))),
    ("Внутренний монтаж и раскрой","Сопоставить трассы, маркировку, партии и цельные отрезки.",(
        ("mount-wires","ME","МЭ","Проводка панели сигналов","ПРИМЕР.030-01МЭ","2","A3",1),
        ("mount-wires","SP","СП","Состав панели сигналов","ПРИМЕР.030-01","2","A4",1),
        ("reels","CUT","Рез","Заготовки для семи сборок","МП-01","1","A4",3),
        ("shortage","SHORTAGE","Стоп","Другой заказ с дефицитом","МП-02","1","A4",1))),
    ("Инструкция и комплектность","Различить требования, пустые бланки и фактически предъявленные файлы.",(
        ("instruction","IM","ИМ","Инструкция по монтажу","ПРИМЕР.020ИМ","1","A4",7),
        ("instruction","protocol","Бланк","Контроль монтажа и сдачи","к ПРИМЕР.020ИМ","1","A4",8),
        ("ved","VE","ВЭ","Ведомость эксплуатационных документов","ПРИМЕР.020ВЭ","1","A4",2),
        ("ved","folders","Опись","Состав двух папок","к ПРИМЕР.020ВЭ","1","A4",4),
        ("ved","packing","Бланк","Укладка экземпляров","к ПРИМЕР.020ВЭ","1","A4",1))),
)
PARTS = "REVIEW.md SB-print.svg SB.svg continuity.csv cut.csv inspection.csv materials.csv pinout.csv sections.csv terminal.csv"
ATTACHMENTS={
    "parent":"E4-01-print.svg E4-01.svg",
    "loom":PARTS,"cable":PARTS+" ends.csv","loom-spec":"SP.csv","cable-spec":"SP.csv",
    "station":"REVIEW.md MC-1-print.svg MC-1.svg MC-2-print.svg MC-2.svg field.csv margins.csv needed.csv",
    "overlay":"REVIEW.md coordinates.csv panel.dxf print-check.json",
    "station-e5":"REVIEW.md E5-print.svg E5.svg connections.csv special.csv",
    "stands":"REVIEW.md E6-print.svg E6.svg E7-print.svg E7.svg connections.csv needed.csv placement.csv",
    "mount-wires":("REVIEW.md ME-print.svg ME.svg SP.csv connections.csv continuity.csv inspection.csv "
                   "labels.csv margins.csv materials.csv operations.csv routing.csv survey.csv"),
    "reels":("REVIEW.md cuts.csv demand.csv measured-cuts.csv measured-returns.csv other.csv "
             "returns.csv summary.csv supply.csv"),
    "shortage":"REVIEW.md demand.csv other.csv shortage.csv summary.csv supply.csv",
    "instruction":"REVIEW.md IM.docx protocol.csv",
    "ved":"REVIEW.md register.csv packing.csv",
}
DOCS={key:sorted([*aux.split(),*(f"{stem}.pdf" for _,_,cards in GROUPS for name,stem,*_ in cards if name==key)])
      for key,aux in ATTACHMENTS.items()}


def origin_map():
    """The register also cites four exact files and four generating reports by hash."""
    def sample(sub,names):
        return {f:f"{DEMO}/{sub}/{f}" for f in names.split()}
    def prefix(prefix,items):
        return {prefix+"/"+k:f for k,f in items.items()}
    files={}
    for name in ("loom","cable"):
        files[name]=sample("interconnect/"+name, "assembly.json parts.csv wiring.csv control.json catalog.json")
        files[name+"-spec"]={**files[name],"spec.json":f"{DEMO}/interconnect/{name}/spec.json"}
    files["parent"]={"wiring":f"{DEMO}/interconnect/wiring.csv",**prefix("assembly-1",files["loom"]),
                     **prefix("assembly-2",files["cable"])}
    fit={**sample("installation","unit.json interface.json panel.json routing.json provision.csv"),
         **prefix("cable",files["cable-spec"])}
    measured=sample("installation","observations.json")
    files["overlay"]=fit
    files["station"]={**fit,**measured}
    files["station-e5"]={**fit,**sample("installation","external.json")}
    files["stands"]={**files["station-e5"],**sample("station","site.json links.csv")}
    files["instruction"]={**files["station-e5"],**measured,**sample("installation","instruction.json")}
    files["ved"]={**files["instruction"],**sample("installation","ved.json")}
    for label,group,pdf in (("assembly","cable","SB"),("mount","station","MC"),
                            ("diagram","station-e5","E5"),("manual","instruction","IM")):
        for name in ("checks.json",pdf+".pdf"):
            files["ved"][label+"/"+name]=f"{OUT}/{group}/{name}"
    files["mount-wires"]=sample("electromount/shop","job.json mechanical.json e3.json e4.json spec.json catalog.json control.json")
    files["reels"]={**sample("reels","process.json stock.csv order.json"),
                    **prefix("cable",files["cable-spec"]),**prefix("loom",files["loom-spec"]),
                    **prefix("panel",files["mount-wires"])}
    files["shortage"]={**files["reels"],"order.json":f"{DEMO}/reels/short.json"}
    return files


ORIGINS=origin_map()
SOURCES=sorted({f for deps in ORIGINS.values() for f in deps.values() if f.startswith(DEMO+"/")})
SOURCE_KEY="085be7afae234acaf554e6fb0786b5d73f6560d21108102ac1446b90ef7ec5e9"


def approved():
    files={f:ROOT/f for f in SOURCES}
    require(all(p.is_file() and not p.is_symlink() for p in files.values()),"Нет полной копии учебных исходников")
    hashes={k:digest(f) for k,f in files.items()}
    require(set_id(hashes)==SOURCE_KEY,"Изменены учебные исходники. Для проекта применяй отдельные генераторы")
    return hashes


def jobs(out):
    demo=ROOT/DEMO
    inter=demo/"interconnect"
    loom,cable,unit,shop=inter/"loom",inter/"cable",demo/"installation",demo/"electromount/shop"
    for folder in (loom,cable):
        yield ("cable",folder,out/folder.name,"--print-svg")
        yield ("specification",folder/"spec.json",out/(folder.name+"-spec"),"--assembly",folder)
    yield ("e4",inter/"wiring.csv",out/"parent","--name","Блок индикации",
           "--code","ПРИМЕР.010Э4","--version","2","--organization","Учебный пример",
           "--assembly",loom,"--assembly",cable,"--te4","--double-head","--print-svg",
           "--instruction","В графах «Примечание» указана расцветка проводов и жил.")
    obs=unit/"observations.json"
    yield ("installation",unit,out/"station","--cable",cable,"--print-svg","--measured",obs)
    yield ("panel_template",unit,out/"overlay","--cable",cable)
    yield ("e5",unit,out/"station-e5","--cable",cable,"--print-svg")
    yield ("station",demo/"station",out/"stands","--unit",unit,"--cable",cable,"--print-svg")
    yield ("instruction",unit,out/"instruction","--cable",cable,"--measured",obs)
    yield ("ved",unit,out/"ved","--cable",cable,"--im",out/"instruction","--mount",out/"station",
           "--e5",out/"station-e5","--sb",out/"cable")
    yield ("electromount_shop",shop,out/"mount-wires","--print-svg")
    options=("--loom",loom,"--cable",cable,"--panel",shop)
    yield ("reels",demo/"reels",out/"reels",*options)
    yield ("reels",demo/"reels",out/"shortage",*options,"--order",demo/"reels/short.json")


def run(folder,font,*,shortage_only=False):
    """The separate negative example must produce a shortage and exit with 1."""
    approved()
    env=dict(os.environ,ESKD_GOST_FONT=str(font.resolve()))
    for cmd,src,out,*options in jobs(folder.resolve()):
        negative=out.name=="shortage"
        if shortage_only and not negative:
            continue
        result=subprocess.run([sys.executable,"-B",ROOT/"scripts"/(cmd+".py"),src,out,*options],
                              env=env,cwd=folder,timeout=240,text=True,capture_output=True)
        require(result.returncode==(1 if negative else 0),
                f"{out.name}. Генератор завершился с кодом {result.returncode}. {result.stderr[-500:]}")
        print(f"Готов раздел {out.name}",flush=True)
