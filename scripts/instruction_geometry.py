"""Cross-check measured dimensions against the geometry assumed by the MC exercise."""
from math import hypot, pi

from fitmodel import Audit, EPS, audit_mount
from fitroute import plug_geometry
from shopdata import require


ROUTE=("face","drop","offset","length","radius1","straight1","radius2","straight2","axis1","axis2")
STUDS=("stud1","stud2","stud3","stud4")
SKIPPED="нужны проверенные показания"
POSSIBLE="совместимы по модели"
CONFLICT="проверить совместность"


def common(*ranges):
    low=max(lo for lo,_ in ranges)
    high=min(hi for _,hi in ranges)
    if low>high+EPS:
        return None
    return low,max(low,high)


def leg_limits(straight,radius,exit_plane):
    """z = x + r + end, x is the measured tangent from the gland to first curvature."""
    return tuple(x+r+z for x,r,z in zip(straight,radius,exit_plane))


def contribution(z,straight,radius,exit_plane,maximum):
    """Extrema of x + (pi/2-1)*r at fixed z, subject to x+r = z-end.

    With both coefficients positive, take the extreme feasible sum x+r.
    The weight of r is below one. At fixed sum use as much r as possible
    for the minimum and as little as possible for the maximum.
    """
    (x,X),(r,R),(a,A)=straight,radius,exit_plane
    if maximum:
        total=min(X+R,z-a)
        selected=max(r,total-X)
    else:
        total=max(x+r,z-A)
        selected=min(R,total-x)
    return total-(2-pi/2)*selected


def fit(measurements,planes):
    """Unequal radii are allowed inside tolerance. There is one common straight spine."""
    v=measurements
    upper=v["straight1"],v["radius1"],planes[0]
    lower=v["straight2"],v["radius2"],planes[1]
    z=common(v["axis1"],v["axis2"],leg_limits(*upper),leg_limits(*lower))
    if z is None:
        return dict(axis_mm=None,needed_mm=None,compatible=False)
    span=[hypot(d,max(x,0)) for d,x in zip(v["drop"],v["offset"])]
    # Each extreme is monotone in z. The constraints form a convex polytope.
    # All intermediate total lengths occur between the two extremes.
    length=tuple(span[i]+contribution(z[i],*upper,i)+contribution(z[i],*lower,i) for i in (0,1))
    return dict(axis_mm=z,needed_mm=length,compatible=common(v["length"],length) is not None)


def evaluate(data,codes,values):
    """Report inconsistency, not a proof of fit. A missing observation stays missing."""
    require(set(codes)==set(ROUTE+STUDS),"ИМ. Уточни строки проверки размеров")
    _,_,d,f,p,r,c,_,parts,*_=data
    pending=[codes[k] for k in ROUTE if k not in values]
    route=dict(checked=not pending,pending=pending,rows=[codes[k] for k in ROUTE])
    issues=[]
    outcomes={codes[k]:SKIPPED for k in ROUTE+STUDS}
    if not pending:
        site=dict(p)
        lo,hi=values["face"]
        site["sensor_face"]=[(lo+hi)/2,(hi-lo)/2]
        _,planes=plug_geometry(d,f,site,r,c,parts)
        result=fit(values,planes)
        route.update(result)
        for k in ROUTE:
            outcomes[codes[k]]=POSSIBLE if result["compatible"] else CONFLICT
        if result["axis_mm"] is None:
            issues.append(dict(code="IM_ROUTE_AXIS",at=", ".join(route["rows"]),
                               actual="нет общей глубины по прямым участкам, радиусам и скобам",
                               expected="сверить замеры от общей базы МЧ и положение обеих скоб"))
        elif not result["compatible"]:
            issues.append(dict(code="IM_ROUTE_LENGTH",at=", ".join(route["rows"]),
                               actual="длина не согласуется с трассой",
                               expected="сверить дуги, прямые участки, проекции и длину между вводами"))
    # Use the full permitted panel range at each stud. A single thickness reading
    # does not establish exactly uniform thickness at all four seats.
    allowed=audit_mount(d,f,p,Audit())["overhang_mm"]
    for k in STUDS:
        if k not in values:
            continue
        compatible=common(values[k],allowed) is not None
        outcomes[codes[k]]=POSSIBLE if compatible else CONFLICT
        if not compatible:
            issues.append(dict(code="IM_STUD_STACK",at=codes[k],actual="невозможный выход шпильки",
                               expected="сверить длину шпильки, толщину панели, шайбы и гайки"))
    return issues,dict(route=route,stud_limits_mm=allowed,outcomes=outcomes)
