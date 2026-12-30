"""Static, offline comparison of a measured matrix with the control document."""
from html import escape
from cable_checks import CLOSED, matrix
from continuity import HINTS, describe, ordered
from shopdata import require

STYLE="""
*{box-sizing:border-box}
body{margin:0 auto;padding:24px 18px 48px;max-width:980px;color:#10273a;background:#fafbfc;
font-variant-emoji:text;font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
header{border-top:5px solid #006c66;padding-top:14px}
h1,h2,h3,p{margin:0 0 .45rem}h1{font-size:clamp(26px,4vw,36px);line-height:1.13}
h2{font-size:22px;margin-top:24px}h3{font-size:17px}
p{max-width:80ch}small,footer{font-size:14px;color:#38556c}
small{font-weight:600;letter-spacing:.03em}
a{color:#005a62;font-weight:650}a:focus-visible{outline:3px solid #335cbd;outline-offset:-3px}
.test{background:#e5efef;margin:15px 0;padding:12px 16px}
.table{max-width:100%;overflow:auto;max-height:70vh;overscroll-behavior:contain}
table{width:100%;background:white;border-spacing:0;border-left:1px solid #cdd9e0;font-size:14px}
td,th{border-right:1px solid #cdd9e0;border-bottom:1px solid #cdd9e0;padding:7px 10px;text-align:left}
th{background:#e8eef2}thead th{position:sticky;top:0;z-index:2}
tbody th{position:sticky;left:0;white-space:nowrap;z-index:1}
thead th:first-child{left:0;z-index:3}
.matrix{width:auto;min-width:min(100%,620px);font-size:15px}
.matrix td,.matrix thead th:not(:first-child){text-align:center;min-width:40px;padding:0}
.matrix a,.matrix span{display:block;text-decoration:none;padding:7px 2px;color:inherit}
.matrix a:hover,.matrix a:focus-visible{background:#173655;color:white}
.matrix td{height:36px;font-weight:700;font-family:monospace}
.matrix th span{display:inline-block;width:2em;padding:0;color:#446277;font-size:13px}
.key{display:flex;flex-wrap:wrap;gap:6px;margin:12px 0}
.key span{font-size:14px;padding:4px 8px;border:1px solid #cdd9e0}
.diag{background:#edf1f3}.link{background:#d6f1eb;color:#005947}.off{color:#567284}
.plus{background:#ffe5cb;color:#883800}.minus{background:#f9dbe5;color:#8e1634}.none{background:#f1edfc;color:#463577}
.issue{background:white;border-left:4px solid #9a401d;padding:12px 16px;margin:12px 0}
.issue div{margin:4px 0}.issue strong{display:inline-block;min-width:9em}
.hint{color:#5a371e;margin:8px 0 0}
tr:target>*,article:target{background:#fff1b7}
footer{border-top:1px solid #cdd9e0;margin-top:26px;padding-top:16px}
td,p,div,code,h1,h2{overflow-wrap:anywhere}
@media print{body{padding:0;font-size:10pt;background:white}h1{font-size:17pt}h2{font-size:13pt}
a{color:inherit;text-decoration:none}.table{max-height:none;overflow:visible}
.matrix{min-width:0;font-size:8pt;width:100%}.matrix td,.matrix thead th:not(:first-child){min-width:0;height:20px}
.matrix a,.matrix span{padding:2px}.large,.jump{display:none}
td,th{font-size:9pt;padding:3px}.issue,tr{break-inside:avoid}h2,h3{break-after:avoid}
thead th,tbody th{position:static}}
"""


def state(want,found):
    if found is None:
        return "none","?","нет записи"
    if want==found:
        return ("link","●","связь") if want==CLOSED else ("off","·","нет связи")
    return ("plus","+","лишняя связь") if found==CLOSED else ("minus","−","нет ожидаемой связи")


def blocks(analysis):
    if analysis["state"]=="CONFLICT":
        yield ('<p>Противоречий в записях — '+str(analysis["conflicts"])+'. Приведено до восьми примеров. '
               'Проверь прямую пару и всю цепочку в одной конфигурации, сравни критерии и оснастку.</p>')
        for v in analysis["witnesses"]:
            yield ('<article class="issue"><h3>'+escape(" — ".join(v["pair"]))+' · нет связи по строке '+
                   str(v["negative"])+'</h3><div>Записаны связи '+escape(" ↔ ".join(v["path"]))+
                   '</div><div>Строки по порядку — '+", ".join(map(str,v["positive"]))+'</div></article>')
    elif analysis["state"]=="INCOMPLETE":
        yield '<p>Остались пары без прямого наблюдения. Вывод по группам отложен до сверки всех строк.</p>'
    elif not analysis["groups"]:
        yield '<p>Все ожидаемые связи и разделения подтверждены в представленных записях.</p>'
    else:
        for i,g in enumerate(analysis["groups"],1):
            title,hint=HINTS[g["kind"]]
            if g["shield"]:
                hint+=" Сверь экран и его заделку у обоих корпусов по контрольному документу."
            yield (f'<article class="issue"><h3>{i}. {title}</h3><div><strong>По документу</strong> '+
                   escape(describe(g["expected"]))+'</div><div><strong>По записям</strong> '+
                   escape(describe(g["observed"]))+'</div><p class="hint">'+hint+'</p></article>')
        yield ('<p>Знак ↔ связывает точки одной группы. Косая черта отделяет следующую группу. '
               'По матрице нельзя однозначно определить место дефекта или выбрать конец для переделки.</p>')


def render(doc,identity,control,rec):
    plan=matrix(control)
    found={(r["a"],r["b"]):r for r in rec["observations"]}
    points=ordered({p for pair in plan for p in pair})
    pairs={frozenset(pair):pair for pair in plan}
    require(len(plan)==rec["expected"] and len(found)==rec["recorded"] and found.keys()<=plan.keys(),
            "Для матрицы нужен тот же набор точек, что и при сверке")
    problems=[p for p,expected in plan.items() if p not in found or found[p]["state"]!=expected]
    links={p:"pair"+str(i) for i,p in enumerate(problems,1)}
    name=escape(doc["designation"]+" · ред. "+doc["revision"])
    sample=escape(rec["specimen"] or "не указан")
    out=[f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Прозвонка · {name}</title><style>{STYLE}</style></head>
<body><header><small>ПРОВЕРКА ЗАПИСЕЙ &nbsp;/&nbsp; {name}</small>
<h1>Прозвонка соединений</h1><p>Образец — {sample}</p></header>
<main><div class="test">Пар по плану <b>{len(plan)}</b> &nbsp; · &nbsp; Совпало <b>{rec["matching"]}</b>
&nbsp; · &nbsp; Расхождений <b>{len(found)-rec["matching"]}</b> &nbsp; · &nbsp; Без записи <b>{len(plan)-len(found)}</b></div>
<section><h2>Что проверить</h2>""",*blocks(rec["analysis"]),'</section>']
    if problems:
        out.append('<a class="jump" href="#detail">Перейти к перечню пар</a>')
    size=" large" if len(points)>14 else ""
    if size:
        out.append('<p>На бумаге для этой матрицы выводится только разбор и перечень требующих проверки пар.</p>')
    out.append(f"""<section id="matrix" class="grid{size}"><h2>Матрица пар</h2>
<p>Номер столбца соответствует номеру строки слева. Каждая пара показана симметрично. Знаки +, − и ? ведут к перечню пар для проверки.</p>
<div class="key"><span class="link">● &nbsp;Связь</span><span class="off">· &nbsp;Нет связи</span>
<span class="plus">+ &nbsp;Лишняя связь</span><span class="minus">− &nbsp;Нет ожидаемой связи</span>
<span class="none">? &nbsp;Нет записи</span></div>
<div class="table" tabindex="0"><table class="matrix" aria-label="Сверка связей"><thead><tr><th>Точка</th>""")
    for i,point in enumerate(points,1):
        out.append(f'<th scope="col" title="{escape(point)}">{i}</th>')
    out.append('</tr></thead><tbody>')
    for i,a in enumerate(points,1):
        out.append(f'<tr><th scope="row"><span>{i}</span>{escape(a)}</th>')
        for b in points:
            if a==b:
                out.append('<td class="diag"></td>')
                continue
            p=pairs[frozenset((a,b))]
            kind,symbol,label=state(plan[p],found[p]["state"] if p in found else None)
            tip=escape(a+" — "+b+", "+label)
            item=(f'<a href="#{links[p]}" aria-label="{tip}">{symbol}</a>' if p in links else
                  f'<span aria-label="{tip}">{symbol}</span>')
            out.append(f'<td class="{kind}" title="{tip}">{item}</td>')
        out.append('</tr>')
    out.append('</tbody></table></div></section>')
    if problems:
        out.append("""<section id="detail"><h2>Пары для проверки</h2><p>В последней графе указан номер строки исходного CSV. Прочерк означает, что прямого наблюдения нет.</p>
<div class="table" tabindex="0"><table><thead><tr><th>Точки</th><th>Ожидалось</th><th>Записано</th><th>Строка</th></tr></thead><tbody>""")
        for p in problems:
            actual=found.get(p,{})
            out.append(f'<tr id="{links[p]}"><th scope="row">{escape(" — ".join(p))}</th><td>{plan[p]}</td>'
                       f'<td>{escape(actual.get("state","нет записи"))}</td><td>{actual.get("line","—")}</td></tr>')
        out.append('</tbody></table></div><a class="jump" href="#matrix">Вернуться к матрице</a></section>')
    out.append("""</main><footer><p>Только для снятой и обесточенной пассивной сборки. Режимы и критерии задаёт методика.
Отдельно проверь бирки, заделку, изоляцию и экраны. Результат сверки не является актом приёмки.</p>
Состав SHA-256 &nbsp; <code>"""+escape(identity)+'</code></footer></body></html>')
    return "\n".join(out)


def write(folder,doc,identity,control,rec):
    (folder/"continuity.html").write_text(render(doc,identity,control,rec),encoding="utf-8")
