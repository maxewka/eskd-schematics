"""One front-view window with tangent quadrant arcs and four independent bores in mm."""
from math import atan, dist, isclose, pi, sqrt
from fitmodel import DATUM
from shopdata import require


def nominal(p):
    require(p["datum"] == DATUM, "Для шаблона нужен вид спереди с началом слева снизу")
    w = p["window"]
    left, bottom, width, height, radius = (w[k][0] for k in ("left","bottom","width","height","corner"))
    holes = [(v["x"][0], v["y"][0], v["diameter"][0] / 2) for v in p["holes"]]
    require(len(holes)==4 and min(width,height)>radius*2>0, "Неверная геометрия окна и отверстий")
    return (left, bottom, left+width, bottom+height, radius), holes


def prefix():
    # A deliberately small AC1015 subset. There is no implicit panel outline,
    # drill centre mark, tool compensation, text, block, image or paper space.
    yield from [(0,"SECTION"),(2,"HEADER"),(9,"$ACADVER"),(1,"AC1015"),
                (9,"$HANDSEED"),(5,"200"),(9,"$INSUNITS"),(70,4),
                (9,"$MEASUREMENT"),(70,1),(0,"ENDSEC"),(0,"SECTION"),(2,"TABLES"),
                (0,"TABLE"),(2,"LTYPE"),(5,"5"),(100,"AcDbSymbolTable"),(70,1),
                (0,"LTYPE"),(5,"14"),(100,"AcDbSymbolTableRecord"),(100,"AcDbLinetypeTableRecord"),
                (2,"CONTINUOUS"),(70,0),(3,"Solid"),(72,65),(73,0),(40,0),(0,"ENDTAB"),
                (0,"TABLE"),(2,"LAYER"),(5,"2"),(100,"AcDbSymbolTable"),(70,3)]
    for name,color,handle in [("0",7,"10"),("WINDOW",5,"11"),("BORES",1,"12")]:
        yield from [(0,"LAYER"),(5,handle),(100,"AcDbSymbolTableRecord"),
                    (100,"AcDbLayerTableRecord"),(2,name),(70,0),(62,color),(6,"CONTINUOUS")]
    yield from [(0,"ENDTAB"),(0,"ENDSEC"),(0,"SECTION"),(2,"ENTITIES")]


def encode(p):
    (l,b,r,t,q),holes = nominal(p)
    vertices = [(l+q,b),(r-q,b),(r,b+q),(r,t-q),(r-q,t),(l+q,t),(l,t-q),(l,b+q)]
    groups = list(prefix())
    groups += [(0,"LWPOLYLINE"),(5,"100"),(100,"AcDbEntity"),(8,"WINDOW"),
               (100,"AcDbPolyline"),(90,8),(70,1)]
    for i,(x,y) in enumerate(vertices):
        groups += [(10,x),(20,y),(42,sqrt(2)-1 if i%2 else 0)]
    for i,(x,y,radius) in enumerate(holes,1):
        groups += [(0,"CIRCLE"),(5,str(100+i)),(100,"AcDbEntity"),(8,"BORES"),
                   (100,"AcDbCircle"),(10,x),(20,y),(30,0),(40,radius)]
    groups += [(0,"ENDSEC"),(0,"EOF")]
    return "".join(f"{key:3d}\r\n{format(v,'.15g') if type(v) is float else v}\r\n"
                   for key,v in groups).encode("ascii")


def verify(payload,p):
    """Read back this narrow exchange profile. Test endpoints and radii separately."""
    rows = payload.decode("ascii").splitlines()
    require(len(rows) % 2 == 0, "DXF. Неполная группа")
    pairs = iter(zip(rows[::2],rows[1::2]))
    def read(g, expected=None):
        code, raw = next(pairs, ("",""))
        require(code.strip()==str(g) and (expected is None or raw==str(expected)),
                f"DXF. Проверь группу {g} и значение {expected}")
        return raw
    for g,v in prefix():
        read(g,v)
    for g,v in [(0,"LWPOLYLINE"),(5,100),(100,"AcDbEntity"),(8,"WINDOW"),
                (100,"AcDbPolyline"),(90,8),(70,1)]:
        read(g,v)
    (l,b,r,t,q),holes = nominal(p)
    corners = [(r-q,b+q),(r-q,t-q),(l+q,t-q),(l+q,b+q)]
    vertices = [(float(read(10)),float(read(20)),float(read(42))) for _ in range(8)]
    def equal(a,b):
        return isclose(a,b,abs_tol=1e-8,rel_tol=0)
    for i,(x,y,bulge) in enumerate(vertices):
        x1,y1,_ = vertices[(i+1)%8]
        if i%2 == 0:
            fixed, length = [(b,r-l-2*q),(r,t-b-2*q),(t,r-l-2*q),(l,t-b-2*q)][i//2]
            a,c = (y,y1) if i%4==0 else (x,x1)
            require(bulge==0 and equal(a,fixed) and equal(c,fixed) and equal(dist((x,y),(x1,y1)),length),
                    "DXF. Прямая сторона окна не совпадает с заданием")
        else:
            centre = corners[i//2]
            require(equal(4*atan(bulge),pi/2) and equal(dist((x,y),(x1,y1)),q*sqrt(2)) and
                    equal(dist(centre,(x,y)),q) and equal(dist(centre,(x1,y1)),q),
                    "DXF. Проверь направление, сопряжение и радиус угла")
    for i,h in enumerate(holes,1):
        for g,v in [(0,"CIRCLE"),(5,100+i),(100,"AcDbEntity"),(8,"BORES"),(100,"AcDbCircle")]:
            read(g,v)
        x,y = float(read(10)),float(read(20))
        read(30,0)
        require(all(equal(a,b) for a,b in zip(h,(x,y,float(read(40))))),
                f"DXF. Центр или радиус отверстия {i}")
    read(0,"ENDSEC")
    read(0,"EOF")
    require(next(pairs,None) is None, "DXF. После конца файла есть лишние группы")
    area = (r-l)*(t-b)-(4-pi)*q*q
    return dict(unit="мм",datum=DATUM,closed_contours=5,straight=4,quarter_arcs=4,holes=holes,
                window_limits=[l,b,r,t],radius=q,area_window_mm2=round(area,6),
                area_cutouts_mm2=round(area+sum(pi*h[2]**2 for h in holes),6))
