"""Declared operating-document scope and independent limits of the panel exercise."""
from decimal import Decimal
from math import hypot

from fitmodel import Audit
from shopdata import array, fields, integer, interval, require, scalar, text, token


PROFILE="Учебный пример. Для производства не применять"
HEADER=("profile edition composition designation revision product unit_revision site sensor assembly "
        "separate_crew separate_reason work_order crew ve environment tightening contacts tester operation")
DOCS={
    "manual":"Инструкция по монтажу",
    "operating":"Руководство по эксплуатации",
    "passport":"Паспорт",
    "mount":"Монтажный чертёж",
    "diagram":"Схема подключения",
    "assembly":"Сборочный чертёж кабеля",
    "workplace":"Безопасность работ на участке",
    "testing":"Методика проверки",
    "hardware":"Крепёж и скобы",
    "assignment":"Задание на монтаж"
}
TOOLS="part tool torque_Nm range_Nm set_Nm error_Nm sequence"
TESTER=("basis instrument voltage_max_V current_max_mA closed_max_ohm open_min_Mohm "
        "closed_error_ohm open_error_Mohm open_lower_Mohm")
OP=("basis warranty_basis start_mark stop_mark power_mark all_on_s step_s response_max_s timer_error_s "
    "adjustment run_in acceptance warranty_months")


def ref(code,rev):
    return f"{code} ред. {rev}"


def decimal(x):
    return Decimal(str(x))


def positive(x,label,maximum=100):
    return decimal(scalar(x,label,.0001,maximum))


def bounds(value,where,minimum=.0001,maximum=100):
    low,high=map(decimal,interval(value,where,minimum,maximum))
    require(low<high,where+". Нужен непустой диапазон")
    return low,high


def link(a,manual,d,f,p,r,c,ext):
    """Treat the VE extract as a separate declaration, not as proof of delivery."""
    m=fields(manual,HEADER,"ИМ")
    for field in HEADER.split()[:9]+["work_order"]:
        text(m[field],"ИМ. "+field,70)
    for name,want in (("profile",PROFILE),("edition","ГОСТ Р 2.610-2019"),("composition","ГОСТ Р 2.601-2019"),
                      ("designation",d["designation"]+"ИМ"),("product",d["designation"]),
                      ("unit_revision",d["version"]),("site",ref(p["code"],p["revision"])),
                      ("sensor",ref(p["sensor"],p["sensor_revision"])),
                      ("assembly",ref(c["designation"],c["revision"]))):
        a.match("IM_BINDING",name,m[name],want)
    require(type(m["separate_crew"]) is bool,"ИМ. Укажи, кто выполняет работы")
    if not m["separate_crew"]:
        a.match("IM_PERSONNEL","Исполнитель работ","будущий эксплуатирующий персонал",
                "помести сведения в РЭ и пересмотри комплект")
    require(isinstance(m["separate_reason"],str),"Основание отдельной ИМ следует указать текстом")
    if not m["separate_reason"]:
        a.match("IM_RATIONALE","Отдельная ИМ","нет обоснования",
                "укажи, почему нецелесообразно или невозможно включить сведения в РЭ")
    else:
        text(m["separate_reason"],"Основание отдельной ИМ",260)
    ve=fields(m["ve"],{"basis",*DOCS},"Выписка ВЭ")
    for k,item in ve.items():
        text(item,"ВЭ. "+k,50)
    require(len({item.partition(" ред. ")[0] for item in ve.values()})==len(ve),"Выписка ВЭ. Повтор документа")
    for key,suffix in (("basis","ВЭ"),("operating","РЭ"),("passport","ПС")):
        a.match("IM_ED",key,ve[key].partition(" ред. ")[0],d["designation"]+suffix)
    for k,item in ve.items():
        code,sep,revision=item.partition(" ред. ")
        require(sep and item.count(" ред. ")==1,"ВЭ. Укажи редакцию "+k)
        text(code,"ВЭ. Обозначение "+k,44)
        token(revision,r"[1-9][0-9]{0,2}","ВЭ. Редакция "+k)
    for k,want in (("assignment",m["work_order"]),("manual",ref(m["designation"],m["revision"])),
                   ("mount",ref(d["designation"]+"МЧ",d["version"])),("diagram",r["basis"]),
                   ("assembly",ref(c["designation"]+"СБ",c["revision"])),("hardware",f["hardware_basis"])):
        a.match("IM_VE",k,ve[k],want)
    for k in ("manual","mount"):
        a.match("IM_E5",k,ve[k],ext[k])
    a.match("IM_TOOL_SOURCE","Скоба",r["guide_basis"],ve["hardware"])


def procedures(a,m,d,f,p,r,c,ext):
    crew=fields(m["crew"],"basis performer reviewer skills","Бригада")
    a.match("IM_SOURCE","Бригада",text(crew["basis"],"Основание допуска"),m["work_order"])
    a.match("IM_CREW","Состав бригады",crew,
            dict(basis=m["work_order"],performer="монтажник",reviewer="наладчик",
                 skills="монтаж щитов, безопасное отключение и измерения"))
    env=fields(m["environment"],"basis temperature_C humidity_percent location other_sources","Среда")
    a.match("IM_SOURCE","Место работ",text(env["basis"],"Основание условий"),m["ve"]["workplace"])
    bounds(env["temperature_C"],"Температура",1,40)
    bounds(env["humidity_percent"],"Влажность",1,95)
    a.match("IM_SITE","Условия",text(env["location"],"Условия"),
            "сухое учебное помещение без взрывоопасной среды")
    require(type(env["other_sources"]) is bool,"Проверь данные об источниках")
    a.match("IM_ENERGY","Посторонние источники",env["other_sources"],False)
    service=fields(m["contacts"],set(ext["service"]),"Интерфейс")
    require(type(service["external_voltage"]) is bool,"Проверь запрет внешнего напряжения")
    for k in ("poll_max_V","poll_max_mA"):
        positive(service[k],k)
    a.match("IM_SIGNAL","Режим Э5",service,ext["service"])
    a.match("IM_SIGNAL","Опрос",service,dict(mode="сухие контакты",channels=["А","Б"],
            normal="разомкнуты",common="Общий",supply="встроенный отключаемый изолированный источник",
            external_voltage=False,poll_max_V=3,poll_max_mA=1))
    # A specific exercise. Never silently keep these steps for a different interface.
    a.match("IM_ORIENTATION","Ориентация",p["orientation"],"клавиши снизу")
    a.match("IM_HARDWARE","Крепёж в поставке прибора",d["fixings_included"],False)
    a.match("IM_ENDS","Места подключения",[e["reference"] for e in r["ends"]],["XP1","XS1"])
    a.match("IM_ENDS","Разъёмы",[e["opposite"] for e in r["ends"]],["XS5","XP4"])
    a.match("IM_SHIELD","Экран",[e["shield"] for e in r["ends"]],["изолировать","корпус"])
    for e in r["ends"]:
        pins=e["nets"]
        a.match("IM_SPARE","Контакты "+e["reference"],sorted(pins),["1","2","3","4"])
        a.match("IM_FREE","Свободное место "+e["reference"],[n for n in pins if pins[n] is None],["4"])
        a.match("IM_SIGNALS","Названия "+e["reference"],sorted(k for k in pins.values() if k),
                ["А","Б","Общий"])
    a.match("IM_SPARE","Номер резервной жилы",sorted(c["cable"]["spares"]),["4"])
    a.match("IM_CLIPS","Число скоб",len(p["guides"]),2)
    a.match("IM_WASHER","Резьба",f["nut_thread"],"М4×0,7-6H")
    o=fields(m["operation"],OP,"Опробование")
    for k,target in (("basis","operating"),("warranty_basis","passport")):
        a.match("IM_SOURCE",target,text(o[k],"Основание "+k),m["ve"][target])
    keys=[text(o[key+"_mark"],"Надпись",14) for key in ("start","stop","power")]
    require(not any("«" in s or "»" in s or "  " in s for s in keys),"Проверь оформление надписей")
    require(len(set(keys+["А","Б"]))==5,"Повтор надписи на индикаторе")
    for k,want in (("run_in","обкатка для этого исполнения заданием не предусмотрена"),
                   ("adjustment","заводская настройка, регулирование на месте не предусмотрено"),
                   ("acceptance","акт монтажа и проверки с приложениями")):
        a.match("IM_PROFILE",k,text(o[k],k,140),want)
    integer(o["warranty_months"],"Условие ПС, месяцев",1,120)
    error=positive(o["timer_error_s"],"Погрешность регистрации, с")
    response=positive(o["response_max_s"],"Отклик, с")
    for k in ("step_s","all_on_s"):
        low,high=bounds(o[k],k)
        if high-low<=2*error:
            a.match("IM_TIMER",k,str(high-low),"ширина больше двух погрешностей")
        if k=="step_s" and low<=response:
            a.match("IM_HOLD",k,str(low),"дольше предельного времени отклика")
    require(error<response,"Невозможно подтвердить время отклика")


def tightening(a,m,f,p,r):
    group=fields(m["tightening"],"basis nuts clips","Затяжка")
    a.match("IM_SOURCE","Затяжка",text(group["basis"],"Основание момента"),m["ve"]["hardware"])
    for k,count,expected in (("nuts",4,f["nut_code"]),("clips",2,r["guide_code"])):
        it=fields(group[k],TOOLS+(" thread" if k=="nuts" else ""),k)
        a.match("IM_FASTENER",k,text(it["part"],k),expected)
        text(it["tool"],k+". Инструмент",16)
        raw=array(it["sequence"],k+". Порядок",count)
        order=[integer(i,k+". Номер",1,count) for i in raw]
        require(sorted(order)==list(range(1,count+1)),k+". Повтор или пропуск места")
        if k=="nuts":
            a.match("IM_FASTENER",k+". Резьба",text(it["thread"],k),f["nut_thread"])
            a.match("IM_KEY",k+". Инструмент",it["tool"],f["tool"]["code"])
            holes={pt["number"]:[pt[axis][0] for axis in ("x","y")] for pt in p["holes"]}
            def distance(i,j):
                return hypot(*(u-v for u,v in zip(holes[i],holes[j])))
            for i,j in (order[:2],order[2:]):
                if distance(i,j)!=max(distance(i,other) for other in order if other!=i):
                    a.match("IM_SEQUENCE",k,order,"обе пары по диагонали")
        else:
            a.match("IM_SEQUENCE",k,order,[1,2])
        low,high=bounds(it["torque_Nm"],k+". Момент")
        start,end=bounds(it["range_Nm"],k+". Диапазон инструмента")
        target=positive(it["set_Nm"],k+". Уставка")
        error=positive(it["error_Nm"],k+". Погрешность")
        if not (start<=target-error and target+error<=end):
            a.match("IM_TOOL_RANGE",k,str(target),"уставка с погрешностью в рабочем диапазоне ключа")
        if not (low<=target-error and target+error<=high):
            a.match("IM_TORQUE",k,str(target),"весь интервал в пределах момента соединения")


def measurement(a,m):
    t=fields(m["tester"],TESTER,"Измеритель")
    a.match("IM_SOURCE","Методика",text(t["basis"],"Методика"),m["ve"]["testing"])
    text(t["instrument"],"Измеритель сопротивления",16)
    for k,key in (("voltage_max_V","poll_max_V"),("current_max_mA","poll_max_mA")):
        if positive(t[k],k)>decimal(m["contacts"][key]):
            a.match("IM_TEST",k,t[k],"не выше "+str(m["contacts"][key]))
    close=positive(t["closed_max_ohm"],"Сопротивление замкнутой цепи")
    opened=positive(t["open_min_Mohm"],"Сопротивление разомкнутой цепи")
    low_error=positive(t["closed_error_ohm"],"Ошибка низкого диапазона")
    high_error=positive(t["open_error_Mohm"],"Ошибка высокого диапазона")
    lower=positive(t["open_lower_Mohm"],"Подтверждённая нижняя граница",1000)
    require(close<opened*1000000,"Критерии цепей перекрываются")
    if low_error>=close or lower-high_error<opened:
        a.match("IM_OHM","Измеритель",t["instrument"],"различать оба предела с погрешностью")


def audit(data,manual):
    _,_,d,f,p,r,c,*_,ext=data
    a=Audit()
    link(a,manual,d,f,p,r,c,ext)
    procedures(a,manual,d,f,p,r,c,ext)
    tightening(a,manual,f,p,r)
    measurement(a,manual)
    return a.issues
