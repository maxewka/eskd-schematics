"""Empty point-by-point forms for the exercise and conservative record comparison."""
from dataclasses import dataclass
from decimal import Decimal
import re

from cable_checks import field_matrix, matrix, CLOSED, OPEN
from instruction_model import decimal
from shopdata import number, require, table, text, write_csv

RECORD=("Состав SHA-256","ИМ","Ред.","Код","Пункт ИМ","Что проверить","Критерий",
        "Ед.","Макс. погрешность ±","Показание","Погрешность ±","Узел №","Кабель №","Средство","Запись")
STATES=("нет","А","А и Б","Б","нет")
YES="да"
PASS="в пределах"
FAIL="отклонение"
BORDER="неопределённость"
EMPTY="нет записи"


def fmt(v):
    return number(float(v))


@dataclass(frozen=True)
class Point:
    clause: str
    where: str
    unit: str=""
    low: Decimal=None
    high: Decimal=None
    max_error: Decimal=None
    state: str=YES
    relation: str=""

    @property
    def target(self):
        if not self.unit:
            return self.state
        if self.low is None:
            return "≤"+fmt(self.high)
        if self.high is None:
            return "≥"+fmt(self.low)
        return fmt(self.low)+" ... "+fmt(self.high)

    @property
    def bound(self):
        return fmt(self.max_error) if self.max_error else ""


def value(ref,where,unit,low=None,high=None,error=None,*,relation=""):
    vals=[decimal(v) if v is not None else None for v in (low,high,error)]
    return Point(ref,where,unit,*vals,relation=relation)


def symmetric(ref,where,pair,*,relation=""):
    n,t=map(decimal,pair)
    return value(ref,where,"мм",n-t,n+t,relation=relation)


def ohms(t,ref,where,state,count=1):
    if state==CLOSED:
        limit=decimal(t["closed_max_ohm"])*count
        return value(ref,where,"Ом",high=limit,error=t["closed_error_ohm"])
    require(state==OPEN,"Неизвестный вид цепи")
    return value(ref,where,"МОм",low=t["open_min_Mohm"],error=t["open_error_Mohm"])


def sensor_matrix(items,t):
    """Three accessible signal pins. A to Б closes only through both contacts in series."""
    pins={v:k for k,v in items.items() if v is not None}
    labels=("Обе отпущены","Нажата «А»","Обе нажаты","Нажата «Б»")
    for state,label in zip(STATES[:-1],labels):
        a,b="А" in state,"Б" in state
        for first,second,active,n in (("А","Общий",a,1),("Б","Общий",b,1),("А","Б",a and b,2)):
            title=f'{label}, XS1 / {pins[first]} – {pins[second]}'
            yield ohms(t,"3.7",title,CLOSED if active else OPEN,n)


def plan(data,m):
    """Order follows field operations. No unmeasurable internal point at the site."""
    _,_,d,f,p,r,c,control,*_=data
    t,op=m["tester"],m["operation"]
    nut,clip=(m["tightening"][k] for k in ("nuts","clips"))
    env=m["environment"]
    pre=[
        Point("1.1","Задание, бригада и допуск"),
        Point("2.1","Участок безопасен"),
        Point("2.2","Отключение и блокировка"),
        Point("2.2","Напряжение отсутствует"),
        value("2.3","Температура воздуха","°С",*env["temperature_C"]),
        value("2.3","Относительная влажность","%",*env["humidity_percent"]),
        Point("3.1","Осмотр, паспорт и комплект"),
        Point("3.2","Кабель и крепёж по МЧ"),
        Point("3.2","Экран и резерв по записи"),
        Point("3.3","Отчёт о разметке панели"),
        symmetric("3.3","Толщина панели",p["size"][2]),
        symmetric("3.3","Глубина до задней стенки",p["rear_wall"]),
        value("3.3","Доступ спереди","мм",low=p["front_access_min"]),
        symmetric("3.3","Глубина торца XS1",p["sensor_face"],relation="face"),
        value("3.3","Полуширина лотка, минимум","мм",low=p["tray_clear_half_width"]),
        symmetric("3.3","Перепад осей XP1 и XS1",p["drop"],relation="drop"),
        value("3.3","Боковое смещение осей","мм",high=p["lateral_offset_max"],relation="offset"),
        symmetric("3.3","Длина кабеля между вводами",c["segments"][0]["length"],relation="length"),
        Point("3.4","Подготовка средств"),
        Point("3.4","Кабель и датчик отсоединены")
    ]
    pairs=field_matrix(control)
    require(len(pairs)==28 and len(matrix(control))==36 and list(pairs.values()).count(CLOSED)==3,
            "Нужны восемь внешних точек и три связанные пары кабеля")
    cable=[ohms(t,"3.5",a+" – "+b,state) for (a,b),state in pairs.items()]
    sensor=list(sensor_matrix(r["ends"][1]["nets"],t))
    sensor += [
        Point("3.7","Обе кнопки датчика вернулись"),
        Point("3.8","Нет замечаний и пропусков")
    ]
    fix=[Point("4.1","Клавиши снизу, без перекоса"),
         Point("4.1","Шайбы и свободный ход гаек")]
    fix.extend(value("4.2",f'Момент гайки {i}',"Н·м",*nut["torque_Nm"],nut["error_Nm"])
               for i in nut["sequence"])
    fix.extend(symmetric("4.2",f'Центр фланца по {k}',[v,tol]) for k,v,tol in
               zip(("X","Y"),p["centre"],f["registration"]))
    fix.extend(value("4.2",f'Выход шпильки {i}',"мм",low=d["min_stud_end_mm"],relation=f"stud{i}") for i in range(1,5))
    fix.extend([
        Point("4.3","Ключи и контакты по Э5"),
        Point("4.3","XP4 с XS1, фиксация"),
        Point("4.3","XS5 с XP1, фиксация")
    ])
    route=[]
    for i,end in enumerate(r["ends"],1):
        label=end["opposite"]
        route += [symmetric("4.4","Радиус по оси у "+label,r["radius"],relation=f"radius{i}"),
                  value("4.4","Прямой выход у "+label,"мм",low=end["min_straight"],relation=f"straight{i}")]
    for i,offset in enumerate(p["guides"],1):
        route += [symmetric("4.4",f"Скоба {i} ниже оси XP1",offset),
                  value("4.4",f"Глубина оси в скобе {i}","мм",*p["guide_adjustment"],relation=f"axis{i}"),
                  value("4.4",f"Момент скобы {i}","Н·м",*clip["torque_Nm"],clip["error_Nm"])]
    route.extend([
        value("4.4","Наименьший зазор","мм",low=r["min_gap"]),
        Point("4.4","Нет натяга и пережатия"),
        Point("4.4","Доступ для демонтажа"),
        Point("5.1","Средства проверки убраны"),
        Point("5.2","Источник заблокирован"),
        Point("5.2","Сверка записей до пуска")
    ])
    test=[
        Point("6.1","Участок готов к опробованию"),
        value("6.2","Оба канала при самопроверке","с",*op["all_on_s"],op["timer_error_s"]),
        Point("6.2","Показания после самопроверки",state=STATES[0]),
        Point("7.1","Пломба не нарушена")
    ]
    for n,state in enumerate(STATES[1:],1):
        test += [value("8.1",f"Такт {n}, выдержка","с",*op["step_s"],op["timer_error_s"]),
                 value("8.1",f"Такт {n}, время отклика","с",high=op["response_max_s"],error=op["timer_error_s"]),
                 Point("8.1",f"Такт {n}, горят каналы",state=state)]
    test.extend([Point("8.2","Питание устойчиво"),
                 Point("8.2","Останов, все огни погасли")])
    final=[
        Point("10.1","Осмотр без вскрытия"),
        Point("10.1","Посторонних предметов нет"),
        Point("10.1","Ограждения закреплены"),
        Point("10.1","Заводская пломба цела"),
        Point("10.2","Маркировка и номера совпали"),
        Point("10.2","Комплект документов по ВЭ"),
        Point("10.2","Условия гарантии по ПС"),
        Point("10.3","Записи переданы для решения")
    ]
    return [
        ("P","Подготовка места и комплекта",pre),
        ("K","Кабель отдельно от обоих устройств",cable[:14]),
        ("L","Кабель отдельно от обоих устройств",cable[14:]),
        ("D","Датчик отдельно от кабеля",sensor),
        ("M","Крепление индикатора и разъёмы",fix),
        ("T","Прокладка и проверка перед пуском",route),
        ("F","Пуск и комплексная проверка",test),
        ("A","Окончание работ и передача",final)
    ]


def numbered(groups):
    return {f"{prefix}{i:02}":point for prefix,_,points in groups for i,point in enumerate(points,1)}


def identity(code,x,m,key):
    return [key,m["designation"],m["revision"],code,x.clause,x.where,x.target,x.unit,x.bound]


def blank(path,groups,m,key):
    write_csv(path,RECORD,[[*identity(k,x,m,key),"","","","","",""] for k,x in numbered(groups).items()])


def reading(text,where):
    require(re.fullmatch(r"[0-9]{1,9}(?:[.,][0-9]{1,7})?",text),where+". Нужна неотрицательная величина")
    return Decimal(text.replace(",","."))


def compare(point,actual,error,t,where):
    """Intervals are closed. Numbers use the written precision until the decision."""
    if not point.unit:
        require(not error,where+". У текстовой записи нет погрешности")
        options=(YES,"нет") if point.state==YES else set(STATES)
        require(actual in options,where+". Проверь запись наблюдения")
        return (PASS if point.state==actual else FAIL)
    margin=reading(error,where)
    require(margin>0,where+". Положительная граница абсолютной погрешности обязательна для сравнения")
    lower_bound=actual.startswith("≥")
    measured=reading(actual[int(lower_bound):],where)
    if lower_bound:
        require(point.unit=="МОм" and measured==decimal(t["open_lower_Mohm"]),
                where+". Нижняя граница только для подтверждённого показания разрыва")
    a,b=measured-margin,measured+margin
    if point.max_error is not None and margin>point.max_error:
        return "недостаточная точность"
    if point.low is not None and a<point.low:
        return FAIL if not lower_bound and b<point.low else BORDER
    if point.high is not None and b>point.high:
        return FAIL if a>point.high else BORDER
    return PASS


CONTACT_ROWS=("D07","D08","D09")


def contacts(required,results,series):
    """For a stable passive star each measured resistance is the sum of two legs.

    Feasibility over independent closed measurement intervals is equivalent to
    three triangle inequalities on their bounds. Start at all upper endpoints.
    If the largest exceeds the other two put together, only it must decrease,
    and equality is feasible exactly when its lower endpoint allows it.
    """
    prep={"P02":"Участок безопасен","P03":"Отключение и блокировка",
          "P04":"Напряжение отсутствует","P19":"Подготовка средств",
          "P20":"Кабель и датчик отсоединены"}
    require(all(required[k].where==v for k,v in prep.items()) and
            all(required[k].unit=="Ом" and required[k].where.startswith("Обе нажаты, XS1 / ")
                for k in CONTACT_ROWS),"ИМ. Проверь привязку точек обесточенного датчика")
    pending=[k for k in (*prep,*CONTACT_ROWS) if results.get(k)!=PASS]
    report=dict(rows=CONTACT_ROWS,checked=False,pending=pending)
    if pending:
        report["status"]="не подтверждены условия или показания"
        return report,[]  # Existing missing-value or individual issues already block the report.
    if len({series[k][:2] for k in CONTACT_ROWS})!=1:
        report["status"]="разные средства или первичные записи"
        return report,[dict(code="IM_CONTACT_SETUP",at=", ".join(CONTACT_ROWS),
                            actual=report["status"],expected="проверь принадлежность к одной серии")]
    report["checked"]=True
    for k in CONTACT_ROWS:
        lower=series[k][2]
        upper_sum=sum(series[j][3] for j in CONTACT_ROWS if j!=k)
        if lower>upper_sum:
            report.update(compatible=False,status="повторить серию",conflict=k)
            return report,[dict(code="IM_CONTACT_STAR",at=k,
                                actual="нижняя граница больше суммы двух других верхних границ",
                                expected="сверить компенсацию и устойчивость контактов, повторить три замера")]
    report.update(compatible=True,status="совместимы по модели")
    return report,[]


def reconcile(path,groups,m,key,*,data,contact_series=False):
    """Compare every line. No output signatures, verdict of acceptance or inferred readings."""
    from instruction_geometry import evaluate
    required=numbered(groups)
    codes={point.relation:k for k,point in required.items() if point.relation}
    require(len(codes)==sum(bool(p.relation) for p in required.values()),"Повтор привязки измерения")
    values={}
    series={}
    seen=set()
    results={}
    sample=None
    issues=[]
    for index,row in table(path,RECORD):
        where="Протокол, строка "+str(index)
        code=row[3]
        require(code in required and code not in seen,where+". Неизвестный код или повтор")
        seen.add(code)
        point=required[code]
        require(row[:9]==identity(code,point,m,key),where+". Чужая редакция или изменена ожидаемая запись")
        raw,error,unit,cable,tool,source=row[9:]
        if not raw:
            require(not error,where+". Нет показания")
            results[code]=EMPTY
            continue
        for cell in (unit,cable,source):
            text(cell,where+". Нужны номера узла, кабеля и первичная запись",128)
        sample=sample or (unit,cable)
        require(sample==(unit,cable),where+". Смешаны разные образцы")
        if point.unit or tool:
            text(tool,where+". Укажи средство измерения")
        state=compare(point,raw,error,m["tester"],where)
        results[code]=state
        if contact_series and state==PASS and code in CONTACT_ROWS:
            x,u=reading(raw,where),reading(error,where)
            series[code]=(tool,source,max(Decimal(0),x-u),x+u)
        if state==PASS and point.relation:
            x,u=reading(raw,where),reading(error,where)
            values[point.relation]=(float(x-u),float(x+u))
        if state!=PASS:
            issues.append(dict(code="IM_READING",at=code+" "+point.where,actual=state,
                               expected=point.target+" "+point.unit))
    missing=[k for k in required if results.get(k,EMPTY)==EMPTY]
    if missing:
        issues.append(dict(code="IM_UNCHECKED",at="Протокол",actual=len(missing),expected="нет пропусков"))
    contradictions,geometry=evaluate(data,codes,values)
    issues.extend(contradictions)
    extra={}
    if contact_series:
        report,findings=contacts(required,results,series)
        issues.extend(findings)
        extra["contact_series"]=report
    return dict(**extra,geometry=geometry,total=len(required),observed=len(required)-len(missing),matching=list(results.values()).count(PASS),
                missing=missing,outcomes={k:results.get(k,EMPTY) for k in required},issues=issues)
