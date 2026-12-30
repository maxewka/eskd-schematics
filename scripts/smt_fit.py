"""Перекрытие прямоугольных контактов чипа до пайки. ГОСТ Р МЭК 61191-2-2017."""
import argparse
from decimal import Decimal as D, InvalidOperation
import json
from pathlib import Path
import sys

import printed
from shopdata import array, digest, fields, load, require, text

STANDARD = "ГОСТ Р МЭК 61191-2-2017"
SCOPE = ("Установка небольшого двухвыводного чипа с прямоугольными торцевыми контактами. "
         "Рассмотрены параллельные площадки, поперечный и продольный сдвиг без поворота. "
         "Условия применения приложения А проверь по п. 6.3. "
         "Расчёт не подтверждает качество пайки или пригодность изделия.")
SOURCES = ("SM-Alignment","SM-AnnexGate","SM-AUse","SM-AClear","SM-AWidth","SM-ALength","SM-Chip","SM-Skew")
KEYS = ("ref side profile source process_control pads_exposed body_length_mm contact_length_mm "
        "contact_width_mm pitch_mm pad_length_mm pad_width_mm shift_x_mm shift_y_mm "
        "error_x_mm error_y_mm clearance_min_mm clearance_worst_mm")
GATE = {"insufficient":"нужна проверка по приложению А",
        "adequate":"достаточность контроля заявлена, сравнение справочное",
        "unknown":"применимость приложения А требует уточнения"}


def dimension(value, key):
    """Fixed decimal lengths. Half units are retained in centre differences."""
    require(type(value) in (float,int) and -1000<=value<=1000,key+". Проверь размер в мм")
    n = D(str(value))
    require(n.as_tuple().exponent>=-6,key+". Для этой проверки допустимо до шести знаков после запятой")
    if key.startswith("shift_"):
        return n
    if key.startswith("error_") or key=="clearance_worst_mm":
        require(n>=0,key+". Укажи неотрицательное значение")
    else:
        require(n>0,key+". Укажи положительное значение")
    return n


def intersection(a,b,offset):
    """Length of the intersection of two intervals given lengths and centre offset."""
    return max(D(0),min(a,b,(a+b)/2-abs(offset)))


def copper(board,wanted):
    """Local geometry stays unchanged when the entire footprint is mirrored or rotated."""
    from inventory import parse, children, props, field

    def one(node,key):
        match = children(node,key)
        require(len(match)==1,"Проверь единственное поле "+key)
        return match[0][1:]

    def coord(v):
        try:
            n=D(v)
            require(n.is_finite() and abs(n)<=100000 and n.as_tuple().exponent>=-9,
                    "Проверь координату, угол или размер KiCad")
            return n
        except (InvalidOperation,TypeError):
            raise ValueError("Проверь геометрию в файле KiCad") from None

    def at(obj):
        row=one(obj,"at")
        require(len(row) in (2,3),"Проверь положение и угол KiCad")
        return tuple(coord(v) for v in (row if len(row)==3 else [*row,"0"]))

    source=digest(board)
    root=parse(board,"kicad_pcb",net_codes=True)
    require(source==digest(board),"Плата изменилась во время чтения")
    revision,=one(["title_block",*one(root,"title_block")],"rev")
    for setup in children(root,"setup"):
        limits=children(setup,"pad_to_mask_clearance")
        require(len(limits)<=1 and all(len(r)==2 and coord(r[1])>=0 for r in limits),
                "Проверь глобальный отступ паяльной маски KiCad")
    result={}
    for fp in children(root,"footprint"):
        metadata=props(fp,checked={"reference","assembly"})
        ref=metadata.get("reference")
        if ref not in wanted:
            continue
        require(ref not in result,ref+". Дубль позиции")
        layer,=one(fp,"layer")
        flags={v for a in children(fp,"attr") for v in a[1:] if isinstance(v,str)}
        require(layer in {"F.Cu","B.Cu"} and "smd" in flags and
                not flags.intersection({"dnp","board_only"}) and field(fp,"dnp","no")=="no" and
                metadata.get("assembly","SMD").upper() not in ("DNP","DNI","THT","THR"),
                ref+". Выбери устанавливаемый чип поверхностного монтажа")
        angle=at(fp)[2]
        pads=children(fp,"pad")
        require(len(pads)==2 and {p[1] for p in pads}=={"1","2"},
                ref+". Нужны две площадки с номерами 1 и 2")
        metrics=[]
        for p in sorted(pads,key=lambda p:p[1]):
            require(p[2:4]==["smd","rect"] and layer in one(p,"layers") and
                    not any(children(p,k) for k in ("drill","rect_delta","offset","primitives")),
                    ref+". Поддерживаются только прямоугольные площадки smd на выбранной стороне")
            margins=[children(node,"solder_mask_margin") for node in (fp,p)]
            require(layer[0]+".Mask" in one(p,"layers") and
                    all(len(rows)<=1 and all(len(r)==2 and coord(r[1])>=0 for r in rows)
                        for rows in margins),ref+". Проверь фактическое раскрытие маски на площадке")
            x,y,a=at(p)
            w,h=map(coord,one(p,"size"))
            require(min(w,h)>0 and (a-angle)%90==0,ref+". Проверь габариты и параллельность площадок")
            if (a-angle)%180:
                w,h=h,w
            metrics.append((x,y,w,h))
        (x1,y1,w1,h1),(x2,y2,w2,h2)=metrics
        require((w1,h1)==(w2,h2) and ((x1==x2) != (y1==y2)),
                ref+". Нужны соосные одинаковые площадки")
        length,width=(w1,h1) if y1==y2 else (h1,w1)
        result[ref]=dict(side=layer[0],pitch_mm=abs(x1-x2)+abs(y1-y2),
                         pad_length_mm=length,pad_width_mm=width)
    require(result.keys()==wanted,"Не найдены позиции "+", ".join(sorted(wanted-result.keys())))
    return revision,source,result


def compare(part):
    ref=part["ref"]
    text(part["source"],ref+". Основание размеров и смещения",240)
    require(part["profile"]=="two-end-rect",ref+". Только два прямоугольных торцевых контакта")
    require(part["side"] in ("F","B"),ref+". Укажи сторону платы")
    gate=part["process_control"]
    require(isinstance(gate,str) and gate in GATE,ref+". Укажи состояние контроля процесса")
    require(type(part["pads_exposed"]) is bool,ref+". Подтверди открытые прямоугольники площадок")
    v={k:dimension(x,k) for k,x in part.items()
       if k.endswith("_mm") and not (k=="clearance_worst_mm" and x is None)}
    body,terminal,w=v["body_length_mm"],v["contact_length_mm"],v["contact_width_mm"]
    pitch,length,p=v["pitch_mm"],v["pad_length_mm"],v["pad_width_mm"]
    require(body>2*terminal and pitch>length,ref+". Торцы и площадки должны быть разделены")
    dx,dy,tx,ty=(v[k+"_mm"] for k in ("shift_x","shift_y","error_x","error_y"))
    gap=v.get("clearance_worst_mm")
    minimum=v["clearance_min_mm"]
    worst_y=abs(dy)+ty
    width=intersection(p,w,worst_y)
    limit=min(p,D(".75")*w)
    ends=[]
    for pin,sign in (("1",-1),("2",1)):
        nominal=dx+sign*(body-terminal-pitch)/2
        worst_x=abs(nominal)+tx
        along=intersection(terminal,length,worst_x)
        # Compare by cross multiplication. A rounded 2/3 must never affect the outcome.
        ends.append(dict(pin=pin,centre_offset_mm=float(nominal),worst_abs_offset_mm=float(worst_x),
                         width_mm=float(width),length_mm=float(along),width_ok=width>=limit,
                         length_ok=3*along>=2*terminal,width_fraction=float(width/w),
                         length_fraction=float(along/terminal)))
    matches=all(item["width_ok"] and item["length_ok"] for item in ends)
    clear=None if gap is None else gap>=minimum
    issues=[]
    if gate!="insufficient":
        issues.append(GATE[gate])
    if not part["pads_exposed"]:
        issues.append("Не подтверждена открытая для монтажа площадь. Проверь маску и реальный размер.")
    if clear is None:
        issues.append("Не задан наихудший зазор до соседних проводников и металлизированных элементов.")
    elif not clear:
        issues.append("Зазор меньше проектного минимума.")
    if not matches:
        issues.append("Не достигается перекрытие по приложению А во всём заданном диапазоне смещений.")
    status="within" if not issues else "review"
    if clear is False or (not matches and part["pads_exposed"] and gate=="insufficient"):
        status="outside"
    return dict(ref=ref,side=part["side"],source=part["source"],gate=gate,status=status,issues=issues,
                min_width_mm=float(limit),min_length_mm=float(2*terminal/3),width_rule="SM-AWidth",
                length_rule="SM-ALength",clearance_ok=clear,ends=ends)


def audit(job,board=None):
    fields(job,"designation board_revision parts","Исходные данные")
    text(job["designation"],"Обозначение")
    text(job["board_revision"],"Ревизия платы")
    parts={}
    for p in array(job["parts"],"Чипы",1,5000):
        fields(p,KEYS,"Позиция")
        ref=text(p["ref"],"Позиция",42)
        require(ref not in parts,ref+". Позиция повторяется")
        parts[ref]=p
    results=[compare(p) for p in parts.values()]
    sha=None
    if board is not None:
        rev,sha,geometry=copper(board,set(parts))
        require(job["board_revision"]==rev,"Файл платы другой ревизии")
        for ref,measure in geometry.items():
            for name,value in measure.items():
                supplied=parts[ref][name]
                if name!="side":
                    supplied=D(str(supplied))
                require(supplied==value,ref+". Плата расходится с заданием в поле "+name)
    cards=printed.database()
    source={}
    for key in SOURCES:
        card=cards[key]
        require(card["standard"]==STANDARD,"Сверь источник "+key)
        source[key]={k:card[k] for k in ("clause","print_pages","source","kind")}
    return dict(standard=STANDARD,scope=SCOPE,designation=job["designation"],
                revision=job["board_revision"],board_sha256=sha,parts=results,sources=source)


def lines(data):
    yield f"{STANDARD} · {data['designation']} · {data['revision']}"
    yield SCOPE
    yield ("Выбранные площадки сверены с файлом платы." if data["board_sha256"]
           else "Геометрия введена вручную, файл платы не проверялся.")
    for item in data["parts"]:
        yield f"{item['ref']} · {item['side']} · "+dict(
            within="В пределах проверки",review="Проверить",outside="Расхождение")[item["status"]]
        for end in item["ends"]:
            yield ("  "+end["pin"]+f" · ширина {end['width_mm']:g} мм, длина {end['length_mm']:g} мм"+
                   (" · проверь А.3.1" if not end["width_ok"] else "")+
                   (" · проверь А.3.2" if not end["length_ok"] else ""))
        for issue in item["issues"]:
            yield "  "+issue


def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("task",type=Path)
    cli.add_argument("--board",type=Path,help="Необязательная сверка площадок в KiCad")
    cli.add_argument("--json",action="store_true")
    args=cli.parse_args(argv)
    try:
        data=audit(load(args.task),args.board)
        print(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)
              if args.json else "\n".join(lines(data)))
    except (OSError,ValueError,TypeError,KeyError,IndexError,ArithmeticError) as err:
        cli.error(str(err))
    return int(any(p["status"]!="within" for p in data["parts"]))


if __name__=="__main__":
    sys.exit(main())
