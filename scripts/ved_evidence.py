"""Reopen the supplied drawing and instruction PDFs against the current source model."""
from io import BytesIO
from pathlib import Path

import pymupdf as fitz

from drawing_print import check_print, print_settings
import e5
import installation
import instruction
from pe3pdf import Lettering
from shopdata import fingerprints, load, require

ARTIFACTS={"manual":"IM.pdf","mount":"MC.pdf","diagram":"E5.pdf","assembly":"SB.pdf"}
MISSING="Не предъявлен"
CHECKED="Макет сверен"
SELF="Эта ведомость"
UNSUPPORTED="Сверка не пройдена"


def inputs(files,hashes,source,options,measured=None):
    """Only explicit paths and known file names. A foreign manifest supplies no paths."""
    packs={}
    for role,folder in options.items():
        if folder is None:
            continue
        pdf=ARTIFACTS[role]
        paths={role+"/"+file:Path(folder)/file for file in ("checks.json",pdf)}
        files.update(paths)
        hashes.update(fingerprints(paths))
        obj=load(paths[role+"/checks.json"])
        require(isinstance(obj,dict) and isinstance(obj.get("input_sha256"),dict),role+". Формат checks.json")
        if "observations.json" in obj["input_sha256"] and role in ("manual","mount"):
            extra={"observations.json":Path(measured) if measured else Path(source)/"observations.json"}
            if "observations.json" not in hashes:
                files.update(extra)
                hashes.update(fingerprints(extra))
        packs[role]=(obj,paths[role+"/"+pdf])
    if measured is not None:
        require("observations.json" in hashes,"Для указанных макетов не использован протокол панели")
    return packs


def expected(role,base):
    if role=="assembly":
        return {k[len("cable/"):]:v for k,v in base.items() if k.startswith("cable/") and k!="cable/spec.json"}
    omit=set()
    if role!="manual":
        omit.add("instruction.json")
    if role=="mount":
        omit.add("external.json")
    return {k:v for k,v in base.items() if k not in omit}


def confirm(role,d,obj,data,files,hashes,settings):
    require(obj.get("ok") is True and obj.get("issues")==[] and obj.get("check_only") is False,
            "Нужен успешный выпуск с печатью")
    code=d["code"][:-2] if role=="assembly" else d["code"]
    require(obj.get("designation")==code and obj.get("revision")==d["version"],
            "Иное обозначение или версия")
    required=expected(role,data[1])
    if role in ("manual","mount") and "observations.json" in obj["input_sha256"]:
        required["observations.json"]=hashes["observations.json"]
        original_files,original_hashes=data[:2]
        site=installation.assess({**original_files,"observations.json":files["observations.json"]},
                                 {**original_hashes,"observations.json":hashes["observations.json"]},
                                 *data[2:-1])
        require(site["ok"],"Не подтверждены размеры панели")
    require(obj["input_sha256"]==required,"Другой состав исходных данных")
    stem=ARTIFACTS[role]
    stamp=obj.get("sha256")
    require(isinstance(stamp,dict) and hashes[role+"/"+stem]==stamp.get(stem),"Изменился PDF после выпуска")
    key="printing" if role=="manual" else "drawing"
    printed=obj.get(key)
    require(isinstance(printed,dict) and printed.get("print_font_sha256")==settings["print_font_sha256"]
            and printed.get("draft_osifont") is settings["draft_osifont"],"Проверь шрифт и режим печати")


def pages(role,data,m,font):
    """Build fresh inspection geometry in memory. An intact hash alone is insufficient."""
    if role=="manual":
        from instruction_print import manual_pages
        from reportlab.lib.units import mm
        from reportlab.pdfgen.canvas import Canvas
        v=instruction.assess(data,m)
        require(v["ok"],"Не согласована ИМ")
        items,tables,_=instruction.prepare(data,m,v)
        canvas=Canvas(BytesIO(),pagesize=(210*mm,297*mm),initialFontName=font.key,invariant=1)
        return manual_pages(canvas,font,data,m,items,tables)
    if role=="mount":
        from installprint import Mount, Route
        v=installation.assess(*data[:-1])
        return [Mount(data[:-1],v,font),Route(data[:-1],v,font)]
    if role=="diagram":
        from e5print import External
        return [External(data,e5.assess(*data),font)]
    if role=="assembly":
        from cable_drawing import Assembly
        return [Assembly(data[6],data[8],font)]
    raise ValueError("Нет проверяющей процедуры "+role)


def examine(role,data,m,path,font,settings):
    shapes=pages(role,data,m,Lettering(font))
    try:
        with fitz.open(path) as book:
            require(book.is_pdf and not book.needs_pass and not book.is_repaired,"Формат PDF")
            require(len(book)==len(shapes),"Неполный комплект листов")
            check_print(book,font,settings)
            for page,sheet in zip(book,shapes):
                if role=="manual":
                    sheet.verify(page)
                else:
                    sheet.verify_ink(page)
    except (fitz.FileDataError,RuntimeError) as err:
        raise ValueError("Файл PDF не открывается или повреждён") from err
    return len(shapes)


def evaluate(docs,packs,data,m,files,hashes,font_path=None,draft_osifont=False):
    issues=[]
    proofs=[]
    if packs:
        font,settings=print_settings(font_path,draft_osifont)
    for d in docs:
        role=d["role"]
        record=dict(role=role,document=d["document"],copies=d["count"],verified=False,
                    status=SELF if role=="basis" else MISSING)
        if role in packs:
            obj,path=packs[role]
            try:
                confirm(role,d,obj,data,files,hashes,settings)
                count=examine(role,data,m,path,font,settings)
            except ValueError as err:
                record.update(status=UNSUPPORTED)
                issues.append(dict(code="VE_PROOF",at=d["document"],actual=str(err),
                                   expected="согласованный макет и отчёт о печати"))
            else:
                record.update(status=CHECKED,verified=True,pages=count,sha256=hashes[role+"/"+ARTIFACTS[role]])
        proofs.append(record)
    return issues,proofs
