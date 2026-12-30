"""Два листа учебной ВЭ. Титул и ведомость запланированной укладки."""
from drawing_print import print_settings
from instruction_print import Page, draw
from pdfcheck import check_frame, read_version
from pe3pdf import Lettering
from shopdata import require
from ved_model import HEADER, TITLE


class LedgerPage(Page):
    def __init__(self,canvas,font,index,revision):
        super().__init__(canvas,font,index,2)
        self.revision=revision

    def verify(self,page):
        result=super().verify(page)
        if self.index==2:
            notes=check_frame(page,"VE",first=True,electronic=True)
            require(not notes,"ВЭ. Основная надпись. "+str(notes[:2]))
            require(read_version(page,"VE",True,visible_only=True)==self.revision,
                    "ВЭ. Уточни версию на заглавном листе")
        return result


def cover(s,v):
    """No signatures, approval, classifier code or dates are inferred."""
    # Additional fields 19–23. The title leaf has no ordinary title block.
    s.line(8,147,8,292)
    s.line(13,147,13,292)
    s.line(8,292,20,292)
    for start,end,text in ((147,182,"Подп. и дата"),(182,207,"Инв. № дубл."),
                           (207,232,"Взам. инв. №"),(232,267,"Подп. и дата"),
                           (267,292,"Инв. № подл.")):
        s.line(8,start,20,start)
        s.label(10.5,(start+end)/2,end-start-2,text,(2.5,),vertical=True,room=4.1)
    s.label(112.5,23,175,v["title"]["organization"],(3.5,))
    s.label(28,37,48,"Код продукции",(3.5,),left=True)
    s.line(60,39,99,39,.25)
    s.label(158,34,81,"ПЛАН УКЛАДКИ",(3.5,))
    s.label(158,42,81,"Для производства не применять",(3.5,))
    s.label(112.5,103,170,v["title"]["product_name"].upper(),(7,),room=13)
    s.label(112.5,122,170,TITLE,(5,),room=10)
    s.label(112.5,151,170,v["designation"],(7,),room=13)
    s.label(112.5,164,170,"Версия "+v["revision"],(3.5,))
    s.blank.extend(((60,32,99,38),(25,49,200,83),(25,181,200,283)))


def schedule(s,rows):
    """Five columns, including headings in the second column only."""
    s.label(25,11,101,"ПЛАН УКЛАДКИ   /   Для производства не применять",(2.5,),left=True)
    s.label(165,11,70,"Комплектность не подтверждена",(2.5,))
    widths=(36,63,24,21,31)
    top=y=17
    for i,rec in enumerate([HEADER,*rows]):
        heading=i>0 and not rec[0]
        size=2.5 if i==0 else 3.5
        leading=5 if i==0 else 6
        lines=[]
        for text,w in zip(rec,widths):
            parts=[p for q in text.splitlines() for p in s.font.wrap(q,w-3,size)]
            require(" ".join(parts).split()==text.split(),"ВЭ. Потеря данных в графе")
            lines.append(parts)
        height=leading*max(map(len,lines))+3
        require(y+height<=241,"ВЭ. Таблица требует второго листа данных")
        if i:
            s.line(25,y,200,y,.55 if heading or not rows[i-1][0] else .25)
        x=25
        for j,(words,w) in enumerate(zip(lines,widths)):
            left=i!=0 and j==1 and not heading
            base=y+(height-leading*(len(words)-1))/2
            for index,word in enumerate(words):
                s.label(x+1.5 if left else x+w/2,base+index*leading,w-3,word,(size,),
                        left=left,room=leading-.2)
            x+=w
        y+=height
    s.rect(25,top,175,y-top,.6)
    x=25
    for width in widths[:-1]:
        x+=width
        s.line(x,top,x,y,.3)
    s.label(25,y+6,175,"Номера экземпляров и места в одной строке сопоставляйте по порядку.",(2.5,),left=True)


def sheets(canvas,font,v,rows):
    pages=[]
    for i,label in enumerate(("Титульный лист",TITLE),1):
        canvas.bookmarkPage(str(i))
        canvas.addOutlineEntry(label,str(i))
        page=LedgerPage(canvas,font,i,v["revision"])
        if i==1:
            cover(page,v)
        else:
            schedule(page,rows)
            page.line(20,252,205,252)
            page.stamp(i,2,v["title"]["product_name"],v["designation"],
                       v["title"]["organization"],v["revision"],TITLE,first=True)
        canvas.showPage()
        pages.append(page)
    return pages


def issue(folder,v,rows,font_path=None,draft_osifont=False):
    path,settings=print_settings(font_path,draft_osifont)
    pages=draw(folder/"VE.pdf",TITLE,Lettering(path),path,settings,sheets,v,rows)
    return dict(**settings,pages=pages)


def checklist_pages(canvas,font,v,expected,key):
    """Separate receipt worksheet. It is not a third leaf of the register."""
    s=Page(canvas,font,1,1)
    s.label(25,11,101,"УЧЕБНЫЙ ПРИМЕР   /   Для производства не применять",(2.5,),left=True)
    s.label(167,11,66,"Состав "+key[:12],(2.5,))
    s.line(25,15,200,15,.3)
    s.label(25,23,175,"Контроль укладки эксплуатационных документов",(5,),left=True,room=9)
    s.label(25,33,175,v["designation"]+" ред. "+v["revision"]+"   /   "+v["title"]["product_name"]+
            "   /   "+v["outside"],(3.5,),left=True)
    for x,a,b,name in ((25,57,96,"Комплект №"),(101,114,141,"Дата"),(145,162,200,"Лист №")):
        s.label(x,43,a-x-1,name,left=True)
        s.line(a,45,b,45,.25)
    rows=[("Код","Документ, версия или тара","Экз.","Место","Есть","Экз.","Где найдено","Запись")]
    for row in expected.values():
        label=row[4] if row[2]=="—" else row[2]+" ред. "+row[3]
        rows.append((row[1],label,row[5],row[6],"","","",""))
    widths=(16,48,11,25,12,11,26,26)
    s.rect(25,52,175,9,.5)
    x=25
    for w,text in ((sum(widths[:2]),"Позиция"),(sum(widths[2:4]),"По плану"),(sum(widths[4:]),"По факту")):
        if x>25:
            s.line(x,52,x,61,.5)
        s.label(x+w/2,56.5,w-2,text,(3.5,))
        x+=w
    step=170/len(rows)
    require(step>=8.5,"Укладка. Подготовь дополнительный бланк для оставшихся позиций")
    s.grid(61,widths,rows,step,blank=(4,5,6,7))
    notes=("В графе «Есть» пишите «да» либо «нет». При отсутствии оставьте пустыми номер и место.",
           "Сверяйте номер папки и номер её экземпляра отдельно. Объём папки укажите на листе содержания и в CSV.",
           "Укажите первичную запись по каждой строке. Номер и расположение папки сверяйте отдельно от содержимого.",
           "Сверка с планом не подтверждает подлинность документов и не заменяет решение о передаче.")
    for i,note in enumerate(notes):
        s.label(25,239+6*i,175,note,(2.5,),left=True)
    s.label(25,266,25,"Замечания",left=True)
    s.line(51,268,200,268,.25)
    s.line(25,275,200,275,.3)
    for x,a,b,name in ((25,58,108,"Проверил"),(112,147,200,"Принял лист")):
        s.label(x,282,a-x-1,name,left=True)
        s.line(a,284,b,284,.25)
    canvas.showPage()
    return [s]


def checklist(folder,v,expected,key,font_path=None,draft_osifont=False):
    path,settings=print_settings(font_path,draft_osifont)
    return draw(folder/"packing.pdf","Контроль укладки",Lettering(path),path,settings,
                checklist_pages,v,expected,key)


def folder_header(page,v,folder,key,index,total):
    page.label(25,11,101,"ПЛАН УКЛАДКИ   /   Для производства не применять",(2.5,),left=True)
    page.label(168,11,64,"Состав "+key[:12],(2.5,))
    page.line(25,15,200,15,.3)
    page.label(25,23,175,folder["inserts"][index-1],(5,),left=True,room=9)
    page.label(25,33,175,v["designation"]+" ред. "+v["revision"]+"   /   "+
               folder["name"]+f" из {total}   /   Вложение {index} из 2",(3.5,),left=True)


def contents(page,folder):
    rows=[("Документ или вложение","Экз.","Источник","Листов","Факт","От и до, л.")]
    for item in folder["items"]:
        count=str(item["pages"]) if item["pages"] is not None else "—"
        rows.append((item["name"],str(item["number"]),item["state"],count,"",""))
    rows.extend((name,"","План","1","","") for name in folder["inserts"])
    rows.extend((name,"","Нет данных","—","","") for name in folder["unissued"])
    step=min(12,154/len(rows))
    require(step>=9,"ВЭ. Для содержания папки нужен дополнительный лист")
    page.label(25,42,175,"Сверьте экземпляры и запишите число листов каждого вложения и его место в папке.",
               (3.5,),left=True)
    y=page.grid(49,(64,13,28,21,21,28),rows,step,blank=(4,5))
    page.label(25,y+8,48,"Дополнительно",left=True)
    page.line(65,y+10,200,y+10,.25)
    while y+20<230:
        y+=10
        page.line(25,y+10,200,y+10,.25)
    page.label(25,236,175,f'Для этого состава нужно не менее {folder["minimum"]} л. '
               'Предел для одной папки — 500 л.',(3.5,),left=True)
    tips=("Число листов приведено для односторонней печати. Прочерк означает отсутствие данных об объёме.",
          "Учитывайте вложения и дополнения. Перенесите фактический итог в строку папки в таблице укладки.")
    for i,tip in enumerate(tips):
        page.label(25,245+i*6,175,tip,(2.5,),left=True)
    for x,a,b,name in ((25,57,102,"Комплект №"),(107,169,200,"Всего листов по пересчёту")):
        page.label(x,264,a-x-1,name,left=True)
        page.line(a,266,b,266,.25)
    page.line(25,273,200,273,.3)
    for x,a,b,name in ((25,58,108,"Проверил"),(112,147,200,"Дата")):
        page.label(x,281,a-x-1,name,left=True)
        page.line(a,283,b,283,.25)


def terms(page,folder):
    rows=[("Запись","Значение в документах комплекта"),
          ("ВЭ",TITLE),
          ("СБ","Сборочный чертёж кабеля датчика"),
          ("МЧ","Монтажный чертёж щитового индикатора"),
          ("Э5","Схема электрическая подключения"),
          ("ИМ","Инструкция по монтажу, пуску, регулированию и обкатке изделия"),
          ("РЭ","Руководство по эксплуатации"),
          ("ПС","Паспорт изделия или модуля"),
          ("экз.","Экземпляр документа, папки или футляра"),
          ("ред.","Редакция документа"),
          ("л.","Лист, листы")]
    page.grid(45,(29,146),rows,10)
    page.label(25,169,175,"Проверка оформления папки",(5,),room=9,left=True)
    notes=("1. Сверьте номер папки с ведомостью и ярлыком в кармане на корешке.",
           "2. Проверьте обложку, крепление листов и защиту замка от раскрытия.",
           "3. Сверьте титулы, разделители, число папок и порядок вложений.",
           "4. Проверьте лист регистрации изменений и наличие временных изменений.",
           "5. Сверьте полные перечни обозначений и условных знаков в документах.",
           "6. Недостающие материалы укажите в записи до передачи комплекта.")
    for i,note in enumerate(notes):
        page.label(25,182+9*i,175,note,(3.5,),left=True)
    page.label(25,242,175,"Данные о регистрации, временных изменениях и дополнительных материалах",
               (3.5,),left=True)
    for y in (254,264,274,284):
        page.line(25,y,200,y,.25)


def folder_pages(canvas,font,v,plans,key):
    result=[]
    for folder in plans:
        for i,body in enumerate((contents,terms),1):
            page=Page(canvas,font,len(result)+1,2*len(plans))
            canvas.bookmarkPage(str(page.index))
            canvas.addOutlineEntry(folder["name"]+"   /   "+folder["inserts"][i-1],str(page.index))
            folder_header(page,v,folder,key,i,len(plans))
            body(page,folder)
            canvas.showPage()
            result.append(page)
    return result


def inserts(folder,v,plans,key,font_path=None,draft_osifont=False):
    path,settings=print_settings(font_path,draft_osifont)
    return draw(folder/"folders.pdf","Вложения в папки",Lettering(path),path,settings,
                folder_pages,v,plans,key)
