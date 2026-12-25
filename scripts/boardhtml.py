"""Portable, filterable board review. Source text is never evaluated as markup or code."""
from collections import Counter
from html import escape

import boardmap

CSS = """
*{box-sizing:border-box}body{margin:0;background:#f4f6f7;color:#162f40;font:15px/1.5 system-ui,sans-serif}
main{max-width:1180px;margin:auto;padding:36px 32px 64px}header{border-top:5px solid #126962;padding:22px 0}
h1{font-size:clamp(23px,3vw,34px);line-height:1.24;margin:14px 0 8px;letter-spacing:-.02em}
h2{font-size:19px;margin:32px 0 12px}.tag,small{font-size:12px;color:#4e6272}.tag{color:#10665e;font-weight:700;letter-spacing:.11em}
code{font:12px monospace}p,h1,td,header,section,small,code{overflow-wrap:anywhere}
header div{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}
section{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}
section>div{background:white;border:1px solid #d5e0e5;border-radius:8px;padding:13px 15px}
section b{display:block;font-size:26px;letter-spacing:-.04em}
.conflict{color:#9e3524}.review{color:#875410}.info{color:#28557a}
aside{background:#e5efee;border-left:3px solid #247a70;padding:12px 18px;font-size:14px;margin:20px 0}
table{width:100%;border-collapse:collapse;table-layout:fixed;background:white;border:1px solid #d3dee3}
td,th{padding:10px 13px;border-bottom:1px solid #d5e0e5;text-align:left;vertical-align:top}
th{background:#19394c;color:white;font-size:13px;font-weight:600}tbody tr:nth-child(even){background:#f9fbfc}
td:nth-child(1){font-weight:600}td small,td code{display:block;font-weight:400;margin:4px 0}tr{break-inside:avoid}
th:nth-child(1){width:21%}th:nth-child(2){width:22%}#findings th:nth-child(3){width:27%}
nav{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:0 0 13px}
input,select,button{padding:8px 10px;border:1px solid #aebfc8;border-radius:5px;background:white;color:#19394c;font:inherit}
input{flex:1;min-width:175px}button{cursor:pointer}button:hover{background:#e6eeef}
a{color:#06645d}ul{padding-left:20px;font-size:14px}li{margin:6px 0}
@media screen and (max-width:720px){main{padding:15px}section{grid-template-columns:repeat(2,1fr)}section>div{padding:9px}
table,tbody,tr,td{display:block;width:100%}td{padding:4px 10px;border:none}tr{padding:9px 0;border-bottom:1px solid #bacbd4}
thead{position:absolute;clip-path:inset(100%);height:1px;width:1px;overflow:hidden}tr[hidden]{display:none}
#findings td:last-child:before{content:'Действие · ';font-weight:600}nav>*{max-width:100%}}
@page{size:A4 portrait;margin:13mm}
@media print{body{background:white;font-size:9pt}main{padding:0}header{padding:8px 0}h1{font-size:16pt}h2{break-after:avoid;margin:14px 0 6px}
nav,.links{display:none!important}tr[hidden]{display:table-row!important}th{background:white;color:#142e40;border-bottom:1px solid}
th,td{padding:5px 7px}li,aside,small,td code{font-size:8pt}aside{margin:9px 0;padding:6px}section>div{padding:7px}section b{font-size:16pt}}
"""
JS = """
const el = id => document.getElementById(id);
const rows = Array.from(el('findings').tBodies[0].rows);
function applyFilters(){
 const q=el('query').value.toLowerCase().trim(), lvl=el('level').value, src=el('source').value;
 let count=0;
 for(const row of rows){
   row.hidden = (lvl && row.dataset.level!==lvl) || (src && row.dataset.source!==src) ||
     !row.textContent.toLowerCase().includes(q);
   if(!row.hidden) count++;
 }
 el('count').textContent = count + ' из ' + rows.length;
}
for(const id of ['query','level','source']) el(id).addEventListener('input',applyFilters);
el('reset').addEventListener('click',()=>{ for(const id of ['query','level','source']) el(id).value='';applyFilters(); });
applyFilters();
"""


def render(doc):
    b = doc["board"]
    level = {"conflict":"Конфликт","review":"Проверить","info":"Справочно"}
    status = {"есть замечания":"review","частично":"review","проверено":"","нет данных":"info"}
    s = doc["summary"]
    counts = Counter(item["level"] for item in doc["issues"])
    if (set(counts) - set(level) or set(s) != set(level)
            or any(type(s[k]) is not int or s[k] != counts[k] for k in level)):
        raise ValueError("Сводка проверки платы расходится с журналом замечаний")
    incomplete = sum(c["status"] in ("частично","нет данных") for c in doc["checks"])
    rev = escape(b["revision"] or "не задана")
    source = "KiCad " + escape(doc["kicad_version"]) if doc["kicad_version"] else "Проверка переданных файлов"
    html = ['<!doctype html><html lang="ru"><meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">""",
            '<title>Проверка платы · '+escape(b["file"])+'</title><style>'+CSS+boardmap.CSS+'</style><main>',
            '<header><div><span class="tag">ЕСКД &nbsp; / &nbsp; ПРОВЕРКА ПЛАТЫ</span><small>'+source+'</small></div>',
            '<h1>'+escape(b["file"])+'</h1><div>Ревизия — '+rev+
            '<span class="links"><a href="review.xlsx">Журнал Excel</a> &nbsp; <a href="review.json">Данные JSON</a></span></div></header>',
            '<section>']
    for k,label in (("conflict","Конфликты"),("review","Нужна проверка"),("info","Справочно")):
        html.append(f'<div>{label}<b class="{k}">{s[k]}</b></div>')
    html.append(f'<div>Неполные разделы<b>{incomplete} / {len(doc["checks"])}</b></div></section>')
    html.append('<aside>Одна запись может относиться к группе позиций. Замечания разных проверок могут описывать одно место. Решения по выпуску фиксируют в журнале после проверки.</aside>')
    html.append(boardmap.render(doc))
    html.append('<h2>Охват проверки</h2><table><thead><tr><th>Раздел</th><th>Состояние</th><th>Результат</th></tr></thead><tbody>')
    for row in doc["checks"]:
        st=row["status"]
        html.append(f'<tr><td>{escape(row["name"])}</td><td class="{status[st]}">{escape(st)}</td><td>{escape(row["detail"])}</td></tr>')
    html.append('</tbody></table><h2>Что требует внимания</h2>')
    if doc["issues"]:
        html.append('<nav><input type="search" aria-label="Поиск" id="query" placeholder="Позиция, цепь или текст">')
        html.append('<select id="level" aria-label="Уровень"><option value="">Все уровни</option>')
        for k,name in level.items():
            html.append(f'<option value="{k}">{name}</option>')
        html.append('</select><select id="source" aria-label="Источник"><option value="">Все источники</option>')
        for name,n in Counter(r["source"] for r in doc["issues"]).items():
            html.append(f'<option value="{escape(name)}">{escape(name)} · {n}</option>')
        html.append('</select><button id="reset">Сбросить</button><small id="count" aria-live="polite"></small></nav>')
        html.append('<table id="findings"><thead><tr><th>Уровень и источник</th><th>Место</th><th>Наблюдение</th><th>Что проверить</th></tr></thead><tbody>')
        for n,i in enumerate(doc["issues"],1):
            k=i["level"]
            src=escape(i["source"])
            button = f'<button class="locate" data-id="{n}">На карте</button>' if i.get("points_mm") else ""
            html.append(f'<tr id="issue-{n}" data-level="{k}" data-source="{src}"><td class="{k}">{n} · {level[k]}<small>{src}</small><code>{escape(i["code"])}</code>{button}</td>')
            html.extend('<td>'+escape(i[key])+'</td>' for key in ("location","message","action"))
            html.append('</tr>')
        html.append('</tbody></table><script>'+JS+boardmap.JS+'</script>')
    else:
        html.append('<p>На проверенных данных замечаний не зарегистрировано.</p>')
    html.append('<h2>Границы проверки</h2><ul>')
    html.extend('<li>'+escape(x)+'</li>' for x in doc["limitations"])
    html.append('</ul><small>SHA-256 платы &nbsp; <code>'+escape(b["sha256"])+'</code></small></main></html>')
    return "\n".join(html)
