"""Specification data for a primary electronic document. Explicit section and procurement basis."""
from collections import Counter, defaultdict

from shopdata import array, fields, integer, number, require, scalar, text, token
from wiring import natural

DOC="Документация"
STD="Стандартные изделия"
OTHER="Прочие изделия"
MAT="Материалы"
KITS="Комплекты"
OWN=("Комплексы","Сборочные единицы","Детали")
ORDER=(DOC,*OWN,STD,OTHER,MAT,KITS)
UNITS=("мм","см","м","м²","м³","г","кг","мл","л","шт.")
HEADER=("Формат","Зона","Поз.","Обозначение","Наименование","Кол.","Примечание")


def format_cell(item,where):
    require(item["media"] in ("ДЭ","ДБ"),where+". Укажи форму записываемого документа")
    if item["media"]=="ДЭ":
        require(item["format"]=="",where+". В этом профиле для ДЭ формат остаётся пустым")
    else:
        token(item["format"],r"А[0-4]",where+". Нужен один основной формат ДБ с кириллической А")
    return item["format"]


def check_refs(values,count,all_refs,where):
    refs=array(values,where,0,500)
    for ref in refs:
        token(ref,r"[A-Z]{1,6}[1-9][0-9]{0,5}",where+". Позиция Э3")
        require(ref not in all_refs,where+". Повтор позиции Э3 "+ref)
        all_refs.add(ref)
    require(not refs or len(refs)==count,where+". Сверь число экземпляров и позиции Э3")
    require(refs==sorted(refs,key=natural),where+". Укажи позиции Э3 в возрастающем порядке")
    return ", ".join(refs)


def validate(data):
    fields(data,"designation name revision organization sections","Спецификация")
    for k in ("designation","name","organization"):
        text(data[k],k,70)
    code=data["designation"]
    text(data["revision"],"Версия",3)
    entries=[]
    previous=-1
    last_pos=0
    all_refs=set()
    ids=set()
    for section in array(data["sections"],"Разделы",1,len(ORDER)):
        fields(section,"title items","Раздел")
        title=section["title"]
        require(title in ORDER,"Вид раздела не поддержан")
        require(ORDER.index(title)>previous,title+". Нарушен порядок или повтор раздела")
        previous=ORDER.index(title)
        for i,item in enumerate(array(section["items"],title,1,1000),1):
            where=f"{title}, запись {i}"
            required={
                DOC:"media format designation name note",
                KITS:"media format designation name count note",
                STD:"pos name document count refs note",
                OTHER:"pos name code document count refs note",
                MAT:"pos name code document count unit note",
            }.get(title,"pos media format designation name count refs note")
            fields(item,required,where)
            name=text(item["name"],where,180)
            note=item["note"]
            if note!="":
                text(note,where,100)
            pos=fmt=designation=qty=refs=""
            if "pos" in item:
                position=integer(item["pos"],where)
                require(position>last_pos,where+". Позиции нужны в возрастающем порядке без повторов")
                last_pos=position
                pos=str(position)
            if "media" in item:
                fmt=format_cell(item,where)
                designation=text(item["designation"],where,60)
                require(designation!=code,where+". Саму спецификацию и изделие в его состав не вносят")
                identity=(title,designation)
            else:
                source=text(item["document"],where+". Основание поставки",72)
                article=text(item["code"],where,50) if "code" in item else ""
                identity=(title,article or name,source)
                name=" ".join(x for x in (name,article,source) if x)
            require(identity not in ids,where+". Повтор позиции номенклатуры. Сверь и объедини количество")
            ids.add(identity)
            if title==MAT:
                require(item["unit"] in UNITS,where+". Проверь единицу измерения")
                qty=number(scalar(item["count"],where,0.0001,10000000))+" "+item["unit"]
            elif title!=DOC:
                qty=str(integer(item["count"],where,1,99999))
            if "refs" in item:
                refs=check_refs(item["refs"],item["count"],all_refs,where)
            notes=". ".join(x for x in (refs,note) if x)
            entries.append(dict(section=title,item=item,cells=(fmt,"",pos,designation,name,qty,notes)))
    return entries


def check_assembly(data,entries,model,control,parts,schedule):
    """Match electrical references and stock to independent lines, without generating the inputs."""
    from cable_model import audit
    for key in ("designation","name","revision","organization"):
        require(data[key]==model[key],"Сборка и спецификация отличаются. Проверь "+key)
    audit_result=audit(model,control,parts,schedule)
    require(not audit_result["issues"],"В самой сборке есть расхождения. "+str(audit_result["issues"][:3]))
    contacts=defaultdict(list)
    for ref,port in model["ports"].items():
        contacts[port["pos"]].append(ref)
    docs=[e["item"] for e in entries if e["section"]==DOC]
    require(len(docs)==1 and docs[0]["designation"]==data["designation"]+"СБ" and
            docs[0]["name"]=="Сборочный чертеж" and docs[0]["media"]=="ДЭ",
            "Для этого учебного комплекта проверь единственный СБ в документации")
    present=set()
    for entry in entries:
        item,title=entry["item"],entry["section"]
        if title==DOC:
            continue
        require(title in (MAT,OTHER),"В профиле жгута используются только покупные изделия и материалы")
        pos=item["pos"]
        where=f"Поз. {pos}"
        require(pos in parts,where+". Лишняя позиция в спецификации")
        part=parts[pos]
        require(title==(MAT if part["unit"]=="мм" else OTHER),where+". Проверь раздел")
        require(item["document"]==model["catalog"],where+". Другой документ поставки")
        require(item["code"]==part["code"] and item["name"]==part["label"],where+". Проверь наименование и код")
        require(item["count"]==part["quantity"] and item.get("unit","шт.")==part["unit"],
                where+". Количество или единица отличается от состава")
        require(sorted(item.get("refs",[]))==sorted(contacts[pos]),where+". Проверь обозначения соединителей")
        present.add(pos)
    require(set(parts)==present,f"Нет позиций сборки {sorted(set(parts)-present)}")
    return dict(positions=len(present),parts=dict(Counter(e["section"] for e in entries)),
                refs=sum(map(len,contacts.values())),cuts=len(audit_result["cuts"]))
