"""Read each end at its physical clamp, then compare the blank and installation evidence."""

from cable_checks import set_id
from electromount_inputs import FILES
from electromount_records import EPS, EVIDENCE, ID, decimal, measurement
from reel_model import tag
from reel_records import TRACE, trace_rows
from shopdata import load, require, table, text, token, write_csv

LABELS = "labels.csv"
HEADER = ID+("Адрес","Номер на конце","Код материала","Бухта","Партия","Рез")+EVIDENCE


def ends(panel,identity):
    d = panel.job
    prefix = (set_id(identity),d["designation"],d["revision"])
    return {(*prefix,w[k]):(w["mark"],panel.parts[w["pos"]]["code"])
            for w in d["wires"] for k in ("a","b")}


def form(folder,panel,identity):
    # No preprinted expected mark. A legible reading must be entered independently.
    write_csv(folder/LABELS,HEADER,((*k,"","","","","","","","") for k in sorted(ends(panel,identity))))


def source_cuts(files,stamp,panel,catalog,sample):
    """Use a successful measured run. A plan or an edited issue sheet is insufficient."""
    manifest = load(files["cuts/checks.json"])
    require(isinstance(manifest,dict) and manifest.get("ok") is True and not manifest.get("issues")
            and manifest.get("mode")=="records","Нужна успешная сверка замеров раскроя")
    hashes = manifest.get("input_sha256")
    require(isinstance(hashes,dict) and all(hashes.get("panel/"+n)==stamp[n] for n in (*FILES,"control.json")),
            "Раскрой выполнен по другому комплекту панели")
    outputs = manifest.get("sha256")
    require(isinstance(outputs,dict) and outputs.get("trace.csv")==stamp["cuts/trace.csv"],
            "Ведомость измерений раскроя изменена")
    token(manifest.get("identity"),r"[a-f0-9]{64}","План раскроя")
    recorded = manifest.get("records")
    require(isinstance(recorded,dict) and isinstance(recorded.get("measurements"),list)
            and not recorded.get("issues"),"Нет измерений отдельных заготовок")
    entries = recorded["measurements"]
    require(len(entries)==manifest.get("pieces") and
            all(isinstance(v,dict) and v.get("ok") is True and isinstance(v.get("allocation"),list)
                and len(v["allocation"])==14 and all(isinstance(v.get(k),str)
                    for k in ("length_mm","error_mm","method","entry")) for v in entries),
            "Неполные измерения заготовок")
    actual = [tuple(row) for _,row in table(files["cuts/trace.csv"],TRACE)]
    require(actual==list(trace_rows(entries)),"Таблица не согласуется с протоколом раскроя")
    by_mark = {w["mark"]:w for w in panel.job["wires"]}
    result,seen = {},set()
    for row in actual:
        plan,reel,cat,rev,code,lot,num,designation,version,unit,pos,mark,blank,loss,value,err,basis,entry = row
        require(plan==manifest.get("identity") and (reel,num) not in seen,
                "Другой план или повтор реза бухты "+reel)
        seen.add((reel,num))
        if unit!=sample:
            continue
        require(designation==panel.job["designation"] and version==panel.job["revision"]
                and mark in by_mark and mark not in result,"Другой образец или повтор провода "+mark)
        w = by_mark[mark]
        require((cat,rev,code,pos)==(catalog["designation"],catalog["revision"],panel.parts[w["pos"]]["code"],
                str(w["pos"])),"Марка заготовки не соответствует позиции "+pos)
        length,error = measurement(value,"Раскрой"),measurement(err,"Ошибка раскроя")
        nominal,tolerance = panel.job["cut"]
        require(error>0 and abs(length-nominal)+error<=tolerance+EPS,"Недопустимый замер заготовки "+mark)
        result[mark] = dict(reel=reel,lot=lot,cut=num,length=length,error=error,basis=basis,entry=entry)
    require(set(result)==set(by_mark),"Нет всех заготовок для экземпляра "+str(sample))
    return manifest["identity"],result


def reconcile(files,stamp,panel,catalog,identity,field):
    plan = ends(panel,identity)
    ordered = "cuts/checks.json" in files
    specimen = field["sample"]
    observed,issues,distinct = [],[],set()
    def problem(code,where,detail):
        issues.append(dict(code=code,at=where,detail=detail))

    for line,row in table(files["records/"+LABELS],HEADER):
        key = tuple(row[:4])
        where = f"{LABELS}, строка {line}"
        require(key in plan and key not in distinct,where+". Другой состав, адрес или повтор конца")
        distinct.add(key)
        if not any(row[4:]):
            continue
        mark,part,reel,lot,cut,sample,basis,entry = row[4:]
        for v in (mark,part,sample,basis,entry):
            text(v,where,120)
        specimen = specimen or sample
        require(sample==specimen,where+". Другой образец")
        if ordered or reel or lot or cut:
            tag(reel,where+". Бухта")
            tag(lot,where+". Партия")
            token(cut,r"[1-9][0-9]{0,5}",where+". Номер реза")
        expected,code = plan[key]
        pin = key[-1]
        if mark!=expected:
            problem("WIRE_MARK",pin,"Ожидался номер "+expected)
        if part!=code:
            problem("WIRE_PART",pin,"Ожидался материал "+code)
        observed.append(dict(pin=pin,mark=mark,expected=expected,code=part,part=code,reel=reel,
                             lot=lot,cut=cut,basis=basis,entry=entry))
    if not observed and not ordered:
        return None
    if len(observed)!=len(plan):
        problem("LABELS_MISSING","Маркировка",f"Нет записей по {len(plan)-len(observed)} концам")
    require(not ordered or specimen,"Для связи с раскроем нужен номер экземпляра из записей МЭ")
    parent,cuts = source_cuts(files,stamp,panel,catalog,specimen) if ordered else (None,{})
    by_mark,owners = {},{}
    for v in observed:
        mark,pin = v["expected"],v["pin"]
        recorded = v["reel"],v["lot"],v["cut"]
        if mark in cuts:
            src = cuts[mark]
            want = src["reel"],src["lot"],src["cut"]
        else:
            want = by_mark.setdefault(mark,recorded)
        if recorded!=want:
            problem("WIRE_SOURCE",pin,"Проверь бухту, партию и номер реза")
        if v["cut"] and owners.setdefault((v["reel"],v["cut"]),mark)!=mark:
            problem("REUSED_CUT",pin,"Один рез отнесён к разным проводам")

    lengths = {v["mark"]:v for v in field["measurements"] if v["code"]=="L"}
    closure = {v["mark"]:v for v in field["closure"]}
    compared = []
    for mark,src in sorted(cuts.items()):
        if mark not in lengths:
            continue  # The independent survey already reports missing readings.
        v = lengths[mark]
        delta = v["value"]-src["length"]
        bound = v["error"]+src["error"]
        possible = abs(delta)<=bound+EPS
        path_ok = None
        if not possible:
            problem("CUT_LENGTH",mark,"Замеры до зачистки не согласуются с раскроем")
        if mark in closure:
            c = closure[mark]
            # Replace L from the survey with L from the cut ledger. This independent
            # test also detects inconsistent installed geometry behind a wide survey interval.
            path_ok = abs(c["residual"]-delta)<=c["error"]-v["error"]+src["error"]+EPS
            if possible and c["possible"] and not path_ok:
                problem("CUT_PATH",mark,"Замер при раскрое не согласуется с установленной трассой")
        compared.append(dict(mark=mark,**src,survey=v["value"],survey_error=v["error"],delta=delta,
                             bound=bound,possible=possible,path_ok=path_ok))
    return dict(sample=specimen,cut_plan=parent,issues=issues,ends=observed,compared=compared)


def write_results(folder,audit):
    write_csv(folder/"ends.csv",("Образец","Адрес","Ожидается","Прочитано","Материал по КД",
              "Прочитано по бирке","Бухта","Партия","Рез","Основание","Запись"),
              [(audit["sample"],*(v[k] for k in ("pin","expected","mark","part","code","reel",
                                                "lot","cut","basis","entry"))) for v in audit["ends"]])
    if audit["cut_plan"]:
        write_csv(folder/"cut-check.csv",("Образец","Провод","Бухта","Партия","Рез","Раскрой, мм",
                  "Ошибка раскроя ±, мм","Перед зачисткой, мм","Ошибка замера ±, мм","Разность, мм","Граница ±, мм",
                  "Замеры совместимы","Трасса совместима","Запись раскроя"),
                  [(audit["sample"],v["mark"],v["reel"],v["lot"],v["cut"],
                    *(decimal(v[k]) for k in ("length","error","survey","survey_error","delta","bound")),
                    "да" if v["possible"] else "нет",
                    {True:"да",False:"нет",None:"нет замера"}[v["path_ok"]],v["entry"])
                   for v in audit["compared"]])
