"""Visible print geometry in millimetres from the displayed top left (including /Rotate)."""
from collections import Counter
import pymupdf as pdf

MM = 25.4/72


def frame(width, height, binding_top=False):
    x, y = (5,20) if binding_top else (20,5)
    right, bottom = width-5, height-5
    return [("левая рамка", x,y,x,bottom), ("правая рамка", right,y,right,bottom),
            ("верхняя рамка", x,y,right,y), ("нижняя рамка", x,bottom,right,bottom)]


def group_lines(first, electronic):
    """Selected form B, ten quantity columns, 14/19 rows. Never inferred from aspect ratio."""
    rows = 14 if first else 19
    base = 35+rows*8
    top = 165 if first else 190
    yield from frame(297,210,True)
    for x in (11,17,25,95,158,258):
        yield (f"графа СП x={x}",x,20,x,base)
    for x in range(168,258,10):
        yield (f"количество x={x}",x,27,x,base)
    yield ("головка количества",158,27,258,27)
    for i in range(rows+1):
        y = 35+i*8
        yield ("низ головки" if not i else f"строка {i}",5,y,292,y)
    yield ("верх основной надписи",107,top,292,top)
    for x in (107,172):
        yield (f"основная надпись x={x}",x,top,x,205)
    if first:
        yield ("низ обозначения",172,180,292,180)
        yield ("графа наименования",242,180,242,205)
    else:
        yield ("графа листа",282,190,282,205)
    if electronic:
        x = 282 if first else 272
        yield ("графа версии",x,top,x,top+15)
        yield ("заголовок версии",x,top+5,x+10,top+5)


def raster(page, dpi=254):
    return page.get_pixmap(dpi=dpi, colorspace=pdf.csGRAY, alpha=False, annots=False)


def probe(pix, line):
    """Dark centre and adjacent light background. The thresholds are sampling choices."""
    label,x,y,a,b = line
    vertical = x==a
    start, stop, centre = (y,b,x) if vertical else (x,a,y)
    i,j,k = (round(v*10) for v in (start,stop,centre))
    length, across = (pix.height,pix.width) if vertical else (pix.width,pix.height)
    if not (0<=i<j<=length and 12<=k<across-12):
        return 0.,0.
    buf = pix.samples_mv
    def stripe(col):
        if vertical:
            return buf[i*pix.stride+col:j*pix.stride+col:pix.stride]
        return buf[col*pix.stride+i:col*pix.stride+j]
    hit = sum(min(row)<178 for row in zip(*(stripe(k+t) for t in range(-3,4))))
    light = sum(max(row)>=178 for row in zip(*(stripe(k+t) for t in (-12,-8,8,12))))
    return hit/(j-i), light/(j-i)


def missing(pix, lines):
    notes = []
    for line in lines:
        hit, light = probe(pix,line)
        if hit<=.963:
            notes.append(f"{line[0]} — видимая длина {hit:.1%}")
        elif light<.5:
            notes.append(f"{line[0]} — сплошная заливка")
    return notes


def group_check(page, first, electronic):
    if any(abs(v*MM-n)>.5 for v,n in zip((page.rect.width,page.rect.height),(297,210))):
        return ["Для СП формы Б требуется поперечный лист А4"]
    pix = raster(page)
    notes = missing(pix, group_lines(first,electronic))
    for x in range(168,258,10):
        if probe(pix,("",x,21,x,26))[0]>.90:
            notes.append(f"Разделитель x={x} пересекает общую головку количества")
    return notes


def words(page, rect):
    out = Counter()
    for word in page.get_text("words"):
        box = pdf.Rect(word[:4])*page.rotation_matrix
        if (box.tl+box.br)*.5 in rect:
            out[word[4]] += 1
    return out


def normalized(page, width, height):
    pix = raster(page,127)
    raw = pix.samples.translate(bytes(int(v<178) for v in range(256)))
    return [raw[r*pix.stride:r*pix.stride+width].ljust(width,b'\0')
            if r<pix.height else bytes(width) for r in range(height)]


def halves(page, portrait, source=None):
    """Check individual frames even when no original is available."""
    w,h = (297,210) if portrait else (210,297)
    width,height = w*5,h*5
    rows = normalized(page,width if portrait else width*2,height*2 if portrait else height)
    pix = raster(page)
    for side in range(2):
        index = 2*page.number+side
        dx,dy = (0,side*h) if portrait else (side*w,0)
        region = pdf.Rect(dx/MM,dy/MM,(dx+w)/MM,(dy+h)/MM)
        part = b''.join(r[dx*5:dx*5+width] for r in rows[dy*5:dy*5+height])
        text = words(page,region)
        msg = f"А4 №{index+1}"
        if source is not None and index>=len(source):
            if any(part) or text:
                yield f"{msg} — лишнее содержимое в свободной половине"
            continue
        if source is None and side and page.number+1==len(page.parent) and not any(part) and not text:
            continue
        lines = [(name,x+dx,y+dy,a+dx,b+dy) for name,x,y,a,b in frame(w,h,portrait)]
        for err in missing(pix,lines):
            yield f"{msg} — {err}"
        if source is None:
            continue
        ref = source[index]
        if max(abs(ref.rect.width*MM-w),abs(ref.rect.height*MM-h))>.2:
            yield f"{msg} — размер или ориентация оригинала"
            continue
        if not text or words(ref,ref.rect)!=text:
            yield f"{msg} — состав текста или порядок листов"
        original = b''.join(normalized(ref,width,height))
        # Tolerate antialiasing at edges, but compare the locations, not just ink totals.
        if (int.from_bytes(original,"little") ^ int.from_bytes(part,"little")).bit_count() > .0005*len(part):
            yield f"{msg} — изображение или порядок листов"
