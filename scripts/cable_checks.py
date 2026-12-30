"""Plan or reconcile a disconnected assembly's point-to-point continuity records.

A matrix entry is an observation classified against an external procedure. This
module sets no test voltages, current or resistance limit. It does not write
measurements into blank rows, including those implied by transitivity.
"""
from collections import defaultdict
from hashlib import sha256
from itertools import combinations
import json

from shopdata import require, table, text, write_csv
from wiring import natural

CLOSED="связь"
OPEN="нет связи"
RECORD=("Состав SHA-256","Изделие","Ред.","Точка А","Точка Б","Ожидается",
        "Наблюдение","Образец","Основание","Запись")
VISUAL=("Место","Что сверить до закрытия","Результат","Запись")


def set_id(stamp):
    """Fingerprint all five original sources, independent of paths and observations."""
    return sha256(json.dumps(stamp,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def matrix(control):
    groups={}
    for ref,info in control["plugs"].items():
        for pin,net in info["pins"].items():
            if net is not None:
                groups[ref+":"+pin]=("цепь",net)
    if control["shield"]:
        groups["Экран"]=("экран",)
        for ref,action in control["shield"].items():
            groups[ref+" корпус"]=("экран",) if action=="корпус" else ("корпус",ref)
    require(len(groups)<=128,"Для сплошной матрицы свыше 128 точек разбей проверку по методике")
    result={}
    for a,b in combinations(sorted(groups,key=natural),2):
        result[a,b]=CLOSED if groups[a]==groups[b] else OPEN
    return result


def field_matrix(control):
    """Only the accessible contacts and shells of a finished unplugged cable.

    The shield itself may be buried under the backshell. Leave its factory
    records in the full matrix. An open entry is not a dielectric test.
    """
    return {pair:state for pair,state in matrix(control).items() if "Экран" not in pair}


def visual_plan(d):
    rows=[]
    for ref,port in d["ports"].items():
        rows.append((ref,"Сверить исполнение, сторону монтажа, ключ и нумерацию"))
        if port["spare_pins"]:
            rows.append((ref,"Оставить свободными места "+", ".join(port["spare_pins"])))
        rows.append((ref,"Проверить длину зачистки, опрессовку, фиксацию и разгрузку натяжения"))
    for s in d["segments"]:
        rows.append((s["a"]+" — "+s["b"],"Проверить длину участка и состояние изоляции"))
    if d["kind"]=="Жгут":
        for op in d["wrap"]:
            rows.append(("Поз. "+str(op["pos"]),"Сверить расположение, материал и закрепление бандажей"))
    else:
        for ref,item in d["cable"]["shield"].items():
            action="Проверить зажим и соединение экрана с корпусом" if item["action"]=="корпус" else (
                   "Проверить изоляцию экрана от корпуса")
            rows.append((ref,action+" и отсутствие свободных проволок"))
        for core,ends in d["cable"]["spares"].items():
            for ref in ends:
                rows.append((f"{ref}, жила {core}","Сверить резервную жилу, отсутствие подключения и изоляцию конца"))
    return rows


def forms(folder,d,control,stamp):
    pairs=matrix(control)
    identity=(set_id(stamp),d["designation"],d["revision"])
    write_csv(folder/"continuity.csv",RECORD,
              [(*identity,a,b,expected,"","","","") for (a,b),expected in pairs.items()])
    visual=visual_plan(d)
    write_csv(folder/"inspection.csv",VISUAL,[(point,op,"","") for point,op in visual])
    return dict(pairs=len(pairs),closed=sum(v==CLOSED for v in pairs.values()),
                open=sum(v==OPEN for v in pairs.values()),visual=len(visual))


def reconcile(filename,d,control,stamp):
    """Rebuild the expected relationships from the control copy, ignoring CSV order."""
    expected=matrix(control)
    identity=[set_id(stamp),d["designation"],d["revision"]]
    keys={frozenset(pair):pair for pair in expected}
    seen,observed=set(),{}
    failures=[]
    specimen=None
    evidence={}
    for line,row in table(filename,RECORD):
        where=f"Наблюдения, строка {line}"
        require(row[:3]==identity,where+". Другой состав, изделие или редакция")
        a,b,plan,actual,unit,method,entry=row[3:]
        pair=keys.get(frozenset((a,b)))
        require(pair is not None,where+". Неизвестная пара точек")
        require(pair not in seen,where+". Повтор пары точек")
        seen.add(pair)
        require(plan==expected[pair],where+". Подменено ожидаемое состояние")
        if not actual:
            continue
        require(actual in (CLOSED,OPEN),where+". Наблюдение должно быть «связь» или «нет связи»")
        for value in (unit,method,entry):
            text(value,where+". Образец, основание и запись",120)
        specimen=specimen or unit
        require(specimen==unit,where+". Смешаны разные образцы")
        observed[pair]=actual
        evidence[pair]=(method,entry)
        if actual!=plan:
            code="UNINTENDED" if actual==CLOSED else "NO_CONTINUITY"
            failures.append(dict(code=code,at=a+" — "+b,detail=f"Ожидалось «{plan}», записано «{actual}»"))

    # An A–B–C chain cannot coexist with an explicit open A–C on this passive assembly.
    adjacent=defaultdict(set)
    for (a,b),actual in observed.items():
        if actual==CLOSED:
            adjacent[a].add(b)
            adjacent[b].add(a)
    cluster={}
    for point in adjacent:
        todo=[point]
        while todo:
            p=todo.pop()
            if p not in cluster:
                cluster[p]=point
                todo.extend(adjacent[p])
    for (a,b),actual in observed.items():
        if actual==OPEN and a in cluster and cluster[a]==cluster.get(b):
            failures.append(dict(code="CONTRADICTION",at=a+" — "+b,
                detail="Прямое наблюдение расходится с цепочкой записанных связей. Проверь условия и записи"))
    missing=[pair for pair in expected if pair not in observed]
    if missing:
        failures.append(dict(code="UNCHECKED",at="Прозвонка",detail=f"Нет записей по {len(missing)} парам"))
    return dict(specimen=specimen,matching=sum(expected[k]==v for k,v in observed.items()),
                expected=len(expected),recorded=len(observed),missing=missing,issues=failures,
                observations=[dict(a=a,b=b,state=v,method=evidence[a,b][0],entry=evidence[a,b][1])
                              for (a,b),v in observed.items()])
