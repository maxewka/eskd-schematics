"""Planar spring-clamp installation. All dimensions in mm unless marked otherwise.

Four tangent quarter-turns connect parallel entries through two open saddles.
The drawing uses chords, the length calculation uses circular arcs. For clearance
tests each subarc is enclosed by a box including its full interval of tolerances.
"""
from itertools import combinations
from math import cos, hypot, pi, sin

from shopdata import require, tolerance


def expand(box, e):
    x, y, a, b = box
    return x-e, y-e, a+e, b+e


def distance(a, b):
    return hypot(max(a[0]-b[2], b[0]-a[2], 0), max(a[1]-b[3], b[1]-a[3], 0))


def gap(a, b):
    return min(distance(x,y) for x in a for y in b)


def edge(box, plate):
    w, h = plate["size"]
    x, y, a, b = box
    return min(x,y,w-a,h-b)-plate["edge_dev"]


def box_for_block(obj, term):
    x, y = obj["mouth"]
    start = x-term["width"] if obj["rotation"]==0 else x
    extent = len(obj["pins"])*term["pitch"]/2
    return start, y-extent, start+term["width"], y+extent


def side(turn):
    return -1 if turn=="вверх" else 1


def trace(left, right, x, level, r, sign, steps=20):
    """Contact face to contact face. Level is the Y ordinate of the parallel run."""
    (a,b), (c,d), (l,h) = left, right, x
    points = [(a,b)]
    for i in range(4):
        for j in range(steps+1):
            t = pi*j/(2*steps)
            u, v = r*(1-sin(t)), r*(1-cos(t))
            points.append(((l-u,b+sign*v), (l+v,level-sign*u),
                           (h-u,level-sign*v), (h+v,d+sign*u))[i])
    return [*points,(c,d)]


def cover(left, right, x, levels, radii, sign, dev, forming):
    """Conservative boxes for straight segments and monotonic subarcs.

    At fixed angle each coordinate is exactly one increasing datum plus a signed
    multiple of that arc's radius. Both datum bounds and both radius bounds suffice
    for each coordinate separately. We deliberately discard correlations here.
    """
    alternatives = []
    for k, s in enumerate((-1,1)):
        for radius in radii:
            alternatives.append(trace(tuple(v+s*dev for v in left), tuple(v+s*dev for v in right),
                                      tuple(v+s*forming for v in x), levels[k], radius, sign))
    points = list(zip(*alternatives))
    boxes = []
    for first, last in zip(points,points[1:]):
        xs, ys = zip(*(first+last))
        boxes.append((min(xs),min(ys),max(xs),max(ys)))
    return boxes


def offset_range(cut, span, mouth_dev, insert, radius):
    """Common half rise H. Opposite mouths can drift independently by ±mouth_dev."""
    k = 8-2*pi
    h0 = (cut[0]-span-2*mouth_dev-2*insert[1]+k*radius[0])/2
    h1 = (cut[1]-span+2*mouth_dev-2*insert[0]+k*radius[1])/2
    return h0-mouth_dev, h1+mouth_dev


def length_window(offset, span, mouth_dev, insert, radius):
    """Invert only the rise condition. Clearance and support require separate checks."""
    k = 8-2*pi
    return (2*offset[0]+span+4*mouth_dev+2*insert[1]-k*radius[0],
            2*offset[1]+span-4*mouth_dev+2*insert[0]-k*radius[1])


def hardware(panel, audit):
    d, m, t = panel.job, panel.base, panel.terminal
    plate, g, dev = m["plate"], m["guide"], m["block_dev"]
    x,y,a,b = plate["boss"]
    objects = {"Упор": expand((x,y,x+a,y+b),plate["boss_dev"])}
    for block in panel.blocks:
        objects[block["ref"]] = expand(box_for_block(block,t),dev)
    for code, slot in panel.slots.items():
        w,l,y = g["saddle_width"]/2, g["length"]/2, slot["y"]
        for i,x in enumerate(slot["x"]):
            objects[code+str(i+1)] = expand((x-w,y-l,x+w,y+l),g["axis_dev"])
    for label, rect in objects.items():
        audit.margin("PART_EDGE",label,edge(rect,plate),d["edge_min"])
    for a,b in combinations(objects,2):
        audit.margin("PART_GAP",a+" / "+b,distance(objects[a],objects[b]),d["spacing_min"])

    tool = d["tool"]
    audit.match("TOOL", "Кнопка зажима", tool["key"], t["tool_key"])
    audit.margin("ACCESS_Z","Над кнопками",plate["free_height"],tool["free_height"])
    r = tool["diameter"]/2
    access = {}
    for block in panel.blocks:
        ref = block["ref"]
        sign = -1 if block["rotation"]==0 else 1
        for pin in block["pins"]:
            contact = f"{ref}:{pin}"
            x,y = panel.pins[contact]
            x += sign*t["button_depth"]
            box = expand((x,y,x,y),dev)
            access[contact] = box
            audit.margin("TOOL_EDGE",contact,edge(box,plate)-r,d["edge_min"])
            free = min(distance(box,v) for k,v in objects.items() if k!=ref)-r
            audit.margin("TOOL_GAP",contact,free,d["spacing_min"])
    a,b = min(combinations(access,2),key=lambda p:distance(access[p[0]],access[p[1]]))
    audit.margin("BUTTON",a+" / "+b,distance(access[a],access[b])-r-t["button_diameter"]/2,
                 d["spacing_min"])
    return objects, access


def capacity(panel, part, mark, audit):
    t, d, g = panel.terminal, panel.job, panel.base["guide"]
    thick = tolerance(part["od"], "Диаметр")
    clean = tolerance(d["strip"], "Зачистка")
    depth = tolerance(t["depth"], "Ввод")
    audit.margin("SECTION_MIN",mark,part["section"],t["section"][0],unit="мм²")
    audit.margin("SECTION_MAX",mark,t["section"][1],part["section"],unit="мм²")
    audit.margin("ENTRY_OD",mark,t["od_max"],thick[1])
    audit.margin("STRIP_MIN",mark,clean[0],t["strip"][0])
    audit.margin("STRIP_MAX",mark,t["strip"][1],clean[1])
    audit.margin("SEAT_MIN",mark,depth[0]-clean[1],t["seat"][0])
    audit.margin("SEAT_MAX",mark,t["seat"][1],depth[1]-clean[0])
    audit.margin("BEND",mark,tolerance(d["bend_axis"],"Радиус")[0],part["axis_radius_min"])
    audit.margin("SNAP_MIN",mark,thick[0],g["accepted_od"][0])
    audit.margin("SNAP_MAX",mark,g["accepted_od"][1],thick[1])
    half = tolerance(g["opening"],"Просвет")[0]/2
    audit.margin("GUIDE_GAP",mark,half,thick[1]/2+g["axis_dev"]+d["forming_dev"],strict=True)
    return thick[1]/2


def route(panel, w, audit):
    d, m, t = panel.job, panel.base, panel.terminal
    mark, slot = w["mark"], panel.slots[w["slot"]]
    lc, rc = panel.pins[w["a"]], panel.pins[w["b"]]
    require(lc[1]==rc[1], "Провод "+mark+". Этот вид рассчитан на ввод и выход на одном уровне")
    span, sign = rc[0]-lc[0], side(slot["turn"])
    turn = slot["x"]
    dev, f = m["block_dev"], d["forming_dev"]
    radius, depth = tolerance(d["bend_axis"],"Радиус"), tolerance(t["depth"],"Ввод")
    cut, offset = tolerance(d["cut"],"Раскрой"), tolerance(d["offset"],"Смещение")
    lo, hi = offset_range(cut,span,dev,depth,radius)
    allowed = length_window(offset,span,dev,depth,radius)
    nominal = (d["cut"][0]-2*t["depth"][0]-span+(8-2*pi)*d["bend_axis"][0])/2
    level = lc[1]+sign*nominal
    levels = sorted((lc[1]+sign*lo,lc[1]+sign*hi))
    audit.margin("REACH",mark,lo,offset[0])
    audit.margin("EXCESS",mark,offset[1],hi)
    audit.margin("INLET",w["a"],turn[0]-lc[0]-f-dev-radius[1],t["straight_min"])
    audit.margin("INLET",w["b"],rc[0]-turn[1]-f-dev-radius[1],t["straight_min"])
    audit.margin("CENTRE",mark,turn[1]-turn[0]-2*f,2*radius[1],strict=True)
    g = m["guide"]
    to_guide = sign*(slot["y"]-lc[1])
    thickness = capacity(panel,panel.parts[w["pos"]],mark,audit)
    lead = dev+g["axis_dev"]+g["length"]/2+thickness
    audit.margin("GUIDE_ENTRY",mark,to_guide-lead,radius[1],strict=True)
    audit.margin("GUIDE_EXIT",mark,lo-to_guide-lead,radius[1],strict=True)
    audit.margin("LEG",mark,lo,2*radius[1],strict=True)
    extent = cover(lc,rc,turn,levels,radius,sign,dev,f)
    info = dict(**w,net=panel.links[mark]["net"],part=panel.links[mark]["part"],span=span,
                outside=d["cut"][0]-2*t["depth"][0],rise=nominal,rise_bounds=(lo,hi),
                cut_for_offset=allowed,level=level,level_bounds=levels)
    return info, trace(lc,rc,turn,level,d["bend_axis"][0],sign), extent, thickness


def audit_layout(panel, audit):
    """Check all four routes, including obstacles of other wires and idle buttons."""
    objects, access = hardware(panel,audit)
    d, plate = panel.job, panel.base["plate"]
    spacing = d["spacing_min"]
    tracks, paths, info = {}, {}, []
    for wire in sorted(d["wires"],key=lambda w:int(w["mark"])):
        mark = wire["mark"]
        row, paths[mark], covers, radius = route(panel,wire,audit)
        info.append(row)
        tracks[mark] = covers,radius
        audit.margin("WIRE_EDGE",mark,min(edge(box,plate) for box in covers)-radius,d["edge_min"])
        for name, obj in objects.items():
            if name in (wire["slot"]+"1",wire["slot"]+"2"):
                # Own saddles are checked for throat clearance and full tangent length instead.
                continue
            start = 1 if name==panel.blocks[0]["ref"] else 0
            end = -1 if name==panel.blocks[1]["ref"] else None
            audit.margin("WIRE_PART",mark+" / "+name,gap(covers[start:end],[obj])-radius,spacing)
        for ref, box in access.items():
            free = gap(covers,[box])-radius-d["tool"]["diameter"]/2
            audit.margin("WIRE_TOOL",mark+" / "+ref,free,spacing)
    for a,b in combinations(tracks,2):
        first, r = tracks[a]
        other, s = tracks[b]
        audit.margin("WIRE_PAIR",a+" / "+b,gap(first,other)-r-s,spacing)
    return info, paths
