"""Контакт-детали и проверка обоих концов обжатого внутреннего жгута."""
import argparse
from collections import Counter
import csv
from decimal import Decimal as D
import json
from pathlib import Path
import re
import sys

import printed
from loom_limits import choice, flag, number
from shopdata import array, fields, integer, load, require, text, write_json

SCOPE = ("Внутренний объёмный монтаж. Сверены только перечисленные параметры. "
         "Применимость, требования конкретных частей, состояние после сборки и "
         "испытания соединений требуют отдельного подтверждения.")
STANDARDS = {"End":"ГОСТ 23587-96", "Volume":"ГОСТ 23592-96", "Tag":"ГОСТ 23594-79"}
COMMON = "designation revision profile"
FLAT = ("address min_metal_area_mm2 nearest_gap_mm holes")
WIRE = ("wire area_mm2 figure insulation gap_mm turn_deg tube_on_wire from_below "
        "separate intact untinned_mm discoloration_mm")
PIN = ("address mark contact tool tag_length_mm readable strip_mm strip_error_mm "
       "protrusion_mm protrusion_error_mm intact record")


def point(mark):
    """The printed dot is a reading aid. It is not part of the E4 wire ID."""
    require(isinstance(mark,str) and re.fullmatch(r"[0-9]+",mark),
            "Для этого профиля нужно цифровое обозначение провода")
    return mark+"." if "6" in mark or "9" in mark else mark


class Findings:
    def __init__(self):
        self.items = []

    def add(self, where, ok, rule, detail, **kw):
        status = "review" if ok is None else "within" if ok else "outside"
        self.items.append(dict(at=where,status=status,rule=rule,detail=detail,**kw))

    def result(self, task):
        sources = {}
        cards = printed.database()
        for code in sorted({i["rule"] for i in self.items}):
            s = cards[code]
            require(s["standard"] == STANDARDS[code.split("-")[0]],"Проверь редакцию "+code)
            sources[code] = {k:s[k] for k in ("standard","clause","kind","print_pages","source")}
        result = {k:task[k] for k in COMMON.split()}
        if "input_id" in task:
            result.update(input_id=task["input_id"],sample=task["sample"])
        return dict(**result,scope=SCOPE,checks=self.items,sources=sources,
                    totals=dict(Counter(i["status"] for i in self.items)))


def flat_wire(wire, site, spacing, add):
    """A flat contact with a hole, not a component lead or a PCB pad."""
    area = number(wire["area_mm2"],site)
    drawing = integer(wire["figure"],site+". Исполнение",15,24)
    insulation = choice(wire["insulation"],("PE","other"),site)
    turn = number(wire["turn_deg"],site+". Обхват",True)
    require(turn<=3600,site+". Проверь угол в градусах")
    thin = area <= D("0.35")
    minimum = 360 if thin else 270
    add(site,(drawing<=20)==thin,"End-Turn","Группа рисунков по сечению.",
        expected="15–20" if thin else "21–24",actual=drawing)
    add(site,turn>=minimum,"End-Turn","Обхват плоского контакта, градусы.",
        minimum=minimum,actual=float(turn))
    if drawing in (16,24):
        require(wire["gap_mm"] is None,site+". Для рисунков 16 и 24 укажи gap_mm равным null")
        add(site,None,"End-Gap","Исключение по рисунку. Проверь подвод и геометрию вручную.")
    else:
        gap = number(wire["gap_mm"],site+". Открытый участок",True)
        lo,hi = (D("0.5"),D(3)) if insulation=="PE" else (D("0.2"),D(2))
        if spacing<5:
            hi = min(hi,D("1.5"))
        add(site,lo<=gap<=hi,"End-Gap","Между торцом изоляции и контактом, мм.",
            minimum=float(lo),maximum=float(hi),actual=float(gap))
    tube = flag(wire["tube_on_wire"],site)
    if spacing<1:
        add(site,tube,"End-Close","Трубка на проводе при расстоянии между контактами менее 1 мм.")
    below = flag(wire["from_below"],site)
    if area<=D("0.2"):
        add(site,below,"End-Bottom","Подвод тонкого провода снизу.")
    add(site,flag(wire["separate"],site),"End-Each","Отдельное закрепление жилы.")
    add(site,flag(wire["intact"],site),"End-Damage","Целостность изоляции и защитного покрова.")
    untinned = number(wire["untinned_mm"],site+". Нелужёный участок",True)
    add(site,untinned<=1,"End-Tin","Участок у торца изоляции без лужения, мм.",
        maximum=1,actual=float(untinned))
    stain = number(wire["discoloration_mm"],site+". Потемнение",True)
    limit = 2 if area>D("0.75") else 1
    add(site,stain<=limit,"End-Damage","Длина местного потемнения или оплавления, мм.",
        maximum=limit,actual=float(stain))
    return area


def flat_contact(contact, add):
    fields(contact,FLAT,"Плоская контакт-деталь")
    addr = text(contact["address"],"Обозначение контакт-детали")
    capacity = number(contact["min_metal_area_mm2"],addr+". Наименьшее сечение металла")
    spacing = number(contact["nearest_gap_mm"],addr+". Зазор между соседними контактами",True)
    holes, wires = set(), set()
    total = D(0)
    for hole in array(contact["holes"],addr,1,100):
        fields(hole,"id wires",addr)
        key = text(hole["id"],addr+". Отверстие")
        require(key not in holes,addr+". Повтор отверстия "+key)
        holes.add(key)
        group = array(hole["wires"],addr,1,100)
        add(addr+" / "+key,len(group)<=4,"End-Hole","Число жил в отверстии.",
            maximum=4,actual=len(group))
        for w in group:
            fields(w,WIRE,addr)
            mark = text(w["wire"],addr+". Номер жилы")
            require(mark not in wires,addr+". Повтор жилы "+mark)
            wires.add(mark)
            total += flat_wire(w,addr+" / "+key+" / "+mark,spacing,add)
    add(addr,len(wires)<=4,"Volume-Count","Всего жил на контакт-детали.",maximum=4,actual=len(wires))
    add(addr,total<=capacity,"Volume-Area","Суммарное сечение на контакт-детали, мм².",
        actual=float(total),maximum=float(capacity))
    return addr


def harness(path):
    """Read the drawings, BOM, independent circuit list, E4 and catalog together."""
    import cable_model
    from cable_checks import set_id
    _,stamp,model,control,parts,schedule = cable_model.object_input(path)
    require(model["kind"]=="Жгут","Ожидается жгут из отдельных проводов")
    observed = cable_model.audit(model,control,parts,schedule)
    require(not observed["issues"],"Разбери расхождения исходной сборки с Э4, составом и каталогом")
    ends = {}
    diameters = {w["mark"]:parts[w["pos"]]["part"]["diameter"] for w in model["wires"]}
    for p in observed["ends"]:
        contact = parts[p["contact"]]
        ends[p["addr"]] = dict(**p,contact_code=contact["code"],label=point(p["mark"]),
                               strip_limits=contact["part"]["strip"],diameter=diameters[p["mark"]])
    return dict(designation=model["designation"],revision=model["revision"],
                input_id=set_id(stamp),profile="internal-crimp"),ends


def blank(path):
    job,ends = harness(path)
    # No expected value, measurement or pass flag in the blank form.
    job["sample"] = ""
    job["ends"] = [dict.fromkeys(PIN.split(),None) for _ in ends]
    for row,address in zip(job["ends"],sorted(ends)):
        row["address"] = address
    return job


def measured(obs, key, lo, hi, rule, label, add):
    """Check a measurement interval. Crossing a boundary needs another reading."""
    address = obs["address"]
    value = number(obs[key+"_mm"],address+". Замер",True)
    error = number(obs[key+"_error_mm"],address+". Абсолютная погрешность")
    left,right = value-error,value+error
    ok = False if right<lo or left>hi else True if left>=lo and right<=hi else None
    add(address,ok,rule,label,minimum=float(lo),maximum=float(hi),actual=float(value),error=float(error))


def crimp(row,p,add):
    at = row["address"]
    text(row["record"],at+". Основание замера",120)
    mark = text(row["mark"],at+". Считанная надпись")
    add(at,mark==p["label"],"Tag-Doc","Надпись на конце по Э4 с учётом точки.",
        expected=p["label"],actual=mark,wire=p["mark"],peer=p["peer"])
    if p["label"] != p["mark"]:
        add(at,mark.endswith("."),"Tag-Media","Точка после последней цифры.")
    add(at,flag(row["readable"],at),"Tag-Read","Читаемость без смещения бирки.")
    length = number(row["tag_length_mm"],at+". Длина бирки")
    add(at,length<=25,"Tag-Media","Длина бирки в мм.",maximum=25,actual=float(length))
    if p["diameter"]<=1:
        add(at,None,"Tag-Thin","Проверь цветную трубку, посадку и отсутствие клея на проводе до 1 мм.")
    for key,source,name in (("contact","contact_code","Контакт"),("tool","tool","Инструмент и матрица")):
        actual = text(row[key],at+". "+name)
        add(at,actual==p[source],"Volume-Method",name+" по выбранному каталогу.",
            expected=p[source],actual=actual,basis="catalog")
    mid,dev = [number(x,at+". Зачистка по чертежу",True) for x in p["strip"]]
    low,high = [number(x,at+". Зачистка по контакту",True) for x in p["strip_limits"]]
    require(low<=mid-dev<=mid+dev<=high,at+". Размер КД выходит за пределы для контакта")
    measured(row,"strip",mid-dev,mid+dev,"Volume-CrimpStrip",
             "Зачистка по чертежу в пределах каталога, мм. Интервал 4–5 мм в ГОСТ рекомендательный.",add)
    measured(row,"protrusion",D(0),D("1.5"),"Volume-CrimpEnd","Выступание после обжима, мм.",add)
    add(at,flag(row["intact"],at),"Volume-CrimpOK","Отсутствие трещин, заусенцев, острых кромок и нарушения покрытия.")


def audit(job,loom=None):
    report = Findings()
    require(isinstance(job,dict),"Нужен объект с заданием")
    mode = choice(job.get("profile"),("internal-flat","internal-crimp"),"Тип узла")
    fields(job,COMMON+(" contacts" if mode=="internal-flat" else " input_id sample ends"),"Задание")
    text(job["designation"],"Обозначение")
    text(job["revision"],"Исполнение")
    seen = set()
    if mode=="internal-flat":
        require(loom is None,"Для плоских контакт-деталей жгут в этом профиле не задают")
        for model in array(job["contacts"],"Контакт-детали",1,256):
            addr = flat_contact(model,report.add)
            require(addr not in seen,"Повтор контакт-детали "+addr)
            seen.add(addr)
    else:
        require(loom is not None,"Для обжатых контактов передай исходный жгут через --loom")
        text(job["sample"],"Номер образца")
        expected,ends = harness(loom)
        require(all(job[k]==v for k,v in expected.items()),"Проверь редакцию и контрольную сумму жгута")
        if len({p["net"] for p in ends.values()})>10:
            report.add(job["designation"],None,"Tag-Digits",
                       "Обнаружено более десяти цепей. Сверь способ цифрового обозначения цепей и наборы трубок.")
        for row in array(job["ends"],"Концы проводов",1,4096):
            fields(row,PIN,"Запись конца")
            addr = text(row["address"],"Адрес конца")
            require(addr in ends and addr not in seen,"Другой адрес или повтор конца "+addr)
            seen.add(addr)
            crimp(row,ends[addr],report.add)
        for missing in sorted(ends.keys()-seen):
            report.add(missing,None,"Tag-Both","Не внесены наблюдения этого конца провода.")
        report.add(job["designation"],seen==ends.keys(),"Tag-Both","Полнота записей обоих концов.",
                   expected=len(ends),actual=len(seen))
    return report.result(job)


def lines(data):
    yield data["designation"]+" · "+data["revision"]+" · "+data["profile"]
    yield data["scope"]
    statuses = {"within":"В пределах","outside":"Расхождение","review":"Проверить"}
    for c in data["checks"]:
        s = data["sources"][c["rule"]]
        label = f"{s['standard']} п. {s['clause']} · с. "+s["print_pages"].replace(" ",", ")
        extra = []
        for field,title in (("minimum","от"),("maximum","до"),("expected","ожидалось"),
                            ("actual","получено"),("error","±")):
            if field in c:
                extra.append(title+" "+str(c[field]))
        yield " · ".join([c["at"],statuses[c["status"]],label,c["detail"],*extra])


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("task",type=Path,help="Задание или новый файл для --blank")
    cli.add_argument("--loom",type=Path,help="Исходный каталог жгута")
    cli.add_argument("--blank",action="store_true",help="Сформировать пустой бланк по адресам жгута")
    cli.add_argument("--json",action="store_true")
    args = cli.parse_args(argv)
    try:
        if args.blank:
            require(args.loom is not None and not args.json,"Используй --blank с --loom без --json")
            write_json(args.task,blank(args.loom))
            return 0
        data = audit(load(args.task),args.loom)
    except (OSError,ValueError,KeyError,ArithmeticError,csv.Error) as err:
        cli.error(str(err))
    print(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)
          if args.json else "\n".join(lines(data)))
    return int(any(key!="within" for key in data["totals"]))


if __name__=="__main__":
    sys.exit(main())
