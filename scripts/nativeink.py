"""Find visible strokes intruding into the wires of a KiCad schematic PDF."""
from collections import defaultdict
from math import hypot

MM = 25.4 / 72
# The centre-line tolerance is a property of the export comparison, not a GOST clearance.
ROUND_MM = 3
END_MM = 1.15


def _distance(a,b,p):
    x,y = b[0]-a[0], b[1]-a[1]
    if not (x or y):
        return hypot(p[0]-a[0],p[1]-a[1])
    t = min(1,max(0,((p[0]-a[0])*x+(p[1]-a[1])*y)/(x*x+y*y)))
    return hypot(a[0]+t*x-p[0],a[1]+t*y-p[1])


def _touch(a,b,c,d,limit):
    """Distance of two closed segments, including crossings between endpoints."""
    def side(u,v,w):
        return (w[0]-u[0])*(v[1]-u[1]) - (v[0]-u[0])*(w[1]-u[1])
    if side(a,b,c)*side(a,b,d) < 0 and side(c,d,a)*side(c,d,b) < 0:
        return True
    return min(_distance(a,b,c),_distance(a,b,d),_distance(c,d,a),_distance(c,d,b)) <= limit


def inspect(page, edges):
    """Match the PDF line art to actual snapped wires, independently of searchable text."""
    expected = {tuple(sorted((tuple(round(x,ROUND_MM) for x in a),tuple(round(x,ROUND_MM) for x in b))))
                for a,b in edges}
    # Inkscape rounds to 1/256 pt in PDF. Match unrounded coordinates
    # within 0.001 mm, and only when a single expected segment qualifies.
    starts = defaultdict(list)
    for edge in expected:
        starts[tuple(round(v*100) for v in edge[0])].append(edge)
    found, extra = {}, []
    for path in page.get_drawings():
        if path["type"] not in ("s","fs") or path.get("stroke_opacity", 1) <= 0:
            continue
        width = path["width"]*MM
        for line in path["items"]:
            if line[0] != "l":
                continue
            c,d = (tuple(v*MM for v in x) for x in line[1:3])
            if abs(c[0]-d[0]) < .002:
                c,d = sorted((c,d), key=lambda pt: pt[1])
            else:
                c,d = sorted((c,d))
            x,y = (round(v*100) for v in c)
            matches = [edge for i in (x-1,x,x+1) for j in (y-1,y,y+1)
                       for edge in starts.get((i,j), ())
                       if all(abs(a-b)<=.001 for a,b in zip(c+d,edge[0]+edge[1]))]
            if len(matches)==1:
                found[matches[0]] = width
            elif c!=d:
                extra.append((c,d,width))

    # Bin by coordinate to avoid comparing all PDF primitives with every wire.
    bins = {0:defaultdict(list), 1:defaultdict(list)}
    long_lines = []
    for c,d,width in extra:
        if width>5 or max(abs(c[k]-d[k]) for k in (0,1))>25:
            long_lines.append((c,d,width))
            continue
        for k in (0,1):
            lo,hi = sorted((c[k],d[k]))
            for i in range(int(lo-width/2)-1,int(hi+width/2)+2):
                bins[k][i].append((c,d,width))
    clashes = []
    for (a,b),weight in sorted(found.items()):
        k = 0 if a[0]==b[0] else 1
        # Do not count junctions or the strokes of the symbol at a contact.
        j = 1-k
        if b[j]-a[j] <= 2*END_MM:
            continue
        p,q = list(a),list(b)
        p[j] += END_MM
        q[j] -= END_MM
        hits = 0
        for c,d,width in bins[k].get(int(a[k]),[])+long_lines:
            gap = (weight+width)/2
            if max(c[j],d[j])+gap < p[j] or min(c[j],d[j])-gap > q[j]:
                continue
            if _touch(p,q,c,d,gap):
                if not hits:
                    first = [list(c),list(d)]
                hits += 1
        if hits:
            clashes.append(dict(wire_mm=[list(a),list(b)], stroke_mm=first, strokes=hits))
    return dict(expected=len(expected), found=len(found), conflicts=clashes,
                missing=[[list(a),list(b)] for a,b in sorted(expected-found.keys())],
                ignored_at_ends_mm=END_MM)
