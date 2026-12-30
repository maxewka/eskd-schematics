"""Fixed datum installation profile. Separate guaranteed design bounds from field records."""
from math import hypot, sqrt

from device import corners, validate
from shopdata import array, fields, integer, interval, require, scalar, text, tolerance

DATUM="спереди, от левого нижнего угла, X вправо, Y вверх"
PANEL=("code revision accepts unit_revision surface datum orientation size centre window holes "
       "front_access_min rear_wall tray_clear_half_width sensor sensor_revision drop lateral_offset_max "
       "sensor_face guides guide_adjustment obstacles")
INTERFACE=("product revision basis stud_thread stud_diameter stud_radial stud_length_dev end_chamfer_max "
           "plain_shank_max registration case_dev case_offset plug_dev plug_offset flange_dev screw_length_dev "
           "blind_thread_dev min_tip_gap min_edge min_cover min_clearance hardware_basis washer_code washer_dev "
           "nut_code nut_thread nut_dev nut_radial min_ring tool")
SIDES=("слева","справа","снизу","сверху")
EPS=1e-8


def close(a,b):
    return abs(a-b)<EPS


class Audit:
    """Compare lower bounds on capacity to upper bounds on demand in the same units."""
    def __init__(self):
        self.rows=[]
        self.issues=[]

    def margin(self,code,at,actual,needed,strict=False,unit="мм"):
        diff=actual-needed
        ok=diff>EPS if strict else diff>=-EPS
        row=dict(code=code,at=at,available=round(actual,7),required=round(needed,7),
                 margin=round(diff,7),strict=strict,unit=unit,ok=ok)
        self.rows.append(row)
        if not ok:
            self.issues.append(row)
        return diff

    def match(self,code,at,actual,expected):
        if actual!=expected:
            self.issues.append(dict(code=code,at=at,actual=actual,expected=expected))


def check_input(d,iface,panel):
    # Direct ordinate dimensions, with the installed position handled below.
    base=validate(d,chain=False)
    for k in ("stud_radial_margin_mm","washer_to_opening_margin_mm"):
        base.pop(k)
    f,p=iface,panel
    fields(f,INTERFACE,"Посадки прибора")
    fields(p,PANEL,"Ответная панель")
    for item,label in ((f,"product"),(p,"accepts")):
        require(item[label]==d["designation"],"Посадки или панель относятся к другому прибору")
    require(p["unit_revision"]==f["revision"]==d["version"],"Сверь версии прибора и установочных данных")
    for key in ("code","revision","surface","sensor","sensor_revision"):
        text(p[key],key,32)
    require(len({p["code"],p["sensor"],d["designation"]})==3,"Сверь обозначения панели, датчика и прибора")
    require(p["datum"]==DATUM and p["orientation"]=="клавиши снизу",
            "Основание или ориентация отличаются. До расчёта преобразуй координаты в одну систему")
    for key in ("basis","hardware_basis","washer_code","nut_code","stud_thread","nut_thread"):
        text(f[key],key,48)
    require(f["stud_thread"]=="М4×0,7-6g" and f["nut_thread"]=="М4×0,7-6H",
            "Нужна подтверждённая резьбовая пара М4×0,7-6g/6H")
    interval(f["stud_diameter"],"Наружный диаметр шпильки",3.5,4)
    for k in ("registration","case_offset","plug_offset","case_dev","plug_dev","flange_dev","washer_dev","nut_dev"):
        key=k.split("_")[0]+"_mm"
        n=2 if k=="registration" or k.endswith("offset") else len(d[key])
        for i,v in enumerate(array(f[k],k,n)):
            scalar(v,k,0,10)
            if k.endswith("_dev"):
                require(v<d[key][i],k+". Проверь отклонения")
    for k in ("stud_radial","stud_length_dev","end_chamfer_max","plain_shank_max","screw_length_dev",
              "blind_thread_dev","min_tip_gap","min_edge","min_cover","min_clearance","nut_radial","min_ring"):
        scalar(f[k],k,0,25)
    require(f["stud_length_dev"]<d["stud_length_mm"] and f["screw_length_dev"]<10 and
            f["blind_thread_dev"]<d["blind_thread_mm"],"Заданы неположительные предельные длины")
    t=f["tool"]
    fields(t,"code flats diameter socket_depth axial_space gap","Инструмент")
    text(t["code"],"Инструмент",32)
    interval(t["flats"],"Размер под ключ",1,100)
    for k in ("diameter","socket_depth","axial_space","gap"):
        scalar(t[k],k,0.01,400)
    require(t["diameter"]>2*t["flats"][1]/sqrt(3),"Неверный габарит торцевой головки")
    for row in array(p["size"],"Размеры панели",3):
        tolerance(row,"Размер панели")
    for v in array(p["centre"],"Разметочный центр",2):
        scalar(v,"Координата центра",0,2000)
    w=fields(p["window"],"left bottom width height corner","Вырез")
    limits={k:tolerance(v,k) for k,v in w.items()}
    for axis,span,extent in (("left","width",0),("bottom","height",1)):
        require(limits[axis][1]+limits[span][1]<tolerance(p["size"][extent],"Размер панели")[0],
                "Вырез выходит за пределы панели")
    require(2*limits["corner"][1]<min(limits["width"][0],limits["height"][0]),"Слишком большой радиус выреза")
    for i,rec in enumerate(array(p["holes"],"Отверстия",4),1):
        fields(rec,"number x y diameter",f"Отверстие {i}")
        require(integer(rec["number"],"Номер отверстия")==i,"Порядок отверстий от нижнего левого по рядам")
        for field in ("x","y","diameter"):
            tolerance(rec[field],field)
    for key in ("front_access_min","tray_clear_half_width","lateral_offset_max"):
        scalar(p[key],key,0 if key=="lateral_offset_max" else 0.1,1000)
    for key in ("drop","sensor_face","rear_wall"):
        tolerance(p[key],key)
    for v in array(p["guides"],"Положение скоб",2):
        tolerance(v,"Отступ скобы")
    interval(p["guide_adjustment"],"Регулировка скоб")
    seen=set()
    for obstacle in array(p["obstacles"],"Препятствия",0,100):
        fields(obstacle,"code x down z","Препятствие")
        code=text(obstacle["code"],"Препятствие",24)
        require(code not in seen,"Повтор препятствия "+code)
        seen.add(code)
        for key in ("x","down","z"):
            x,y=interval(obstacle[key],code+"."+key,-10000)
            require(x<y,code+". Нужен непустой объём")
    return base


def bounds(dim):
    x,t=dim
    return x-t,x+t


def rect_clearance(mx,my,r):
    """Signed distance of the worst sharp corner to a rounded rectangular opening."""
    qx,qy=r-mx,r-my
    return r-hypot(max(qx,0),max(qy,0))-min(0,max(qx,qy))


def point_rect_distance(point,rect):
    x,y=point
    a,b,c,d=rect
    return hypot(max(a-x,0,x-b),max(c-y,0,y-d))


def envelope(d,f,p,audit):
    cx,cy=p["centre"]
    rx,ry=f["registration"]
    x,y=[bounds(row)[0] for row in p["size"][:2]]
    w={k:bounds(v) for k,v in p["window"].items()}
    # A cutout with edges defined by a lower-left corner and positive sizes.
    l,r=w["left"][1],w["left"][0]+w["width"][0]
    b,t=w["bottom"][1],w["bottom"][0]+w["height"][0]
    outer=(w["left"][0],w["left"][1]+w["width"][1],w["bottom"][0],w["bottom"][1]+w["height"][1])
    for name in ("case","plug"):
        u,v=[(d[name+"_mm"][i]+f[name+"_dev"][i])/2+f[name+"_offset"][i]+f["registration"][i]
             for i in (0,1)]
        m=(cx-u-l,r-cx-u,cy-v-b,t-cy-v)
        for i,k in enumerate(SIDES):
            audit.margin("WINDOW_"+name.upper(),k,m[i],f["min_clearance"],True)
        audit.margin("CORNER_"+name.upper(),"Скругление выреза",
                     rect_clearance(min(m[:2]),min(m[2:]),w["corner"][1]),f["min_clearance"],True)
    fx,fy=[(d["flange_mm"][i]-f["flange_dev"][i])/2-f["registration"][i] for i in (0,1)]
    gx,gy=[(d["flange_mm"][i]+f["flange_dev"][i])/2+f["registration"][i] for i in (0,1)]
    cover=(fx-cx+outer[0],fx+cx-outer[1],fy-cy+outer[2],fy+cy-outer[3])
    for k,over,edge in zip(SIDES,cover,(cx-gx,x-cx-gx,cy-gy,y-cy-gy)):
        audit.margin("FLANGE_COVER",k,over,f["min_cover"])
        audit.margin("BEZEL_EDGE",k,edge,f["min_edge"])
    audit.margin("FRONT_ACCESS","Ввод спереди",p["front_access_min"],
                 sum(d[k+"_mm"][2]+f[k+"_dev"][2] for k in ("case","plug","flange"))+f["min_clearance"])
    return outer


def fasteners(d,f,p,outer,audit):
    rx,ry=f["registration"]
    cx,cy=p["centre"]
    pw,ph=[bounds(s)[0] for s in p["size"][:2]]
    rod_min,rod_max=f["stud_diameter"]
    wd,wi,wt=[(n-t,n+t) for n,t in zip(d["washer_mm"],f["washer_dev"])]
    flat,nut=[(n-t,n+t) for n,t in zip(d["nut_mm"],f["nut_dev"])]
    tool=f["tool"]
    play=(wi[1]-rod_min)/2
    rad=f["stud_radial"]
    audit.margin("WASHER_BORE","Отверстие шайбы",wi[0],rod_max,True)
    audit.margin("WASHER_FLAT","Опора гайки",flat[0]/2-wi[1]/2-play-f["nut_radial"],f["min_ring"])
    audit.margin("WASHER_EXTENT","Габарит гайки",wd[0]/2,flat[1]/sqrt(3)+play+f["nut_radial"])
    audit.margin("TOOL_S_MIN","Зев головки",flat[0],tool["flats"][0])
    audit.margin("TOOL_S_MAX","Зев головки",tool["flats"][1],flat[1])
    result=[]
    bw,bh=[(d["case_mm"][j]+f["case_dev"][j])/2+f["case_offset"][j] for j in (0,1)]
    body=(cx-bw,cx+bw,cy-bh,cy+bh)
    for rec,(x,y) in zip(p["holes"],corners((cx,cy),d["stud_pitch_mm"])):
        n=rec["number"]
        label=f"Шпилька {n}"
        a,b=(abs(offset[0]-v)+offset[1]+registration
             for offset,v,registration in [(rec["x"],x,rx),(rec["y"],y,ry)])
        eccentric=hypot(a,b)+rad
        s,t=bounds(rec["diameter"])
        gap=audit.margin("STUD_PASS",label,(s-rod_max)/2,eccentric,True)
        ring=audit.margin("RING",label,wd[0]/2-t/2-eccentric-play,f["min_ring"])
        # Bounding rectangle encloses every possible version of the rounded aperture.
        near=(max(outer[0]-x-rx,0,x-rx-outer[1]),max(outer[2]-y-ry,0,y-ry-outer[3]))
        audit.margin("WASHER_WINDOW",label,hypot(*near)-rad-play-wd[1]/2,f["min_clearance"])
        edge=min(x-rx,pw-x-rx,y-ry,ph-y-ry)-rad
        audit.margin("WASHER_EDGE",label,edge-play-wd[1]/2,f["min_edge"])
        space=tool["diameter"]/2+f["nut_radial"]
        audit.margin("TOOL_EDGE",label,edge-space,tool["gap"])
        audit.margin("TOOL_CASE",label,point_rect_distance((x,y),body)-rad-space,tool["gap"])
        result.append(dict(number=n,centre=[x,y],offset_max=round(eccentric,6),
                           radial_margin=round(gap,6),support_margin=round(ring,6)))
    panel=bounds(p["size"][2])
    stud=bounds((d["stud_length_mm"],f["stud_length_dev"]))
    stack_min,stack_max=(panel[i]+wt[i]+nut[i] for i in (0,1))
    over=stud[0]-stack_max,stud[1]-stack_min
    audit.margin("STUD_END","Выход за гайку",over[0],d["min_stud_end_mm"])
    audit.margin("THREAD_END","Полная резьба над гайкой",over[0],f["end_chamfer_max"])
    audit.margin("THREAD_START","Начало полной резьбы",panel[0]+wt[0],f["plain_shank_max"])
    audit.margin("SOCKET_DEPTH","Вход шпильки в головку",tool["socket_depth"],stud[1]-panel[0]-wt[0]+tool["gap"])
    audit.margin("TOOL_DEPTH","Место под инструмент",bounds(p["rear_wall"])[0],stack_max+tool["axial_space"])
    screw=bounds((10,f["screw_length_dev"]))
    flange=bounds((d["flange_mm"][2],f["flange_dev"][2]))
    engage=screw[0]-flange[1],screw[1]-flange[0]
    audit.margin("THREAD_M3","Зацепление М3",engage[0],d["min_engagement_mm"])
    audit.margin("BOTTOM_M3","До дна отверстия М3",d["blind_thread_mm"]-f["blind_thread_dev"]-engage[1],f["min_tip_gap"])
    return dict(holes=result,stack_mm=[round(v,5) for v in (stack_min,stack_max)],
                overhang_mm=[round(v,5) for v in over],engagement_mm=[round(v,5) for v in engage])


def audit_mount(d,f,p,audit):
    nominal=check_input(d,f,p)
    for row,value,where in zip(p["size"],d["panel_mm"],("Ширина","Высота","Толщина")):
        audit.match("PANEL_SIZE",where,row[0],value)
    for k,v in zip(("width","height"),d["window_mm"]):
        audit.match("PANEL_WINDOW",k,p["window"][k][0],v)
    for rec,(x,y) in zip(p["holes"],corners(p["centre"],d["stud_pitch_mm"])):
        for k,expected in (("x",x),("y",y),("diameter",d["hole_mm"])):
            audit.match("PANEL_DIM",f"Отверстие {rec['number']}, {k}",rec[k][0],expected)
            audit.margin("PANEL_TOL",f"Отверстие {rec['number']}, {k}",d["panel_tolerance_mm"],rec[k][1])
    for k in ("left","bottom","width","height"):
        audit.margin("PANEL_CUT_TOL",k,d["panel_tolerance_mm"],p["window"][k][1])
    for k,v,t in (("left",p["centre"][0],d["window_mm"][0]),("bottom",p["centre"][1],d["window_mm"][1])):
        audit.match("PANEL_DATUM",k,p["window"][k][0],v-t/2)
    outer=envelope(d,f,p,audit)
    return dict(nominal=nominal,**fasteners(d,f,p,outer,audit))
