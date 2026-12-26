"""Independent stamp, lettering and per-sheet checks for the KiCad issue command."""
from collections import defaultdict
import re
import fitz

import gostcheck
import listcheck
import listpdf
import pdfcheck
import papertrace
import pe3pdf
import pe3xlsx
import printfont
import readback
import sheetnotes
import visualaudit

MM=25.4/72


def make_list(stage, cfg, font, compact, trace):
    table=stage/'PE3.csv'
    cfg=dict(cfg)
    for mod, ext in [(pe3pdf,'pdf'), (pe3xlsx,'xlsx')]:
        mod.generate(table,stage/('PE3.'+ext),font_path=font,compact=compact,**cfg)
    listpdf.check(table,stage/'PE3.pdf',compact=compact,font_path=font)
    listcheck.check(table,stage/'PE3.xlsx')
    # readback accepts the companion E3 code and derives PE3 from it.
    cfg["code"]=cfg["code"][:-3]+"Э3"
    count=locate(table,font,compact,trace)
    readback.check_workbook(stage/'PE3.xlsx',cfg,count,font)
    with fitz.open(stage/'PE3.pdf') as doc:
        readback.check_pdf_stamp(doc[0],"PE3",cfg)
    return count


def locate(table,font,compact,trace):
    entries={r['reference']:r for r in trace}
    items=pe3pdf.read_items(table,compact)
    pages=pe3pdf.paginate(items,{},pe3pdf.Lettering(font))
    for page,blocks in enumerate(pages,1):
        row=1
        for b in blocks:
            if b is None:
                row+=1
                continue
            item=b.item
            for n in range(item.start,item.end+1):
                entries[f'{item.prefix}{n}'].update(list_page=page,list_row=row,list_span=b.rows)
            row+=b.rows
    return len(pages)


def visible_fields(labels, width, height, first, form):
    """Use printed ink. Skip title, inventory and paper fields when looking for references."""
    positions=defaultdict(list)
    notation=[]
    upper=[]
    kind=[]
    sheet=[]
    count=[]
    top=height-((60 if form=="E3" else 45) if first else 20)
    for label in labels:
        rect=label.rect
        x,y=(rect.x0+rect.x1)*MM/2,(rect.y0+rect.y1)*MM/2
        text=" ".join(label.text.split())
        right=width-x
        up=height-y
        if form=="E3" and 20<x<90 and 5<y<19:
            upper.append(text)
        if form=="E3" and first and 55<right<125 and 20<up<35:
            kind.append((y,x,text))
        if width-125<x<width-(5 if first else 15) and top<y<top+15:
            if text!="Вер." and (right>=(15 if first else 25) or up>=height-top-5):
                notation.append((x,text))
        if not first and 5<right<15 and 5<up<15:
            sheet.append(text)
        elif first and form=="E3" and 18<up<27:
            if 28<right<55 and re.fullmatch(r"(?:Лист )?[0-9]+",text):
                sheet.append(text.split()[-1])
            if 5<right<28 and re.fullmatch(r"(?:Листов )?[0-9]+",text):
                count.append(text.split()[-1])
        elif first and form=="PE3" and 20<up<25:
            if 25<right<40:
                sheet.append(text)
            elif 5<right<25:
                count.append(text)
        if form!="E3" or not (20<x<width-5 and 5<y<height-5):
            continue
        if (x>width-190 and y>top) or (x<90 and y<19):
            continue
        match=re.fullmatch(r"([A-Z]+[1-9][0-9]*)(?:[A-Z]|[.][0-9]+)?[*]?",text)
        if match:
            positions[match[1]].append(dict(label=text,x_mm=round(x,2),y_mm=round(y,2),
                                           w_mm=round(rect.width*MM,2),h_mm=round(rect.height*MM,2)))
    return dict(code="".join(t for _,t in sorted(notation)),sheet=" ".join(sheet),
                total=" ".join(count),positions=dict(positions),upper=" ".join(upper),
                kind=" ".join(t for _,_,t in sorted(kind)))


def review(path, form, font, identity, add, *, sheets=(), zones=False, electronic=False,
           anchors=None,trace=None,contacts=None,circuits=()):
    folder=path.with_suffix('.review')
    report=visualaudit.audit(path,folder,positions=form=='E3',font=font,frame=True,layers=True)
    if report['findings']:
        add("review","visual",form,f"См. {folder.name}/review.pdf, замечаний {len(report['findings'])}")
    info=printfont.describe(font)
    gostcheck.verify_metrics(info)
    for note in gostcheck.audit(path,info):
        add("review","glyph",form,note.replace(str(path),path.name))
    records=[]
    face=pe3pdf.Lettering(font)
    with fitz.open(path) as doc:
        if sheets and len(doc)!=len(sheets):
            raise ValueError("Разное число экземпляров и напечатанных страниц Э3")
        for i,page in enumerate(doc,1):
            where=("Э3" if form=="E3" else "ПЭ3")+f" · лист {i}"
            fmt,_,flags=pdfcheck.inspect(page,'A4' if form=='PE3' else None,None,visible_only=True)
            flags.extend(pdfcheck.check_frame(page,form,i==1,electronic,zones))
            for flag in flags:
                add("review","frame",where,flag)
            labels=visualaudit.visible_labels(page)
            fields=visible_fields(labels,page.rect.width*MM,page.rect.height*MM,i==1,form)
            if form=="E3":
                for key,message in sheetnotes.inspect(labels,page.rect.width*MM,page.rect.height*MM,
                                                      i,len(doc),references=trace):
                    add("review",key,where,message)
                if not fields["upper"] or "".join(fields["upper"].split())!="".join(identity["code"].split()):
                    add("review","code26",where,f"Сверь графу 26. Прочитано «{fields['upper']}»")
                if i==1 and fields["kind"]!="Схема электрическая принципиальная":
                    add("review","kind",where,f"Сверь вид схемы в основной надписи. Прочитано «{fields['kind']}»")
                if anchors is not None:
                    fields["evidence"]=papertrace.inspect(anchors[str(i)],labels,trace,contacts,circuits)
                    for item in fields["evidence"]:
                        for event in item["issues"]:
                            add(event["level"],event["code"],where+" · "+item["reference"],event["message"])
            sizes=gostcheck.heights(page,face.cap/face.em)
            for msg in gostcheck.height_notes(sizes):
                add("review","height",where,msg)
            fields.update(page=i,format=fmt,heights=sizes,width_mm=round(page.rect.width*MM,3),
                          height_mm=round(page.rect.height*MM,3))
            if electronic:
                fields["version"]=pdfcheck.read_version(page,form,i==1,visible_only=True)
                if not fields["version"] or fields["version"]!=identity["version"]:
                    add("review","version",where,f"Сверь графу 35. Прочитано «{fields['version']}», ожидалось «{identity['version']}»")
            if not fields["code"] or ''.join(fields['code'].split())!=''.join(identity["code"].split()):
                add("review","code",where,f"Сверь обозначение. Прочитано «{fields['code']}», ожидалось «{identity['code']}»")
            if i==1 and fields["total"]!=str(len(doc)):
                add("review","total",where,"В графе «Листов» не подтверждено общее количество")
            if (len(doc)>1 or fields["sheet"]) and fields["sheet"]!=str(i):
                add("review","number",where,"Проверь номер в графе «Лист»")
            if i==1 and form=="E3":
                try:
                    readback.check_pdf_stamp(page,form,identity)
                except ValueError as exc:
                    add("review","identity",where,str(exc))
            if sheets:
                expected=sheets[i-1]
                fields.update(file=expected["file"],path=expected["path"],expected=expected["parts"])
                for ref in expected['parts']:
                    if ref not in fields['positions']:
                        add("review","missing_label",where,f"{ref} не распознано отдельно в поле схемы. Сверь видимость")
                for ref in fields['positions']:
                    if not any(ref in s["parts"] for s in sheets):
                        add("review","extra_label",where,f"Подпись {ref} похожа на позицию, которой нет в проекте. Сверь метки и примечания")
                    elif ref not in expected['parts']:
                        add("review","other_sheet",where,f"{ref} относится к другому листу. Сверь перекрёстную ссылку")
            scale=min(200/72,4800/max(page.rect.width,page.rect.height))
            page.get_pixmap(matrix=fitz.Matrix(scale,scale)).save(folder/f'{i:03}.png')
            records.append(fields)
    if form=="E3" and circuits:
        seen={(r["reference"],p["pin"]) for sheet in records for r in sheet["evidence"] for p in r["pins"]}
        for item in circuits:
            ref,pin=item["reference"],item["pin"]
            if (ref,pin) not in seen:
                add("review","circuit_missing",f"{ref}.{pin}","В профиле задана «Цепь», строка таблицы не распознана")
    return records
