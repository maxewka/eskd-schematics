"""Local, self-contained review index. Never draw findings over the original PDFs."""
from collections import Counter
from html import escape
import json
import re
from urllib.parse import urlsplit

from issuecad import digest

LEVELS={"conflict":"Расхождение","review":"Проверить","info":"Справочно"}
LINKS=[("E3.pdf","Схема · PDF"),("PE3.pdf","Перечень · PDF"),("PE3.xlsx","Перечень · Excel"),
       ("PE3.csv","Позиции · CSV"),("E3.review/review.pdf","Пометки Э3"),("PE3.review/review.pdf","Пометки ПЭ3")]


def save_json(path, data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding='utf8')


def html(value):
    return escape(str(value),quote=True)


def md(value):
    return re.sub(r"([\\\[\]()*_~|<!>#])", r"\\\1"," ".join(str(value).split()))


def official(url,label):
    if url and url.startswith("https://protect.gost.ru/") and urlsplit(url).netloc=="protect.gost.ru":
        return f'<a href="{html(url)}" rel="noreferrer">{html(label)}</a>'
    return html(label)


def actions(report,cad):
    events=sorted(report["events"],key=lambda e:list(LEVELS).index(e["level"]))
    erc=cad["erc"]
    counts=erc['summary']
    nets=cad['netlist']
    domain=cad["grounds"]
    lines=[f"Состав · {len(report['positions'])} поз. · Э3 на {len(report['drawings'])} л. · ПЭ3 на {len(report['lists'])} л.",
           f"KiCad {erc['kicad_version']} · ERC, ошибок {counts['errors']}, предупреждений {counts['warnings']}, исключений {counts['exclusions']}",
           f"Экспорт XML · цепей {nets['nets']}, контактов {nets['pins']}"]
    if domain['profile']:
        lines.append('Профиль общих проводов · '+("есть замечания" if domain["errors"] else
                     f"групп {len(domain['domains'])}, проверено пар {domain['independent_pairs']}"))
    if "board" in cad:
        pcb=cad["board"]
        if "membership" in pcb:
            m=pcb["membership"]
            lines.append(f"Плата · сверено общих контактов {m['shared']}, разделённых цепей {len(m['split'])}, объединений {len(m['merged'])}")
        if "drc" in pcb:
            d=pcb["drc"]
            c=d["summary"]
            parity="запрошена сверка со схемой" if d["parity_requested"] else "без сверки со схемой в DRC"
            lines.append(f"DRC · ошибок {c['errors']}, предупреждений {c['warnings']}, исключений {c['exclusions']}, {parity}")
    if "comparison" in cad:
        diff=cad["comparison"]
        lines.append(f"Сравнение с исходной схемой · различий XML {len(diff['errors'])}, перенумеровано {diff['renamed']}")
    return events,lines


def markdown(report,cad):
    events,lines=actions(report,cad)
    text=["# Э3 и ПЭ3 · черновик","",md(report['identity']['name']),"",
          "[Открыть отчёт](CHECK.html) · [Схема](E3.pdf) · [Перечень](PE3.pdf) · [Нормы](NORM.md)","",
          *("- "+md(s) for s in lines),"","## Результаты",""]
    if not events:
        text.append("Автоматические проверки не выявили замечаний в охваченной части.")
    for item in events:
        text.append(f"- **{LEVELS[item['level']]}** · {md(item['where'])} · {md(item['message'])}")
    text+=["","## Ручная проверка","",*("- [ ] "+md(s) for s in report["manual"]),"",
           "Сверка цепей относится к списку соединений САПР. Она не доказывает изоляцию, безопасность и работоспособность изделия.",
           "Результаты проверки относятся к приложенным файлам. После правок повтори выпуск и проверку.",""]
    return "\n".join(text)


STYLE="""
:root{font:16px/1.53 system-ui,sans-serif;color:#142e3b;background:#f3f6f7;--line:#d3dfe4;--blue:#065a79}
*{box-sizing:border-box}body{max-width:1180px;margin:auto;padding:2rem}a{color:var(--blue);text-underline-offset:3px}
h1,h2,p{margin:0 0 .65rem}h1{font-size:clamp(1.7rem,4vw,2.4rem);line-height:1.2}h2{font-size:1.25rem}
header{background:#12384c;color:#fff;padding:1.7rem;border-top:5px solid #26a799}header .hint{color:#cde4e4}
nav,.files{display:flex;flex-wrap:wrap;gap:.45rem 1rem;margin:1rem 0}nav a{font-weight:550}
.files a{padding:.32rem .75rem;background:white;border-radius:.2rem;text-decoration:none}
section{background:white;border:1px solid var(--line);margin:1rem 0;padding:1.2rem;overflow-wrap:anywhere}
.kpi{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:.5rem;margin-top:1.5rem}
.kpi div{padding-top:.6rem;border-top:1px solid #517480}.kpi b{display:block;font-size:1.65rem}
.hint,small{font-size:.87rem;color:#48616b}small{display:block}details{padding:.55rem 0}summary{cursor:pointer;font-weight:600}
table{width:100%;border-collapse:collapse;font-size:.9rem}td,th{padding:.55rem;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}
th{background:#eef4f6}td:first-child{min-width:8rem}.table{overflow-x:auto}td{min-width:6rem}td:last-child{min-width:12rem}
tr:hover td{background:#f5fafb}.conflict{color:#a72922;font-weight:650}.review{color:#825000;font-weight:650}.info{color:#30636a}
input,select{font:inherit;border:1px solid #8da6b4;padding:.4rem;background:white;color:inherit;width:min(100%,22rem);margin:.3rem .6rem .8rem 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(12rem,100%),1fr));gap:1rem}.grid img{height:215px;width:100%;object-fit:contain;display:block;margin-bottom:.5rem}
figure{margin:0;background:#f3f6f7;padding:.7rem;text-align:center}li{margin:.25rem 0}
dialog{max-width:min(900px,96%);width:100%;border:1px solid var(--line);border-radius:.5rem;color:inherit;padding:1rem}
dialog::backdrop{background:#102e3d99}dialog canvas{width:100%;background:#fff;border:1px solid var(--line)}
dialog header{display:flex;justify-content:space-between;align-items:center;margin-bottom:1rem;padding:.8rem 1rem}
dialog h2{margin:0;font-size:1.04rem}button{font:inherit;border:1px solid #679aa8;border-radius:.28rem;background:white;color:var(--blue);cursor:pointer;padding:.33rem .7rem}
button:hover{background:#e5f6f7}button[data-spot]{margin:.35rem 0;white-space:nowrap}button[hidden]{display:none}
.tiny{font-size:.84rem;margin-top:.3rem}.show{display:flex;justify-content:space-between;align-items:center;gap:.45rem;flex-wrap:wrap}
#detail-status{margin:0;color:#7a2d15}.kpi b{line-height:1.25}a:hover{color:#8a4913}
:focus-visible{outline:3px solid #e28112;outline-offset:3px}
@media(max-width:600px){body{padding:.5rem}header,section{padding:.9rem}}
@media print{body{padding:0;background:#fff}header{color:#142e3b;background:#fff}header .hint{color:inherit}nav,.files,.filters,button,dialog{display:none}section{border:0;padding:0}
.table{overflow:visible}td,th{font-size:8pt;min-width:0!important}tr,figure{break-inside:avoid}h2{break-after:avoid}
tr[hidden]{display:table-row}}
"""
SEARCH="""
for (const el of document.querySelectorAll('[data-filter]')) {
 const box = document.getElementById(el.dataset.filter);
 const counter = document.getElementById(el.dataset.filter+'-count');
 el.addEventListener('input',()=>{
  let shown=0; const q=el.value.toLocaleLowerCase().trim();
  for (const row of box.querySelectorAll('tbody tr')) {
   row.hidden = !(row.dataset.level ? row.dataset.level.includes(q) : row.textContent.toLocaleLowerCase().includes(q));
   if(!row.hidden)shown++;
  }
  counter.textContent='Показано '+shown;
 });
}
const detail = document.getElementById('detail');
if (detail && detail.showModal) {
 const canvas=detail.querySelector('canvas'), ctx=canvas.getContext('2d');
 const status=document.getElementById('detail-status');
 let last;
 function draw(scale){
  if (!last || !last.im.complete || !last.im.naturalWidth) return;
  const {im,b}=last;
  const W=canvas.width, H=canvas.height, k=W/scale;
  const a=Number(b.dataset.x), d=Number(b.dataset.y);
  const x=W/2-a*k, y=H/2-d*k;
  ctx.fillStyle='#e6ecef';ctx.fillRect(0,0,W,H);
  ctx.drawImage(im,x,y,k*Number(b.dataset.width),k*Number(b.dataset.height));
  const rw=k*(Number(b.dataset.w)/2+1.6),rh=k*(Number(b.dataset.h)/2+1.1);
  ctx.lineWidth=3;ctx.strokeStyle='#b64119';
  ctx.strokeRect(W/2-rw,H/2-rh,2*rw,2*rh);
 }
 detail.querySelector('form button').addEventListener('click',()=>detail.close());
 detail.querySelectorAll('button[data-mm]').forEach(x=>x.addEventListener('click',()=>draw(Number(x.dataset.mm))));
 document.querySelectorAll('[data-spot]').forEach(b=>{
  b.hidden=false;
  b.addEventListener('click',async ()=>{
   const im=document.getElementById('image-'+b.dataset.page);
   last={im,b}; im.loading='eager';
   detail.querySelector('h2').textContent=b.dataset.spot+' · Э3, лист '+b.dataset.page;
   ctx.clearRect(0,0,canvas.width,canvas.height);status.textContent='Загрузка фрагмента…';
   if(!detail.open) detail.showModal();
   try{await im.decode();draw(108);status.textContent='';}
   catch(e){status.textContent='Откройте весь лист из комплекта.';}
  });
 });
}
"""


def table(headers, rows, key=''):
    identity=f' id="{key}"' if key else ''
    return (f'<div class="table"><table{identity}><thead><tr>'+
            ''.join(f'<th scope="col">{html(h)}</th>' for h in headers)+
            '</tr></thead><tbody>'+''.join(rows)+'</tbody></table></div>')


def tr(*items,level=""):
    extra=f' data-level="{level}"' if level else ''
    return f"<tr{extra}>"+''.join(f"<td>{item}</td>" for item in items)+"</tr>"


def note_cell(event):
    level=event['level']
    return f'<span class="{level}">{LEVELS[level]}</span>'


def index(report,cad,scope):
    events,lines=actions(report,cad)
    counts=Counter(e["level"] for e in events)
    style="'unsafe-inline'"
    output=['<!doctype html><html lang="ru"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        f'<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src \'self\' file: data:; style-src {style}; script-src {style}; base-uri \'none\'; form-action \'none\'">',
        '<link rel="icon" href="data:,"><title>Проверка Э3 и ПЭ3</title><style>'+STYLE+'</style></head><body>',
        '<header><p class="hint">ЕСКД &nbsp; / &nbsp; ПРОВЕРКА КОМПЛЕКТА &nbsp; / &nbsp; ЧЕРНОВИК</p>',
        '<h1>'+html(report["identity"]["name"] or "Наименование не задано")+'</h1>',
        html(report["identity"]["code"])+' &nbsp; · &nbsp; '+html(report["list_identity"]["code"]),
        '<div class="kpi">']
    for value,caption in [(counts['conflict'],'Расхождения'),(counts['review'],'На проверку'),
                          (len(report['trace']),'Позиции'),(cad['netlist']['nets'],'Цепи'),
                          (len(scope["standards"]),'Документы для сверки')]:
        output.append(f'<div><b>{value}</b>{caption}</div>')
    output+=['</div></header>','<nav aria-label="Разделы">']
    for section,label in [('todo','Замечания'),('pages','Листы'),('parts','Состав'),('nets','Соединения'),
                          ('norms','Нормы'),('manual','Ручная проверка')]:
        output.append(f'<a href="#{section}">{label}</a>')
    output+=['</nav><div class="files">',*(f'<a href="{url}">{label}</a>' for url,label in LINKS),'</div>',
        '<section id="todo"><h2>Что требует внимания</h2>']
    if report.get("fixed_frame"):
        output.append('<p><a href="ESKD.kicad_wks">Бланк KiCad с заполненными реквизитами</a> · только для этого комплекта</p>')
    if events:
        output+=['<div class="filters"><label>Показать <select data-filter="issues"><option value="">Все записи</option>',
                *(f'<option value="{key}">{text}</option>' for key,text in LEVELS.items()),
                '</select></label><small aria-live="polite" id="issues-count"></small></div>',
                table(['Оценка','Где','Что обнаружено'],
                      (tr(note_cell(e),html(e['where']),html(e['message']),level=e["level"]) for e in events),'issues')]
    else:
        output.append('<p>В выполненных автоматических проверках замечаний нет. Осталась ручная сверка.</p>')
    output+=['</section><section id="pages"><h2>Печатные листы</h2>',
             '<p class="hint">Откройте страницу в PDF для проверки при масштабе 100 %.</p><div class="grid">']
    for folder,label,key in [('E3','Э3','drawings'),('PE3','ПЭ3','lists')]:
        for sheet in report[key]:
            i=sheet["page"]
            identity=f' id="image-{i}"' if folder=="E3" else ""
            output.append(f'<figure><a href="{folder}.pdf#page={i}"><img{identity} loading="lazy" src="{folder}.review/{i:03}.png" alt="{label}, лист {i}">{label} · лист {i}</a><small>{html(sheet["format"])}</small></figure>')
    output+=['</div></section><section id="parts"><h2>От позиции на схеме до строки перечня</h2>',
        '<p class="hint">Номер строки считается от первой строки под заголовком таблицы. DNP относится к монтажу.</p>',
        '<div class="filters"><label>Поиск <input type="search" data-filter="entries" placeholder="Позиция, артикул, номинал"></label><small aria-live="polite" id="entries-count"></small></div>']
    rows=[]
    for row in report['trace']:
        name=row['reference']
        tag=name+('*' if row.get('adjustable') else '')
        zone=' · зона '+row['zone'] if row['zone'] else ''
        refs=[]
        for sheet in report['drawings']:
            for spot in sheet["positions"].get(name,[]):
                x,y=spot['x_mm'],spot['y_mm']
                i=sheet["page"]
                spot_link=''
                if "width_mm" in sheet:
                    spot_link=(f'<button hidden type="button" class="tiny" data-spot="{html(tag)}" data-page="{i}" '
                               f'data-width="{sheet["width_mm"]}" data-height="{sheet["height_mm"]}" '
                               f'data-w="{spot["w_mm"]}" data-h="{spot["h_mm"]}" data-x="{x}" data-y="{y}" aria-label="Показать {html(tag)} на листе {i}">Фрагмент</button>')
                refs.append(f'<a href="E3.pdf#page={i}">Лист {i}</a> <small>({x}, {y}) мм</small>'+spot_link)
        page=row['list_page']
        target=f'<a href="PE3.pdf#page={page}">Лист {page} · стр. {row["list_row"]}</a>'
        rows.append(tr(f'<b>{html(tag)}</b>{html(zone)}<small>{html({"no":"Без отметки DNP","yes":"DNP · без монтажа"}.get(row["dnp"],"Монтаж уточнить"))}</small>',
                       ' '.join(refs) or 'Проверить вручную',
                       html(row["value"])+'<small>'+html(row['mpn'])+'</small>',target,
                       html(row['name'])+'<small>'+html(row["note"])+'</small>'))
    output.append(table(['Позиция','Э3 · от левого верхнего угла','Значение / MPN','ПЭ3','Запись в перечне'],rows,'entries'))
    output+=['</section><section id="nets"><h2>Сверка схемы</h2>',*('<p>'+html(t)+'</p>' for t in lines),
        '<p class="hint">Список цепей относится к проекту KiCad. Он не подтверждает гальваническую изоляцию, допустимые зазоры и безопасность устройства.</p>']
    if cad['grounds']['domains']:
        output.append(table(['Группа','Назначение по профилю','Сеть','Контактов в профиле'],
                     (tr(html(d['domain']),html(', '.join(d['signs'])),html(d['net']),str(d['contacts'])) for d in cad['grounds']['domains'])))
    ports=[]
    for page in report["drawings"]:
        for evidence in page.get("evidence",[]):
            for p in evidence["pins"]:
                expected=p.get("expected") or {}
                ports.append(tr(html(evidence["reference"])+" · "+html(p["pin"]),
                              html(" / ".join(p["printed"]) or "—"),html(" / ".join(p.get("circuit",[])) or "—"),
                              html(expected.get("circuit","Не задано")),html(p["net"] or "—")))
    if ports:
        output+=['<details><summary>Чтение таблиц соединителей по печатным листам</summary>',
                 table(["Вывод KiCad","Номер на Э3","Цепь на Э3","Задание","Сеть в XML"],ports),'</details>']
    if cad.get('board',{}).get('drc',{}).get('findings'):
        output+=['<details><summary>Результаты DRC</summary>',table(['DRC','Раздел','Тип','Сообщение'],
            (tr(html(d['category']),html(d['section']),html(d['type']),html(d['description']))
             for d in cad['board']['drc']['findings'])),'</details>']
    if cad['erc']['findings']:
        output.append(table(['ERC','Тип','Сообщение'],
                     (tr(html(d['category']),html(d['type']),html(d['description'])) for d in cad['erc']['findings'])))
    output+=['<details><summary>Физические контакты</summary>',
        table(['Позиция','Контакт','Функция','Цепь'], (tr(html(p["reference"]),html(p["pin"]),html(p["function"]),html(p["net"])) for p in cad['netlist']['contacts'])),
        '</details><p><a href="CAD.json">Данные KiCad</a> · <a href="Audit/audit.md">Аудит исходников</a></p></section>',
        '<section id="norms"><h2>Редакции для проверки в РФ</h2>',
        f'<p>Дата контроля {html(scope["as_of"])}. Подбор по виду документа и кодам элементов. Уточните применимость по заданию.</p>']
    rows=[]
    for row in scope['standards']:
        c=row['card']
        items=list(dict.fromkeys(row['attention']+row['alerts']))
        for label,target in row['linked'].items():
            items.append(label+' · '+(target.get('effective') or 'дата требует уточнения'))
        rows.append(tr(official(c.get("url"),row['name']),html(c.get('status','Уточнить'))+'<small>'+html(c.get('checked',''))+'</small>',
                       html(', '.join(row['reasons'])),'<br>'.join(map(html,items)) or '—'))
    output+=[table(['Стандарт','Статус и сверка','Отбор','Оговорки и связи'],rows),
        '<p><a href="NORM.md">Переходы и поправки</a> · <a href="NORM.json">Карточки и привязки к правилам</a></p></section>',
        '<section id="manual"><h2>До передачи документации</h2><ul>',
        *('<li>'+html(v)+'</li>' for v in report["manual"]),
        '</ul><p class="hint">Это черновик. Отчёт относится только к сохранённым версиям файлов. После изменений повторите контроль.</p>',
        '<a href="checks.json">Результаты и контрольные суммы</a></section>',
        '<dialog id="detail" aria-labelledby="detail-caption"><header><h2 id="detail-caption">Фрагмент</h2>',
        '<form method="dialog"><button type="button" autofocus>Закрыть</button></form></header>',
        '<p id="detail-status" role="status"></p><canvas width="1120" height="640">Фрагмент печатного листа</canvas>',
        '<div class="show"><small>Рамка видна только в окне просмотра.</small>',
        '<div><button data-mm="65">Ближе</button> <button data-mm="180">Шире</button></div></div></dialog>',
        '<script>'+SEARCH+'</script></body></html>']
    return '\n'.join(output)


def write(folder,report,cad,scope):
    (folder/'CHECK.md').write_text(markdown(report,cad),encoding='utf8')
    (folder/'CHECK.html').write_text(index(report,cad,scope),encoding='utf8')
    report['files']={p.relative_to(folder).as_posix():digest(p)
                     for p in sorted(folder.rglob('*')) if p.is_file()}
    save_json(folder/'checks.json',report)
    (folder/'checks.sha256').write_text(digest(folder/'checks.json')+'  checks.json\n',encoding='ascii')
