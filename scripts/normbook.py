"""A local Excel review register for the same catalog as standardwatch, without network access."""
import argparse
from datetime import date
from io import BytesIO
from pathlib import Path
import re
import textwrap

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.hyperlink import Hyperlink
from openpyxl.worksheet.page import PageMargins

import norms
import normscope


NAVY="143449"
TEAL="056764"
INK="18394B"
LINK="065782"
TYPES={"!":"Требование","+":"Допускается","~":"Рекомендация",">":"Отсылка"}
OFFICIAL=re.compile(r"https://protect[.]gost[.]ru/(?:gost|rst)/(?:details|changesdetails)/[a-fA-F0-9-]{36}")


def _fill(c):
    return PatternFill("solid",fgColor=c)


def _font(bold=False,color=INK,size=11,link=False):
    return Font(name="Calibri",size=size,bold=bold,color=color,underline="single" if link else None)


def _line(items):
    return "\n".join(dict.fromkeys(str(i) for i in items if i and i!="-"))


def _write(cell,v):
    # All text, including portal metadata and examples, must be literal spreadsheet text.
    if isinstance(v,str):
        if len(v)>32767:
            raise ValueError(f"{cell.coordinate}. Слишком длинная запись для Excel")
        cell.value=v
        cell.data_type="s"
    else:
        cell.value=v


def _link(cell,target):
    if not target:
        return
    if isinstance(target,tuple):
        sheet,row=target
        cell.hyperlink=Hyperlink(ref=cell.coordinate,location=f"'{sheet}'!A{row}")
    elif OFFICIAL.fullmatch(target):
        cell.hyperlink=target
    else:
        raise ValueError("Поддерживаются только официальные карточки и локальные переходы")
    cell.font=_font(bold=True,color=LINK,link=True)


def _sheet(wb,name,title,help_text,columns,*,freeze="B5"):
    ws=wb.create_sheet(name)
    ws.sheet_view.showGridLines=False
    ws.sheet_properties.pageSetUpPr.fitToPage=True
    ws.sheet_properties.tabColor=TEAL
    ws.freeze_panes=freeze
    ws.print_title_rows="1:4"
    ws.page_setup.orientation="landscape"
    ws.page_setup.paperSize=ws.PAPERSIZE_A3
    ws.page_setup.fitToWidth=1
    ws.page_setup.fitToHeight=0
    ws.page_margins=PageMargins(left=.3,right=.3,top=.4,bottom=.45,header=.18,footer=.2)
    ws.oddFooter.left.text="Справочная ведомость · &A"
    ws.oddFooter.right.text="&P / &N"
    for r,text,shade,pt in [(1,title,NAVY,16),(2,help_text,"E5F0F3",11)]:
        ws.merge_cells(start_row=r,start_column=1,end_row=r,end_column=len(columns))
        cell=ws.cell(r,1)
        _write(cell,text)
        cell.font=_font(r==1,"FFFFFF" if r==1 else INK,pt)
        cell.alignment=Alignment(vertical="center",indent=1,wrap_text=True)
        for col in range(1,len(columns)+1):
            ws.cell(r,col).fill=_fill(shade)
        ws.row_dimensions[r].height=36
    for i,(label,width) in enumerate(columns,1):
        col=get_column_letter(i)
        ws.column_dimensions[col].width=width
        cell=ws.cell(4,i)
        _write(cell,label)
        cell.font=_font(True,"FFFFFF")
        cell.fill=_fill(TEAL)
        cell.alignment=Alignment(vertical="center",indent=1,wrap_text=True)
    ws.row_dimensions[4].height=32
    ws.row_dimensions[3].height=8
    return ws


def _row(ws,values,links=None,*,mark=None):
    if len(values)!=ws.max_column:
        raise ValueError("Проверь состав граф книги "+ws.title)
    row=ws.max_row+1
    lines=1
    for col,value in enumerate(values,1):
        c=ws.cell(row,col)
        _write(c,value if value not in ("",None) else "—")
        c.font=_font(col==1)
        c.fill=_fill(mark if col==1 and mark else ("F0F6F7" if row%2==0 else "FFFFFF"))
        c.alignment=Alignment(wrap_text=True,vertical="center",horizontal="left",indent=1)
        if isinstance(value,date):
            c.number_format="dd.mm.yyyy"
        if isinstance(value,str):
            width=max(5,int((ws.column_dimensions[c.column_letter].width-3)*.84))
            count=sum(max(1,len(textwrap.wrap(text,width=width))) for text in value.splitlines())
            lines=max(lines,count)
        _link(c,(links or {}).get(col))
    ws.row_dimensions[row].height=min(408,max(27,17*lines+9))


def _date(value):
    return date.fromisoformat(value) if value else None


def render(scope,docs,rules):
    book=Workbook()
    del book[book.sheetnames[0]]
    book.properties.creator="eskd-schematics"
    book.properties.title="ЕСКД · сверка нормативных оснований"
    rows=scope["standards"]
    stamp=scope["date"]
    indices={r["name"]:("Реестр РФ",i) for i,r in enumerate(rows,5)}
    main=_sheet(book,"Сводка",f"ЕСКД   /   Обзор оснований для РФ   ·   {stamp}",
                "Инженерный указатель. Выберите раздел в первой графе. Даты проверки карточек и поисков указаны отдельно.",
                [("Раздел",30),("Количество",18),("Что включено",84)],freeze="A5")
    totals=dict(known=sum(bool(r["card"]) for r in rows),alerts=sum(bool(r["alerts"] or r["attention"]) for r in rows),
                searches=len({r["search"]["query"] for r in rows if r["search"]["checked"]}),
                empty_lookups=len({r["search"]["query"] for r in rows if r["search"].get("empty")}),
                empty_cards=sum(bool(r.get("empty")) for r in rows),
                errors=sum(bool(r["error"]) for r in rows)+len({r["search"]["query"] for r in rows if r["search"]["error"]}),
                queries=len({r["search"]["query"] for r in rows}),future=sum(r["card"].get("status")=="Принят" for r in rows),
                notes=sum(len(r["card"].get("sources",{})) for r in rows),
                candidates=len({k for r in rows for k in r.get("candidates",{})}),
                missing=sum(not r["card"] for r in rows))
    for label,count,desc,tab in [
        ("Реестр РФ",len(rows),"Включены национальные, межгосударственные, смежные и исторические документы. Число обозначений не равно числу действующих редакций.","Реестр РФ"),
        ("Карточки",totals["known"],"Есть сохранённые сведения Росстандарта. Ссылка в первой графе открывает официальный источник.","Реестр РФ"),
        ("Без карточки",totals["missing"],_line(r["name"] for r in rows if not r["card"]) or "Все обозначения имеют карточки.","Проверить"),
        ("Проверить",totals["alerts"],"Сигналы для разбора, включая сроки переходов, оговорки и сбои. Это не число ошибок документации.","Проверить"),
        ("Поиск по номеру",f'{totals["searches"]} из {totals["queries"]}',"Номера без года с сохранёнными результатами. Последующие нулевые ответы и ошибки указаны отдельно.","Реестр РФ"),
        ("Нулевые ответы",totals["empty_cards"]+totals["empty_lookups"],f'По точному обозначению — {totals["empty_cards"]}, без года — {totals["empty_lookups"]}. Отсутствие результата не устанавливает статус документа.',"Пробелы"),
        ("Сбои",totals["errors"],"Отдельно учтены ошибки доступа, формата и распознавания. Нулевые ответы сюда не входят.","Пробелы"),
        ("Новые кандидаты",totals["candidates"],"Новые обозначения, найденные вне реестра. Нужна проверка полных карточек и текстов.","Проверить"),
        ("Приняты",totals["future"],"Для каждого документа отдельно проверь дату введения, замену и право досрочного применения.","Переходы"),
        ("Изменения и поправки",totals["notes"],"По одной строке на ссылку в официальной карточке. Полный текст и применимость проверяются отдельно.","Изменения"),
        ("Правила",len(rules),"Рабочие пересказы. Для PDF считай страницы от обложки, для печатного издания используй номер на самой странице.","Правила"),
        ("Страницы",len({(r["standard"], p) for r in rules.values() for p in r.get("page_sources", {})}),
         "Сверенные печатные страницы, адреса копий и контрольные суммы изображений. Полнота издания не проверялась.","Страницы"),
        ("Расхождения",len(scope["conflicts"]),"Проверки инструкций, выполненные программой. Ноль не исключает нераспознанного смыслового противоречия.","Расхождения")]:
        _row(main,[label,count,desc],{1:(tab,1)})
    gaps=_sheet(book,"Пробелы","00   /   Чего не удалось подтвердить",
                "Прямая ссылка в последней графе ведёт к другому документу. Его карточка не доказывает текущий статус запрошенного обозначения.",
                [("Запрос",30),("Предмет",26),("Попытка",18),("Последние данные",22),("Результат сверки",65),("Ссылка из другой карточки",31)])
    queries=set()
    for r in rows:
        n,c=r["name"],r["card"]
        if not c or r["error"] or r.get("empty"):
            indirect=list(r.get("indirect",{}).items())
            for label,info in indirect or [(None,{})]:
                why=_line([r["error"],"0 результатов · "+r["empty"] if r.get("empty") else "",
                           "Нет подтверждённой карточки" if not c else "",
                           "Упоминание в поле «Обозначение заменяемого(ых)» · "+info["checked"] if info else ""])
                _row(gaps,[n,"Точная карточка",_date(r.get("attempted")),_date(c.get("checked")),why,label],
                     {1:indices[n],6:info.get("url")},mark="FDE1D8")
        query=r["search"]
        if (query["error"] or query.get("empty")) and query["query"] not in queries:
            queries.add(query["query"])
            _row(gaps,[query["query"],"Поиск без года",_date(query.get("attempted")),_date(query["checked"]),
                       _line([query["error"],"0 результатов · "+query["empty"] if query.get("empty") else ""]),None],
                       {1:indices[n]},mark="FBE8D0")
    _row(main,["Пробелы",gaps.max_row-4,"Строки для проверки отсутствующих карточек, нулевых ответов и сбоев. Дата последнего успешного получения сведений указана отдельно."],{1:("Пробелы",1)})
    review=_sheet(book,"Проверить","01   /   Очередь сверки","Первая графа ведёт к записи реестра. Сначала разбери отсутствующие карточки, ошибки и изменения.",
                  [("Обозначение",29),("Статус",23),("Проверено",18),("Введение",18),("Что проверить",66),("Кандидаты и ошибки",49)])
    register=_sheet(book,"Реестр РФ","02   /   Реестр РФ","Обозначение ведёт на портал Росстандарта, если есть подтверждённая карточка. Отбор из этого списка зависит от ТЗ.",
                  [("Обозначение",29),("Группа",28),("Наименование",63),("Статус",23),("Проверено",18),
                   ("Введение",18),("Поиск по номеру",19),("Последняя ошибка",30),("Правила",30)])
    amend=_sheet(book,"Изменения","03   /   Поправки и изменения","Переход к строке реестра в первой графе, к записи портала в последней.",
                 [("Обозначение",31),("Запись в карточке",89),("Источник",24)])
    change=_sheet(book,"Переходы","04   /   Переходы и применимость","Связанные редакции и оговорки из карточек. Срок введения не подтверждает автоматическую применимость.",
                  [("Обозначение",30),("В РФ применять",32),("Полная замена",30),("Заменён в части",31),
                   ("Отменён в части",31),("Связанные редакции",38),("Примечание",61)])
    cards=_sheet(book,"Правила","05   /   Рабочие правила","Сверь применимость пункта, рисунков и исключений. Номер печатной страницы ведёт к записи об изображении. Графа «Проверка» содержит советы автора.",
                 [("Ключ",23),("Стандарт",31),("Пункт",22),("Стр. PDF",14),("С. издания",16),("Характер",22),
                  ("Область",19),("Тема",29),("Смысл правила",66),("Проверка",55)])
    paper=_sheet(book,"Страницы","05а   /   Указатель печатных страниц",
                 "Ссылка в первой графе ведёт к реестру. Адрес файла и SHA-256 даны для проверки конкретного изображения. Сверь изменения по карточке Росстандарта.",
                 [("Стандарт",31),("С. издания",17),("Сверено",18),("Адрес изображения",51),
                  ("SHA-256 изображения",47),("Издание и границы сверки",70)])
    conflicts=_sheet(book,"Расхождения","06   /   Расхождения в инструкциях","Сигнал сканера требует сверки обоих фрагментов и применимого пункта.",
                     [("Файл",41),("Строка",14),("Сигнал",73),("Фрагмент",64)])
    for item in scope["conflicts"]:
        _row(conflicts,[item["file"],item["line"],item["message"],item.get("excerpt")])
    stamps, first_rule = {}, {}
    for c in rules.values():
        for n, stamp in c.get("page_sources", {}).items():
            stamps[c["standard"], int(n)] = (stamp, c["reviewed"], c["copy_note"])
    indexed = {}
    for (name, n), (stamp, reviewed, note) in sorted(stamps.items()):
        indexed[name, n] = (paper.title, paper.max_row+1)
        _row(paper,[name,n,_date(reviewed),stamp["source"],stamp["sha256"],note],{1:indices[name]})
    for key,c in sorted(rules.items(),key=lambda item:item[1]["standard"]):
        name = c["standard"]
        refs = {2:indices[name]}
        if c.get("print_pages"):
            refs[5] = indexed[name, int(c["print_pages"].split()[0])]
        first_rule.setdefault(name, (cards.title, cards.max_row+1))
        _row(cards,[key,name,c["clause"],c.get("pages"),c.get("print_pages"),TYPES[c["kind"]],
                    c["scope"],c["subject"],c["rule"],c["check"]],refs)
    for r in rows:
        n,c=r["name"],r["card"]
        _row(register,[n,docs[n]["Группа"],r["title"],c.get("status"),_date(c.get("checked")),_date(c.get("effective")),
                       _date(r["search"]["checked"]),_line([r["error"],r["search"]["error"]]),
                       ("Открыть · "+str(len(r["rules"]))) if r["rules"] else None],
                       {1:c.get("url"),9:first_rule.get(n)},mark="FDE1D8" if not c else None)
        for url,label in c.get("sources",{}).items():
            _row(amend,[n,label,"Росстандарт"],{1:indices[n],3:url})
        if r["linked"] or c.get("note","-")!="-" or c.get("status")=="Принят":
            related=_line(f"{k} · {d['effective'] or 'срок не уточнён'}" for k,d in r["linked"].items())
            _row(change,[n,c.get("rf"),c.get("replacement"),c.get("partial"),c.get("withdrawn"),related,c.get("note")],{1:indices[n]})
    for r in sorted(rows,key=lambda r:(bool(r["card"]),not r["error"],not r["changes"],not r["attention"],r["name"])):
        n,c=r["name"],r["card"]
        if r["alerts"] or r["attention"]:
            _row(review,[n,c.get("status"),_date(c.get("checked")),_date(c.get("effective")),
                         _line(r["attention"]+r["alerts"]),_line([*r.get("candidates",{}),r["error"],r["search"]["error"]])],
                         {1:indices[n]},mark="FBE8D0" if r["attention"] else "E0F1E9")
    for ws in book:
        if ws.max_row>4 and ws!=main:
            ws.auto_filter.ref=f"A4:{get_column_letter(ws.max_column)}{ws.max_row}"
        ws.print_area=ws.dimensions
    return book


def save(book,path):
    if path.suffix.casefold()!=".xlsx" or path.exists() or path.is_symlink():
        raise ValueError("Нужен новый файл с расширением .xlsx")
    stream=BytesIO()
    book.save(stream)
    stream.seek(0)
    other=load_workbook(stream)
    try:
        for ws in book:
            sheet=other[ws.title]
            if sheet.max_row!=ws.max_row or sheet.max_column!=ws.max_column:
                raise ValueError("Нарушена размерность листа "+ws.title)
            for row in sheet:
                for c in row:
                    if c.data_type=="f":
                        raise ValueError(f"Формула в {sheet.title} {c.coordinate}")
                    original=ws[c.coordinate]
                    wanted=original.value
                    got=c.value
                    if isinstance(wanted,date) and hasattr(got,"date"):
                        got=got.date()
                    if wanted!=got:
                        raise ValueError(f"Расхождение ячейки {sheet.title} {c.coordinate}")
                    if original.hyperlink and (not c.hyperlink or
                       (c.hyperlink.target,c.hyperlink.location)!=(original.hyperlink.target,original.hyperlink.location)):
                        raise ValueError("Потеря ссылки "+c.coordinate)
    finally:
        other.close()
    with path.open("xb") as file:
        file.write(stream.getvalue())


def build(out,store=None):
    docs,rules=norms.search_database()
    scope=normscope.run({n:["Реестр РФ"] for n in docs},store)
    book=render(scope,docs,rules)
    save(book,out)
    return {ws.title:ws.max_row-4 for ws in book}


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out",type=Path)
    cli.add_argument("--store",type=Path,help="Кэш наблюдений standardwatch")
    args=cli.parse_args()
    try:
        print(build(args.out,args.store))
    except (ValueError,OSError,KeyError,TypeError) as exc:
        cli.error(str(exc))
