"""Clickable reading copy with intact A3/A4 sheets. No overlays on engineering artwork."""
from io import BytesIO
import pymupdf as fitz
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor

from drawing_print import check_print
from pe3pdf import Lettering,Sheet
from pdfcheck import inspect,MM
from shopdata import require
import visualaudit
from workshop_profile import GROUPS, OUT

TITLE="Монтаж и кабели"
DESC="Учебные примеры. Для производства не применять."


def cards():
    page=2
    y=49
    for i,(name,_,sections) in enumerate(GROUPS):
        y+=9.5
        for key,stem,label,caption,full,edition,fmt,n in sections:
            yield dict(group=i,heading=name,key=key,stem=stem,tag=label,title=caption,code=full,version=edition,
                       path=f"{OUT}/{key}/{stem}.pdf",picture=f"preview/{key}-{stem}.png",fmt=fmt,
                       y=round(y,3),first=page,pages=n,last=page+n-1,span=str(page) if n==1 else f"{page}–{page+n-1}")
            y+=8.2
            page+=n
        y+=4


def bookmarks(items):
    result=[]
    prev=""
    for v in items:
        if v["heading"]!=prev:
            result.append([1,v["heading"],v["first"]])
            prev=v["heading"]
        result.append([2,v["tag"]+"   "+v["title"],v["first"]])
    return result


def cover(items,font_path,settings):
    font=Lettering(font_path)
    buf=BytesIO()
    c=Canvas(buf,pagesize=(210*mm,297*mm),initialFontName=font.key,invariant=1)
    c.scale(mm,mm)
    sheet=Sheet(c,font)
    navy,teal,muted,orange="#0B243C","#006865","#284965","#9D3A14"
    def label(x,y,w,s,size=2.5,color=navy,left=True):
        c.setFillColor(HexColor(color))
        sheet.label(x,y,w,s,(size,),room=size*1.6,left=left)
    def line(y,color,width):
        c.setStrokeColor(HexColor(color))
        sheet.line(13,y,197,y,width)
    label(13,13,142,"ЕСКД      /      ПРАКТИКУМ      /      ЭЛЕКТРОМОНТАЖ",2.5,teal)
    label(178,13,37,f'{len(items)} файлов PDF',2.5,muted,False)
    label(13,26,145,TITLE,10)
    label(178,24,38,f'{items[-1]["last"]} стр.',5,teal,False)
    label(13,37,106,"Нажмите на строку для перехода к документу.",2.5,muted)
    for x,w,s in ((141,45,"Обозначение"),(168,9,"Ред."),(178,9,"Лист"),(191,14,"Стр.")):
        label(x,37,w,s,2.5,muted,False)
    line(42,navy,.6)
    marker=None
    for v in items:
        y=v["y"]
        if marker!=v["group"]:
            marker=v["group"]
            label(13,y-9.5,180,f'{marker+1:02d}     '+v["heading"],3.5,teal)
            line(y-5,"#79AAA8",.24)
        label(13,y,19,v["tag"],2.5,orange if v["key"]=="shortage" else teal)
        label(34,y,85,v["title"],2.5)
        label(141,y,41,v["code"],2.5,muted,False)
        label(168,y,8,v["version"],2.5,muted,False)
        label(178,y,9,v["fmt"].replace("A","А"),2.5,muted,False)
        label(191,y,14,v["span"],2.5,navy,False)
        if v is not items[-1]:
            line(y+4.1,"#BBCDD0",.17)
    line(267,navy,.6)
    label(13,274,183,DESC,3.5,orange)
    label(13,282,183,"Для печати используйте отдельные оригиналы из комплекта. Для шаблона выберите масштаб 100 %.",2.5,muted)
    label(13,289,183,"МП-02 показывает нехватку материала. Непредъявленные документы перечислены в отчёте к ВЭ.",2.5,muted)
    c.showPage()
    c.save()
    payload=buf.getvalue()
    with fitz.open(stream=payload,filetype="pdf") as doc:
        check_print(doc,font_path,settings)
        _,issues=visualaudit.inspect(doc[0],layers=True)
        require(not issues,"Проверь оглавление. "+str(issues[:2]))
    return payload


def produce(files,font_path,settings):
    catalog=list(cards())
    head=cover(catalog,font_path,settings)
    with fitz.open(stream=head,filetype="pdf") as doc:
        for v in catalog:
            with fitz.open(stream=files[v["path"]],filetype="pdf") as part:
                require(len(part)==v["pages"],"Проверь число листов "+v["path"])
                doc.insert_pdf(part,links=False,annots=False)
                # insert_pdf omits the page-level isolated group of a Cairo/Inkscape
                # page. Restore only this self-contained dictionary (no indirect objects).
                for idx,original in enumerate(part):
                    group=part.xref_get_key(original.xref,"Group")
                    if group[0]!="null":
                        require(group[0]=="dict" and "".join(group[1].split())==
                                "<</Type/Group/S/Transparency/Itrue/CS/DeviceRGB>>",
                                "Проверь группу прозрачности "+v["path"])
                        doc.xref_set_key(doc[v["first"]-1+idx].xref,"Group",group[1])
                # Pictures are made from the first source page only, never from a project image.
                page=part[0]
                files[v["picture"]]=page.get_pixmap(matrix=fitz.Matrix(540/page.rect.width,540/page.rect.width),
                                                   colorspace=fitz.csRGB,alpha=False).tobytes("png")
        doc.set_metadata({"title":TITLE,"subject":DESC,"author":""})
        doc.set_toc(bookmarks(catalog),collapse=1)
        first=doc[0]
        for v in catalog:
            first.insert_link(dict(kind=fitz.LINK_GOTO,page=v["first"]-1,to=fitz.Point(0,0),
                                   **{"from":fitz.Rect(12,v["y"]-4,198,v["y"]+4)*fitz.Matrix(mm,mm)}))
        doc.xref_set_key(doc.pdf_catalog(),"ViewerPreferences","<</PrintScaling/None>>")
        return doc.tobytes(garbage=4,deflate=True,no_new_id=True)


def check(files):
    """Check all target positions and compare each page against the original rendered image."""
    items=list(cards())
    pages=items[-1]["last"]
    with fitz.open(stream=files["book.pdf"],filetype="pdf") as whole:
        require(not whole.needs_pass and len(whole)==pages and whole.get_toc()==bookmarks(items),
                "Проверь листы и закладки альбома")
        require(whole.embfile_count()==0 and not whole.is_repaired,"Файл альбома повреждён или содержит вложения")
        first=whole[0]
        require(not inspect(first,"A4")[2] and not visualaudit.inspect(first,layers=True)[1],"Проверь титульную страницу")
        require(whole.xref_get_key(whole.pdf_catalog(),"ViewerPreferences/PrintScaling")==("name","/None"),
                "Проверь запрет подгонки при печати")
        text="".join(first.get_text().split())
        for s in (TITLE,DESC,*[v["title"] for v in items]):
            require("".join(s.split()) in text,"На первой странице пропала надпись "+s)
        links=sorted(first.get_links(),key=lambda x:x["from"].y0)
        require(len(links)==len(items),"Проверь полноту оглавления")
        for v,link in zip(items,links):
            require(link["kind"]==fitz.LINK_GOTO and link["page"]==v["first"]-1 and
                    abs((link["from"].y0+link["from"].y1)*MM/2-v["y"])<.05,
                    "Ошибочный адрес в оглавлении "+v["title"])
            with fitz.open(stream=files[v["path"]],filetype="pdf") as part:
                require(not part.is_repaired and not part.needs_pass and part.embfile_count()==0 and
                        len(part)==v["pages"],"Проверь документ "+v["path"])
                for idx,page in enumerate(part):
                    label=f'{v["path"]}, лист {idx+1}'
                    derived=whole[v["first"]-1+idx]
                    require(page.rect==derived.rect and not page.rotation and not derived.rotation and
                            not inspect(page,v["fmt"])[2],"Размер или поворот листа "+label)
                    require(not page.get_links() and not page.first_annot and not page.first_widget and
                            not derived.get_links() and not derived.first_annot and not derived.first_widget,
                            "Лишняя ссылка или аннотация "+label)
                    require(v["code"].removeprefix("к ") in "".join(page.get_text().split()),
                            "Не совпадает обозначение "+label)
                    require(page.get_pixmap().digest==derived.get_pixmap().digest and
                            page.get_text()==derived.get_text(),"Изменилось изображение или текст "+label)
                probe=fitz.Pixmap(files[v["picture"]])
                zoom=540/part[0].rect.width
                require(probe.digest==part[0].get_pixmap(matrix=fitz.Matrix(zoom,zoom)).digest,
                        "Подмена миниатюры "+v["picture"])
    return dict(total=pages,originals=pages-1,links=len(items),formats={
        size:sum(v["pages"] for v in items if v["fmt"]==size) for size in ("A3","A4")})
