"""Whole-blank demand and measured stock. Fixed-point length arithmetic in 0.0001 mm."""
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from shopdata import array, fields, fingerprints, load, require, table, text, token

UNITS = {"м":10_000_000, "см":100_000, "мм":10_000}
STOCK = ("Срез","Бухта","Каталог","Ред.","Марка","Партия","Статус","Ед. длин",
         "Длина","Ошибка ±","Начало","Конец")
FREE, BY_UNIT, BY_ORDER = "нет","изделие","заказ"


def ticks(value, unit="мм", where="Длина"):
    require(unit in UNITS, where+". Требуется мм, см или м")
    if type(value) in (float,int):
        require(0<=value<=100_000_000,where+". Значение вне диапазона")
        amount = Decimal(str(value))
    else:
        token(value,r"(?:0|[1-9][0-9]{0,11})(?:[.,][0-9]{1,7})?",where)
        amount = Decimal(value.replace(",","."))
    n = amount*UNITS[unit]
    require(n<=100_000_000*UNITS["м"],where+". Значение вне диапазона")
    require(n==int(n), where+". Длина должна быть кратна 0,0001 мм")
    return int(n)


def mm(n):
    """Readable decimal notation in mm, without floating-point roundoff."""
    q,r = divmod(abs(n),UNITS["мм"])
    return ("-" if n<0 else "")+str(q)+(f",{r:04d}".rstrip("0") if r else "")


def band(center, dev):
    return mm(center)+("±"+mm(dev) if dev else "")


def tag(value, where):
    return token(value,r"[A-Za-zА-Яа-яЁё0-9][A-Za-zА-Яа-яЁё0-9_.-]{0,39}",where)


@dataclass(frozen=True, order=True)
class Material:
    catalog: str
    revision: str
    code: str

    def __post_init__(self):
        for v in (self.catalog,self.revision,self.code):
            tag(v,"Каталог, редакция или марка")


@dataclass(frozen=True)
class Piece:
    material: Material
    label: str
    designation: str
    revision: str
    unit: str
    pos: int
    mark: str
    nominal: int
    dev: int

    @property
    def key(self):
        return self.designation,self.unit,self.pos,self.mark


@dataclass(frozen=True)
class Rule:
    lots: tuple
    scope: str
    kerf: int
    error: int
    keep: int


@dataclass(frozen=True)
class Reel:
    reel: str
    material: Material
    lot: str
    status: str
    length: int
    error: int
    head: int
    tail: int

    def available(self, side):
        return self.length-self.head-self.tail-side*self.error

    def excluded(self, rules):
        if self.status!="годен":
            return self.status
        if self.material not in rules:
            return "другая марка или редакция каталога"
        if self.lot not in rules[self.material].lots:
            return "партия вне перечня"
        return ""


def inventory(path, order):
    seen = set()
    for line, row in table(path,STOCK):
        snapshot,key,catalog,revision,code,lot,status,unit,*values = row
        where = f"Остатки, строка {line}"
        require(snapshot==order["snapshot"],where+". Другой срез")
        tag(key,where)
        require(key not in seen,where+". Дубль бухты или отрезка "+key)
        seen.add(key)
        tag(lot,where)
        require(status in ("годен","карантин","резерв"),where+". Неизвестный статус")
        length,err,head,tail = (ticks(v,unit,where) for v in values)
        require(length>0 and length>=err+head+tail,where+". Недостаточно длины даже для торцевых потерь")
        yield Reel(key,Material(catalog,revision,code),lot,status,length,err,head,tail)


def read_rules(proc, order):
    fields(proc,"id revision rules","Технологические данные")
    require((proc["id"],proc["revision"])==(order["process"],order["process_revision"]),
            "Маршрут или его версия отличаются от задания")
    rules = {}
    for item in array(proc["rules"],"Условия раскроя",1,500):
        fields(item,"catalog revision code lots one_lot kerf_mm return_min_mm","Условие раскроя")
        key = Material(item["catalog"],item["revision"],item["code"])
        require(key not in rules, "Повтор условия "+key.code)
        lots = tuple(tag(v,"Партия") for v in array(item["lots"],"Разрешённые партии",1,500))
        scope = item["one_lot"]
        require(len(lots)==len(set(lots)) and scope in (FREE,BY_UNIT,BY_ORDER),
                key.code+". Проверь партии и условия их сочетания")
        cut,dev = (ticks(v) for v in array(item["kerf_mm"],"Потеря на рез",2))
        require(cut>=dev,key.code+". Нижняя граница потери отрицательна")
        rules[key] = Rule(lots,scope,cut,dev,ticks(item["return_min_mm"]))
    return rules


def assembly(root, source):
    """Use audited blank records, never conductor/core rows or finish dimensions."""
    import cable_model
    from specmodel import validate, check_assembly
    files,hashes,d,control,parts,rows = cable_model.object_input(root)
    require(d["kind"]=={"loom":"Жгут","cable":"Кабель"}[source],"Перепутаны жгут и кабель")
    files["spec.json"] = Path(root)/"spec.json"
    hashes.update(fingerprints({"spec.json":files["spec.json"]}))
    spec = load(files["spec.json"])
    check_assembly(spec,validate(spec),d,control,parts,rows)
    audit = cable_model.audit(d,control,parts,rows)
    stock = []
    for c in audit["cuts"]:
        p = parts[c["pos"]]
        expected = "wire" if source=="loom" else "cable"
        require(p["unit"]=="мм" and p["part"]["type"]==expected,"Нужна заготовка проводника в мм")
        material = Material(d["catalog"],d["catalog_revision"],p["code"])
        stock.append((material,p["label"],c["pos"],str(c["mark"]),c["nominal_mm"],c["deviation_mm"]))
    require(len(stock)==(len(d["wires"]) if source=="loom" else 1),"Проверь число заготовок")
    ancillary = [(i,p["code"],p["label"],p["quantity"]) for i,p in parts.items() if p["part"]["type"]=="tape"]
    return files,hashes,d,spec,stock,ancillary


def panel(root):
    from electromount_shop import analyse, inputs
    sources = inputs(root)
    report,p,_,_ = analyse(*sources)
    require(report["ok"],"МЭ. Сначала разреши замечания к сборке "+str(report["issues"][:2]))
    c = sources[2]["catalog.json"]
    stock = [(Material(c["designation"],c["revision"],w["part"]),p.parts[w["pos"]]["name"],
              w["pos"],w["mark"],*p.job["cut"]) for w in report["wires"]]
    return sources[0],sources[1],p.job,p.spec,stock,[]


def inputs(root, *, loom=None, cable=None, panel_dir=None, order=None, stock=None):
    root = Path(root)
    paths = {"order.json":Path(order) if order else root/"order.json",
             "process.json":root/"process.json","stock.csv":Path(stock) if stock else root/"stock.csv"}
    hashes = fingerprints(paths)
    plan = load(paths["order.json"])
    required = "id revision process process_revision snapshot items"
    if isinstance(plan,dict) and "previous_order" in plan:
        required += " previous_order"
        tag(plan["previous_order"],"Предыдущий заказ")
    fields(plan,required,"Задание")
    for key in ("id","revision","process","process_revision","snapshot"):
        tag(plan[key],key)
    rules = read_rules(load(paths["process.json"]),plan)
    reels = sorted(inventory(paths["stock.csv"],plan),key=lambda x:x.reel)
    selected = {k:v for k,v in (("loom",loom),("cable",cable),("panel",panel_dir)) if v is not None}
    pieces,extras,seen,labels = [],[],set(),{}
    for item in array(plan["items"],"Состав партии",1,3):
        fields(item,"source designation revision spec_revision units","Задание")
        source = tag(item["source"],"Тип источника")
        require(source in selected,"Не указан или повторяется каталог --"+source)
        directory = selected.pop(source)
        bundle = panel(directory) if source=="panel" else assembly(directory,source)
        files,baseline,d,spec,needs,aux = bundle
        paths.update({source+"/"+key:value for key,value in files.items()})
        hashes.update({source+"/"+key:value for key,value in baseline.items()})
        require(item["designation"]==d["designation"] and item["revision"]==d["revision"] and
                item["spec_revision"]==spec["revision"],"Проверь изделие или версии КД "+source)
        for unit in array(item["units"],"Номера экземпляров",1,180):
            tag(unit,"Экземпляр")
            require(unit not in seen,"Повтор номера экземпляра "+unit)
            seen.add(unit)
            for key,label,pos,mark,nom,error in needs:
                require(key in rules,"Нет условий по марке "+key.code)
                require(labels.setdefault(key,label)==label,"У одной марки разные наименования")
                text(mark,"Проводник",40)
                length,dev = ticks(nom),ticks(error)
                require(length>dev,"Неположительная длина заготовки")
                pieces.append(Piece(key,label,d["designation"],d["revision"],unit,pos,mark,length,dev))
        for pos,code,label,amount in aux:
            extras.append((d["designation"],d["revision"],pos,code,label,mm(len(item["units"])*ticks(amount))))
    require(not selected,"Переданы источники вне состава задания")
    require(pieces and len({p.key for p in pieces})==len(pieces),"Нет потребности или повтор заготовки")
    return paths,hashes,plan,rules,reels,pieces,extras
