"""Portable, script-free index. All entries use fixed project-independent names."""
from html import escape
from pathlib import PurePosixPath
from workshop_book import cards,TITLE,DESC
from workshop_profile import DOCS,GROUPS,OUT,SOURCES

LABELS={
    "parent":"Э4 и ТЭ4", "loom":"СБ жгута", "loom-spec":"Спецификация жгута",
    "cable":"СБ кабеля", "cable-spec":"Спецификация кабеля", "station":"Монтажный чертёж",
    "station-e5":"Схема подключения", "overlay":"Примерка и DXF", "stands":"Э6 и Э7",
    "mount-wires":"Электромонтаж", "reels":"Раскрой", "shortage":"Дефицит",
    "instruction":"Инструкция и протокол", "ved":"Ведомость и укладка",
}
ACTIONS=(
    ("overlay/panel.dxf","Контуры панели","DXF"),
    ("instruction/IM.docx","Редактируемая ИМ","DOCX"),
    ("instruction/protocol.csv","Бланк контроля","CSV"),
    ("mount-wires/labels.csv","Бирки обоих концов","CSV"),
    ("reels/measured-cuts.csv","Замеры отрезков","CSV"),
    ("ved/packing.csv","Укладка документации","CSV"),
)
STYLE="""
:root{color-scheme:light;--text:#122d41;--ink:#071e2e;--dim:#456071;--accent:#00675e;--pale:#e7f2ef;
--paper:#fff;--line:#cbd9dc;--stop:#944019;--focus:#bc4f17}
*{box-sizing:border-box}body{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;font-size:16px;
line-height:1.55;margin:0;color:var(--text);background:#f4f6f6}
main,header,footer,nav{max-width:1160px;margin:auto;padding-inline:clamp(16px,4vw,48px)}
a{color:var(--accent);text-decoration-thickness:1px;text-underline-offset:.2em}
a:hover{color:var(--stop)}a:focus-visible,summary:focus-visible{outline:3px solid var(--focus);outline-offset:3px}
h1,h2,h3,p{margin:0}h1{font-size:clamp(34px,5vw,62px);line-height:1.1;letter-spacing:-.04em}
h2{font-size:clamp(22px,3vw,31px);line-height:1.2;letter-spacing:-.022em;color:var(--ink)}
h3{font-size:19px;line-height:1.3;letter-spacing:-.013em}p{max-width:64ch}
.hero{background:var(--ink);color:#fff;border-top:6px solid #009c88}
header{padding-top:32px;padding-bottom:38px;display:grid;grid-template-columns:minmax(0,1fr) 248px;gap:12px 32px;align-items:center}header h1{margin:10px 0 12px}
header p{font-size:16px;color:#c5dbe4}header .kicker{color:#82ddce;font-size:13px;
font-weight:680;letter-spacing:.13em;text-transform:uppercase}
.action{align-self:center;display:block;text-decoration:none;
padding:14px 22px;background:#d3fcf4;line-height:1.3;color:#0b443e;font-weight:700;border-radius:4px}
.action small{display:block;font-weight:500;font-size:14px;margin-top:3px}
nav{display:flex;flex-wrap:wrap;gap:10px 24px;padding-top:16px;padding-bottom:16px;border-bottom:1px solid var(--line)}
nav a{font-size:15px;font-weight:650;text-decoration:none}
.quick{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:1px;background:var(--line);
border:1px solid var(--line);margin:24px 0 0}
.quick a{padding:10px 13px;background:var(--paper);font-weight:580;font-size:14px;display:flex;
align-items:center;justify-content:space-between;gap:8px;text-decoration:none}
.quick a:hover{background:#e5efee}
code,small,.doc-id,.meta,.num{font-family:"SFMono-Regular",Consolas,"Liberation Mono",monospace}
small{font-size:12px}section{margin-block:37px;scroll-margin-top:16px}
section>p{color:var(--dim);margin-top:5px;margin-bottom:16px;max-width:80ch}
.num{color:var(--accent);font-size:.77em;margin-right:.65em}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
article{background:var(--paper);border:1px solid var(--line);display:flex;align-items:stretch}
.view{display:flex;flex:0 0 36%;padding:11px;align-items:center;justify-content:center;min-height:145px;background:#e6edef}
.view img{display:block;max-height:138px;max-width:100%;height:auto;width:auto;box-shadow:0 1px 5px #25425825}
.body{padding:15px;display:flex;flex-direction:column;gap:6px;min-width:0}
.meta{color:var(--accent);font-weight:700;font-size:13px}.doc-id{color:var(--dim);font-size:13px;overflow-wrap:anywhere}
h3 a{color:var(--ink);text-decoration:none}.book{font-size:14px;margin-top:auto;padding-top:5px}
details{border-bottom:1px solid var(--line);font-size:14px}
summary{padding:10px 3px;color:var(--accent);cursor:pointer;font-weight:600}
details p{max-width:100%;padding:5px 0 11px}details a{display:inline-block;margin:0 16px 7px 0;overflow-wrap:anywhere;max-width:100%}
.notice{color:var(--stop);background:#fff1df;padding:12px 16px;margin-top:14px;max-width:100%;font-size:15px;border-left:3px solid currentColor}
footer{padding-top:20px;padding-bottom:36px;border-top:1px solid var(--line);font-size:14px;color:var(--dim)}
footer p{max-width:94ch;margin-bottom:8px}.stop .meta{color:var(--stop)}
@media(max-width:850px){.grid{grid-template-columns:1fr}.quick{grid-template-columns:repeat(2,minmax(0,1fr))}
.view{flex-basis:30%}.action{justify-self:start;margin-top:10px}header{grid-template-columns:1fr}}
@media(max-width:490px){.quick{grid-template-columns:1fr}nav{gap:7px 15px}.view{flex-basis:29%;padding:7px}
h3{font-size:16px}.body{padding:12px}.doc-id{font-size:12px}section{margin-block:29px}}
@media print{body{background:white;font-size:10pt}header,main,footer{padding:0}header,.hero{display:block;color:var(--ink);
background:white;border:none}h1{font-size:20pt}header p,header .kicker,.action,nav,.view,.quick,details,#sources,footer{display:none}
section{margin:10pt 0;break-inside:avoid}h2{font-size:13pt}section>p{margin:2pt 0 4pt}.grid{display:block}
article{display:block;border:0;border-bottom:1px solid var(--line)}.body{padding:3pt 0;display:grid;
grid-template-columns:18% 40% 27% 15%;gap:0;align-items:center}.meta,.doc-id,h3,.book{font-size:8pt;line-height:1.2}
.book{padding:0;white-space:nowrap}.book span{display:none}.notice{padding:2pt 4pt;font-size:9pt;margin-top:4pt}}
"""


def paths(folder,items):
    return "".join(f'<a href="{folder}/{f}"><code>{escape(f)}</code></a>' for f in items)


def render():
    items=list(cards())
    head=f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{TITLE} · ЕСКД</title><style>{STYLE}</style></head>
<body id="top"><div class="hero"><header><div><p class="kicker">ЕСКД &nbsp;/&nbsp; Учебный комплект</p>
<h1>{TITLE}</h1><p>Четыре раздела для разбора сборки и контроля. Все изделия и обозначения условны.</p></div>
<a class="action" href="book.pdf">Открыть альбом <small>{len(items)} файлов PDF · {items[-1]["last"]} стр.</small></a>
</header></div><nav aria-label="Разделы">"""
    parts=[head]
    for i,tag in enumerate(("Соединения","Монтаж","Раскрой","Документация"),1):
        parts.append(f'<a href="#group{i}">{i:02d} &nbsp;{tag}</a>')
    parts.append('<a href="#sources">Исходники</a></nav><main><div class="quick">')
    for f,caption,ext in ACTIONS:
        parts.append(f'<a href="{OUT}/{f}">{caption} <small>{ext}</small></a>')
    parts.append('</div>')
    for i,(name,desc,_) in enumerate(GROUPS):
        parts.append(f'<section id="group{i+1}"><h2><span class="num">0{i+1}</span>{name}</h2><p>{desc}</p><div class="grid">')
        sections=[]
        for v in items:
            if v["group"]!=i:
                continue
            key,href=v["key"],v["path"]
            if key not in sections:
                sections.append(key)
            kind="stop" if key=="shortage" else "normal"
            label=escape(v["title"])
            parts.append(f"""<article class="{kind}">
<a class="view" href="{href}" tabindex="-1" aria-hidden="true"><img src="{v["picture"]}" alt=""></a>
<div class="body"><span class="meta">{v["tag"]} · {v["fmt"]} · {v["pages"]} л.</span>
<h3><a href="{href}">{label}</a></h3><span class="doc-id">{v["code"]} · ред. {v["version"]}</span>
<a class="book" href="book.pdf#page={v["first"]}"><span>В альбоме, </span>стр. {v["span"]}</a></div></article>""")
        parts.append('</div>')
        if i==1:
            parts.append('<p class="notice">Для примерки печатайте отдельный PDF на А4 при 100 %. Проверьте обе шкалы и диагональ. До обработки сверьтесь с чертежом панели.</p>')
        if i==2:
            parts.append('<p class="notice">МП-01 рассчитан на 19 заготовок. МП-02 показывает отдельный случай нехватки восьми заготовок. Задание на резку по нему не выпущено.</p>')
        if i==3:
            parts.append('<p class="notice">ВЭ описывает план. Проверены четыре исходных макета, ещё семь документов не предъявлены. Состав папок и подписи требуют фактической проверки.</p>')
        for key in sections:
            aux=[f for f in DOCS[key] if not f.endswith('.pdf')]+['checks.json']
            parts.append(f'<details><summary>{LABELS[key]} · файлы и контроль</summary><p>{paths(OUT+"/"+key,aux)}</p></details>')
        parts.append('</section>')
    parts.append('<section id="sources"><h2>Исходники</h2><p>Работайте с копиями. Основные обозначения и редакции связаны в отчётах каждого раздела.</p>')
    for folder in sorted({str(PurePosixPath(x).parent) for x in SOURCES}):
        rows=[PurePosixPath(f).name for f in SOURCES if str(PurePosixPath(f).parent)==folder]
        parts.append(f'<details><summary>{folder}</summary><p>{paths(folder,rows)}</p></details>')
    parts.append(f"""</section></main><footer><p>{DESC} Координаты и результаты испытаний в исходных данных моделируют пример. Бланки контроля оставлены пустыми.</p>
<a href="README.txt">Как пользоваться</a> &nbsp; · &nbsp; <a href="manifest.json">Состав и контрольные суммы</a> &nbsp; · &nbsp; <a href="#top">Наверх</a></footer></body></html>""")
    return "\n".join(parts).encode("utf-8")


GUIDE="""МОНТАЖ И КАБЕЛИ  /  ЕСКД

Распакуйте архив целиком. Откройте index.html в браузере или book.pdf в программе
просмотра PDF. Подключение к сети не требуется. Нажмите на строку оглавления
альбома, чтобы перейти к документу. В папке documents сохранены отдельные листы,
исходные рисунки, таблицы и отчёты. В подпапках examples находятся учебные данные.

Как читать комплект
1. Сверьте жгут и кабель с Э4 блока. Проверьте точку разветвления, вид на контакты,
   номера жил, резерв, корпус и экран. Обозначение разъёма действует внутри изделия.
2. У индикатора и стенда другие обозначения. Здесь тот же кабель показан в условиях
   монтажа. Сопоставьте МЧ, Э5 и кабель. На Э7 порядок постов при взгляде сзади меняется.
3. Для бумажной примерки возьмите отдельный documents/overlay/overlay.pdf.
   Напечатайте на А4 при 100 % без подгонки. Измерьте 100 мм по каждой оси и 141,42 мм
   по диагонали. Отдельно сверьте номиналы и допуски. В DXF отсутствует наружный контур.
4. На МЭ показана панель сигналов. Сравните бирки обоих концов и длины до зачистки.
   Для раскроя МП-01 и МП-02 заданы разные заказы, один и тот же начальный запас.
   МП-02 — учебный дефицит. Продолжать расход из него нельзя.
5. Работайте с копиями бланков CSV. При импорте сохраните текстовый тип обозначений.
   В ИМ оставлены поля для проверки самого изделия. ВЭ и листы укладки показывают
   план, недостающие документы и места для фактического пересчёта листов.
6. Для редактирования ИМ доступен DOCX. Метрики и пагинация зависят от шрифта и
   редактора. Эталон просмотра — PDF. Для проверки архива используйте команду
   python -B scripts/workshop.py ПУТЬ_К_ZIP --verify из той же версии навыка.

Учебный пример. Для производства не применять. Числа и измерения в исходниках
условны. Исходные производственные документы, разрешение на пуск и протокол
реальной приёмки в комплект не входят.
""".encode("utf-8")
