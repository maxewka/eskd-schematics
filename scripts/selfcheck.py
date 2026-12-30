"""Reproduce the installed skill examples in a new directory. No network access."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]


def run(out, native=False, clearance=False, office=False, font=None):
    import pymupdf as fitz
    import ensure_gost
    import printfont
    from pdfcheck import inspect, check_frame, read_version

    # Do not let a child renderer initiate a download during the offline check.
    # The explicit trial face is also the default for the RLC XLSX and its proof.
    if font:
        font = font.expanduser().resolve()
        face = font
    else:
        try:
            face = ensure_gost.ensure(offline=True)
        except FileNotFoundError as err:
            raise FileNotFoundError(f"{err}. Подготовь шрифт командой python -B scripts/ensure_gost.py "
                                    "или укажи локальный TTF через --font") from err
    if not face.is_file():
        raise ValueError(f"Нет файла шрифта {face}")
    env = dict(os.environ, ESKD_GOST_FONT=str(face))
    out=out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    work=out/"kicad-rc"
    log=out/"commands.log"
    checks=[]
    def execute(title,*cmd,timeout=420):
        with log.open("ab") as stream:
            stream.write(("\n"+title+"\n").encode())
            stream.flush()
            subprocess.run([str(s) for s in cmd],stdout=stream,stderr=subprocess.STDOUT,
                           check=True,timeout=timeout,cwd=out,env=env)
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
    # Hundreds of separate CAD, rasterisation and rendering tests run in this one command.
    execute("unittest",sys.executable,"-B","-m","unittest","discover","-s",ROOT/"scripts","-p","test_*.py",
            timeout=1800)
    script("lookup","--standard","2.702","--clause","5.3.28")
    script("ugocheck","--audit")
    script("normatlas","--audit")
    script("pcb_limits",demo/"pcb"/"limits.json")
    script("smt_fit",demo/"pcba/fit-smt.json","--board",demo/"pcb/board.kicad_pcb")
    script("tht",demo/"pcb/board.kicad_pcb",demo/"pcba/assembly.json","--check",demo/"pcba/tht.json")
    script("requisites",demo/"requisites.json","--title",demo/"title.json")
    script("loom_limits",demo/"interconnect/limits.json","--loom",demo/"interconnect/loom")
    script("wire_ends",demo/"interconnect/contact.json")
    script("wire_ends",demo/"interconnect/crimp.json","--loom",demo/"interconnect/loom")
    script("wire_ends",out/"ends-blank.json","--loom",demo/"interconnect/loom","--blank")
    script("normview",out/"ESKD.html","--audit")
    script("ugocheck","--svg",demo/"rc-checked.svg","--map",demo/"rc-ugo.json")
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
    with fitz.open(out/"rlc/Review/review.pdf") as reviewed:
        printfont.check_face(reviewed, printfont.describe(face)["postscript"])
    if office:
        proof=out/"office"
        proof.mkdir()
        execute("LibreOffice","soffice","-env:UserInstallation="+(out/"profile").as_uri(),
                "--headless","--convert-to","pdf","--outdir",proof,out/"rlc/PE3.xlsx")
        document(proof/"PE3.pdf","A4","PE3","1")
        script("officeproof",demo/"rlc/PE3.csv",out/"rlc/PE3.xlsx",proof/"PE3.pdf","--font",face)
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
    interconnect=demo/"interconnect"
    for name,pairs,count in [("loom",28,4),("cable",36,1)]:
        script("cable",interconnect/name,out/name,"--print-svg")
        document(out/name/"SB.pdf","A3","E3","1" if name=="loom" else "2")
        spec=out/f"{name}-spec"
        script("specification",interconnect/name/"spec.json",spec,"--assembly",interconnect/name)
        document(spec/"SP.pdf","A4","SP","1" if name=="loom" else "2")
        if json.loads((spec/"checks.json").read_bytes())["assembly"]["positions"]!=(9 if name=="loom" else 8):
            raise ValueError(f"Проверь спецификацию {name}")
        verified=json.loads((out/name/"checks.json").read_bytes())
        if not verified["ok"] or verified["forms"]["pairs"]!=pairs or len(verified["cuts"])!=count:
            raise ValueError(f"Проверь раскрой и карту контроля {name}")
    script("e4",interconnect/"wiring.csv",out/"parent","--name","Блок индикации",
           "--code","ПРИМЕР.010Э4","--version","2","--organization","Учебный пример",
           "--assembly",interconnect/"loom","--assembly",interconnect/"cable",
           "--te4","--double-head","--print-svg",
           "--instruction","В графах «Примечание» указана расцветка проводов и жил.")
    document(out/"parent/E4.pdf","A3","E3","2")
    document(out/"parent/TE4.pdf","A4","TE4","2")
    parent=json.loads((out/"parent/checks.json").read_bytes())
    if parent["table_connections_checked"]!=7 or len(parent["connectors"])!=5:
        raise ValueError("Проверь Э4 с разветвлённым жгутом")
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
        package=out/"pcb-package"
        request=demo/"pcb/register.json"
        script("pcbpackage","build",board,package,"--register",request,"--code","ПРИМЕР.001",
               "--version","1","--font",face.resolve(),"--print-svg")
        script("pcbpackage","check",board,package,"--register",request)
        export=json.loads((package/"package.json").read_bytes())
        if (export["release_approved"] or len(export["cam"]["files"])!=10 or
                export["cam"]["drill_delta_mm"]!=0 or not export["cam"]["drc"]["unconnected_items"]):
            raise ValueError("Раздели совпадение файлов CAM и нерешённые замечания DRC")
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
    station=demo/"installation"
    script("installation",station,out/"station","--cable",interconnect/"cable","--print-svg",
           "--measured",station/"observations.json")
    station_data=json.loads((out/"station/checks.json").read_bytes())
    if (not station_data["ok"] or len(station_data["observations"]["dimensions"])!=24 or
        len(station_data["routing"]["phases"])!=3 or len(station_data["drawing"]["pages"])!=2):
        raise ValueError("Проверь монтажный чертёж, замеры и ход разъёмов")
    overlay_args=("--cable",interconnect/"cable","--font",face.resolve())
    script("panel_template",station,out/"overlay",*overlay_args)
    script("panel_template",station,out/"overlay-verify",*overlay_args,"--verify",out/"overlay")
    panel=json.loads((out/"overlay-verify/checks.json").read_bytes())
    if (not panel["ok"] or panel["paper"] is not None or panel["dxf"]["closed_contours"]!=5 or
        panel["print"]["scale"]!=1 or panel["source_id"]!=json.loads((out/"overlay/checks.json").read_bytes())["source_id"]):
        raise ValueError("Проверь наложение 1:1 и замкнутые контуры панели")
    script("e5",station,out/"station-e5","--cable",interconnect/"cable","--print-svg")
    document(out/"station-e5/E5.pdf","A3","E3","1")
    external=json.loads((out/"station-e5/checks.json").read_bytes())
    if (external["field_pairs"]!=28 or external["full_pairs"]!=36 or
        [s["sensor"] for s in external["lines"]]!=["XS1:1","XS1:2","XS1:3"] or
        [s["unit"] for s in external["lines"]]!=["XP1:2","XP1:1","XP1:3"]):
        raise ValueError("Проверь адреса внешнего монтажа и экран Э5")
    script("station",demo/"station",out/"stands","--unit",station,
           "--cable",interconnect/"cable","--print-svg")
    for code in ("E6","E7"):
        document(out/"stands"/(code+".pdf"),"A3","E3","1")
    stands=json.loads((out/"stands/checks.json").read_bytes())
    if (stands["order_back"]!=["Пост 2","Пост 1"] or len(stands["links"])!=6 or
        sum(row["count"] for row in stands["needed"] if row["code"]=="ПРИМЕР.012")!=1):
        raise ValueError("Проверь ориентацию постов и поставку кабелей")
    script("instruction",station,out/"instruction","--cable",interconnect/"cable",
           "--measured",station/"observations.json","--font",face.resolve())
    im=json.loads((out/"instruction/checks.json").read_bytes())
    if (not im["ok"] or im["form_rows"]!=119 or im["field_pairs"]!=28 or im["full_pairs"]!=36 or
        len(im["printing"]["pages"])!=7 or len(im["printing"]["form"])!=8 or
        sum(row["empty"] for row in im["printing"]["form"])!=2*im["form_rows"]):
        raise ValueError("Проверь комплект ИМ, число доступных пар и пустые клетки протокола")
    script("ved",station,out/"ved","--cable",interconnect/"cable","--im",out/"instruction",
           "--mount",out/"station","--e5",out/"station-e5","--sb",out/"cable","--font",face.resolve())
    ve=json.loads((out/"ved/checks.json").read_bytes())
    if (not ve["ok"] or ve["complete"] or ve["verified_drafts"]!=4 or len(ve["missing"])!=7 or
        len(ve["printing"]["pages"])!=2 or len(ve["printing"]["folders"])!=4 or
        ve["printing"]["packing"][0]["empty"]!=68 or [f["minimum"] for f in ve["folders"]]!=[21,8]):
        raise ValueError("Проверь ВЭ, непредъявленные документы и минимальный состав папок")
    wiring_shop=demo/"electromount/shop"
    script("electromount_shop",wiring_shop,out/"mount-wires","--print-svg")
    script("electromount_shop",wiring_shop,out/"mount-verify","--verify",out/"mount-wires")
    document(out/"mount-wires/ME.pdf","A3","E3","2")
    m=json.loads((out/"mount-verify/checks.json").read_bytes())
    if not m["ok"] or m["planned"]!=dict(pairs=45,closed=4,visual=18,dimensions=60):
        raise ValueError("Проверь монтаж между колодками и план контроля МЭ")
    script("reels",demo/"reels",out/"reels","--cable",interconnect/"cable",
           "--loom",interconnect/"loom","--panel",wiring_shop,"--font",face.resolve())
    cuts=json.loads((out/"reels/checks.json").read_bytes())
    if (not cuts["ok"] or cuts["pieces"]!=19 or cuts["units"]!=7 or cuts["opened"]!=10 or
        cuts["printing"]["pages"]!=3 or cuts["records"] is not None):
        raise ValueError("Проверь потребность в целых заготовках и раскрой бухт")
    script("workshop",out/"workshop","--collect",out,"--font",face.resolve())
    script("workshop",out/"workshop","--pack",out/"workshop.zip")
    script("workshop",out/"workshop.zip","--verify")
    atlas=json.loads((out/"workshop/manifest.json").read_bytes())
    if (atlas["pages"]!=dict(total=41,originals=40,links=20,formats={"A3":9,"A4":31})
            or len(atlas["evidence"]["missing"])!=7 or atlas["evidence"]["complete"] is not False):
        raise ValueError("Проверь оглавление и статус комплектности учебного альбома")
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
            script("verifyissue",draft,"--deep","--font",font,"--source",twin/"twin.kicad_sch",
                   "--archive",out/"draft.zip","--html",out/"draft.html")
            report=json.loads((draft/"checks.json").read_text(encoding="utf-8"))
            if (len(report["drawings"])!=3 or len(report["trace"])!=8 or
                    any(event["level"]=="conflict" for event in report["events"])):
                raise ValueError("Проверь печать двух экземпляров одного узла")
            # One shared E3, a separate PE3 and no electrical change after transfer.
            import issuedelta
            moved=out/"twin-02"
            second=out/"issue-02"
            shutil.copytree(twin,moved)
            title=moved/"title.json"
            details=json.loads(title.read_text(encoding="utf-8"))
            details.update(pe3_code="ПРИМЕР-02ПЭ3",pe3_version="3")
            title.write_text(json.dumps(details,ensure_ascii=False),encoding="utf-8")
            root=moved/"twin.kicad_sch"
            script("issue",root,second,"--compact","--store",out/"norm-cache","--title",title,"--font",font)
            script("verifyissue",second,"--deep","--font",font,"--source",root,"--against",draft,"--json")
            script("issuedelta",draft,second,"--json")
            latest=issuedelta.read(second)
            delta=issuedelta.compare(issuedelta.read(draft),latest)
            listing=latest.report["list_identity"]
            if (delta["status"]!="publication" or delta["print_fields"]!=["list_identity"]
                    or delta["changed_inputs"]!=["title"] or listing["code"]!=details["pe3_code"]
                    or listing["version"]!=details["pe3_version"]
                    or any(event["level"]=="conflict" for event in latest.report["events"])):
                raise ValueError("При смене исполнения ПЭ3 проверь реквизиты Э3 и электрические связи")
        script("retitle",demo/"rlc",demo/"title.json",out/"reissued-src","--font",font)
        script("release",out/"reissued-src",out/"reissued","--font",font,"--visual","--strict",
               *(["--kicad"] if native else []))
        script("release","--verify",out/"reissued")
        with fitz.open(out/"reissued/Review/review.pdf") as reviewed:
            printfont.check_face(reviewed, printfont.describe(font)["postscript"])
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


def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out",type=Path,help="Новый каталог результатов")
    cli.add_argument("--kicad",action="store_true",help="Дополнительно выполнить ERC и экспорт в KiCad 9+")
    cli.add_argument("--clearance",action="store_true",help="Дополнительно проверить просветы УГО с NumPy и SciPy")
    cli.add_argument("--office",action="store_true",help="Проверить печать ПЭ3 XLSX в LibreOffice")
    cli.add_argument("--font",type=Path,help="Дополнительно перевыпустить пример с новым штампом и заданным TTF")
    args=cli.parse_args(argv)
    log = args.out / "commands.log"
    previous = args.out.exists() or args.out.is_symlink()
    try:
        run(args.out,args.kicad,args.clearance,args.office,args.font)
    except (OSError,ValueError,ImportError,subprocess.SubprocessError) as err:
        hint = ""
        if previous:
            hint = ". Укажи новый каталог результатов"
        elif log.is_file():
            hint = f". Проверь журнал {log}"
        print(f"Проверка прервана. {err}{hint}", file=sys.stderr)
        return 1
    return 0


if __name__=="__main__":
    sys.exit(main())
