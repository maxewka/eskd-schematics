"""Verify a local draft bundle, compare two releases, or archive only validated outputs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import zipfile


FIXED={"E3.pdf","PE3.pdf","PE3.xlsx","PE3.csv","CAD.json","NORM.json","NORM.md",
       "CHECK.html","CHECK.md","Audit/audit.json","Audit/audit.md"}


def _unique(items):
    result={}
    for key,value in items:
        if key in result:
            raise ValueError(f"Дублированный ключ {key}")
        result[key]=value
    return result


def _read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"),object_pairs_hook=_unique)


def _digest(path):
    h=sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()


def manifest(folder):
    """Report integrity, not authenticity. Use no path outside the documented layout."""
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("Нужен обычный каталог с checks.json")
    actual=set()
    folders=set()
    for path in folder.rglob("*"):
        rel=path.relative_to(folder).as_posix()
        if path.is_symlink() or getattr(path,"is_junction",lambda:False)():
            raise ValueError(f"Ссылка в составе комплекта · {rel}")
        if path.is_file():
            actual.add(rel)
        elif path.is_dir():
            folders.add(rel)
        else:
            raise ValueError(f"Необычный тип файла · {rel}")
    if folders!={"Audit","E3.review","PE3.review"}:
        raise ValueError("Неожиданный состав подкаталогов")
    expected=_digest(folder/"checks.json")
    if (folder/"checks.sha256").read_text(encoding="ascii").strip()!=expected+"  checks.json":
        raise ValueError("Изменён checks.json или checks.sha256")
    report=_read(folder/"checks.json")
    if report["schema"]!=2 or report["status"]!="Черновик" or not report["positions"]:
        raise ValueError("Неизвестный формат или статус комплекта")
    if report.get("fixed_frame",False) not in (True,False):
        raise ValueError("Недопустимый статус бланка")
    expected_notes=[]
    for event in report["events"]:
        if event["level"] not in {"info","review","conflict"}:
            raise ValueError("Неизвестный тип замечания")
        if event["level"]!="info":
            expected_notes.append(f"{event['where']} — {event['message']}")
    if expected_notes!=report["findings"]:
        raise ValueError("Расхождение событий и замечаний в отчёте")
    allowed=set(FIXED)
    if report.get("fixed_frame"):
        allowed.add("ESKD.kicad_wks")
    for name,key in [("E3","drawings"),("PE3","lists")]:
        pages=report[key]
        if not pages or any(row["page"]!=i for i,row in enumerate(pages,1)):
            raise ValueError(f"{name}. Проверь номера листов")
        allowed.update(f"{name}.review/{i:03}.png" for i in range(1,len(pages)+1))
        allowed.update(f"{name}.review/{f}" for f in ("review.pdf","report.json"))
    if not isinstance(report["files"],dict) or set(report["files"])!=allowed:
        raise ValueError("Состав ведомости не соответствует формату комплекта")
    expected_files=allowed|{"checks.json","checks.sha256"}
    if actual!=expected_files:
        raise ValueError(f"Отсутствуют {sorted(expected_files-actual)}. Посторонние файлы {sorted(actual-expected_files)}")
    modified=[]
    for rel,value in report["files"].items():
        if not isinstance(value,str) or not re.fullmatch(r"[a-f0-9]{64}",value) or _digest(folder/rel)!=value:
            modified.append(rel)
    if modified:
        raise ValueError("После сборки изменены файлы · "+", ".join(sorted(modified)))
    for name in ("E3","PE3"):
        log=_read(folder/f"{name}.review/report.json")
        if log["sha256"]!=report["files"][name+".pdf"]:
            raise ValueError(f"{name}. Пометки относятся к другой печати")
    audit=_read(folder/"Audit/audit.json")
    if (audit["sheets"][0]["sha256"]!=report["source_sha256"] or
        set(report["positions"])!=set(audit["parts"]) or
        set(report["positions"])!={r["reference"] for r in report["trace"]} or
        len(report["trace"])!=len(audit["parts"]) or
        len(report["positions"])!=len(audit["parts"]) or
        len(report["drawings"])!=len(audit["sheets"])):
        raise ValueError("Расхождение состава Э3 и сведений о проекте")
    for record,sheet in zip(report["drawings"],audit["sheets"]):
        if (record["file"]!=sheet["file"] or record["path"]!=sheet["path"] or
            record["expected"]!=sheet["parts"] or
            sheet["sha256"]!=report["sources"].get("sch/"+sheet["file"])):
            raise ValueError(f"Изменилась привязка листа {record['page']}")
    return report


def deep_check(folder,report,font=None):
    """Independent content checks from recorded audit data. No CAD or network needed."""
    import fitz
    import gostcheck
    import issueprint
    import issuereport
    import issueframe
    import issuecad
    import normscope
    import papertrace
    import pdfcheck
    import listcheck
    import listpdf
    import partproof
    import pe3pdf
    import printfont
    from projectaudit import compact
    import readback
    import sheetnotes
    import visualaudit
    from ensure_gost import ensure

    font=font or ensure(True)
    if [v for k,v in report["sources"].items() if k.startswith("font/")]!=[_digest(font)]:
        raise ValueError("Для повторного контроля нужен тот же файл шрифта, что при выпуске")
    info=printfont.describe(font)
    gostcheck.verify_metrics(info)
    if info!=report["font"]:
        raise ValueError("Изменились сведения о шрифте")
    table=folder/"PE3.csv"
    audit=_read(folder/"Audit/audit.json")
    check=partproof.assess(audit["parts"],pe3pdf.read_items(table))
    pages=issueprint.locate(table,font,report["compact"],check)
    if pages!=len(report["lists"]) or check!=report["trace"]:
        raise ValueError("ПЭ3 расходится с таблицей соответствия при повторной сверке")
    cad=_read(folder/"CAD.json")
    norm=_read(folder/"NORM.json")
    if norm["summary"]!=report["norms"]:
        raise ValueError("Расхождение итогов нормативной проверки")
    if (folder/"NORM.md").read_text(encoding="utf-8")!=normscope.markdown(norm):
        raise ValueError("Расхождение текстового и машинного отчётов об основаниях")
    for path,body in (("CHECK.md",issuereport.markdown(report,cad)),
                      ("CHECK.html",issuereport.index(report,cad,norm))):
        if (folder/path).read_text(encoding="utf-8")!=body:
            raise ValueError(f"{path}. Проверь соответствие отчёта сохранённым данным и версии генератора")
    for level,key,where,message in issuecad.report_issues(cad):
        if dict(level=level,code=key,where=where,message=message) not in report["events"]:
            raise ValueError(f"{where}. Замечание САПР потеряно при сборке")
    if report.get("fixed_frame"):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as work:
            wks=issueframe.generate(Path(work)/"sheet.kicad_wks",report["identity"],font)
            if wks.read_text(encoding="utf-8")!=(folder/"ESKD.kicad_wks").read_text(encoding="utf-8"):
                raise ValueError("Реквизиты бланка изменены")
    refs={row["reference"]:row for row in check}
    def require(level,key,where,message):
        if dict(level=level,code=key,where=where,message=message) not in report["events"]:
            raise ValueError(f"{where}. Не отражено замечание {key}")
    for row in norm["standards"]:
        if row["attention"]:
            require("review","norm",row["name"],". ".join(row["attention"]))
    for conflict in norm["conflicts"]:
        require("review","instruction",f"{conflict['file']} · {conflict['line']}",conflict['message'])
    for item in audit["issues"]:
        require(item["level"],item["code"],compact(item["refs"]),item["message"])
    grouped={}
    for row in check:
        for msg in row["issues"]:
            grouped.setdefault((msg["level"],msg["code"],msg["message"]),[]).append(row["reference"])
    for (level,code,message),positions in grouped.items():
        require(level,code,compact(positions)+" · ПЭ3",message)
    nets=cad["netlist"]
    pins={(r["reference"],r["pin"]):r["net"] for r in nets["contacts"]}
    if len(pins)!=nets["pins"] or len(pins)!=len(nets["contacts"]):
        raise ValueError("Расхождение сведений о физических контактах")
    face=pe3pdf.Lettering(font)
    listcheck.check(table,folder/"PE3.xlsx")
    listpdf.check(table,folder/"PE3.pdf",compact=report["compact"],font_path=font)
    cfg=dict(report["list_identity"])
    cfg["code"]=cfg["code"][:-3]+"Э3"
    readback.check_workbook(folder/"PE3.xlsx",cfg,len(report["lists"]),font)
    for form,key in [("E3","drawings"),("PE3","lists")]:
        path=folder/(form+".pdf")
        with fitz.open(path) as doc:
            printfont.check_face(doc,info["postscript"])
            if len(doc)!=len(report[key]):
                raise ValueError(f"{form}. Изменилось число листов")
            if form=="PE3":
                readback.check_pdf_stamp(doc[0],form,cfg)
            for i,page in enumerate(doc):
                mm=issueprint.MM
                labels=visualaudit.visible_labels(page)
                seen=issueprint.visible_fields(labels,page.rect.width*mm,page.rect.height*mm,i==0,form)
                seen["heights"]=gostcheck.heights(page,face.cap/face.em)
                seen["width_mm"]=round(page.rect.width*mm,3)
                seen["height_mm"]=round(page.rect.height*mm,3)
                if (report["electronic"] if form=="E3" else cfg["version"]):
                    seen["version"]=pdfcheck.read_version(page,form,i==0,visible_only=True)
                if form=="E3":
                    seen["evidence"]=papertrace.inspect(audit["anchors"][str(i+1)],labels,refs,pins,cad.get("circuits",[]))
                    location=f"Э3 · лист {i+1}"
                    for name,description in sheetnotes.inspect(labels,page.rect.width*mm,page.rect.height*mm,
                                                               i+1,len(doc),references=refs):
                        require("review",name,location,description)
                    for observation in seen["evidence"]:
                        for event in observation["issues"]:
                            require(event["level"],event["code"],location+" · "+observation["reference"],event["message"])
                    if i==0:
                        try:
                            readback.check_pdf_stamp(page,"E3",report["identity"])
                        except ValueError as exc:
                            if not any(e["code"]=="identity" and e["message"]==str(exc) for e in report["events"]):
                                raise
                if any(v!=report[key][i][k] for k,v in seen.items()):
                    raise ValueError(f"{form}. Изменились видимые реквизиты или позиции на листе {i+1}")

    for event in papertrace.uncovered(cad.get("circuits",[]),pins,report["drawings"]):
        require(*event)


def changes(before,after):
    """Semantic delta does not equate PDF byte equality with identical components."""
    result={}
    for key in ["sources","files"]:
        a,b=before[key],after[key]
        result[key]=[k for k in sorted(a.keys()|b.keys()) if a.get(k)!=b.get(k)]
    for key in ["identity","list_identity","font"]:
        if before[key]!=after[key]:
            result[key]=[before[key],after[key]]
    a,b=({r["reference"]:r for r in doc["trace"]} for doc in (before,after))
    result["added"]=sorted(b.keys()-a.keys())
    result["removed"]=sorted(a.keys()-b.keys())
    result["updated"]={}
    for ref in sorted(a.keys()&b.keys()):
        missing={"missing":True}
        diff={k:[a[ref].get(k,missing),b[ref].get(k,missing)]
              for k in sorted(a[ref].keys()|b[ref].keys())
              if a[ref].get(k,missing)!=b[ref].get(k,missing)}
        if diff:
            result["updated"][ref]=diff
    for key,side,other in (("new_findings",after,before),("resolved_findings",before,after)):
        result[key]=sorted(set(side["findings"])-set(other["findings"]))
    return result


def archive(folder,out):
    if out.suffix.lower()!=".zip" or out.resolve().is_relative_to(folder.resolve()):
        raise ValueError("Нужен новый ZIP вне проверяемой папки")
    if out.exists() or out.is_symlink():
        raise FileExistsError(out)
    report=manifest(folder)
    files=dict(report["files"])
    for f in ("checks.json","checks.sha256"):
        files[f]=_digest(folder/f)
    created=False
    try:
        with zipfile.ZipFile(out,"x",compression=zipfile.ZIP_DEFLATED) as z:
            created=True
            for rel,checksum in sorted(files.items()):
                data=(folder/rel).read_bytes()
                if sha256(data).hexdigest()!=checksum:
                    raise ValueError(f"Файл изменился в процессе упаковки · {rel}")
                z.writestr("Draft/"+rel,data)
        with zipfile.ZipFile(out) as z:
            if z.testzip() or set(z.namelist())!={"Draft/"+s for s in files}:
                raise ValueError("Ошибка проверки архива")
        if report!=manifest(folder):
            raise ValueError("Состав изменился при упаковке")
    except BaseException:
        if created:
            out.unlink(missing_ok=True)
        raise


def portable(folder,out):
    """Build one offline review copy. Never embed the source project or arbitrary side files."""
    import base64
    import issuereport
    import mimetypes
    if out.suffix.lower()!=".html" or out.resolve().is_relative_to(folder.resolve()):
        raise ValueError("Укажи новый HTML вне проверяемой папки")
    if out.exists() or out.is_symlink():
        raise FileExistsError(out)
    report=manifest(folder)
    body=issuereport.index(report,_read(folder/"CAD.json"),_read(folder/"NORM.json"))
    if body!=(folder/"CHECK.html").read_text(encoding="utf-8"):
        raise ValueError("Для переноса нужен отчёт той же версии генератора")
    included={}
    size=0
    def encoded(rel):
        nonlocal size
        if rel not in report["files"] and rel!="checks.json":
            raise ValueError("Нет ссылки в ведомости · "+rel)
        path=folder/rel
        size+=path.stat().st_size
        if size>64*1024*1024:
            raise ValueError("Для такого объёма используй --archive. Лимит вложений HTML по профилю 64 МиБ")
        binary=path.read_bytes()
        if rel!="checks.json" and sha256(binary).hexdigest()!=report["files"][rel]:
            raise ValueError("Состав изменился при переносе · "+rel)
        return base64.b64encode(binary).decode("ascii")
    def picture(match):
        return 'src="data:image/png;base64,'+encoded(match[1])+'"'
    body=re.sub(r'src="((?:E3|PE3)[.]review/[0-9]+[.]png)"',picture,body)
    def links(match):
        ref=match[1]
        if ref=="data:," or ref.startswith(("#","https://protect.gost.ru/")):
            return match[0]
        path,_,frag=ref.partition("#")
        if path not in included:
            mime=mimetypes.guess_type(path)[0] or "application/octet-stream"
            included[path]=[mime,encoded(path)]
        return f'href="#files" data-file="{path}" data-fragment="{frag}"'
    body=re.sub(r'href="([^"]+)"',links,body)
    script="""
const embedded=EMBEDDED_DATA;
const localURLs=new Map();
for(const link of document.querySelectorAll('a[data-file]')){
 const key=link.dataset.file;
 if(!localURLs.has(key)){
  const [type,data]=embedded[key];
  const bytes=Uint8Array.from(atob(data),x=>x.charCodeAt(0));
  localURLs.set(key,URL.createObjectURL(new Blob([bytes],{type})));
 }
 link.href=localURLs.get(key)+(link.dataset.fragment?'#'+link.dataset.fragment:'');
 if(key.endsWith('.pdf')){link.target='_blank';link.rel='noopener';}
 else link.download=key.replaceAll('/','-');
}
""".replace("EMBEDDED_DATA",json.dumps(included,separators=(",",":")))
    body=body.replace('<div class="files">','<div id="files" class="files">')
    body=body.replace("</body>",'<script>'+script+'</script></body>')
    if manifest(folder)!=report:
        raise ValueError("Состав изменился при подготовке HTML")
    with out.open("x",encoding="utf-8") as file:
        file.write(body)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('folder',type=Path)
    cli.add_argument('--deep',action='store_true',help='Перечитать содержимое ведомости и печатных листов')
    cli.add_argument('--font',type=Path)
    cli.add_argument('--against',type=Path,help='Сравнить с предыдущей папкой этого формата')
    cli.add_argument('--html',type=Path,help='Один автономный HTML с приложенными PDF и таблицами')
    cli.add_argument('--archive',type=Path,help='Упаковать проверенную папку без посторонних файлов')
    cli.add_argument('--strict',action='store_true',help='Вернуть 1 при оставшихся замечаниях')
    args=cli.parse_args()
    try:
        report=manifest(args.folder)
        if args.deep:
            deep_check(args.folder,report,args.font)
        if args.against:
            print(json.dumps(changes(manifest(args.against),report),ensure_ascii=False,indent=2))
        if args.html:
            portable(args.folder,args.html)
        if args.archive:
            archive(args.folder,args.archive)
        print("Контроль комплекта пройден · черновик · замечаний",len(report["findings"]))
        return int(args.strict and bool(report["findings"]))
    except (ValueError,OSError,KeyError,AttributeError,TypeError,ImportError,IndexError,RuntimeError,zipfile.BadZipFile) as exc:
        print(f"Ошибка проверки · {exc}",file=sys.stderr)
        return 2


if __name__=="__main__":
    raise SystemExit(main())
