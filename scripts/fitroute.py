"""Planar U bend between two parallel rear connectors. Dimensions are axial, in mm."""
from itertools import product
from math import cos, hypot, pi, sin, sqrt

from cable_model import grid
from fitmodel import bounds
from shopdata import array, fields, interval, require, scalar, text, tolerance

MOTION="неподвижно, снятие по одному после освобождения обеих скоб"
KEYS={"слева":"справа","справа":"слева","верх":"верх","низ":"низ"}
ROUTE=("cable revision product revision_unit panel revision_panel sensor revision_sensor basis catalog "
       "catalog_revision guide_basis guide_code guide_diameters guide_length guide_width guide_rear guide_front "
       "guide_gap min_guide_pitch max_guide_pitch motion handling_basis handling_radius static_basis "
       "handling_basis_line radius diameter_dev min_gap ends")
END=("reference part opposite compatible face key nets shield length_dev height_dev overlap withdrawal "
     "min_straight access_half_width access_half_height access_extra")
PHASES=("Прокладка","Снятие сверху","Снятие снизу")


def check_route(d,p,r,c,control,parts,audit):
    fields(r,ROUTE,"Прокладка")
    require(c["kind"]=="Кабель" and len(c["segments"])==1 and len(c["ports"])==2,
            "Нужна отдельная двухконцевая кабельная сборка")
    for field,want in (("product",d["designation"]),("revision_unit",d["version"]),("panel",p["code"]),
                       ("revision_panel",p["revision"]),("sensor",p["sensor"]),("revision_sensor",p["sensor_revision"]),
                       ("cable",c["designation"]),("revision",c["revision"]),("catalog",c["catalog"]),
                       ("catalog_revision",c["catalog_revision"])):
        require(r[field]==want,"Несогласованная редакция или обозначение в карте прокладки. "+field)
    require(r["motion"]==MOTION,"Проверь режим движения и обслуживание. Ресурс в движении не рассчитан")
    for field in ("basis","guide_basis","guide_code","handling_basis"):
        text(r[field],field,64)
    require(r["basis"]!=control["basis"],"Укажи самостоятельное основание для подключения")
    for key in ("static_basis","handling_basis_line"):
        require(r[key] in ("ось","внутренняя поверхность"),key+". Не указана база радиуса")
    for key in ("guide_length","guide_width","guide_rear","guide_front","guide_gap","min_guide_pitch",
                "max_guide_pitch","min_gap","handling_radius"):
        scalar(r[key],key,0.01,4000)
    require(r["min_guide_pitch"]<=r["max_guide_pitch"],"Перепутаны пределы шага")
    tolerance(r["radius"],"Радиус по оси")
    interval(r["guide_diameters"],"Диаметр под скобу",0.001)
    stock=parts[c["cable"]["pos"]]["part"]
    require(stock["shielded"],"Этот профиль подключения требует экранированный кабель")
    diameter=stock["diameter"]
    scalar(r["diameter_dev"],"Допуск диаметра",0,diameter*.5)
    dlo,dhi=diameter-r["diameter_dev"],diameter+r["diameter_dev"]
    audit.margin("GUIDE_D_MIN","Обжатие оболочки",dlo,r["guide_diameters"][0])
    audit.margin("GUIDE_D_MAX","Проход оболочки",r["guide_diameters"][1],dhi)
    audit.margin("GUIDE_ENVELOPE","Габарит скобы",min(r["guide_width"],2*r["guide_rear"],2*r["guide_front"]),dhi,True)
    audit.margin("BEND_POSITIVE","Внутренний радиус",bounds(r["radius"])[0],dhi/2,True)
    for code,key,minimum in (("STATIC_RADIUS","static_basis",stock["bend_static"]),
                             ("HANDLING_RADIUS","handling_basis_line",r["handling_radius"])):
        minimum+=dhi/2 if r[key]=="внутренняя поверхность" else 0
        audit.margin(code,"Радиус по оси",bounds(r["radius"])[0],minimum)
    ends=array(r["ends"],"Концы",2)
    for i,rec in enumerate(ends):
        fields(rec,END,f"Конец {i+1}")
        for key in ("reference","part","opposite","compatible"):
            text(rec[key],key,24)
        require(rec["reference"]==("XP1","XS1")[i],"Проверь обозначения разъёмов прибора и датчика")
        ref=rec["opposite"]
        require(ref in c["ports"],"Проверь обозначение конца кабеля "+ref)
        require(ref.startswith(("XS","XP")[i]),"Сверь вилку и розетку для "+ref)
        part=parts[c["ports"][ref]["pos"]]
        sleeve=parts[c["cable"]["shield"][ref]["pos"]]["part"]["diameter"]
        audit.margin("SHIELD_D_MIN",ref,dlo,sleeve[0])
        audit.margin("SHIELD_D_MAX",ref,sleeve[1],dhi)
        body=part["part"]
        audit.match("MATE",ref,rec["compatible"],part["code"])
        # Both views look into the mating face. Top remains up when they meet.
        require(rec["key"] in KEYS,"Сторона ключа")
        pins=grid(rec["face"],ref)
        fields(rec["nets"],pins,"Цепи "+ref)
        for value in rec["nets"].values():
            if value is not None:
                text(value,"Имя цепи",40)
        audit.match("MATE_KEY",ref,rec["key"],KEYS[body["key"]])
        audit.match("MATE_FACE",ref,rec["face"],[row[::-1] for row in body["face"]])
        audit.match("MATE_NET",ref,rec["nets"],control["plugs"][ref]["pins"])
        audit.match("MATE_SCREEN",ref,rec["shield"],control["shield"][ref])
        for key in ("withdrawal","min_straight","access_half_width","access_half_height","access_extra"):
            scalar(rec[key],ref+"."+key,0.001,1000)
        length,height=body["envelope_mm"]
        scalar(rec["length_dev"],ref,0,length/2)
        scalar(rec["height_dev"],ref,0,height/2)
        a,b=tolerance(rec["overlap"],"Перекрытие корпусов",0.001,length)
        audit.margin("MATE_PULL",ref,rec["withdrawal"],b,True)
        audit.margin("MATE_LENGTH",ref,length-rec["length_dev"],b,True)
        audit.margin("MATE_ACCESS",ref,rec["access_half_height"],(height+rec["height_dev"])/2)
        for code,lo,hi in (("ENTRY_D_MIN",dlo,body["entry_mm"][0]),("ENTRY_D_MAX",body["entry_mm"][1],dhi)):
            audit.margin(code,ref,lo,hi)
    require({e["opposite"] for e in ends}==set(c["ports"]),"Повтор одного конца кабеля")
    return dlo,dhi


def plug_geometry(d,f,p,r,c,parts):
    planes=[]
    exits=[]
    for i,end in enumerate(r["ends"]):
        if i==0:
            mating=sum(d[k+"_mm"][2] for k in ("case","plug"))
            variation=sum(f[k+"_dev"][2] for k in ("case","plug"))
            face=mating,variation
        else:
            face=p["sensor_face"]
        planes.append(bounds(face))
        shell=parts[c["ports"][end["opposite"]]["pos"]]["part"]["envelope_mm"][0]
        axial=shell-end["overlap"][0]
        dev=end["length_dev"]+end["overlap"][1]
        exits.append(bounds((face[0]+axial,face[1]+dev)))
    return planes,exits


def geometry(length,span,radius,top,bottom):
    """Two quarter circles, three tangents. No flat copper cut length in this function."""
    spine=(length+top+bottom-span+(4-pi)*radius)/2
    return spine,spine-top-radius,spine-bottom-radius,span-2*radius


def bounds_of(samples):
    return [(min(axis),max(axis)) for axis in zip(*samples)]


def box_distance(first,second):
    return sqrt(sum(max(0,a-d,c-b)**2 for (a,b),(c,d) in zip(first,second)))


def boxes(p,r,phase,planes,exits,spine,dhi):
    """Conservative interval covers for the complete stroke, including all arc interiors.

    X transverse to the channel, down from the installed upper axis, Z into the cabinet.
    The second port may be off-axis. The bend plane rotates with it about the Z axis.
    """
    half=dhi/2
    dx=p["lateral_offset_max"]
    h,H=bounds(p["drop"])
    tilt=h/hypot(h,dx)
    a,b=bounds(r["radius"])
    u,v=spine
    def box(label,x,down,z,expand=0):
        return label,[(-x-expand,x+expand),(down[0]-expand,down[1]+expand),(z[0]-expand,z[1]+expand)]
    yield box("Вертикаль",dx,(a*tilt,H-a),(u,v),half)
    for i,end in enumerate(r["ends"]):
        key=end["opposite"]
        y=(h,H) if i else (0,0)
        reach=end["withdrawal"] if i+1==phase else 0
        yield box(key+" доступ",dx+end["access_half_width"],
                  (y[0]-end["access_half_height"],y[1]+end["access_half_height"]),
                  (planes[i][0]-sum(end["overlap"]),exits[i][1]+reach+end["access_extra"]))
        yield box(key+" прямая",dx,y,(exits[i][0],v-a),half)
        # For each interval of angles, use monotone endpoint limits. Unlike
        # point sampling this also covers a rib crossing between two angles.
        for n in range(12):
            q0,q1=n*pi/24,(n+1)*pi/24
            lo,hi=a*(1-cos(q0))*tilt,b*(1-cos(q1))
            down=(h-hi,H-lo) if i else (lo,hi)
            z=u-b*(1-sin(q0)),v-a*(1-sin(q1))
            yield box(key+" дуга",dx,down,z,half)
    if not phase:
        for i,guide in enumerate(p["guides"],1):
            lo,hi=bounds(guide)
            yield box("Скоба "+str(i),dx+r["guide_width"]/2,(lo-r["guide_length"]/2,hi+r["guide_length"]/2),
                      (u-r["guide_front"],v+r["guide_rear"]))


def check_space(p,r,stage,parts,audit):
    gap=r["min_gap"]
    zmax=max(box[2][1] for _,box in parts)
    width=max(box[0][1] for _,box in parts)
    audit.margin("REAR_WALL",stage,bounds(p["rear_wall"])[0]-zmax,gap)
    audit.margin("TRAY_WIDTH",stage,p["tray_clear_half_width"]-width,gap)
    for k in p["obstacles"]:
        shape=[k[axis] for axis in ("x","down","z")]
        distance,label=min((box_distance(area,shape),name) for name,area in parts)
        audit.margin("OBSTACLE",f"{stage}, {label}, {k['code']}",distance,gap)
    return zmax+gap


def check_guides(p,r,audit):
    a,b=map(bounds,p["guides"])
    h=bounds(p["drop"])[0]
    cos_base=h/hypot(h,p["lateral_offset_max"])
    straight=r["guide_length"]/2+sum(r["radius"])+r["guide_gap"]
    audit.margin("GUIDE_START","Скоба 1 после поворота",a[0],straight)
    audit.margin("GUIDE_END","Скоба 2 до поворота",bounds(p["drop"])[0]-b[1],straight)
    audit.margin("GUIDE_STEP_LOW","Минимальный шаг",b[0]-a[1],max(r["min_guide_pitch"],r["guide_length"]))
    audit.margin("GUIDE_STEP_HIGH","Максимальный шаг",r["max_guide_pitch"],(b[1]-a[0])/cos_base)


def equipment(d,f,p,r,planes,audit):
    """Fixed equipment and access for the socket tool, before attaching the cable."""
    from device import corners
    key="Монтаж прибора"
    # Enclose every permitted case and plug relative to the installed XP1 axis.
    u,v=[(d["case_mm"][j]+f["case_dev"][j])/2+f["case_offset"][j]+f["plug_offset"][j]
         for j in (0,1)]
    w,h=[(d["plug_mm"][j]+f["plug_dev"][j])/2 for j in (0,1)]
    audit.margin("PORT_FRONT",key,d["plug_mm"][2]-f["plug_dev"][2],sum(r["ends"][0]["overlap"]))
    audit.margin("PORT_BOTTOM","Датчик",planes[1][0],sum(r["ends"][1]["overlap"]))
    audit.margin("PORT_H",key,r["ends"][0]["access_half_height"],h)
    audit.margin("PORT_W",key,r["ends"][0]["access_half_width"],w)
    audit.margin("END_DISTANCE","Расстояние между зонами доступа",bounds(p["drop"])[0],
                 max(v,r["ends"][0]["access_half_height"])+r["ends"][1]["access_half_height"]+r["min_gap"])
    case_max=d["case_mm"][2]+f["case_dev"][2]
    shapes=[("Корпус",((-u,u),(-v,v),(0,case_max))),("XP1",((-w,w),(-h,h),(0,planes[0][1])))]
    rad=f["tool"]["diameter"]/2+f["nut_radial"]+f["stud_radial"]
    ax,ay=[rad+v for v in f["plug_offset"]]
    rear=sum(p["size"][2])+d["washer_mm"][2]+f["washer_dev"][2]+d["nut_mm"][1]+f["nut_dev"][1]
    for i,(x,y) in enumerate(corners((0,0),d["stud_pitch_mm"]),1):
        shapes.append((f"Ключ {i}",((x-ax,x+ax),(-y-ay,-y+ay),(0,rear+f["tool"]["axial_space"]))))
    audit.margin("REAR_ASSEMBLY",key,bounds(p["rear_wall"])[0],max(case_max,planes[0][1])+f["min_clearance"])
    for k in p["obstacles"]:
        shape=[k[axis] for axis in ("x","down","z")]
        for label,box in shapes:
            gap=f["tool"]["gap"] if label.startswith("Ключ") else f["min_clearance"]
            audit.margin("BODY_OBSTACLE",f"{label}, {k['code']}",box_distance(box,shape),gap,True)


def audit_route(d,f,p,r,c,control,parts,audit):
    dlo,dhi=check_route(d,p,r,c,control,parts,audit)
    planes,exits=plug_geometry(d,f,p,r,c,parts)
    equipment(d,f,p,r,planes,audit)
    lengths=bounds(c["segments"][0]["length"])
    h,H=bounds(p["drop"])
    span=h,hypot(H,p["lateral_offset_max"])
    check_guides(p,r,audit)
    rad=bounds(r["radius"])
    out=[]
    for phase,title in enumerate(PHASES):
        # The four expressions are affine in L,D,R,Z1,Z2 and the withdrawal.
        # All extremes, including the complete service stroke, are at corners.
        axial=[(a,b+(r["ends"][i]["withdrawal"] if i+1==phase else 0))
               for i,(a,b) in enumerate(exits)]
        extrema=bounds_of(geometry(*row) for row in product(lengths,span,rad,*axial))
        depth,top,bottom,run=extrema
        for i,straight in enumerate((top,bottom)):
            end=r["ends"][i]
            audit.margin("OUTLET",title+", "+end["opposite"],straight[0],end["min_straight"])
        audit.margin("VERTICAL",title,run[0],0,True)
        if not phase:
            lo,hi=p["guide_adjustment"]
            audit.margin("GUIDE_NEAR",title,depth[0],lo)
            audit.margin("GUIDE_FAR",title,hi,depth[1])
        space=list(boxes(p,r,phase,planes,exits,depth,dhi))
        minimum=check_space(p,r,title,space,audit)
        out.append(dict(phase=title,spine_mm=depth,upper_mm=top,lower_mm=bottom,straight_mm=run,
                        min_wall_mm=minimum,boxes=len(space)))
    nominal=geometry(c["segments"][0]["length"][0],p["drop"][0],r["radius"][0],
                     *(sum(pair)/2 for pair in exits))
    return dict(nominal_mm=nominal,phases=out,diameter_mm=[dlo,dhi],exit_planes_mm=exits,
                plug_planes_mm=planes,span_mm=span,route_mm=lengths,stock_mm=c["cable"]["blank"])
