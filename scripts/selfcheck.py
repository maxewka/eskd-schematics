"""Reproduce the installed skill examples in a new directory. No network access."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]


def run(out, native=False, clearance=False, office=False, font=None):
    import fitz
    from pdfcheck import inspect, check_frame, read_version

    out=out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    work=out/"kicad-rc"
    log=out/"commands.log"
    checks=[]
    def execute(title,*cmd):
        with log.open("ab") as stream:
            stream.write(("\n"+title+"\n").encode())
            stream.flush()
            subprocess.run([str(s) for s in cmd],stdout=stream,stderr=subprocess.STDOUT,
                           check=True,timeout=420,cwd=out)
        checks.append(title)
        print("OK",title,flush=True)
    def script(name,*args):
        execute(name,sys.executable,"-B",ROOT/"scripts"/(name+".py"),*args)
    def document(path,fmt,form=None,version=None):
        with fitz.open(path) as doc:
            if len(doc)!=1:
                raise ValueError(f"{path.name}. Проверь число листов")
            page=doc[0]
            notes=inspect(page,fmt)[2]
            if form:
                notes.extend(check_frame(page,form,True,bool(version)))
                if version and read_version(page,form)!=version:
                    notes.append("Проверь графу 35")
            if notes:
                raise ValueError(f"{path.name}. "+", ".join(notes))
    demo=ROOT/"examples"
    execute("unittest",sys.executable,"-B","-m","unittest","discover","-s",ROOT/"scripts","-p","test_*.py")
    script("lookup","--standard","2.702","--clause","5.3.28")
    script("codes","--pe3",demo/"rlc/PE3.csv")
    script("structure",demo/"structure.json",out/"E1.svg","--pdf",out/"E1.pdf")
    document(out/"E1.pdf","A3","E3","1")
    script("functional",demo/"functional/protection.json",out/"E2.svg","--pdf",out/"E2.pdf")
    document(out/"E2.pdf","A4","E3","1")
    script("multisheet",demo/"multisheet",out/"multisheet",*(["--font",font.resolve()] if font else []))
    script("multisheet","--verify",out/"multisheet")
    multi=json.loads((out/"multisheet/checks.json").read_text(encoding="utf-8"))
    if multi["counts"]!=dict(parts=9,pins=18,nets=6,transitions=2,sheets=2) or multi["values_checked"]!=7:
        raise ValueError("Проверь межлистовые связи")
    if multi["links_checked"] != 4 or multi["xlsx_checked"]["positions_by_page"] != [9]:
        raise ValueError("Проверь печатный экземпляр и перечень многостраничной Э3")
    with fitz.open(out/"multisheet/E3.pdf") as pdf:
        if len(pdf)!=2 or any(sum(link.get("page")==1-i for link in page.get_links())!=2
                            for i,page in enumerate(pdf)):
            raise ValueError("Проверь переходы в Э3")
    script("circuit",out/"rc.svg")
    execute("Inkscape", "inkscape",out/"rc.svg","--export-area-page","-o",out/"rc.pdf")
    document(out/"rc.pdf","A4","E3","1")
    script("printcheck",out/"rc.svg",out/"rc.pdf")
    execute("RLC",sys.executable,"-B",demo/"rlc/redraw.py",out/"rebuilt.svg")
    if (out/"rebuilt.svg").read_text(encoding="utf-8")!=(demo/"rlc/E3.svg").read_text(encoding="utf-8"):
        raise ValueError("Различаются размеченный SVG и пример RLC")
    script("release",demo/"rlc",out/"rlc","--visual","--strict",*(["--kicad"] if native else []))
    script("release","--verify",out/"rlc")
    if office:
        proof=out/"office"
        proof.mkdir()
        execute("LibreOffice","soffice","-env:UserInstallation="+(out/"profile").as_uri(),
                "--headless","--convert-to","pdf","--outdir",proof,out/"rlc/PE3.xlsx")
        document(proof/"PE3.pdf","A4","PE3","1")
    script("projectaudit",demo/"kicad-rc/rc.kicad_sch",out/"audit-rc")
    info=json.loads((out/"rlc/checks.json").read_text(encoding="utf-8"))
    if info["warnings"] or info["values_checked"]!=29:
        raise ValueError("Проверь rlc/checks.json")
    if info["pdf_list_checked"]["positions_by_page"] != info["xlsx_checked"]["positions_by_page"]:
        raise ValueError("Проверь распределение позиций ПЭ3 по листам")
    script("wiring",demo/"wiring.csv",out/"TE4.pdf","--name","Блок связи",
           "--code","ПРИМЕР ТЭ4","--version","1","--organization","Учебный пример",
           "--reference",demo/"wiring-pins.csv")
    document(out/"TE4.pdf","A4","TE4","1")
    script("e4",demo/"wiring.csv",out/"wiring","--name","Блок связи",
           "--code","ПРИМЕР Э4","--version","1","--organization","Учебный пример",
           "--reference",demo/"wiring-pins.csv","--te4")
    document(out/"wiring/E4.pdf","A3","E3","1")
    document(out/"wiring/TE4.pdf","A4","TE4","1")
    script("e4",demo/"wiring-compact.csv",out/"compact","--name","Блок связи",
           "--code","ПРИМЕР Э4","--version","1","--organization","Учебный пример",
           "--reference",demo/"wiring-pins.csv","--te4")
    for folder,width in [("compact",25),("wiring",45)]:
        tables=json.loads((out/folder/"checks.json").read_text(encoding="utf-8"))["connectors"]
        if [(t["width"],t["height"],t["header"]) for t in tables]!=[(width,24,"single")]*6:
            raise ValueError(f"Проверь таблицы Э4 в {folder}")
    script("plot",demo/"plot.csv",out/"response","--x","f_Hz","--xlabel","Частота, Гц",
           "--y","C100_dB","C = 100 нФ","--ylabel","Коэффициент передачи, дБ","--log-x","--a4")
    document(out/"response.pdf","A4")
    # KiCad 10 may place .kicad_prl beside the input even in CLI mode.
    board=out/"pcb/board.kicad_pcb"
    board.parent.mkdir()
    shutil.copyfile(demo/"pcb/board.kicad_pcb", board)
    extra=[]
    if native:
        drill=out/"drill"
        drill.mkdir()
        execute("Excellon","kicad-cli","pcb","export","drill","-o",drill,"--excellon-separate-th",board)
        execute("Placement","kicad-cli","pcb","export","pos","--format","csv","--units","mm",
                "--side","both","--exclude-dnp","-o",out/"kicad.csv",board)
        extra=["--pth",drill/"board-PTH.drl","--npth",drill/"board-NPTH.drl","--positions",out/"kicad.csv"]
    paste=[]
    if native:
        folder=out/"paste"
        folder.mkdir()
        execute("Gerber X2","kicad-cli","pcb","export","gerbers","--no-protel-ext",
                "--layers","F.Paste,B.Paste","-o",folder,board)
        for gerber in sorted(folder.glob("*.gbr")):
            paste.extend(["--paste",gerber])
        if len(paste)!=4:
            raise ValueError("Нужны обе стороны пасты")
    script("boardreview", board, out/"board-review", "--revision","A",
           "--plan",demo/"pcba/assembly.json","--bom",demo/"mounting/bom.csv",
           "--fit",demo/"mounting/fit.json", *paste)
    review=json.loads((out/"board-review/review.json").read_bytes())
    if review["dnp"]!=["R2"] or review["summary"]["conflict"]:
        raise ValueError("Проверь анализ учебной платы")
    if native and sum(p["dnp_flashes"] for p in review["details"]["paste"])!=2:
        raise ValueError("На тестовой плате должно быть два нанесения на R2")
    journal = out/"board-review/review.json"
    script("boarddelta",journal,journal,out/"review-delta","--strict")
    script("boarddiff",demo/"pcb/board.kicad_pcb",board,out/"board-diff","--strict")
    script("harnesscheck",board,board,demo/"harness.json",out/"harness")
    wiring=json.loads((out/"harness/harness.json").read_bytes())
    if (wiring["summary"]["wires"]!=2 or wiring["summary"]["conflict"] or
            [r["code"] for r in wiring["issues"]]!=["wire_order"]):
        raise ValueError("Проверь разворот второй учебной платы")
    script("drawing_set",board,demo/"pcba/assembly.json",out/"drawings","--code","ПРИМЕР.001",
           "--version","1","--bom",demo/"mounting/bom.csv","--fit",demo/"mounting/fit.json",*extra)
    kit=json.loads((out/"drawings/checks.json").read_text(encoding="utf-8"))
    if (kit["matched"]!=dict(positions=7,keys=4,footprint_holes=8,vias=2)
            or [e["code"] for e in kit["issues"]]!=["dnp_paste"] or kit["dnp"]!=["R2"]):
        raise ValueError("Проверь данные сверления, СБ и DNP")
    print("Учебное исполнение · у R2 есть слой пасты, требуется проверка трафарета.")
    script("device",demo/"device/controller.json",out/"device")
    script("device",demo/"device/controller.json","--panel",out/"device/panel.csv","--check-only")
    script("electromount",demo/"electromount/panel.json",out/"electromount")
    for path in ["device/SB","device/MC","electromount/ME","drawings/PCB/PCB","drawings/PCBA/SB"]:
        document(out/(path+".pdf"),"A3")
    if [(t["ref"],t["width"],t["height"]) for t in info["connectors"]]!=[
            ("XT1",25,24),("XT2",25,24),("XP1",29,24)]:
        raise ValueError("Нарушена геометрия клеммников или соединителя RLC")
    if clearance:
        script("test_symbols","--clearance")
    if native:
        if list((out/"rlc/KiCad").glob("*.kicad_prl")):
            raise ValueError("В выпуск попали локальные настройки KiCad")
        project=shutil.copytree(out/"rlc/KiCad",out/"relocated")
        electrical=json.loads((project/"checks.json").read_text(encoding="utf-8"))
        if any(electrical.get(k)!=v for k,v in dict(parts=33,pins=66,nets=15,mpn=32,erc_issues=0,
                                                     excluded=["X1"],topology="verified").items()):
            raise ValueError("Проверь контрольный экспорт RLC")
        if (electrical["wire_ink"]["expected"] != 93 or electrical["wire_ink"]["found"] != 93
                or electrical["wire_ink"]["conflicts"]):
            raise ValueError("Проверь печать проводников электронной копии")
        info["electrical"]=electrical
        # Run ERC again after moving the generated project. Relative library and
        # worksheet references must keep working, without the temporary folder.
        execute("Relocated ERC","kicad-cli","sch","erc","--exit-code-violations","-o",
                out/"rlc-erc.rpt",project/"scheme.kicad_sch")
        with fitz.open(project/"native.pdf") as doc:
            if len(doc)!=1 or check_frame(doc[0],"E3",True,True):
                raise ValueError("Проверь рамку электрической копии RLC")
        shutil.copytree(demo/"kicad-rc",work)
        sch=work/"rc.kicad_sch"
        execute("KiCad", "kicad-cli","version")
        execute("ERC", "kicad-cli","sch","erc","--exit-code-violations","-o",out/"erc.rpt",sch)
        execute("Netlist", "kicad-cli","sch","export","netlist","--format","kicadxml","-o",out/"rc.xml",sch)
        script("connectivity",out/"rc.xml","--svg",out/"rc.svg")
        script("kicadprint",sch,out/"native.pdf",*(["--font",font.resolve()] if font else []))
        with fitz.open(out/"native.pdf") as doc:
            if len(doc)!=1 or check_frame(doc[0],"E3",True,True):
                raise ValueError("Проверь рамку и графы в native.pdf")
            from connectorcheck import check_print
            for xs in ([35.76,50.76,60.76],[164.03,174.03,189.03]):
                check_print(doc[0],xs,[99.76,107.76,115.76,123.76],[["•","•"]]*3)
            info["native_pdf_notes"]=inspect(doc[0],"A4")[2]
            for note in info["native_pdf_notes"]:
                print("KiCad PDF ·",note)
    script("release","--verify",out/"rlc")
    if font:
        font=font.resolve()
        if native:
            twin=out/"twin"
            draft=out/"issue"
            script("demo_issue",twin)
            script("issue",twin/"twin.kicad_sch",draft,"--compact","--store",out/"norm-cache",
                   "--title",twin/"title.json","--font",font)
            script("verifyissue",draft,"--deep","--font",font,"--archive",out/"draft.zip","--html",out/"draft.html")
            report=json.loads((draft/"checks.json").read_text(encoding="utf-8"))
            if (len(report["drawings"])!=3 or len(report["trace"])!=8 or
                    any(event["level"]=="conflict" for event in report["events"])):
                raise ValueError("Проверь печать двух экземпляров одного узла")
        script("retitle",demo/"rlc",demo/"title.json",out/"reissued-src","--font",font)
        script("release",out/"reissued-src",out/"reissued","--font",font,"--visual","--strict",
               *(["--kicad"] if native else []))
        script("release","--verify",out/"reissued")
        script("changes",out/"rlc",out/"reissued",out/"diff")
        diff=json.loads((out/"diff/changes.json").read_text(encoding="utf-8"))
        if diff["parts"] or diff["positions"] or diff["topology_changed"] or diff["renamed_nets"]:
            raise ValueError("После смены реквизитов изменился состав или связи")
        data=json.loads((out/"reissued/checks.json").read_text(encoding="utf-8"))
        if data.get("print_font_sha256")!=hashlib.sha256(font.read_bytes()).hexdigest():
            raise ValueError("Проверь шрифт перевыпуска")
        info["reissued"]=data
    summary={"checks":checks,"drawings":kit,"rlc":info,
             "outputs":{str(p.relative_to(out)):hashlib.sha256(p.read_bytes()).hexdigest()
                        for p in sorted(out.rglob("*.pdf"))}}
    (out/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print("Сохранены контрольные примеры и журнал в",out)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out",type=Path,help="Новый каталог результатов")
    cli.add_argument("--kicad",action="store_true",help="Дополнительно выполнить ERC и экспорт в KiCad 9+")
    cli.add_argument("--clearance",action="store_true",help="Дополнительно проверить просветы УГО с NumPy и SciPy")
    cli.add_argument("--office",action="store_true",help="Проверить печать ПЭ3 XLSX в LibreOffice")
    cli.add_argument("--font",type=Path,help="Дополнительно перевыпустить пример с новым штампом и заданным TTF")
    args=cli.parse_args()
    try:
        run(args.out,args.kicad,args.clearance,args.office,args.font)
    except (OSError,ValueError,ImportError,subprocess.SubprocessError) as err:
        sys.exit(f"Проверка прервана. {err}. Проверь зависимости и журнал {args.out/'commands.log'}")
