"""Empty workbench forms and optional evidence reconciliation, never inferred measurements."""
from collections import defaultdict
from math import pi

import cable_checks
from shopdata import number, require, table, text, tolerance, token, write_csv

RECORDS = ("continuity.csv", "survey.csv", "inspection.csv")
ID = ("Состав SHA-256", "Изделие", "Ред.")
EVIDENCE = ("Образец", "Основание", "Запись")
SURVEY = ID+("Проводник", "Код", "Параметр", "Мин., мм", "Макс., мм",
             "Значение, мм", "Граница ошибки ±, мм")+EVIDENCE
INSPECTION = ID+("Место", "Критерий", "Наблюдение")+EVIDENCE
EPS = 1e-8


def dimensions(panel):
    d,m,t = panel.job,panel.base,panel.terminal
    dev = 2*m["block_dev"]
    for wire in sorted(d["wires"],key=lambda w:int(w["mark"])):
        mark = wire["mark"]
        part = panel.parts[wire["pos"]]
        slot = panel.slots[wire["slot"]]
        span = panel.pins[wire["b"]][0]-panel.pins[wire["a"]][0]
        yield mark,"OD","Диаметр по изоляции",tolerance(part["od"],mark)
        yield mark,"L","Длина до зачистки",tolerance(d["cut"],mark)
        yield mark,"S","Между вводами по X",(span-dev,span+dev)
        for i,k in enumerate(("a","b"),1):
            where = wire[k]
            yield mark,"Z"+str(i),"Зачистка у "+where,tolerance(d["strip"],mark)
            yield mark,"D"+str(i),"Глубина ввода у "+where,tolerance(t["depth"],mark)
            yield mark,"H"+str(i),"Смещение от оси "+where,tolerance(d["offset"],mark)
            x = slot["x"][i-1]
            yield mark,"X"+str(i),"Ось в пазу со стороны "+where,(x-d["forming_dev"],x+d["forming_dev"])
        for i in range(1,5):
            yield mark,"R"+str(i),f"Радиус {i} от {wire['a']} по оси",tolerance(d["bend_axis"],mark)


def observations(panel):
    yield "Основание",panel.base["plate"]["code"]+" и сторона монтажа подтверждены"
    for b in panel.blocks:
        pins = ", ".join(map(str,b["pins"]))
        yield b["ref"],"Марка "+b["code"]+", выводы сверху вниз "+pins
    for p in panel.spares:
        yield p,"Вывод свободен"
    for wire in sorted(panel.job["wires"],key=lambda w:int(w["mark"])):
        label = "Провод "+wire["mark"]
        yield label,"Марка "+panel.parts[wire["pos"]]["code"]+", оба паза "+wire["slot"]+" заняты"
        for k in ("a","b"):
            yield wire[k],"Все проволоки целы, находятся в зажиме, зажим закрыт"
    yield "Панель","Нет натяжения, защемления, повреждения изоляции и посторонних предметов"


def forms(folder, panel, identity):
    d = panel.job
    prefix = (cable_checks.set_id(identity),d["designation"],d["revision"])
    pairs = cable_checks.matrix(panel.matrix_source)
    write_csv(folder/RECORDS[0],cable_checks.RECORD,(
        (*prefix,a,b,expected,"","","","") for (a,b),expected in pairs.items()))
    write_csv(folder/RECORDS[1],SURVEY,(
        (*prefix,mark,code,title,number(lo),number(hi),"","","","","")
        for mark,code,title,(lo,hi) in dimensions(panel)))
    write_csv(folder/RECORDS[2],INSPECTION,(
        (*prefix,place,criterion,"","","","") for place,criterion in observations(panel)))


def measurement(value, where):
    value = token(value, r"[0-9]{1,5}(?:[.,][0-9]{1,6})?", where+". Введи число в мм")
    return float(value.replace(",","."))


def decimal(x):
    return f"{x:.6f}".rstrip("0").rstrip(".").replace(".",",")


def reconcile_length(observed, block_dev):
    """Residual bounds combine independent absolute errors, not RMS uncertainties."""
    factor = 2-pi/2
    terms = {"L":1, "S":-1, "H1":-1, "H2":-1, "D1":-1, "D2":-1,
             **{"R"+str(i):factor for i in range(1,5)}}
    if not terms.keys()<=observed.keys():
        return None
    diff = sum(k*observed[n][0] for n,k in terms.items())
    error = sum(abs(k)*observed[n][1] for n,k in terms.items())
    a,b = observed["H1"],observed["H2"]
    return dict(residual=diff, error=error, possible=abs(diff)<=error+EPS,
                aligned=abs(a[0]-b[0])<=2*block_dev+a[1]+b[1]+EPS)


def reconcile(files, panel, identity):
    d = panel.job
    continuity = cable_checks.reconcile(files[RECORDS[0]],d,panel.matrix_source,identity)
    unit = continuity["specimen"]
    prefix = (cable_checks.set_id(identity),d["designation"],d["revision"])
    issues = list(continuity["issues"])
    results, visual, closure = [], [], []
    observed = defaultdict(dict)
    def problem(code, at, detail):
        issues.append(dict(code=code,at=at,detail=detail))

    def filled(name, header, plan):
        nonlocal unit
        seen = set()
        for line,row in table(files[name],header):
            where = f"{name}, строка {line}"
            key = tuple(row[:8 if header==SURVEY else 5])
            require(key in plan,where+". Другой состав, адрес, критерий или предел")
            require(key not in seen,where+". Повтор строки")
            seen.add(key)
            tail = row[len(key):]
            if not any(tail):
                continue
            require(all(tail),where+". Неполная запись наблюдения")
            sample, basis, entry = tail[-3:]
            for value in (sample,basis,entry):
                text(value,where,120)
            unit = unit or sample
            require(sample==unit,where+". Смешаны разные образцы")
            yield key, tail[:-3], basis, entry, where

    specs = {(*prefix,mark,code,title,number(lo),number(hi)):(lo,hi)
             for mark,code,title,(lo,hi) in dimensions(panel)}
    for key, values, basis, entry, where in filled(RECORDS[1],SURVEY,specs):
        mark,code = key[3:5]
        value,err = (measurement(v,where) for v in values)
        require(err>0,where+". Задай положительную границу ошибки")
        low,high = specs[key]
        a,b = value-err,value+err
        observed[mark][code] = (value,err)
        status = "в пределах"
        if a<low-EPS or b>high+EPS:
            outside = b<low-EPS or a>high+EPS
            status = "вне поля" if outside else "пересекает границу"
            problem("OUTSIDE" if outside else "BORDER",mark+" / "+code,status)
        results.append(dict(mark=mark,code=code,value=value,error=err,lo=low,hi=high,
                            status=status,basis=basis,entry=entry))
    for mark,values in observed.items():
        check = reconcile_length(values,panel.base["block_dev"])
        if check:
            closure.append(dict(mark=mark,**check))
            if not check["possible"]:
                problem("PATH_MISMATCH",mark,"Невязка длины "+decimal(check["residual"])+
                        " мм превышает границу ±"+decimal(check["error"])+" мм")
            if not check["aligned"]:
                problem("DATUM",mark,"Различие двух смещений больше допуска взаимного положения вводов")
    checks = {(*prefix,point,criterion) for point,criterion in observations(panel)}
    for key, values, basis, entry, where in filled(RECORDS[2],INSPECTION,checks):
        status, = values
        require(status in ("подтверждено","отклонение"),where+". Укажи «подтверждено» или «отклонение»")
        if status=="отклонение":
            problem("VISUAL",key[3],key[4])
        visual.append(dict(point=key[3],criterion=key[4],status=status,basis=basis,entry=entry))
    for label, recorded, expected in (("Замеры",len(results),len(specs)),("Осмотр",len(visual),len(checks))):
        if recorded<expected:
            problem("UNCHECKED",label,f"Нет записей по {expected-recorded} из {expected} проверок")
    return dict(sample=unit,continuity=continuity,measurements=results,visual=visual,
                closure=closure,issues=issues)
