"""Dimensional observations and a fixed-angle common translation test for four studs."""
from math import hypot, sqrt
from itertools import combinations

from device import corners
from fitmodel import EPS
from shopdata import array, fields, integer, require, text, tolerance

FRONT="спереди"
REAR="сзади, верх сохранён"


def intersections(a,b):
    """Include a tangent point once. Concentric discs need no pair intersections."""
    x,y,r=a
    dx,dy=b[0]-x,b[1]-y
    dist=hypot(dx,dy)
    if dist<1e-12 or dist>r+b[2]+EPS or dist<abs(r-b[2])-EPS:
        return
    step=(r*r-b[2]*b[2]+dist*dist)/(2*dist)
    orth=sqrt(max(0,r*r-step*step))
    for k in (-1,1) if orth else (1,):
        yield (x+(dx*step-k*dy*orth)/dist,y+(dy*step+k*dx*orth)/dist)


def common_position(discs,registration):
    """Intersection of closed clearance disks and the permitted XY registration box.

    If present, a vertex is a box corner or belongs to two intersecting boundaries.
    Otherwise one constraint lies wholly inside the others, so use its centre.
    """
    rx,ry=registration
    if not discs or min(z[2] for z in discs)<0:
        return None
    tests=[(0,0)]+[(x,y) for x in (-rx,rx) for y in (-ry,ry)]
    for x,y,r in discs:
        tests.append((x,y))
        for u in (-rx,rx):
            if abs(u-x)<=r+EPS:
                v=sqrt(max(0,r*r-(u-x)**2))
                tests.extend(((u,y-v),(u,y+v)))
        for v in (-ry,ry):
            if abs(v-y)<=r+EPS:
                u=sqrt(max(0,r*r-(v-y)**2))
                tests.extend(((x-u,v),(x+u,v)))
    for a,b in combinations(discs,2):
        tests.extend(intersections(a,b))
    for x,y in tests:
        if abs(x)<=rx+EPS and abs(y)<=ry+EPS and all(hypot(a-x,b-y)<=r+EPS for a,b,r in discs):
            return x,y
    return None


def best_position(discs,registration):
    """Maximise the least radial residual. Negative values diagnose incompatible disks."""
    require(bool(discs),"Нет отверстий")
    lo=min(r-hypot(x,y) for x,y,r in discs)
    hi=min(r for _,_,r in discs)
    witness=(0,0)
    for _ in range(50):
        mid=(lo+hi)/2
        trial=common_position([(x,y,r-mid) for x,y,r in discs],registration)
        if trial is None:
            hi=mid
        else:
            lo=mid
            witness=trial
    x,y=[min(limit,max(-limit,v)) for v,limit in zip(witness,registration)]
    actual=min(r-hypot(a-x,b-y) for a,b,r in discs)
    return x,y,actual


def observations(m,d,f,p,c,audit):
    fields(m,("source panel revision product revision_unit view method instrument size window holes wall "
              "drop sensor_face cable cable_revision length_between_glands"),"Протокол измерений")
    for field in ("source","method","instrument"):
        text(m[field],field,130)
    for field,expected in (("panel",p["code"]),("revision",p["revision"]),("product",d["designation"]),
                           ("revision_unit",d["version"]),("cable",c["designation"]),
                           ("cable_revision",c["revision"])):
        require(m[field]==expected,"Чужая конфигурация протокола. "+field)
    require(m["view"] in (FRONT,REAR),"Подтверди сторону и ориентацию протокола")
    rear=m["view"]==REAR
    checked=[]
    def measure(value,label):
        tolerance(value,label)
        require(value[1]>0,label+". Укажи положительную границу погрешности")
        return value
    def check(value,target,label):
        x,u=measure(value,label)
        center,limit=target
        e=abs(x-center)
        disposition="в пределах"
        if e-u>limit+EPS:
            disposition="вне допуска"
        elif e+u>limit+EPS:
            disposition="интервал пересекает границу"
        if disposition!="в пределах":
            audit.match("FIELD_DIM" if disposition=="вне допуска" else "FIELD_UNCERTAIN",
                        label,disposition,"в пределах")
        checked.append(dict(at=label,value=x,uncertainty=u,nominal=center,tolerance=limit,
                            status=disposition,margin=round(limit-e-u,7)))
    for i,(value,name) in enumerate(zip(array(m["size"],"Панель",3),("Ширина","Высота","Толщина"))):
        check(value,p["size"][i],name)
    width,uw=m["size"][0]
    window=fields(m["window"],p["window"],"Измеренный вырез")
    for k,value in window.items():
        x,u=measure(value,k)
        if rear and k=="left":
            span,err=measure(window["width"],"Ширина выреза")
            value=[width-x-span,uw+u+err]
        check(value,p["window"][k],"Вырез "+k)
    centres=corners(p["centre"],d["stud_pitch_mm"])
    discs={}
    for rec in array(m["holes"],"Измеренные отверстия",4):
        fields(rec,"number x y diameter","Отверстие")
        n=integer(rec["number"],"Номер отверстия",1,4)
        require(n not in discs,"Повтор отверстия")
        design=p["holes"][n-1]
        x,ux=measure(rec["x"],"Координата X")
        if rear:
            x,ux=width-x,ux+uw
        y,uy=measure(rec["y"],"Координата Y")
        dia,de=measure(rec["diameter"],"Диаметр")
        for key,pair in (("x",[x,ux]),("y",[y,uy]),("diameter",[dia,de])):
            check(pair,design[key],f"Отверстие {n}, {key}")
        radius=(dia-de-f["stud_diameter"][1])/2-hypot(ux,uy)-f["stud_radial"]
        a,b=centres[n-1]
        discs[n]=(x-a,y-b,radius)
    ordered=[discs[i] for i in range(1,5)]
    dx,dy,margin=best_position(ordered,f["registration"])
    audit.margin("GROUP_FIT","Общий перенос без поворота",margin,0,True)
    check(m["wall"],p["rear_wall"],"Задняя стенка")
    check(m["drop"],p["drop"],"Расстояние по вертикали")
    check(m["sensor_face"],p["sensor_face"],"Плоскость датчика")
    check(m["length_between_glands"],c["segments"][0]["length"],"Между вводами")
    return dict(view=m["view"],source=m["source"],method=m["method"],instrument=m["instrument"],
                dimensions=checked,translation_mm=[dx,dy],best_residual_mm=margin,discs_mm=ordered,
                status="Только сопоставление представленных чисел. Приёмку и выполнение измерений не подтверждает.")
