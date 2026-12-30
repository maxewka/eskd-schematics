"""Reconcile individual cut records and measured remnants, without changing inventory."""
from collections import defaultdict

from reel_model import band, mm, ticks
from shopdata import require, table, text, write_csv

RECORDS = ("measured-cuts.csv","measured-returns.csv")
BASE = ("План SHA-256","Бухта","Каталог","Ред. каталога","Марка","Партия")
EVIDENCE = ("Основание","Запись")
CUT = BASE+("Порядок","Изделие","Ред.","Экз.","Поз.","Проводник","Заготовка, мм","Потеря, мм",
            "Замер, мм","Ошибка ±, мм","Потеря факт, мм","Ошибка потери ±, мм")+EVIDENCE
TRACE = CUT[:16]+EVIDENCE
LEFT = BASE+("Расчёт мин., мм","Расчёт макс., мм","Замер, мм","Ошибка ±, мм")+EVIDENCE


def base(identity, r):
    k = r.material
    return identity,r.reel,k.catalog,k.revision,k.code,r.lot


def keys(identity, runs, rules):
    blanks,remnants = {},{}
    for run in runs:
        r = run.reel
        prefix = base(identity,r)
        rule = rules[r.material]
        for j,p in enumerate(run.cuts,1):
            key = prefix+(str(j),p.designation,p.revision,p.unit,str(p.pos),p.mark,
                          band(p.nominal,p.dev),band(rule.kerf,rule.error))
            blanks[key] = (p,rule)
        remnants[prefix+(mm(run.low),mm(run.high))] = run
    return blanks,remnants


def forms(folder, identity, runs, rules):
    cuts,remnants = keys(identity,runs,rules)
    write_csv(folder/RECORDS[0],CUT,((*k,"","","","","","") for k in cuts))
    write_csv(folder/RECORDS[1],LEFT,((*k,"","","","") for k in remnants))


def recorded(path, header, plan, n):
    seen = set()
    for line, row in table(path,header):
        where = f"{path.name}, строка {line}"
        key = tuple(row[:-n])
        require(key in plan,where+". Другой план, партия, отрезок или норматив")
        require(key not in seen,where+". Повтор строки")
        seen.add(key)
        if not any(row[-n:]):
            continue
        require(all(row[-n:]),where+". Неполная запись")
        for value in row[-2:]:
            text(value,where,100)
        yield key,[ticks(t,"мм",where) for t in row[-n:-2]],row[-2],row[-1],where


def reconcile(identity, runs, rules, files):
    cuts,remnants = keys(identity,runs,rules)
    seen,measurements,issues,returns = defaultdict(list),[],[],[]
    def problem(code,where,detail):
        issues.append(dict(code=code,at=where,detail=detail))
    for key,nums,method,entry,where in recorded(files[0],CUT,cuts,6):
        p,rule = cuts[key]
        length,err,loss,dev = nums
        require(length>err>0 and loss>=dev and (dev>0 or rule.error==0),
                where+". Проверь положительную длину и границы ошибок")
        ok = True
        for code,value,error,nominal,tol in (
            ("BLANK",length,err,p.nominal,p.dev), ("KERF",loss,dev,rule.kerf,rule.error)):
            if abs(value-nominal)+error>tol:
                ok = False
                state = "вне допуска" if abs(value-nominal)-error>tol else "на границе допуска"
                problem(code, f"{key[1]} / {p.unit} / {p.mark}",state)
        seen[key[1]].append((length+loss,err+dev,ok))
        measurements.append(dict(reel=key[1],unit=p.unit,mark=p.mark,blank_mm=band(length,err),
                                 kerf_mm=band(loss,dev),method=method,entry=entry,ok=ok,
                                 length_mm=mm(length),error_mm=mm(err),allocation=key))
    for key,nums,method,entry,where in recorded(files[1],LEFT,remnants,4):
        run = remnants[key]
        r,actual = run.reel,seen[key[1]]
        left,error = nums
        require(left>=error and (error>0 or left==0),where+". Проверь остаток и границу ошибки")
        low,high,minimum = left-error,left+error,rules[r.material].keep
        complete = len(actual)==len(run.cuts)
        delta = (r.length-r.head-r.tail-left-sum(v[0] for v in actual)) if complete else None
        bound = (r.error+error+sum(v[1] for v in actual)) if complete else None
        if complete and abs(delta)>bound:
            problem("BALANCE",r.reel,"Длины с потерями не сходятся с исходной бухтой")
        if not complete or not all(v[2] for v in actual) or abs(delta)>bound:
            action = "до выяснения"
        elif high==0:
            action = "израсходовано"
        elif low>=minimum and low>0:
            action = "возврат"
        elif high<minimum:
            action = "короткий остаток"
        else:
            action = "перемерить"
            problem("RETURN_BORDER",r.reel,"Замер не определяет пригодность остатка")
        returns.append(dict(reel=r.reel,lot=r.lot,code=r.material.code,reading_mm=band(left,error),
                            length_mm=mm(left),error_mm=mm(error),minimum_mm=mm(minimum),
                            method=method,entry=entry,action=action,
                            spent_mm=band(sum(v[0] for v in actual),sum(v[1] for v in actual)) if complete else "",
                            residual_mm=mm(delta) if complete else "",bound_mm=mm(bound) if complete else ""))
    for name,actual,expect in (("Замеры заготовок",measurements,cuts),("Замеры остатков",returns,remnants)):
        if len(actual)!=len(expect):
            problem("UNRECORDED",name,f"Нет записей по {len(expect)-len(actual)} из {len(expect)}")
    return dict(measurements=measurements,returns=returns,issues=issues)

def trace_rows(measurements):
    """Retain the complete material, lot and sequential cut key with each observation."""
    for v in measurements:
        yield (*v["allocation"],v["length_mm"],v["error_mm"],v["method"],v["entry"])
