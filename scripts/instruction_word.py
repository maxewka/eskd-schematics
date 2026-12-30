"""Редактируемая ИМ. Абзацы и таблицы получены из тех же записей, что и PDF."""
from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt
from reportlab.lib.units import mm

from instruction_model import ref
from shopdata import require
from textdocs_layout import _prepare, word


def warning(paragraph):
    """Keep warnings together and distinct even with monochrome printing."""
    paragraph.paragraph_format.left_indent=Mm(3)
    paragraph.paragraph_format.right_indent=Mm(3)
    paragraph.paragraph_format.keep_together=True
    paragraph.paragraph_format.space_before=Mm(3)
    paragraph.paragraph_format.space_after=Mm(2)
    border=OxmlElement("w:pBdr")
    for side in ("top","left","bottom","right"):
        part=OxmlElement("w:"+side)
        for k,v in (("val","single"),("sz","10"),("space","4"),("color","000000")):
            part.set(qn("w:"+k),v)
        border.append(part)
    paragraph._p.get_or_add_pPr().append(border)


def add_table(doc,after,aid,family,italic,ratio):
    caption=doc.add_paragraph()
    layout=caption.paragraph_format
    layout.keep_with_next=True
    layout.space_before=Mm(3)
    layout.space_after=Mm(1.5)
    layout.line_spacing=Mm(7)
    run=caption.add_run(_prepare(aid.caption))
    run.font.name,run.font.size,run.font.italic=family,Pt(3.5*mm*ratio),italic
    tab=doc.add_table(rows=len(aid.rows),cols=len(aid.widths))
    tab.autofit=False
    tab.style="Table Grid"
    for column,width in zip(tab.columns,aid.widths):
        column.width=Mm(width)
    for i,(row,labels) in enumerate(zip(tab.rows,aid.rows)):
        row.height=Mm(9)
        props=row._tr.get_or_add_trPr()
        props.append(OxmlElement("w:cantSplit"))
        if i==0:
            props.append(OxmlElement("w:tblHeader"))
        for cell,label,width in zip(row.cells,labels,aid.widths):
            cell.width=Mm(width)
            cell.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
            p=cell.paragraphs[0]
            p.alignment=(WD_ALIGN_PARAGRAPH.CENTER if width<65 else WD_ALIGN_PARAGRAPH.LEFT)
            p.paragraph_format.space_before=Mm(0)
            p.paragraph_format.space_after=Mm(0)
            p.paragraph_format.line_spacing=Mm(6)
            run=p.add_run(_prepare(label))
            run.font.name,run.font.size,run.font.italic=family,Pt(3.5*mm*ratio),italic
    after._p.addnext(caption._p)
    caption._p.addnext(tab._tbl)


def editable(path,m,pages,tables,family,italic,ratio):
    prepared=[("text" if b.role in ("subject","warning") else b.role,b.text)
              for _,items in pages for b in items]
    word(path,prepared,family,italic,ratio)
    doc=Document(path)
    header=doc.sections[0].header.paragraphs[0]
    header.runs[0].text="ЧЕРНОВИК    /    Для производства не применять    /    "+ref(m["designation"],m["revision"])
    source=iter(doc.paragraphs)
    expected=[]
    for page,(_,items) in enumerate(pages,1):
        for i,b in enumerate(items):
            para=next(source)
            expected.append(_prepare(b.text))
            if not i and page>1:
                para.paragraph_format.page_break_before=True
                para.paragraph_format.space_before=Mm(0)
            if b.role=="warning":
                warning(para)
            if b.role=="subject":
                para.alignment=WD_ALIGN_PARAGRAPH.LEFT
                para.paragraph_format.keep_with_next=True
        if page in tables:
            add_table(doc,para,tables[page],family,italic,ratio)
            expected.append(_prepare(tables[page].caption))
    doc.save(path)
    saved=Document(path)
    require(expected==[p.text for p in saved.paragraphs],"ИМ. Изменился текст редактируемых абзацев")
    require(len(saved.tables)==len(tables),"ИМ. Неполный комплект таблиц в DOCX")
    for table,aid in zip(saved.tables,tables.values()):
        cells=[[c.text for c in row.cells] for row in table.rows]
        require(cells==[[_prepare(x) for x in line] for line in aid.rows],aid.caption+". Изменились данные")
        for row in table.rows:
            for cell in row.cells:
                for run in cell.paragraphs[0].runs:
                    require(run.font.name==family and run.font.italic==italic,"ИМ. Подмена шрифта в таблице")
