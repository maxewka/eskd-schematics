"""Проверки участков внутреннего жгута по отдельным пунктам ГОСТ 23586-96."""
import argparse
from collections import Counter
import csv
from decimal import Decimal
import json
from pathlib import Path
import sys

import printed
from shopdata import array, fields, integer, load, require, scalar, text

STANDARD = "ГОСТ 23586-96"
SCOPE = ("Внутренний монтаж аппаратуры. Сверены только заданные участки и параметры. "
         "Приложение Б даёт оценку. Подтверди применимость, размеры в КД, "
         "ограничения проводов и фактическую укладку.")
# For each row: largest included finished diameter in mm (None means no upper
# bound), lower pitch, upper pitch, lower bound included. All upper pitches
# are inclusive. There is NO row in table 4 for (20, 25] in the reviewed copy.
RANGES = {
    1: ((10,15,20,True),(30,20,30,False),(None,30,40,False)),
    2: ((5,5,10,True),(8,10,12,False),(10,12,18,False),(None,25,30,True)),
    3: ((10,None,200,False),(30,None,250,False),(None,None,300,False)),
    4: ((5,30,50,True),(10,50,80,False),(15,80,100,False),(20,100,150,False),
        (25,None,None,False),(None,150,200,False)),
}
TABLE = {1:"Loom-PitchLarge",2:"Loom-PitchSmall",3:"Loom-Clamp",4:"Loom-Glue"}
D = Decimal


def row(table, diameter):
    require(table in RANGES and diameter > 0, "Проверь таблицу и наружный диаметр")
    for d, low, high, include in RANGES[table]:
        if d is None or diameter <= d:
            if high is None:
                return None
            return dict(min_mm=low,max_mm=high,include_min=include)


def inside(bound, value):
    low=bound["min_mm"]
    return (value <= bound["max_mm"] and
            (low is None or value > low or (bound["include_min"] and value == low)))


def number(value, where, zero=False):
    scalar(value,where,0 if zero else .000001,100000)
    n=D(str(value))
    require(n.as_tuple().exponent >= -6, where+". В профиле до шести десятичных знаков")
    return n


def flag(value, where):
    require(type(value) is bool, where+". Требуется true или false")
    return value


def choice(value, options, where):
    require(isinstance(value, str) and value in options, where+". Варианты " + ", ".join(options))
    return value


def inventory(source):
    """Reuse the checked wire paths and outside diameters, never bare core areas."""
    import cable_model
    _, stamp, data, control, parts, schedule = cable_model.object_input(source)
    require(data["kind"] == "Жгут", "Выбранный профиль относится к внутреннему жгуту")
    observed=cable_model.audit(data,control,parts,schedule)
    require(not observed["issues"], "Сначала разбери расхождения исходного жгута, включая Э4 и состав")
    by_edge = {tuple(sorted((s["a"],s["b"]))):Counter() for s in data["segments"]}
    for shaft in observed["cuts"]:
        wire=parts[shaft["pos"]]["part"]
        path=shaft["route"]["points"]
        for a,b in zip(path,path[1:]):
            by_edge[tuple(sorted((a,b)))][wire["section"],wire["diameter"]]+=1
    return data, stamp, by_edge


def parse_wires(groups):
    result=Counter()
    for wire in array(groups,"Провода участка",1,1000):
        fields(wire,"count section_mm2 outside_mm","Группа проводов")
        area=number(wire["section_mm2"],"Сечение")
        width=number(wire["outside_mm"],"Диаметр изолированного провода")
        result[area,width]+=integer(wire["count"],"Количество",1,10000)
    require(sum(result.values()) <= 10000, "В этом профиле не более 10000 проводов в одном сечении")
    return result


def estimate(wires):
    """Recommended formula Б.1. Preserve an interval without using it to pick a row."""
    count=sum(wires.values())
    mean=sum(v*w for (_,w),v in wires.items())/count
    base=D(count).sqrt()*mean
    return dict(count=count,mean_wire_mm=float(mean),min_mm=float(D("1.2")*base),
                max_mm=float(D("1.3")*base),source="Loom-Formula")


def check_binding(op, diameter, areas, add):
    # This profile covers the lacing in fig. 6, not a zip tie or a mounting clamp.
    fields(op,"straight_mm curve_mm","Вязка по рисунку 6")
    straight=number(op["straight_mm"],"Шаг вязки на прямом участке")
    curve=number(op["curve_mm"],"Шаг на криволинейном участке") if op["curve_mm"] is not None else None
    if min(areas)<D("0.35")<=max(areas):
        add(None,"Loom-Pitch","Сечения относятся к разным таблицам. Согласуй выбор до проверки шага.")
    else:
        tab=1 if min(areas)>=D("0.35") else 2
        limits=row(tab,diameter)
        add(inside(limits,straight),TABLE[tab],"Шаг вязки по рисунку 6 на прямой.",
            pitch_mm=float(straight),**limits)
    if curve is not None:
        low,high=straight*D("0.5"),straight*D("0.7")
        add(low<=curve<=high,"Loom-Pitch","Уменьшение шага на криволинейном участке на 30–50 %.",
            min_mm=float(low),max_mm=float(high),pitch_mm=float(curve))


def check_mount(op, diameter, add):
    method=choice(op.get("method") if isinstance(op,dict) else None, ("clamp","glue"),"Крепление")
    extra="metal protection overhang_mm" if method=="clamp" else "groove auxiliary seam_mm"
    fields(op,"method intervals_mm "+extra,"Крепление прямого участка")
    gaps=[number(x,"Интервал крепления") for x in array(op["intervals_mm"],"Интервалы",1,256)]
    table=3 if method=="clamp" else 4
    limits=row(table,diameter)
    if limits is None:
        add(None,TABLE[table],"Для диаметра свыше 20 до 25 мм включительно в проверенной таблице нет строки.")
    else:
        bad=[i for i,v in enumerate(gaps,1) if not inside(limits,v)]
        add(not bad,TABLE[table],"Расстояния между креплениями прямого участка.",
            offending=bad,intervals_mm=[float(v) for v in gaps],**limits)
    if method=="clamp":
        metal=flag(op["metal"],"Материал крепления")
        protection=choice(op["protection"],("none","tube","liner"),"Защита")
        extra=op["overhang_mm"]
        if protection=="liner":
            width=number(extra,"Выступ изоляции",True)
            if metal:
                add(1<=width<=3,"Loom-Metal","Выступ изоляции за край металлической скобы или хомута.",
                    min_mm=1,max_mm=3,measured_mm=float(width))
        else:
            require(extra is None,"Выступ изоляции в этом профиле задают только для обёрнутого жгута")
            if metal:
                add(protection=="tube","Loom-Metal","На металле нужна электроизоляционная трубка либо обёртка жгута.")
    else:
        width=number(op["seam_mm"],"Ширина склеивающего шва")
        low=D("1.4")*diameter
        add(width>=low,"Loom-Seam","Ширина склеивающего шва не менее 1,4 диаметра.",
            min_mm=float(low),measured_mm=float(width))
        groove=flag(op["groove"],"Укладка в паз блока")
        auxiliary=flag(op["auxiliary"],"Дополнительная фиксация")
        if diameter>=10 and not groove:
            add(auxiliary,"Loom-Double","Для приклейки жгута от 10 мм вне паза проверь крепление через отверстия.")


def check_bend(op, shape, size, areas, add):
    fields(op,"inner_mm at_installation tied_here protection","Изгиб")
    radius=number(op["inner_mm"],"Внутренний радиус")
    install=flag(op["at_installation"],"Изгиб при укладке")
    tied=flag(op["tied_here"],"Вязка на изгибе")
    cover=choice(op["protection"],("none","tube","tape"),"Защита изгиба")
    source="Loom-Round" if shape=="round" else "Loom-Flat"
    if size<=20:
        add(radius>=3*size,source,"Внутренний радиус изгиба с учётом формы сечения.",
            min_mm=float(3*size),measured_mm=float(radius))
    elif shape=="round" and install and min(areas)<=D("0.2"):
        add(False,"Loom-Prohibit","Жгут свыше 20 мм с проводом до 0,2 мм² нельзя изгибать при укладке.")
    else:
        add(None,source,"Размер больше 20 мм. Правило тройного размера на него здесь не распространяется.")
    if install:
        add(not tied,"Loom-NoBind","На месте будущего изгиба при укладке вязку не выполняют.")
        add(cover!="none","Loom-NoBind","Предусмотри трубку либо вариант обмотки по п. 9.1.")
        if cover=="tape":
            add(None,"Loom-BendTape","Вручную сверь два слоя, направление липкой стороны и удаление временных элементов.")


def check_moving(op, shape, bend, add):
    fields(op,"motion fixed_start fixed_end start_mm end_mm","Подвижный переход")
    motion=choice(op["motion"], ("twist","flex"), "Движение перехода")
    add(motion==("twist" if shape=="round" else "flex"),"Loom-Transition",
        "Проверь работу круглого перехода на кручение или плоского на изгиб.")
    if shape=="flat" and bend is None:
        add(None,"Loom-Transition","Для плоского перехода дополнительно нужен радиус изгиба.")
    fixed=[flag(op[k],"Концы перехода") for k in ("fixed_start","fixed_end")]
    edges=[number(op[k],"Выступ защиты на подвижном участке",True) for k in ("start_mm","end_mm")]
    add(all(fixed),"Loom-Travel","Крепление обоих концов подвижного участка.")
    add(min(edges)>=10,"Loom-Travel","Выступ защиты подвижной части с каждой стороны.",
        min_mm=10,measured_mm=float(min(edges)))


def segment(item, pair, wires):
    shape=choice(item["shape"],("round","flat"),"Форма жгута")
    size=number(item["diameter_mm" if shape=="round" else "thickness_mm"],"Размер сечения")
    areas={area for area,_ in wires}
    total=sum(wires.values())
    checks=[]
    def add(ok, source, detail, **values):
        checks.append(dict(status="review" if ok is None else "within" if ok else "outside",
                           rule=source,detail=detail,**values))
    if total < 2:
        add(None,"Loom-Terms","Проверен одиночный выход. Сверь область применимости правил жгута.")
    if shape=="round":
        require("thickness_mm" not in item,"Для круглого жгута задай диаметр")
        # Two undeformed circular wires in a round envelope need at least
        # the sum of their diameters. Report, never silently enlarge a value.
        pair_width=sorted((od for (_,od),n in wires.items() for _ in range(min(n,2))), reverse=True)[:2]
        if pair_width[0]>size:
            add(False,"Loom-DRef","Введённый диаметр жгута меньше наружного диаметра одного провода.")
        elif len(pair_width)==2 and sum(pair_width)>size:
            add(None,"Loom-DRef","Геометрическая проверка. Сумма диаметров двух крупнейших недеформированных проводов превышает размер сечения.")
        elif total>1 and sum(n*od*od for (_,od),n in wires.items())>=size*size:
            # The common pi/4 cancels. Multiple circular sections cannot
            # tile a disk without gaps. Passing is only a necessary condition.
            add(None,"Loom-DRef","Геометрическая проверка. Сумма площадей круглых проводов по изоляции не оставляет места для зазоров в сечении.")
        if "binding" in item:
            check_binding(item["binding"],size,areas,add)
        if "mount" in item:
            check_mount(item["mount"],size,add)
    else:
        require(not {"diameter_mm","binding","mount"} & set(item),
                "В этом профиле шаг вязки и интервал крепления выбирают только для круглого сечения")
    if "bend" in item:
        check_bend(item["bend"],shape,size,areas,add)
    if "moving" in item:
        check_moving(item["moving"],shape,item.get("bend"),add)
    if "overlap_pct" in item:
        amount=number(item["overlap_pct"],"Перекрытие",True)
        require(amount<=100,"Для процента перекрытия укажи значение не более 100")
        add(50<=amount<=70,"Loom-Overlap","Перекрытие обмотки лентой или плёнкой.",measured_pct=float(amount))
    if "tails" in item:
        for i,tail in enumerate(array(item["tails"],"Выходы",1,1000),1):
            fields(tail,"section_mm2 intervals_mm","Крепление выходящего провода")
            section=number(tail["section_mm2"],"Сечение выхода")
            require(section in areas,"Сечение выходящего провода отсутствует в жгуте")
            gaps=[number(x,"Интервал крепления") for x in array(tail["intervals_mm"],"Интервалы",1,256)]
            if section<=D("0.35"):
                add(max(gaps)<=50,"Loom-Tail","Интервал крепления выходящего провода.",
                    tail=i,max_mm=50,measured_mm=float(max(gaps)))
            else:
                add(None,"Loom-Tail","Сечение выше границы п. 10.3. Сверь КД и отдельные требования.",tail=i)
    if not checks:
        add(None,"Loom-Scope","Помимо сечения нужно указать хотя бы один измеряемый параметр.")
    return dict(segment=list(pair),shape=shape,size_mm=float(size),conductors=total,
                estimated_diameter=estimate(wires) if shape=="round" and total>=2 else None,
                checks=checks)


def audit(task, loom=None):
    fields(task,"designation revision segments","Проверка жгута")
    for key in ("designation","revision"):
        text(task[key],key)
    stamp=None
    stock={}
    if loom is not None:
        assembly,stamp,stock=inventory(loom)
        require(all(assembly[k]==task[k] for k in ("designation","revision")),
                "Производственное задание другого жгута или версии")
    used=set()
    rows=[]
    for item in array(task["segments"],"Участки",1,128):
        required={"a","b","shape"}
        optional={"wires","diameter_mm","thickness_mm","binding","mount","moving","bend","overlap_pct","tails"}
        require(isinstance(item,dict) and required<=item.keys()<=required|optional,"Проверь поля участка")
        pair=(text(item["a"],"Начало"),text(item["b"],"Конец"))
        edge=tuple(sorted(pair))
        require(edge not in used and pair[0]!=pair[1],"Повтор либо петля участка")
        used.add(edge)
        require(("diameter_mm" if item["shape"]=="round" else "thickness_mm") in item,
                "Нужен диаметр круглого жгута либо толщина плоской части")
        if loom is None:
            require("wires" in item, "Дай состав участка или передай исходный жгут через --loom")
            wires=parse_wires(item["wires"])
        else:
            require(edge in stock,"Неизвестный участок в задании на проверку")
            wires=Counter({(number(s,"Сечение"),number(d,"Диаметр")):n for (s,d),n in stock[edge].items()})
            if "wires" in item:
                require(wires==parse_wires(item["wires"]),"Состав участка расходится с Э4 или каталогом проводов")
        rows.append(segment(item,pair,wires))
    if loom is not None:
        require(used==set(stock),"Проверь все участки исходного жгута")
    cards=printed.database()
    keys={c["rule"] for s in rows for c in s["checks"]}
    if any(s["estimated_diameter"] for s in rows):
        keys.add("Loom-Formula")
    used_rules={}
    for k in sorted(keys):
        src=cards[k]
        require(src["standard"]==STANDARD,"Ссылка на иную редакцию "+k)
        used_rules[k]={"clause":src["clause"],"print_pages":src["print_pages"],"url":src["source"]}
    return dict(standard=STANDARD,scope=SCOPE,designation=task["designation"],revision=task["revision"],
                sources=used_rules,loom_inputs=stamp,results=rows,
                totals=dict(Counter(c["status"] for s in rows for c in s["checks"])))


def report(data):
    yield STANDARD+" · "+data["designation"]+" · "+data["revision"]
    yield data["scope"]
    statuses={"within":"В пределах","outside":"Расхождение","review":"Проверить"}
    for part in data["results"]:
        yield ""
        yield " — ".join(part["segment"])+f" · проводов {part['conductors']} · размер {part['size_mm']:g} мм"
        d=part["estimated_diameter"]
        if d:
            yield f"Оценка по Б.1 от {d['min_mm']:.3f} до {d['max_mm']:.3f} мм"
        for c in part["checks"]:
            source=data["sources"][c["rule"]]
            label=source["clause"]+" · с. "+source["print_pages"].replace(" ",", ")
            msg=statuses[c["status"]]+" · "+label+" · "+c["detail"]
            if "max_mm" in c and c.get("min_mm") is not None:
                low="От" if c.get("include_min",True) else "Свыше"
                msg+=f" {low} {c['min_mm']:g} до {c['max_mm']:g} мм включительно."
            elif c.get("min_mm") is not None:
                msg+=f" Минимум {c['min_mm']:g} мм."
            elif "max_mm" in c:
                msg+=f" Максимум {c['max_mm']:g} мм."
            if c.get("offending"):
                msg+=" Номера интервалов "+", ".join(map(str,c["offending"]))+"."
            yield msg


def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("task",type=Path)
    cli.add_argument("--loom",type=Path,help="Исходный жгут с Э4, составом и каталогом")
    cli.add_argument("--json",action="store_true")
    args=cli.parse_args(argv)
    try:
        result=audit(load(args.task),args.loom)
    except (OSError,ValueError,KeyError,ArithmeticError,csv.Error) as err:
        cli.error(str(err))
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)
          if args.json else "\n".join(report(result)))
    return int(any(key!="within" for key in result["totals"]))


if __name__=="__main__":
    sys.exit(main())
