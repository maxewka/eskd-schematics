"""Forms 1 and 1a of an electronic specification. A4, all dimensions in mm."""
from collections import defaultdict
from io import BytesIO

import pymupdf as fitz
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas

from drawing_print import check_print
from listpdf import _appearance
from pdfcheck import inspect, check_frame, read_version, MM
from pe3pdf import Lettering, Sheet
from shopdata import require
from specmodel import HEADER
import visualaudit

# Appendix A, specification form, 6+6+8+70+63+10+22 = 185 mm.
X=(20,26,32,40,110,173,183,205)
BLANK=("",)*7

# Hyphenation in the printed note only. Neither the source nor the data
# exported for searching, reconciliation and procurement are modified.
NOTE_FOR_PRINT={
    "Устанавливают при электромонтаже":"Устанавли-\nвают при\nэлектро-\nмонтаже",
}


# Keep the amount and its unit on one line in the original 10 mm column.
# The ordinary fit is unchanged. Wider fonts can have a generous space.
# Reduce only this space, preserving natural glyph outlines and a visible gap.
QTY_WIDTH=9.05


def quantity_spacing(font,value):
    message="Количеству с единицей нужна одна строка. Проверь набор и единицы"
    require(value.isprintable() and value==value.strip(),message)

    def span(t):
        a,_,b,_=font.bounds(t,2.5)
        return b-a

    width=span(value)
    if width<=QTY_WIDTH:
        return 0
    require(value.count(" ")==1,message)
    amount,unit=value.split(" ")
    space=font.glyph[" "][0]*2.5/font.cap
    gap=width-span(amount)-span(unit)
    # 9 mm of ink leaves 0.2 mm clear of the 0.6 mm rules on both sides.
    # These are local print checks, not a change to the standard form.
    correction=width-9
    require(correction<=space/2 and gap-correction>=.75,message)
    return -correction


def dimensions(page):
    bottom,rows=(252,29) if page==1 else (277,32)
    return bottom,rows,(bottom-20)/rows


def split_record(cells,font):
    columns=[]
    for j,value in enumerate(cells):
        if not value:
            columns.append([])
            continue
        if j==6:
            value=NOTE_FOR_PRINT.get(value,value)
        width=X[j+1]-X[j]-(2.25 if j in (4,6) else 2)
        if j==5:
            quantity_spacing(font,value)
            columns.append([value])
            continue
        lines=None
        # Keep the primary text at 3.5. If required, use a smaller complete
        # character size for a long code.
        for h in (3.5,2.5):
            try:
                lines=font.wrap(value,width,h)
            except ValueError:
                continue
            if lines:
                break
        require(lines is not None,f"Не помещается поле «{HEADER[j]}» с текстом {value}")
        columns.append(lines)
    return [tuple(col[i] if i<len(col) else "" for col in columns) for i in range(max(map(len,columns)))]


def paginate(entries,font):
    pages=[[]]
    chapter=None
    for entry in entries:
        rows=split_record(entry["cells"],font)
        heading=entry["section"]!=chapter
        prefix=int(heading and bool(pages[-1]))
        capacity=dimensions(len(pages))[1]
        if len(pages[-1])+len(rows)+int(heading)+prefix>capacity:
            pages.append([])
            prefix=0
        require(len(rows)+int(heading)<=dimensions(len(pages))[1],"Запись не помещается на листе")
        if heading:
            if prefix:
                pages[-1].append((BLANK,False))
            chapter=entry["section"]
            pages[-1].append((("","","","",chapter,"",""),True))
        pages[-1].extend((row,False) for row in rows)
    return pages


def draw(sheet,page,rows):
    bottom,total,dy=dimensions(page)
    sheet.c.setLineWidth(.6)
    sheet.c.rect(20,5,185,287)
    for x in X[1:-1]:
        sheet.line(x,5,x,bottom)
    sheet.line(20,20,205,20)
    for i in range(1,total):
        y=20+dy*i
        sheet.line(20,y,205,y,.25)
    sheet.line(20,bottom,205,bottom)
    for j,(a,b,title) in enumerate(zip(X,X[1:],HEADER)):
        if j in (0,1,2,5):
            sheet.label((a+b)/2,12.5,13,title,(2.5,),vertical=True,room=b-a-1)
        elif j==6:
            sheet.label((a+b)/2,9.5,20,"Приме-",(3.5,))
            sheet.label((a+b)/2,15,20,"чание",(3.5,))
        else:
            sheet.label((a+b)/2,12.5,b-a-2,title,(3.5,))
    for i,(values,heading) in enumerate(rows):
        y=20+dy*(i+.5)
        for j,(a,b,t) in enumerate(zip(X,X[1:],values)):
            if not t:
                continue
            if heading:
                left,_,right,_=sheet.font.bounds(t,3.5)
                radius=(right-left)/2
                sheet.label((a+b)/2,y-.5,b-a-2,t,(3.5,))
                sheet.line((a+b)/2-radius,y+2.35,(a+b)/2+radius,y+2.35,.32)
            elif j in (4,6):
                sheet.label(a+1.25,y,b-a-2.25,t,left=True)
            elif j==5:
                sheet.label((a+b)/2,y,QTY_WIDTH,t,word_space=quantity_spacing(sheet.font,t))
            else:
                sheet.label((a+b)/2,y,b-a-2,t)


def render(data,entries,font_path):
    font=Lettering(font_path)
    pages=paginate(entries,font)
    output=BytesIO()
    canvas=Canvas(output,pagesize=(210*mm,297*mm),initialFontName=font.key,invariant=1)
    canvas.setTitle(f"{data['designation']} · {data['name']} · Спецификация")
    canvas.setAuthor(data["organization"])
    sheet=Sheet(canvas,font)
    for index,records in enumerate(pages,1):
        canvas.scale(mm,mm)
        draw(sheet,index,records)
        sheet.stamp(index,len(pages),data["name"],data["designation"],data["organization"],
                    data["revision"],kind="Спецификация")
        canvas.showPage()
    canvas.save()
    return output.getvalue(),pages


def inspect_body(page,records):
    """Match all data cells, including nominally empty ones. No interpolation between rows."""
    bottom,n,dy=dimensions(page.number+1)
    printed=defaultdict(list)
    headers=defaultdict(list)
    labels=visualaudit.visible_labels(page)
    for item in labels:
        a,b,c,d=[v*MM for v in item.rect]
        x,y=(a+c)/2,(b+d)/2
        if not (20<x<205 and 5<y<bottom):
            continue
        j=next((k for k,(left,right) in enumerate(zip(X,X[1:])) if left<x<right),None)
        require(j is not None,f"Надпись на границе графы «{item.text}»")
        require(X[j]+.1<a and c<X[j+1]-.1,f"Вышла за графу надпись «{item.text}»")
        if y<20:
            headers[j].append((y,item.text))
        else:
            i=int((y-20)/dy)
            require(b>20+i*dy and d<20+(i+1)*dy,f"Смещение строки с надписью «{item.text}»")
            printed[i,j].append((x,item.text))
    for j,word in enumerate(HEADER):
        value="".join(v for _,v in sorted(headers[j])).replace("-","")
        require(value==word,"Не подтверждён заголовок "+word)
    for i in range(n):
        values=records[i][0] if i<len(records) else BLANK
        for j,expected in enumerate(values):
            value="".join(v for _,v in sorted(printed[i,j]))
            require("".join(expected.split())=="".join(value.split()),
                    f"Лист {page.number+1}, строка {i+1}, «{HEADER[j]}». В PDF «{value}», ожидалось «{expected}»")
    return sum(bool(c) for values,_ in records for c in values)


def verify(path,data,entries,font_path,settings):
    """Recreate the print reference from the declared records, independent of the output PDF."""
    ref,pages=render(data,entries,font_path)
    observed=[]
    with fitz.open(path) as doc,fitz.open(stream=ref,filetype="pdf") as reference:
        require(len(doc)==len(pages),"Число листов СП не соответствует составу")
        check_print(doc,font_path,settings)
        for page in doc:
            n=page.number
            issues=inspect(page,"A4")[2]+check_frame(page,"SP",n==0,True)
            require(not issues,"Форма СП. "+str(issues[:3]))
            require(read_version(page,"SP",n==0,visible_only=True)==data["revision"],
                    "Проверь графу 35 спецификации")
            visual,problems=visualaudit.inspect(page,frame=True,layers=True)
            require(not problems,"Проверь видимость СП. "+str(problems[:2]))
            cells=inspect_body(page,pages[n])
            _appearance(page,reference[n])
            clip=fitz.Rect(20,dimensions(n+1)[0],205,292)*(1/MM)
            actual_stamp=page.get_pixmap(clip=clip,matrix=fitz.Matrix(2,2),colorspace=fitz.csGRAY)
            target_stamp=reference[n].get_pixmap(clip=clip,matrix=fitz.Matrix(2,2),colorspace=fitz.csGRAY)
            require(actual_stamp.samples==target_stamp.samples,"В основной надписи обнаружено изменение")
            observed.append(dict(page=n+1,cells=cells,rows=len(pages[n]),
                                 positions=[int(r[2]) for r,_ in pages[n] if r[2]],visual=visual))
    return observed
