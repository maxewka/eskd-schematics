"""A planned set of operating documents. Roles, revisions, document copies and storage."""
from collections import Counter
import re

from fitmodel import Audit
from instruction_content import TITLE as IM_TITLE
from instruction_model import DOCS, PROFILE, ref
from shopdata import array, fields, integer, require, text, token


TITLE="Ведомость эксплуатационных документов"
HEADER=("Обозначение документа","Наименование документа","Количество экземпляров, шт.",
        "Номер экземпляра","Местонахождение")
SECTIONS=("Документация общая","Документация на составные части изделия","Перечень папок и футляров")
# The four supporting documents follow the order of this exercise's work order.
ORDER=("basis","assembly","mount","diagram","operating","manual","passport",
       "assignment","hardware","testing","workplace")
TOP=("profile designation revision product unit_revision basis medium paper layout selection title "
     "general component outside containers")
LABELS=dict(DOCS,basis=TITLE,manual=IM_TITLE,diagram="Схема электрическая подключения",
            module="Модуль индикации. Паспорт")


def split(document):
    text(document,"Запись ВЭ",54)
    code,sep,revision=document.partition(" ред. ")
    require(sep and document.count(sep)==1,"ВЭ. Для документа нужна одна редакция")
    text(code,"Обозначение документа",44)
    token(revision,r"[1-9][0-9]{0,2}","Редакция документа")
    return code,revision


def purpose(a,d,m,v):
    fields(v,TOP,"План ВЭ")
    for k,target in (("profile",PROFILE),("layout","ГОСТ Р 2.610-2019"),("medium","бумажный комплект"),
                     ("product",d["designation"]),("unit_revision",d["version"]),
                     ("basis",m["work_order"]),("designation",d["designation"]+"ВЭ")):
        a.match("VE_SCOPE",k,text(v[k],k,70),target)
    token(v["revision"],r"[1-9][0-9]{0,2}","Версия ВЭ")
    a.match("VE_ID","Выписка ИМ",ref(v["designation"],v["revision"]),m["ve"]["basis"])
    choice=fields(v["selection"],"basis separate record ongoing_entries reason","Состав ЭД")
    require(type(choice["ongoing_entries"]) is bool,"ВЭ. Уточни необходимость текущих записей")
    a.match("VE_STANDARD","Комплект",text(choice["basis"],"Основание"),m["composition"])
    text(choice["reason"],"Основание выбора ПС",240)
    entries=[text(item,"Вид ЭД",8) for item in array(choice["separate"],"Самостоятельные ЭД",1,16)]
    require(len(entries)==len(set(entries)),"Повтор самостоятельного ЭД")
    principal=[code for code in entries if code in ("ПС","ФО","ЭТ")]
    a.match("VE_PRINCIPAL","Основные показатели",principal,[text(choice["record"],"Вид документа",4)])
    a.match("VE_RECORD","Текущие записи",choice["ongoing_entries"],False)
    a.match("VE_SET","Профиль изделия",entries,["РЭ","ИМ","ПС"])
    title=fields(v["title"],"product_name organization classification","Титул")
    for k,what in (("product_name","product"),("organization","organization")):
        a.match("VE_TITLE",k,text(title[k],"Титул"),d[what])
    # No classification evidence has been issued for this synthetic product.
    if title["classification"] is not None:
        a.match("VE_CLASS","Код продукции",text(title["classification"],"Код продукции"),
                "требуется независимый источник кода продукции")


def places(a,v):
    """The indexing number belongs to the folder name. The copy number is optional."""
    boxes={}
    outside=text(v["outside"],"Внешняя упаковка",22)
    allowed={"Папка":"П","Футляр":"Ф"}
    for record in array(v["containers"],"Папки и футляры",1,10):
        fields(record,"type index copy place","Папка или футляр")
        kind=text(record["type"],"Вид укладки",12)
        require(kind in allowed,"Проверь вид папки или футляра")
        index=integer(record["index"],"Номер папки или футляра",1,99)
        code=allowed[kind]+str(index)
        require(code not in boxes,"Повтор места "+code)
        if record["copy"] is not None:
            integer(record["copy"],"Номер экземпляра",1,999)
        place=text(record["place"],"Где лежит "+code,12)
        boxes[code]=dict(record,code=code,name=f"{kind} № {index}",place=place)
    require(outside not in {x["name"] for x in boxes.values()},"Упаковка и её содержимое совпадают")
    a.match("VE_CONTAINERS","Порядок папок и футляров",list(boxes),["П1","П2","Ф1"])
    for key,box in boxes.items():
        seen=set()
        parent=key
        while parent!="коробка":
            require(parent not in seen,"Цикл вложения папок и футляров")
            require(parent in boxes,"Неизвестное место для "+key)
            seen.add(parent)
            parent=boxes[parent]["place"]
        a.match("VE_CONTAINER",box["name"],box["place"],"Ф1" if box["type"]=="Папка" else "коробка")
    return boxes


def component(a,d,v):
    rec=fields(v["component"],"position name supplier_id basis document","Составная часть")
    at=integer(rec["position"],"Позиция составной части")
    a.match("VE_PART","Источник",text(rec["basis"],"Основание составной части"),v["basis"])
    found=[p for p in d["parts"] if p["position"]==at]
    a.match("VE_PART","Позиция модуля",[p["role"] for p in found],["module"])
    if found:
        a.match("VE_PART","Наименование модуля",text(rec["name"],"Модуль"),found[0]["type"])
    code=text(rec["supplier_id"],"Условное обозначение модуля",24)
    require(isinstance(rec["document"],dict),"Документ составной части")
    return code,rec["document"]


def documents(a,d,m,c,v,boxes):
    module_code,part=component(a,d,v)
    registry={**m["ve"],"module":ref(module_code+"ПС","1")}
    names=dict(LABELS,assembly=c["name"]+". Сборочный чертёж")
    entries=array(v["general"],"Документация общая",1,32)
    docs=[]
    used=set()
    for i,rec in enumerate([*entries,part]):
        fields(rec,"role document name count copies","Документ в ВЭ")
        role=text(rec["role"],"Назначение документа",18)
        code,version=split(rec["document"])
        name=text(rec["name"],"Наименование документа",100)
        if re.search(r"[-‐‑–—−]\s*ЛУ$",code,re.I) or "лист утверждения" in name.lower():
            a.match("VE_APPROVAL",code,"Лист утверждения","исключить из ВЭ")
        require(code not in used,"Повтор обозначения в ВЭ "+code)
        used.add(code)
        if role not in registry:
            a.match("VE_ROLE",code,role,"согласовать состав с ИМ")
        else:
            a.match("VE_REFERENCE",role,rec["document"],registry[role])
            a.match("VE_NAME",code,name,names[role])
        qty=integer(rec["count"],"Тираж "+code,1,99)
        copies=array(rec["copies"],"Экземпляры "+code,1,20)
        a.match("VE_QUANTITY",code,len(copies),qty)
        numbers=set()
        for item in copies:
            fields(item,"number place","Экземпляр "+code)
            num=integer(item["number"],"Номер экземпляра",1,999)
            require(num not in numbers,"Повтор номера экземпляра "+code)
            numbers.add(num)
            location=text(item["place"],"Место документа",12)
            require(location in boxes,"Нет места для "+code)
            a.match("VE_FOLDER",code,boxes[location]["type"],"Папка")
        docs.append(dict(rec,section=int(i==len(entries)),code=code,version=version))
    roles=[item["role"] for item in docs]
    require(len(set(roles))==len(roles),"ВЭ. Повтор назначения документа")
    a.match("VE_FIRST","Первая запись",roles[0],"basis")
    a.match("VE_ORDER","Документация общая",roles[:-1],list(ORDER))
    a.match("VE_PART","Документация на составные части",roles[-1],"module")
    a.match("VE_COVERAGE","Выписка ИМ",sorted(set(registry)-set(roles)),[])
    # Both folders must be usable by their intended readers. This is a local task condition.
    local=Counter((k["role"],copy["place"]) for k in docs for copy in k["copies"])
    for folder,expected in (("П1",set(ORDER)-{"passport"}),("П2",{"basis","operating","passport","module"})):
        actual={k:n for (k,place),n in local.items() if place==folder}
        a.match("VE_DISTRIBUTION",folder,actual,dict.fromkeys(sorted(expected),1))
    return docs


def audit(data,m,v):
    d,c=data[2],data[6]
    a=Audit()
    purpose(a,d,m,v)
    boxes=places(a,v)
    docs=documents(a,d,m,c,v,boxes)
    return a.issues,docs,boxes


def register(docs,boxes,outside):
    """Table 28. The heading occupies only the document-name column."""
    for i,heading in enumerate(SECTIONS):
        yield ("",heading,"","","")
        if i<2:
            for d in docs:
                if d["section"]==i:
                    copies=d["copies"]
                    yield (d["code"], d["name"], str(d["count"]),
                           ", ".join(str(x["number"]) for x in copies),
                           "\n".join(boxes[x["place"]]["name"] for x in copies))
        else:
            for b in boxes.values():
                location=outside if b["place"]=="коробка" else boxes[b["place"]]["name"]
                yield ("—", b["name"], "1", str(b["copy"] or ""), location)
