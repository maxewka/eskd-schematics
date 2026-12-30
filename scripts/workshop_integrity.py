"""Verify the cross-document links of a closed set of training examples before collecting it."""
import csv
import hashlib
from io import StringIO
import json
from pathlib import Path
import stat
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from cable_checks import set_id
from shopdata import require, unique, bad_number
from workshop_profile import DOCS, GROUPS, ORIGINS, OUT, ROOT, SOURCE_KEY, SOURCES, approved

PREFIX="eskd-workshop/"
MAX_ITEM=12*1024*1024
MAX_TOTAL=64*1024*1024
BASE=set(SOURCES)|{f"{OUT}/{k}/{f}" for k,items in DOCS.items() for f in [*items,"checks.json"]}
THUMBS={f"preview/{key}-{stem}.png" for _,_,cards in GROUPS for key,stem,*_ in cards}
ALL=BASE|THUMBS|{"index.html","book.pdf","README.txt","manifest.json"}


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def obj(blob):
    return json.loads(blob.decode("utf-8-sig"),object_pairs_hook=unique,parse_constant=bad_number)


def read_regular(path):
    require(not path.is_symlink() and path.is_file() and 0<path.stat().st_size<=MAX_ITEM,
            f"Проверь обычный файл и его размер — {path.name}")
    return path.read_bytes()


def collect(root,negative=None):
    """Do not glob the workspace or include discovered files, even in a verified folder."""
    approved()
    files={f:read_regular(ROOT/f) for f in SOURCES}
    for key,names in DOCS.items():
        local=(negative if negative and key=="shortage" else root)/key
        require(not local.is_symlink() and local.is_dir(),f"Нет отдельного каталога {key}")
        required={*names,"checks.json"}
        require({f.name for f in local.iterdir()}==required,f"Проверь комплект файлов в {key}")
        for name in sorted(required):
            files[f"{OUT}/{key}/{name}"]=read_regular(local/name)
    return files


def fonts(value):
    if isinstance(value,dict):
        if "print_font_sha256" in value:
            require(value.get("draft_osifont") is False,"В альбом попал черновой шрифт")
            yield value["print_font_sha256"]
        for item in value.values():
            if isinstance(item,(dict,list)):
                yield from fonts(item)
    elif isinstance(value,list):
        for item in value:
            yield from fonts(item)


# Rows, columns, first observation field. Every following column is also left blank.
BLANKS={
    "instruction/protocol":(119,15,"Показание"),
    "ved/packing":(17,15,"В наличии"),
    "mount-wires/labels":(8,12,"Номер на конце"),
    "mount-wires/continuity":(45,10,"Наблюдение"),
    "mount-wires/inspection":(18,9,"Наблюдение"),
    "mount-wires/survey":(60,13,"Значение, мм"),
    "reels/measured-cuts":(19,20,"Замер, мм"),
    "reels/measured-returns":(10,12,"Замер, мм"),
    "cable/ends":(2,6,"Запись"),
}
for _name,_pairs,_cuts,_sections,_ends in (("loom",28,4,3,8),("cable",36,1,1,6)):
    BLANKS.update({_name+"/continuity":(_pairs,10,"Наблюдение"),
                   _name+"/cut":(_cuts,10,"Факт, мм"),_name+"/inspection":(11,4,"Результат"),
                   _name+"/sections":(_sections,5,"Факт, мм"),_name+"/terminal":(_ends,12,"Состояние")})


def verify_blanks(files,reports):
    cells=0
    for name,(n,width,first) in BLANKS.items():
        key=name.split("/")[0]
        msg="Нужен незаполненный бланк из текущего примера — "+name
        try:
            head,*rows=csv.reader(StringIO(files[f"{OUT}/{name}.csv"].decode("utf-8-sig"),newline=""),strict=True)
        except (csv.Error,ValueError) as err:
            raise ValueError(msg) from err
        require(len(head)==len(set(head))==width and first in head and len(rows)==n,msg)
        index=head.index(first)
        require(all(len(row)==width and not any(row[index:]) for row in rows),msg)
        if head[0].endswith(" SHA-256"):
            field={"loom":"set_sha256","cable":"set_sha256","mount-wires":"identity","reels":"identity"}.get(key,"source_id")
            require(all(row[0]==reports[key][field] for row in rows),msg)
        cells+=n*(width-index)
    actual=obj(files[f"{OUT}/overlay/print-check.json"])
    require(actual==dict(source_id=reports["overlay"]["source_id"],pdf_sha256=sha(files[f"{OUT}/overlay/overlay.pdf"]),
                         record="",basis="",limit_mm=None,uncertainty_mm=None,measured_mm=dict(X=None,Y=None,XY=None)),
            "Проверь бланк контроля бумажного шаблона")
    return dict(tables=len(BLANKS),rows=sum(n for n,_,_ in BLANKS.values()),cells=cells)


def evidence(files):
    require(BASE <= files.keys(),"Нет одного из файлов учебного комплекта")
    current=approved()
    hashes={name:sha(files[name]) for name in BASE}
    require({k:hashes[k] for k in SOURCES}==current,"Исходники отличаются от поставляемого примера")
    reports={}
    font=set()
    for key,items in DOCS.items():
        stem=f"{OUT}/{key}/"
        r=obj(files[stem+"checks.json"])
        require(isinstance(r,dict),f"{key}. Нарушена структура отчёта")
        require(r["input_sha256"]=={k:hashes[name] for k,name in ORIGINS[key].items()},
                f"{key}. Основание, состав или редакция отличаются от связанных документов")
        require(r["sha256"]=={f:hashes[stem+f] for f in items},f"{key}. Изменены результаты сборки")
        require(r.get("check_only",False) is False,f"{key}. Нужна сборка документов, а не только проверка")
        for field in ("source_id","set_sha256"):
            if field in r:
                require(r[field]==set_id(r["input_sha256"]),f"{key}. Недостоверная ссылка на исходники")
        if key=="parent":
            require(r.get("ok",True) is True and not r.get("issues") and
                    r["reference_checked"] is True and r["connections"]==r["table_connections_checked"]==7,
                    "Проверь Э4 и ТЭ4")
        elif key=="shortage":
            require(r["ok"] is False and r["issues"] and r["opened"] is None and r["pieces"]==28 and
                    sum(row["unplaced"] for row in r["materials"])==8,"Нужен отрицательный пример без задания на резку")
        else:
            require(r.get("ok") is True and not r.get("issues"),f"{key}. Проверка не пройдена")
        faces=list(fonts(r))
        require(faces,f"{key}. Нет идентификатора шрифта")
        font.update(faces)
        reports[key]=r
    require(len(font)==1, "Разные печатные шрифты. Собери всё одним профилем")
    verify_relations(reports)
    return dict(training_source=SOURCE_KEY,font_sha256=next(iter(font)),blanks=verify_blanks(files,reports),
                input_links=sum(len(g) for g in ORIGINS.values()),output_links=sum(map(len,DOCS.values())),
                stages=len(reports),missing=reports["ved"]["missing"],complete=False,
                shortage_order=reports["shortage"]["order"],shortage_pieces=8)


def verify_relations(r):
    # The same cable is used by two parent contexts. A connector name alone isn't globally unique.
    for key,number,revision in (("loom","ПРИМЕР.011","1"),("cable","ПРИМЕР.012","2"),
               ("station","ПРИМЕР.020МЧ","1"),("overlay","ПРИМЕР.020МЧ","1"),
               ("station-e5","ПРИМЕР.020Э5","1"),("instruction","ПРИМЕР.020ИМ","1"),
               ("ved","ПРИМЕР.020ВЭ","1"),("stands","ПРИМЕР.040","1"),("mount-wires","ПРИМЕР.030-01МЭ","2")):
        require((r[key]["designation"],r[key]["revision"])==(number,revision),
                f"{key}. Несогласованное обозначение или версия")
    require((r["parent"]["code"],r["parent"]["version"])==("ПРИМЕР.010Э4","2"),"Проверь версию Э4")
    require(len(r["parent"]["assemblies"])==2,"Э4 должна содержать обе сборки")
    for item,key in zip(r["parent"]["assemblies"],("loom","cable")):
        for field in ("designation","revision"):
            require(r[key][field]==r[key+"-spec"][field]==item[field],f"{key}. Э4, СБ и СП расходятся")
    im,ve,e=r["instruction"],r["ved"],r["station-e5"]
    require(e["lines"]==im["lines"] and e["full_pairs"]==im["full_pairs"]==36 and
            e["field_pairs"]==im["field_pairs"]==28 and im["form_rows"]==119,
            "Различаются таблицы подключения Э5 и ИМ")
    require(r["overlay"]["paper"] is None and r["overlay"]["print"]["scale"]==1 and
            len(r["station"]["observations"]["dimensions"])==24 and
            "имитация" in r["station"]["observations"]["source"],"Смешаны реальные и учебные наблюдения")
    require(ve["complete"] is False and len(ve["missing"])==7 and ve["verified_drafts"]==4 and
            ve["copies"]==14 and ve["packing_rows"]==17 and all(f["actual"] is None for f in ve["folders"]),
            "Нельзя объявлять демонстрационную ВЭ комплектной")
    for key,pairs in (("loom",28),("cable",36)):
        require(r[key]["forms"]==dict(pairs=pairs,closed=4,open=pairs-4,visual=11)
                and "records" not in r[key],f"{key}. Нужна исходная программа проверки без результатов")
    require(r["mount-wires"]["mode"]=="print" and r["mount-wires"]["records"] is None
            and r["mount-wires"]["planned"]==dict(pairs=45,closed=4,visual=18,dimensions=60),
            "Проверь пустые записи МЭ")
    require([(r[k]["order"],r[k]["mode"]) for k in ("reels","shortage")]==[("МП-01","plan"),("МП-02","plan")]
            and all(r[k]["records"] is None and r[k]["next"] is None and r[k]["released"]==[]
                    for k in ("reels","shortage"))
            and r["reels"]["snapshot"]==r["shortage"]["snapshot"]=="ОСТ-1"
            and r["reels"]["pieces"]==19 and r["reels"]["opened"]==10,"Различай расчёт и выдачу материалов")


def inventory(files,proof,pages):
    return dict(format=1,description="Монтаж и кабели. Учебный комплект",evidence=proof,pages=pages,
                sha256={k:sha(b) for k,b in sorted(files.items()) if k!="manifest.json"})


def read(root):
    root=Path(root)
    require(not root.is_symlink(),"Укажи сам каталог или архив")
    if root.is_dir():
        dirs={str(p.as_posix()) for f in ALL for p in Path(f).parents if p!=Path(".")}
        files={}
        total=0
        for p in root.rglob("*"):
            name=p.relative_to(root).as_posix()
            require(not p.is_symlink(),"В комплекте есть ссылка на другой файл")
            if p.is_dir():
                require(name in dirs,"Посторонняя папка в комплекте")
                continue
            require(name in ALL,"В каталоге посторонний файл")
            total+=p.stat().st_size
            require(total<=MAX_TOTAL,"Превышен размер комплекта")
            files[name]=read_regular(p)
    else:
        require(root.is_file() and root.stat().st_size<=MAX_TOTAL,"Проверь объём ZIP или путь")
        with ZipFile(root) as z:
            infos=z.infolist()
            require(len(infos)==len(ALL) and {i.filename for i in infos}=={PREFIX+f for f in ALL},
                    "Проверь пути, повторы и состав архива")
            require(all(0<i.file_size<=MAX_ITEM and not i.flag_bits & 1 and
                        not stat.S_ISLNK(i.external_attr>>16) for i in infos)
                    and sum(i.file_size for i in infos)<=MAX_TOTAL,"Проверь типы и размеры файлов ZIP")
            files={i.filename[len(PREFIX):]:z.read(i) for i in infos}
    require(files.keys()==ALL and sum(map(len,files.values()))<=MAX_TOTAL,"Неполный комплект или превышен лимит")
    return files


def save_archive(output,files):
    """Fixed names, neutral metadata, exclusive write. Never include a path from the archive itself."""
    require(files.keys()==ALL,"Неполный комплект для архива")
    with output.open("xb") as target:
        try:
            with ZipFile(target,"w") as z:
                for name,data in sorted(files.items()):
                    info=ZipInfo(PREFIX+name)
                    info.create_system=3
                    info.external_attr=0o100644<<16
                    z.writestr(info,data,compress_type=ZIP_DEFLATED,compresslevel=8)
        except Exception:
            target.close()
            output.unlink(missing_ok=True)
            raise
