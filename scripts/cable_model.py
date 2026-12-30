"""Physical cable or loom, independently declared contacts, stock and connection table.

Lengths are in millimetres. This profile handles point-to-point conductors in a
tree, not electrical splices. A branch of the path never shorts two conductors.
"""
from collections import Counter, defaultdict
from pathlib import Path
import re

from shopdata import (array, fields, fingerprints, integer, interval, load, number, require,
                      scalar, table, text, token, tolerance)
import wiring

INPUTS = ("assembly.json", "parts.csv", "wiring.csv", "control.json", "catalog.json")
BOM = ("Изделие","Версия","Поз.","Код","Наименование","Кол.","Ед.")
ASSEMBLY = ("designation revision name organization mass_g kind group source source_revision "
            "catalog catalog_revision layout ports segments wires wrap cable")
CONTROL = "designation revision source source_revision kind group basis basis_revision plugs shield spare_cores"
PORT = "pos contact key view spare_pins strip allowance"
ITEMS = {
    "housing": "face key turn contacts envelope_mm entry_for entry_mm jacket_mm",
    "contact": "section insulation strip tool",
    "wire": "section diameter color",
    "cable": "section diameter core_diameter colors shielded bend_static",
    "sleeve": "diameter",
    "bond": "diameter housing",
    "tape": "width",
}
KEYS = ("верх", "низ", "слева", "справа")
REF = r"[A-Z]{1,6}[1-9][0-9]{0,3}"
PIN = r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,7}"
BRANCH = r"У[1-9][0-9]{0,2}"
UNITS = {"wire":"мм", "cable":"мм", "tape":"мм"}
EPS = 1e-8


def within(item, limits):
    return item[0] >= limits[0]-EPS and item[1] <= limits[1]+EPS


def small_mark(value, where):
    return token(value, r"[+-]?[A-Za-zА-Яа-яЁё0-9][A-Za-zА-Яа-яЁё0-9._+/-]{0,15}", where)


def part_no(v, where):
    return integer(v, where, 1, 9999)


def check_length(value, where):
    a,b=tolerance(value, where)
    number(value[0])
    number(value[1])
    return a,b


def distinct(items, where, pattern=PIN):
    array(items, where, 0, 256)
    for x in items:
        token(x, pattern, where)
    require(len(items)==len(set(items)), where+". Повтор обозначения")
    return set(items)


def grid(matrix, where):
    array(matrix, where, 1, 16)
    labels=[]
    for row in matrix:
        array(row, where, 1, 32)
        require(len(row)==len(matrix[0]),where+". Нужна прямоугольная сетка")
        labels.extend(row)
    return distinct(labels, where)


def wiring_side(body):
    """Turn about a documented axis in the plane of the mating face. No default."""
    face=body["face"]
    key=body["key"]
    if body["turn"]=="вертикаль":
        result=[list(reversed(row)) for row in face]
        flip={"слева":"справа","справа":"слева"}
    elif body["turn"]=="горизонталь":
        result=list(reversed(face))
        flip={"верх":"низ","низ":"верх"}
    else:
        raise ValueError("Укажи подтверждённую ось смены стороны разъёма")
    return result,flip.get(key,key)


def catalog_items(doc):
    fields(doc, "code revision items", "Справочник комплектующих")
    text(doc["code"],"Документ комплектующих",40)
    text(doc["revision"],"Редакция справочника",12)
    items=doc["items"]
    require(isinstance(items,dict) and items, "Не найдены данные комплектующих")
    for code, item in items.items():
        text(code, "Обозначение части",40)
        require(isinstance(item,dict) and isinstance(item.get("type"),str) and item["type"] in ITEMS,
                code+". Неизвестный тип части")
        t=item["type"]
        fields(item,"type "+ITEMS[t],code)
        if t=="housing":
            grid(item["face"],code+". Стыковочная сторона")
            require(item["key"] in KEYS,code+". Укажи положение ключа")
            wiring_side(item)
            for x in array(item["envelope_mm"],code+". Габариты",2):
                scalar(x,code+". Габариты",1,1000)
            require(item["entry_for"] in ("изолированный провод","оболочка кабеля"),code+". Тип ввода")
            interval(item["entry_mm"],code+". Ввод",0.01)
            interval(item["jacket_mm"],code+". Разделка")
            for c in array(item["contacts"],code+". Контакты",1,16):
                text(c,code+". Контакт",40)
                require(isinstance(items.get(c),dict) and items[c].get("type")=="contact",
                        code+". Не определён контакт "+c)
        if t=="contact":
            for k in ("section","insulation","strip"):
                interval(item[k],code+"."+k,0.001)
            text(item["tool"],code+". Инструмент",60)
        if t in ("wire","cable"):
            scalar(item["section"],code+". Сечение",0.001)
            scalar(item["diameter"],code+". Наружный диаметр",0.01,1000)
        if t=="wire":
            small_mark(item["color"],code+". Цвет")
        if t=="cable":
            scalar(item["core_diameter"],code+". Диаметр изолированной жилы",0.001,item["diameter"])
            require(type(item["shielded"]) is bool,code+". Проверь признак экрана")
            colors=item["colors"]
            require(isinstance(colors,dict) and 1<=len(colors)<=256,code+". Проверь перечень жил")
            for core,color in colors.items():
                token(core,PIN,code+". Номер жилы")
                small_mark(color,code+". Цвет жилы")
            scalar(item["bend_static"],code+". Радиус неподвижной прокладки",item["diameter"]/2)
        if t in ("sleeve","bond"):
            interval(item["diameter"],code+". Диапазон диаметров",0.001)
        if t=="bond":
            c=text(item["housing"],code+". Корпус",40)
            require(isinstance(items.get(c),dict) and items[c].get("type")=="housing",
                    code+". Не определён корпус "+c)
        if t=="tape":
            scalar(item["width"],code+". Ширина",0.01,500)
    return items


def read_parts(filename, model, items):
    out={}
    for line,row in table(filename,BOM):
        name,version,pos,code,label,qty,unit=row
        place=f"parts.csv, строка {line}"
        require(name==model["designation"] and version==model["revision"],
                place+". Чужое изделие или другая редакция состава")
        number_key=token(pos,r"[1-9][0-9]{0,3}",place)
        index=int(number_key)
        require(index not in out,place+f". Повтор позиции {pos}")
        require(code in items,place+f". В справочнике нет {code}")
        text(label,place,80)
        kind=items[code]["type"]
        require(unit==UNITS.get(kind,"шт."),place+". Единица учёта не соответствует типу части")
        token(qty,r"[1-9][0-9]{0,7}([.,][0-9]{1,4})?" if unit=="мм" else r"[1-9][0-9]{0,5}",place)
        out[index]=dict(code=code,label=label,unit=unit,quantity=float(qty.replace(",",".")),
                        line=line,part=items[code])
    require(out,"Нет состава комплекта")
    return out


class RouteTree:
    """Unique route between two connector exit planes with a worst-case tolerance band."""
    def __init__(self, models, ports):
        self.edges={}
        self.neighbours=defaultdict(list)
        for i,s in enumerate(array(models,"Участки",1,128),1):
            where=f"Участок {i}"
            fields(s,"a b length",where)
            a,b=s["a"],s["b"]
            for end in (a,b):
                token(end,rf"(?:{REF}|{BRANCH})",where)
                require(end in ports or re.fullmatch(BRANCH,end),
                        f"{where}. Неизвестный конец {end}")
            check_length(s["length"],where)
            key=tuple(sorted((a,b)))
            require(a!=b and key not in self.edges,where+". Петля либо повтор участка")
            self.edges[key]=s
            self.neighbours[a].append(b)
            self.neighbours[b].append(a)
        require(set(ports)<=self.neighbours.keys(),"Не все разъёмы включены в трассу")
        for vertex,adj in self.neighbours.items():
            require(len(adj)==1 if vertex in ports else len(adj)>=3,
                    f"{vertex}. Разъём должен быть концом, а развилка иметь не менее трёх направлений")
        seen=set()
        todo=[next(iter(ports))]
        while todo:
            current=todo.pop()
            if current not in seen:
                todo.extend(self.neighbours[current])
                seen.add(current)
        require(len(self.edges)==len(seen)-1 and seen==set(self.neighbours),
                "Трасса должна быть единым деревом без контуров и разрывов")
        self.used=Counter()

    def path(self, start, end, *, count=True):
        require(start!=end, start+". Возврат на тот же разъём вне этого профиля")
        todo=[(start,[start],0,0)]
        while todo:
            node,steps,length,dev=todo.pop()
            if node==end:
                if count:
                    for a,b in zip(steps,steps[1:]):
                        self.used[tuple(sorted((a,b)))]+=1
                return dict(points=steps, nominal_mm=round(length,6), deviation_mm=round(dev,6))
            for nxt in self.neighbours[node]:
                if nxt not in steps:
                    l,d=self.edges[tuple(sorted((node,nxt)))]["length"]
                    todo.append((nxt,steps+[nxt],length+l,dev+d))
        raise ValueError(f"{start}–{end}. Путь отсутствует")


def cutting(route, ends, length):
    nominal,err=route["nominal_mm"],route["deviation_mm"]
    min_cut,max_cut=tolerance(length,"Заготовка")
    minimum,maximum=(sum(e["allowance"][i] for e in ends) for i in (0,1))
    # Worst independent deviations. Total usable allowance is declared by the designer.
    short=min_cut-(nominal+err+minimum)
    long=nominal-err+maximum-max_cut
    return dict(nominal_mm=length[0], deviation_mm=length[1],
                remaining_short_mm=round(short,6), remaining_long_mm=round(long,6),
                min_allowance_mm=round(minimum,6),max_allowance_mm=round(maximum,6))


def object_input(root):
    root=Path(root)
    files={n:root/n for n in INPUTS}
    stamp=fingerprints(files)
    d,control,catalog=(load(files[n]) for n in ("assembly.json","control.json","catalog.json"))
    fields(d,ASSEMBLY,"Сборка")
    fields(control,CONTROL,"Независимые соединения")
    for name in ("designation","name","organization","source","catalog"):
        text(d[name],name,42)
    for name in ("source_revision","catalog_revision","revision"):
        text(d[name],name,10)
    require(d["kind"] in ("Кабель","Жгут"),"Поддерживаются кабельная сборка и жгут")
    token(d["group"],r"[1-9][0-9]{0,4}","Группа Э4")
    scalar(d["mass_g"],"Расчётная масса, г",0.001,1000000)
    number(d["mass_g"])
    for name in ("designation","revision","source","source_revision","kind","group"):
        require(d[name]==control[name],f"control.json. Не совпало поле {name} изделия или исходной схемы")
    text(control["basis"],"Контрольный документ",42)
    text(control["basis_revision"],"Версия контрольного документа",10)
    require(control["basis"]!=d["source"],"Укажи независимое основание контроля цепей")
    items=catalog_items(catalog)
    require(catalog["code"]==d["catalog"] and catalog["revision"]==d["catalog_revision"],
            "Справочник другой редакции или другого изделия")
    ports=d["ports"]
    require(isinstance(ports,dict) and 2<=len(ports)<=48,"Нужно от двух до 48 разъёмов")
    require(distinct(d["layout"],"Порядок разъёмов",REF)==set(ports),
            "Проверь состав разъёмов и порядок на развёртке")
    for ref,port in ports.items():
        fields(port,PORT,ref)
        part_no(port["pos"],ref)
        part_no(port["contact"],ref)
        require(port["key"] in KEYS,ref+". Сторона ключа")
        grid(port["view"],ref+". Вид со стороны монтажа")
        distinct(port["spare_pins"],ref+". Свободные контакты")
        check_length(port["strip"],ref+". Зачистка")
        for value in interval(port["allowance"],ref+". Концевой участок"):
            number(value)
    fields(control["plugs"],ports,"Разъёмы по контрольному документу")
    for ref,spec in control["plugs"].items():
        fields(spec,"part pins",ref+". Ответная часть контрольной схемы")
        text(spec["part"],ref+". Корпус",40)
        require(isinstance(spec["pins"],dict) and spec["pins"],ref+". Нет списка контролируемых контактов")
        for k,v in spec["pins"].items():
            token(k,PIN,ref+". Вывод")
            if v is not None:
                text(v,ref+":"+k+". Цепь",40)
    require(isinstance(control["shield"],dict),"Проверь контрольные данные по экрану")
    distinct(control["spare_cores"],"Контрольный список резервных жил")
    parts=read_parts(files["parts.csv"],d,items)
    # The source document is a single, identified schedule extract for this item.
    for lineno,line in table(files["wiring.csv"],wiring.HEADER):
        for cell in line:
            text(cell,f"wiring.csv, строка {lineno}",80)
    rows=wiring.read_schedule(files["wiring.csv"])
    require(all((w.kind,w.group)==(d["kind"],d["group"]) for w in rows),
            "wiring.csv. Нужна выписка только по выбранному изделию и группе")
    return files,stamp,d,control,parts,rows


def audit(d,control,parts,rows):
    """Check independent identities and calculate consumption. Never synthesise a passing result."""
    issues=[]
    used=Counter()
    ports=d["ports"]
    tree=RouteTree(d["segments"],ports)
    loom=d["kind"]=="Жгут"
    cuts,ends,sections=[],[],[]
    pin_nets={}
    occupied={}
    nets=defaultdict(list)
    housings={}
    contacts={}

    def expect(ok,code,where,message):
        if not ok:
            issues.append(dict(code=code,at=where,detail=message))

    def use(pos,role,where,quantity=1):
        part_no(pos,where)
        require(pos in parts,f"{where}. Нет позиции {pos} в составе")
        part=parts[pos]["part"]
        require(part["type"]==role,f"{where}. Позиция {pos} должна иметь тип {role}")
        used[pos]+=quantity
        return part

    def fit(value,limits,where,code,message):
        sample=(value,value) if not isinstance(value,tuple) else value
        def display(a,b):
            return number(a) if a==b else number(a)+"…"+number(b)
        expect(within(sample,limits),code,where,
               f"{message}. Получено {display(*sample)}, предусмотрено {display(*limits)}")

    def cut(label,pos,path,values):
        check_length(values,label+". Длина")
        limits=cutting(path,[ports[path["points"][k]] for k in (0,-1)],values)
        for key,code,description in (("remaining_short_mm","CUT_SHORT","Не хватает"),
                                     ("remaining_long_mm","CUT_LONG","Избыток")):
            reserve=limits[key]
            expect(reserve>=-EPS,code,label,description+" "+number(-reserve)+" мм при крайних отклонениях")
        cuts.append(dict(mark=label,pos=pos,route=path,**limits))

    for ref,port in ports.items():
        spec=control["plugs"][ref]
        body=housings[ref]=use(port["pos"],"housing",ref)
        expect(parts[port["pos"]]["code"]==spec["part"],"HOUSING",ref,
               "Корпус не совпадает с контрольной схемой")
        expect(body["entry_for"]==("изолированный провод" if loom else "оболочка кабеля"),
               "ENTRY_KIND",ref,"Проверь вид ввода")
        contact=contacts[ref]=use(port["contact"],"contact",ref,0)
        expect(parts[port["contact"]]["code"] in body["contacts"],"CONTACT",ref,
               "Контакт не входит в перечень для корпуса")
        strip=tolerance(port["strip"],ref+". Зачистка")
        fit(strip,contact["strip"],ref,"STRIP","Зачистка, мм")
        expect(strip[1]<=port["allowance"][0]+EPS,"ALLOWANCE",ref,
               "Концевой участок короче длины зачистки")
        wire_view,wire_key=wiring_side(body)
        expect(wire_view==port["view"],"MIRROR",ref,
               "Не совпала нумерация со стороны монтажа. Проверь сторону и ось переворота")
        expect(wire_key==port["key"],"KEY",ref,"Со стороны монтажа ключ ожидается "+wire_key)
        face=grid(body["face"],ref)
        expect(face==set(spec["pins"]),"PIN_SET",ref,"Разный состав контактов схемы и корпуса")
        spare_pins={x for x,v in spec["pins"].items() if v is None}
        expect(set(port["spare_pins"])==spare_pins,"SPARE_PIN",ref,
               "Перечень свободных гнёзд не совпадает с контрольной схемой")
        for pin,net in spec["pins"].items():
            address=ref+":"+pin
            pin_nets[address]=net
            if net is not None:
                nets[net].append(address)
    for net,addresses in nets.items():
        require(len(addresses)==2,net+". В этом профиле цепь имеет ровно две точки")
    require(nets,"Нет активных цепей")

    wires=array(d["wires"],"Проводники",1,2048)
    cable=d["cable"]
    stock=None
    cores=set()
    if loom:
        require(cable is None and not control["spare_cores"] and not control["shield"],
                "Для жгута из отдельных проводов убери описание общего кабеля")
        for i,op in enumerate(array(d["wrap"],"Крепление в жгут",1,32),1):
            where=f"Бандаж {i}"
            fields(op,"pos length where",where)
            text(op["where"],where,180)
            length=scalar(op["length"],where,0.01)
            use(op["pos"],"tape",where,length)
    else:
        require(len(ports)==2 and d["wrap"]==[],"Нужен цельный кабель с двумя концами без обмотки")
        fields(cable,"pos blank jackets shield spares","Кабель")
        min_blank,_=check_length(cable["blank"],"Заготовка кабеля")
        stock=use(cable["pos"],"cable","Кабель",cable["blank"][0])
        cut("Кабель",cable["pos"],tree.path(*d["layout"],count=False),cable["blank"])
        fields(cable["jackets"],ports,"Разделка оболочки")
        shield=ports if stock["shielded"] else {}
        fields(cable["shield"],shield,"Заделка экрана")
        fields(control["shield"],shield,"Контрольная заделка экрана")
        for ref,action in control["shield"].items():
            require(action in ("корпус","изолировать"),ref+". Проверь контрольную заделку экрана")
        for core in control["spare_cores"]:
            require(core not in {w.get("mark") for w in d["wires"]
                                 if isinstance(w,dict) and isinstance(w.get("mark"),str)},
                    "Обозначение резервной жилы совпало с рабочим проводником")
        jacket_total=0
        for ref,port in ports.items():
            body=housings[ref]
            jacket=check_length(cable["jackets"][ref],ref+". Разделка")
            jacket_total+=jacket[1]
            fit(jacket,body["jacket_mm"],ref,"JACKET","Разделка, мм")
            expect(jacket[0]>=sum(port["strip"])-EPS,"STRIP_JACKET",ref,
                   "Зачистка выходит за границу снятия оболочки")
            expect(jacket[1]<=port["allowance"][0]+EPS,"ENTRY_GRIP",ref,
                   "При коротком концевом участке оболочка не дойдёт до ввода")
            fit(stock["diameter"],body["entry_mm"],ref,"ENTRY","Диаметр кабеля, мм")
            if stock["shielded"]:
                action=cable["shield"][ref]
                fields(action,"action pos",ref+". Экран")
                require(action["action"] in ("изолировать","корпус"),ref+". Неизвестная заделка экрана")
                expect(action["action"]==control["shield"][ref],"SHIELD",ref,
                       "Заделка экрана не совпала с контрольным документом")
                bond=action["action"]=="корпус"
                detail=use(action["pos"],"bond" if bond else "sleeve",ref+". Экран")
                if bond:
                    expect(detail["housing"]==parts[port["pos"]]["code"],"BOND",ref,
                           "Зажим экрана не подходит для корпуса")
                fit(stock["diameter"],detail["diameter"],ref,"SHIELD_FIT","Заделка экрана, мм")
        expect(jacket_total<min_blank-EPS,"JACKET_LENGTH","Кабель","Разделки пересекаются")
        spares=cable["spares"]
        require(isinstance(spares,dict),"Проверь резервные жилы")
        expect(set(spares)==set(control["spare_cores"]),"SPARE_CORE","Кабель",
               "Не совпали номера резервных жил")
        for core,insulation in spares.items():
            token(core,PIN,"Резервная жила")
            fields(insulation,ports,f"Изоляция жилы {core} с двух сторон")
            for ref,pos in insulation.items():
                detail=use(pos,"sleeve",ref+f". Резервная жила {core}")
                fit(stock["core_diameter"],detail["diameter"],ref,"SPARE_FIT",
                    "Изоляция резервной жилы "+core+", мм")

    schedule={r.order:r.values for r in rows}
    seqs,marks=set(),set()
    for i,w in enumerate(wires,1):
        place=f"Проводник {i}"
        fields(w,"no mark a b color "+("pos blank" if loom else "core"),place)
        seq=integer(w["no"],place)
        mark=small_mark(w["mark"],place)
        color=small_mark(w["color"],place)
        require(seq not in seqs and mark not in marks,place+". Повтор номера или обозначения")
        seqs.add(seq)
        marks.add(mark)
        place=f"Проводник {mark}"
        a,b=(text(w[k],place,30) for k in ("a","b"))
        ref1,ref2=(wiring.endpoint(addr)[0] for addr in (a,b))
        require(ref1 in ports and ref2 in ports,place+". Неизвестный разъём")
        path=tree.path(ref1,ref2)
        expect(seq in schedule,"ROW",place,"Нет строки в выписке Э4")
        if seq in schedule:
            m,p,q,data,note=schedule[seq]
            expect(m==mark,"MARK",place,"Другая маркировка в выписке Э4")
            expect({p,q}=={a,b},"ROUTE",place,"Расхождение адресов с выпиской Э4")
            expect(data==d["designation"],"ITEM",place,"В выписке Э4 другое обозначение сборки")
            expect(note==color,"COLOR_SCHEDULE",place,"Цвет в выписке Э4 отличается")
        if loom:
            check_length(w["blank"],place)
            wire=use(w["pos"],"wire",place,w["blank"][0])
            expect(color==wire["color"],"COLOR",place,"Другой цвет у материала провода")
            cut(mark,w["pos"],path,w["blank"])
            diameter=wire["diameter"]
        else:
            core=token(w["core"],PIN,place)
            expect(core not in cores,"CORE_TWICE",place,"Жила уже назначена")
            cores.add(core)
            wire=stock
            diameter=stock["core_diameter"]
            expect(stock["colors"].get(core)==color,"COLOR",place,"Проверь номер и цвет жилы по каталогу")
        for ref,address,other in ((ref1,a,b),(ref2,b,a)):
            expect(address not in occupied,"PIN_TWICE",address,"Два проводника на одном контакте")
            occupied[address]=mark
            expect(address in pin_nets,"PIN",address,"Нет контакта на контрольной схеме")
            expect(pin_nets.get(address) is not None,"FREE",address,"Свободный или неизвестный контакт занят")
            port=ports[ref]
            contact=contacts[ref]
            used[port["contact"]]+=1
            if loom:
                fit(diameter,housings[ref]["entry_mm"],address,"ENTRY","Диаметр провода, мм")
            fit(diameter,contact["insulation"],address,"INSULATION","Диаметр по изоляции, мм")
            fit(wire["section"],contact["section"],address,"SECTION","Сечение, мм²")
            ends.append(dict(ref=ref,mark=mark,addr=address,peer=other,color=color,contact=port["contact"],
                             tool=contact["tool"],strip=port["strip"],section=wire["section"],
                             core=w.get("core",""),net=pin_nets.get(address)))
        expect(pin_nets.get(a)==pin_nets.get(b),"CROSS",place,"По контрольной схеме концы в разных цепях")
    for ref in ports:
        expect(any(k.startswith(ref+":") for k in occupied),"DISCONNECTED",ref,
               "Все места свободны. Проверь назначение корпуса")
    for seq in sorted(set(schedule)-seqs):
        expect(False,"SURPLUS",str(seq),"Строка выписки Э4 отсутствует в сборке")
    for address,net in pin_nets.items():
        if net is not None:
            expect(address in occupied,"OPEN",address,"Нет проводника до контакта")
    if stock is not None:
        reserved=set(cable["spares"])
        expect(not cores&reserved,"SPARE_LIVE","Кабель","Резервная жила подключена")
        expect(cores|reserved==stock["colors"].keys(),"CORES","Кабель",
               "Состав рабочих и резервных жил отличается от марки кабеля")
    for key,edge in tree.edges.items():
        count=tree.used[key]
        expect(count>0,"EMPTY","–".join(key),"Незадействованный участок")
        sections.append(dict(**edge,conductors=count))
    for pos,p in parts.items():
        expect(abs(p["quantity"]-used[pos])<EPS,"MATERIAL",f"Поз. {pos}",
               f"По составу {number(p['quantity'])}, по применению {number(used[pos])} {p['unit']}")
    return dict(issues=issues,cuts=cuts,ends=ends,sections=sections,
                consumption=dict(sorted(used.items())),nets=dict(nets))
