"""Проверка пользовательского профиля таблиц на размеченных SVG и отпечатках."""
import argparse
import json
import math
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

from connectors import ROW, HEIGHT, column_width, header_lines, HEAD_SHIFT

LINE = re.compile(r"M([-.\d]+) ([-.\d]+) L([-.\d]+) ([-.\d]+)")
MOVE = re.compile(r"translate\(([-.\d]+) ([-.\d]+)\) rotate\(0\)")


def close(x, y):
    return abs(x-y) < .001


def read_grid(group, parent):
    side = group.get("data-side")
    if side not in ("left","right"):
        raise ValueError("Нужна сторона подключения")
    dx = dy = 0
    if group.get("transform"):
        move = MOVE.fullmatch(group.get("transform"))
        if not move:
            raise ValueError("В таблице недопустимы масштабирование, поворот или отражение")
        dx,dy = map(float,move.groups())
    boxes = group.findall("{*}rect")
    if len(boxes)!=1:
        raise ValueError("Проверь внешний контур")
    x,y,width,height = (float(boxes[0].attrib[k]) for k in ("x","y","width","height"))
    if not all(map(math.isfinite,(x,y,width,height))) or not 1<=width<=594 or not 2*ROW<=height<=420:
        raise ValueError("Проверь габариты")
    n = round(height/ROW)
    if not close(height,n*ROW):
        raise ValueError("Головка и строки должны быть по 8 мм в компактном профиле")
    xx,yy,leads = [x,x+width],[],{}
    for path in group.findall("{*}path"):
        m = LINE.fullmatch(path.attrib["d"])
        if not m:
            raise ValueError("Неизвестный контур в таблице")
        a,b,c,d = map(float,m.groups())
        number = path.get("data-port")
        if number:
            if number in leads or not close(b,d) or not close(c,x if side=="left" else x+width):
                raise ValueError("Проверь вынос провода")
            leads[number]=(a,b)
        elif close(a,c) and close(min(b,d),y) and close(max(b,d),y+height):
            xx.append(a)
        elif close(b,d) and close(min(a,c),x) and close(max(a,c),x+width):
            yy.append(b)
        else:
            raise ValueError("Проверь концы линий в таблице")
    double = len(yy)==n
    levels=[*header_lines(y+ROW,double), *[y+i*ROW for i in range(2,n)]]
    if len(yy)!=len(levels) or not all(close(v,u) for v,u in zip(sorted(yy),levels)):
        raise ValueError("Нарушена высота головки или строки 8 мм")
    xx.sort()
    if len(xx) not in (3,4) or xx[0]!=x or xx[-1]!=x+width:
        raise ValueError("Проверь количество граф или их границы")
    grid = [[""]*(len(xx)-1) for _ in range(n)]
    for el in group.findall("{*}text"):
        tx,ty,em = (float(el.attrib[k]) for k in ("x","y","font-size"))
        ty -= .49*HEIGHT if el.get("transform") else .335*em
        if ty<y-1:
            continue  # Position and title above the grid.
        if (el.get("text-anchor")!="middle" or not close(em*1511/2048,HEIGHT) or
                el.get("font-style")!="italic" or not el.get("font-family","").startswith("osifont")):
            raise ValueError("Проверь высоту 2,5 мм и начертание OSIFont в ячейках")
        if el.get("transform"):
            m=re.fullmatch(r"rotate\(0 ([-.\d]+) ([-.\d]+)\)",el.get("transform"))
            if not m or not close(float(m[1]),tx) or not close(float(m[2]),ty):
                raise ValueError("Проверь привязку текста")
        i = round((ty-y)/ROW-.5)
        j = next((k for k,(a,b) in enumerate(zip(xx,xx[1:])) if close(tx,(a+b)/2)),None)
        if (not 0<=i<n or j is None or not close(ty,y+(i+.5)*ROW) or
                grid[i][j] or len(el) or not el.text):
            raise ValueError(f"Проверь положение ячейки {el.text!r}")
        grid[i][j]=el.text
    titles = grid[0] if side=="left" else grid[0][::-1]
    if titles[:1]!=["Конт."] or titles[1] not in ("Цепь","Провод") or titles[2:] not in ([],["Примечание"]):
        raise ValueError("Проверь сторону подхода, заголовки Конт. и Цепь")
    widths = {}
    for j,title in enumerate(grid[0]):
        cells=[row[j] for row in grid[1:]]
        if (title!="Примечание" and not all(cells)) or not any(cells):
            raise ValueError(f"Пустые поля графы {title}")
        goal=column_width(title,cells)
        if not close(xx[j+1]-xx[j],goal):
            raise ValueError(f"Для графы {title} профиль даёт {goal} мм")
        widths[title]=goal
    pins = {}
    for i,row in enumerate(grid[1:]):
        number = row[0 if side=="left" else -1]
        cy = y+(i+1.5)*ROW
        px,py = leads.get(number,(x if side=="left" else x+width,cy))
        if number in pins or not close(py,cy) or (leads and number not in leads):
            raise ValueError(f"Проверь номер или выход контакта {number}")
        pins[number]=[px+dx,py+dy]
    for el in (group,parent):
        for attr in ("data-pins","data-pins-mm"):
            if el is not None and attr in el.attrib and pins!=json.loads(el.get(attr)):
                raise ValueError("Положение или номер вывода не совпадает с таблицей")
    return dict(width=width,height=height,columns=widths,side=side,pins=pins,
                header="double" if double else "single",
                x=[u+dx for u in xx],y=[y+dy+i*ROW for i in range(n+1)],cells=grid)


def check_print(page, xs, ys, cells, *, double=False):
    """Sample actual ink in each grid cell, including stroked text in KiCad PDFs."""
    import fitz
    unit, scale = 72/25.4, 12
    clip = fitz.Rect(xs[0]-.5,ys[0]-.5,xs[-1]+.5,ys[-1]+.5)
    pix=page.get_pixmap(matrix=fitz.Matrix(scale/unit,scale/unit),clip=clip*unit,
                        colorspace=fitz.csGRAY,alpha=False,annots=False)
    buf=pix.samples_mv
    def black(x,y):
        a,b=int(x*scale)-pix.x,int(y*scale)-pix.y
        return 0<=a<pix.width and 0<=b<pix.height and buf[b*pix.stride+a]<158
    rows=[ys[0],*header_lines(ys[1],double),*ys[2:]]
    for axes,limits,swap in [(xs,ys,False),(rows,xs,True)]:
        for a in axes:
            for i in range(math.ceil((limits[-1]-limits[0])*2)):
                b=limits[0]+i*.5
                if not (black(b,a) if swap else black(a,b)):
                    raise ValueError(f"Разрыв сетки в PDF у отметки {a:.2f} мм")
    for i,(row,t,u) in enumerate(zip(cells,ys,ys[1:])):
        if double and i==0:
            u -= HEAD_SHIFT
        if double and i==1:
            t += HEAD_SHIFT
        for value,l,r in zip(row,xs,xs[1:]):
            # Only inspect inside the stroke. Visible lettering needs room on all sides.
            left,right=math.ceil((l+.45)*scale),math.floor((r-.45)*scale)
            top,bottom=math.ceil((t+.45)*scale),math.floor((u-.45)*scale)
            found=False
            for b in range(top,bottom):
                start=(b-pix.y)*pix.stride+left-pix.x
                scan=buf[start:start+right-left]
                if not scan or min(scan)>=158:
                    continue
                found=True
                if b<top+4 or b>=bottom-4 or min(scan[:4])<158 or min(scan[-4:])<158:
                    raise ValueError(f"Проверь зазор у сетки в PDF, ячейка {value!r}")
            if found!=bool(value):
                raise ValueError(f"Проверь заполнение PDF, ячейка {value!r}")


def check_space(ref, xs, ys, boxes, wires):
    # The 2 mm between grids is a conservative layout choice, not a UGO classification.
    l,r,t,b=xs[0],xs[-1],ys[0],ys[-1]
    for name,x,u,y,v in boxes:
        distance=math.hypot(max(l-u,x-r,0),max(t-v,y-b,0))
        if distance<1.999:
            raise ValueError(f"До таблицы {name} осталось {distance:g} мм, проверь компоновку")
    for x1,y1,x2,y2 in wires:
        if (min(x1,x2)<r-.001 and max(x1,x2)>l+.001
                and min(y1,y2)<b-.001 and max(y1,y2)>t+.001):
            raise ValueError("Линия связи пересекает внутреннее поле таблицы")
    boxes.append((ref,l,r,t,b))


def inspect(svg, page=None, *, native=False):
    root=ET.parse(svg).getroot()
    if not any(el.get("data-connector")=="compact" for el in root.iter()):
        return []
    a,b,w,h=map(float,root.attrib["viewBox"].split())
    if (root.get("transform") or not close(float(root.get("width","").removesuffix("mm")),w)
            or not close(float(root.get("height","").removesuffix("mm")),h)
            or not all(root.get(k,"").endswith("mm") for k in ("width","height"))):
        raise ValueError("Нужен SVG в мм без изменения масштаба")
    if page is not None and (page.rotation or abs(w-page.rect.width*25.4/72)>.05
                             or abs(h-page.rect.height*25.4/72)>.05):
        raise ValueError("Не совпадают размер или поворот листа")
    parents={el:group for group in root.iter() for el in group}
    checked=[]
    boxes=[]
    wires=[tuple(float(e.attrib[k]) for k in ("x1","y1","x2","y2"))
           for e in root.findall(".//{*}line") if e.get("data-eskd")=="wire"]
    for group in root.iter():
        if group.get("data-connector")!="compact":
            continue
        ref=group.get("data-position",group.get("data-ref",group.get("id","?")))
        try:
            ancestor=parents.get(group)
            while ancestor is not None:
                if "transform" in ancestor.attrib:
                    raise ValueError("Преобразование координат у родительского элемента")
                ancestor=parents.get(ancestor)
            if any(set(e.attrib)&{"opacity","style","mask","clip-path","visibility","display"}
                   for e in group.iter()):
                raise ValueError("Проверь видимость таблицы")
            if any(el.get("transform") for el in group if not el.tag.endswith("text")):
                raise ValueError("Смещена часть контура таблицы")
            grid=read_grid(group,parents.get(group))
            xs,ys,cells=[grid.pop(k) for k in ("x","y","cells")]
            if xs[0]<a or xs[-1]>a+w or ys[0]<b or ys[-1]>b+h:
                raise ValueError("Сетка вышла за пределы листа")
            check_space(ref,xs,ys,boxes,wires)
            if page is not None:
                dx,dy=-a,-b
                if native:
                    from native_e3 import snap
                    pts=list(grid["pins"].values())
                    dx,dy=[sum(snap(p)[k]-p[k] for p in pts)/len(pts) for k in (0,1)]
                check_print(page,[x+dx for x in xs],[y+dy for y in ys],cells,double=grid["header"]=="double")
            checked.append(dict(ref=ref,**grid))
        except (ValueError,TypeError,KeyError) as err:
            raise ValueError(f"{ref}. {err}") from err
    return checked


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("svg",type=Path)
    cli.add_argument("--pdf",type=Path)
    cli.add_argument("--page",type=int,default=1)
    cli.add_argument("--native",action="store_true",help="PDF, полученный через native_e3.py")
    args=cli.parse_args()
    try:
        if args.pdf:
            import fitz
            with fitz.open(args.pdf) as doc:
                if not 1<=args.page<=len(doc):
                    raise ValueError("Укажи существующий лист PDF")
                result=inspect(args.svg,doc[args.page-1],native=args.native)
        elif args.native or args.page!=1:
            raise ValueError("Для указанных параметров нужен --pdf")
        else:
            result=inspect(args.svg)
        if not result:
            raise ValueError("Отсутствуют размеченные компактные таблицы")
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except (ValueError,OSError,ET.ParseError,TypeError,KeyError) as err:
        cli.error(str(err))
