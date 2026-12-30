"""One full-size overlay, a fixed origin and independent calibration distances."""
from io import BytesIO
from math import cos, sin, pi
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
import pymupdf as fitz

from drawing_print import check_print
from instruction_print import Page
from panel_dxf import nominal
from pdfcheck import MM
from pe3pdf import Lettering
from shopdata import dimension, number, require

NAVY = (.055,.15,.235)
TEAL = (0,.34,.41)
RED = (.66,.20,.075)


def draw(p,report,font_path):
    """Page coordinates are in mm from top left. The DXF uses bottom left of the panel."""
    width,height = [v[0] for v in p["size"][:2]]
    require(width<=158 and height<=118, "Для полноразмерного шаблона нужен другой формат. Уменьшение запрещено")
    (l,b,r,t,q),holes = nominal(p)
    x0,y0 = 119-width/2,173
    buf = BytesIO()
    font = Lettering(font_path)
    canvas = Canvas(buf,pagesize=(210*mm,297*mm),initialFontName=font.key,invariant=1)
    canvas.setTitle(f'{p["code"]}   Примерка лицевой панели')
    canvas.setAuthor("")
    canvas.setViewerPreference("PrintScaling","None")
    page = Page(canvas,font,1,1)
    label,line = page.label,page.line
    def colour(c):
        canvas.setFillColorRGB(*c)
        canvas.setStrokeColorRGB(*c)
    colour(NAVY)
    label(25,15,144,"Шаблон для примерки",(7,5),left=True,room=11)
    label(183,15,34,"1:1",(7,),room=11)
    label(25,27,172,f'{p["code"]}   ред. {p["revision"]}     /     {report["designation"]}   ред. {report["revision"]}',
          (3.5,),left=True)
    line(25,34,200,34,.5)
    colour(TEAL)
    label(25,41,131,"Вид спереди. Начало слева внизу.",(3.5,),left=True)
    label(174,41,49,"ВЕРХ",(3.5,))
    line(190,44,190,38,.45)
    line(188,40,190,38,.45)
    line(192,40,190,38,.45)
    label(25,49,173,"Панель "+dimension(p["size"][0])+" × "+dimension(p["size"][1])+
          "     Окно "+dimension(p["window"]["width"])+" × "+dimension(p["window"]["height"])+
          "     R"+dimension(p["window"]["corner"])+"     Размеры в мм",(2.5,),left=True)
    # Calibration segments share their physical origin and have distinct end marks.
    line(31,184,31,84,.28)
    line(31,184,131,184,.28)
    for x,y in ((31,184),(31,84),(131,184)):
        line(x-2.5,y,x+2.5,y,.28)
        line(x,y-2.5,x,y+2.5,.28)
    label(31,77,11,"Y",(3.5,))
    label(139,184,10,"X",(3.5,))
    label(172,184,52,"X и Y по 100 мм",(3.5,))
    colour(NAVY)
    page.rect(x0,y0-height,width,height,.28)
    for x,y,rad in holes:
        px,py = x0+x,y0-y
        canvas.setLineWidth(.36)
        canvas.circle(px,297-py,rad)
        line(px-rad-1.6,py,px+rad+1.6,py,.2)
        line(px,py-rad-1.6,px,py+rad+1.6,.2)
    for h in p["holes"]:
        label(x0+h["x"][0],y0-h["y"][0]-10,12,str(h["number"]),(3.5,))
    canvas.setLineWidth(.4)
    canvas.roundRect(x0+l,297-y0+b,r-l,t-b,q)
    cx,cy = x0+(l+r)/2,y0-(b+t)/2
    colour(TEAL)
    label(cx,cy-7,r-l-4,"ОКНО",(3.5,))
    label(cx,cy+1,r-l-4,number(r-l)+" × "+number(t-b)+"    R"+number(q),(5,3.5),room=8)
    label(cx,cy+10,r-l-4,"Клавиши снизу",(2.5,))
    colour(RED)
    label(x0,y0+5,9,"0",(2.5,))
    line(x0-3,y0,x0,y0,.5)
    line(x0,y0,x0,y0+2.5,.5)
    colour(NAVY)
    label(25,195,173,"Координаты от базовых кромок, мм",(3.5,),left=True)
    rows=[["Отверстие","X","Y","Диаметр"]]
    for h in p["holes"]:
        rows.append([str(h["number"]),*[dimension(h[k]) for k in ("x","y","diameter")]])
    page.grid(201,[40,45,45,45],rows,8)
    line(25,209.8,200,209.8,.22)
    label(25,248,173,"Окно от базы     X "+dimension(p["window"]["left"])+"     Y "+
          dimension(p["window"]["bottom"])+"      Толщина панели "+dimension(p["size"][2]),left=True)
    colour(TEAL)
    label(25,259,173,"Печатать на А4 в масштабе 100 % без подгонки.",(3.5,),left=True)
    label(25,267,173,"Измерить обе шкалы и расстояние между их концами (141,42 мм).",left=True)
    colour(RED)
    label(25,278,173,"Учебный пример. Перед обработкой сверить размеры по документам панели.",left=True)
    colour(NAVY)
    label(25,286,172,"Основание     "+report["source_id"][:16]+"      /      Размеры на бумаге требуют проверки.",(2.5,),left=True)
    canvas.showPage()
    canvas.save()
    return buf.getvalue(),page,(x0,y0)


def verify(payload,p,expected,font_path,settings):
    """Confirm ink, labels, frame, untouched vectors and scaling even for a re-opened PDF."""
    original,plan,(x0,y0) = expected
    (l,b,r,t,q),holes = nominal(p)
    with fitz.open(stream=payload,filetype="pdf") as doc,fitz.open(stream=original,filetype="pdf") as ref:
        require(len(doc)==1 and not doc.needs_pass,"Нужен один открытый лист")
        sheet=doc[0]
        require(sheet.rotation==0 and sheet.rect==ref[0].rect and not sheet.first_annot and
                not sheet.first_widget and not sheet.get_links() and not sheet.get_images(),
                "Неверный формат шаблона или посторонние объекты")
        check_print(doc,font_path,settings)
        stats=plan.verify(sheet)
        require(sheet.get_drawings()==ref[0].get_drawings(),"Проверь геометрию PDF и добавленные контуры")
        scale=12
        pix=sheet.get_pixmap(matrix=fitz.Matrix(scale*MM,scale*MM),colorspace=fitz.csGRAY)
        pixels=pix.samples_mv
        def ink(x,y):
            i,j=int((x0+x)*scale),int((y0-y)*scale)
            require(pixels[j*pix.stride+i]<182,f"Проверь контур у {x:.2f} и {y:.2f} мм")
        for a,b0,c,d in ((l+q,b,r-q,b),(l+q,t,r-q,t),(l,b+q,l,t-q),(r,b+q,r,t-q)):
            for i in range(501):
                ink(a+(c-a)*i/500,b0+(d-b0)*i/500)
        for k,(x,y) in enumerate(((r-q,t-q),(l+q,t-q),(l+q,b+q),(r-q,b+q))):
            for i in range(61):
                phi=(k+i/60)*pi/2
                ink(x+q*cos(phi),y+q*sin(phi))
        for x,y,rad in holes:
            for i in range(240):
                phi=i*pi/120
                ink(x+rad*cos(phi),y+rad*sin(phi))
        stats.update(arc_checks=244,circle_checks=960,side_checks=2004,origin_mm=[x0,y0],scale=1)
    return stats
