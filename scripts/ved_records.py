"""One blank observation per proposed physical copy, folder and case."""
from collections import Counter

from ved_folders import check_volume
from shopdata import require, table, text, token, write_csv


HEADER=("Состав SHA-256","Код","Обозначение","Ред.","Наименование","Экземпляр по плану",
        "Где по плану","Далее по плану","Предъявление макета","В наличии","Экземпляр по факту",
        "Где найдено","Комплект №","Запись","Листов в папке")
MATCH="совпадает с планом"
MISSING="нет записи"


def locations(key,boxes,outside):
    while key!="коробка":
        yield boxes[key]["name"]
        key=boxes[key]["place"]
    yield outside


def plan(docs,boxes,outside,proofs,key):
    result={}
    status={p["role"]:p["status"] for p in proofs}
    for i,d in enumerate(docs,1):
        for rec in d["copies"]:
            code=f'D{i:02}-{rec["number"]}'
            where,*rest=locations(rec["place"],boxes,outside)
            result[code]=[key,code,d["code"],d["version"],d["name"],str(rec["number"]),where,
                          " / ".join(rest),status[d["role"]]]
    for i,box in enumerate(boxes.values(),1):
        code=f'P{i:02}'
        where,*rest=locations(box["place"],boxes,outside)
        result[code]=[key,code,"—","",box["name"],str(box["copy"] or ""),where,
                      " / ".join(rest),"Тара"]
    require(len(result)==sum(d["count"] for d in docs)+len(boxes),"ВЭ. Потеряна строка укладки")
    return result


def blank(path,expected):
    write_csv(path,HEADER,([*rec,"","","","","",""] for rec in expected.values()))


def compare(path,expected,folders):
    """The check cannot sign off shipment, validate originals or infer an unobserved copy."""
    by_name={f["name"]:f for f in folders}
    issues=[]
    outcomes={}
    observed=0
    sample=None
    copies=Counter()
    for n,row in table(path,HEADER):
        where="Укладка, строка "+str(n)
        code=row[1]
        require(code in expected and code not in outcomes,where+". Повтор или чужой код")
        require(row[:9]==expected[code],where+". Подмена плана или другой комплект исходников")
        present,number,place,unit,source,sheets=row[9:]
        outcomes[code]=MISSING
        if not present:
            require(not number and not place and not sheets,where+". Укажи наличие")
            continue
        observed+=1
        require(present in ("да","нет"),where+". Отметь наличие словами «да» или «нет»")
        text(unit,where+". Комплект №")
        text(source,where+". Укажи первичную запись",128)
        sample=sample or unit
        require(sample==unit,where+". Смешаны разные экземпляры комплекта")
        if present=="нет":
            require(not number and not place and not sheets,where+". Для отсутствующей позиции оставь факт пустым")
            outcome="отсутствует"
        else:
            text(place,where+". Укажи фактическое место")
            if row[4] in by_name:
                token(sheets,r"[1-9][0-9]{0,4}",where+". Укажи число листов в папке")
            else:
                require(not sheets,where+". Число листов заполняют только для папки")
            if number or expected[code][5]:
                token(number,r"[1-9][0-9]{0,2}",where+". Номер экземпляра")
            copies[(row[2],row[4],number)]+=1
            if number!=row[5]:
                outcome="иной экземпляр"
            elif place!=row[6]:
                outcome="иное место"
            else:
                outcome=MATCH
        if outcome!=MATCH:
            issues.append(dict(code="VE_PACK",at=code+" "+row[4],actual=outcome,expected=row[6]))
        if sheets:
            folder=by_name[row[4]]
            issue=check_volume(row[4],int(sheets),folder)
            if issue:
                issues.append(issue)
                if outcome==MATCH:
                    outcome="проверить объём"
            folder["actual"]=int(sheets)
        outcomes[code]=outcome
    require(all(n==1 for n in copies.values()),"Один и тот же экземпляр учтён несколько раз")
    missing=[k for k in expected if outcomes.get(k,MISSING)==MISSING]
    if missing:
        issues.append(dict(code="VE_UNCHECKED",at="Укладка",actual=len(missing),expected="нет пропусков"))
    return issues,dict(observed=observed,matching=list(outcomes.values()).count(MATCH),missing=missing,
                       outcomes={k:outcomes.get(k,MISSING) for k in expected})
