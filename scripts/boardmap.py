"""Small, local-only SVG locator for proven PCB coordinates in a review journal."""
from html import escape
import math


CSS = """
#locator{margin:0;border:1px solid #cbd9df;border-radius:8px;background:white;overflow:hidden}
#locator figcaption{padding:10px 15px;font-size:13px;border-top:1px solid #dfebef}
#locator svg{width:100%;height:auto;max-height:58vh;display:block;background:#f7fafb}
#locator svg path{fill:none;stroke:#9db0b9;stroke-width:1;vector-effect:non-scaling-stroke}
#locator g[data-id]{cursor:pointer;outline:none}
#locator g circle{fill:white;stroke:currentColor;stroke-width:2;vector-effect:non-scaling-stroke}
#locator g.marker:hover circle,#locator g.marker:focus circle,#locator g.active circle{fill:currentColor;stroke:#172e42}
#locator line{stroke:currentColor;stroke-width:4;vector-effect:non-scaling-stroke;stroke-linecap:round}
#locator .marker.active{color:#8f2f97}
.mark-uuid{color:#b53225}.mark-dnp{color:#0a7068}.mark-axis{color:#b16400}
.map-nav{display:flex;align-items:center;gap:7px;flex-wrap:wrap;padding:10px;background:white;margin:0}
.map-nav select{flex:1;min-width:120px;max-width:100%;width:180px}
#where{margin:0;padding:10px 15px;border-top:1px solid #dfebef;color:#114964;font-size:14px;overflow-wrap:anywhere}
button.locate{margin-top:5px;font-size:13px;padding:4px 9px}
#findings tr:target{background:#e5efee}
@media print{#locator{break-inside:avoid}#locator svg{max-height:86mm}#locator figcaption{font-size:8pt}
#where,.locate,.map-nav{display:none!important}#locator svg g.active circle{fill:white}}
"""


JS = """
const map=document.getElementById('locator');
if(map){
 const drawing=map.querySelector('svg'), options=document.getElementById('target');
 const base=drawing.getAttribute('viewBox'), info=document.getElementById('where');
 const initial=info.textContent, goto=document.getElementById('goto');
 let current=base;
 function selectPoint(id,zoom){
   options.value=id;
   const node=document.getElementById('pin-'+id);
   map.querySelectorAll('.marker.active').forEach(p=>p.classList.remove('active'));
   if(!node){
     current=base;
     info.textContent=initial;
     goto.hidden=true;
   }else{
     node.classList.add('active');
     drawing.appendChild(node);
     current=zoom?node.dataset.view:base;
     info.textContent=node.querySelector('title').textContent;
     goto.hidden=false;
   }
   drawing.setAttribute('viewBox',current);
 }
 const choose=(id)=>selectPoint(id, document.getElementById('zoom').checked);
 options.addEventListener('change',()=>choose(options.value));
 document.getElementById('zoom').addEventListener('change',()=>choose(options.value));
 map.querySelectorAll('[data-id]').forEach(node=>{
    node.addEventListener('click',()=>choose(node.dataset.id));
    node.addEventListener('keydown',e=>{
       if(e.key==='Enter'||e.key===' '){e.preventDefault();choose(node.dataset.id);}
    });
 });
 document.querySelectorAll('button.locate').forEach(btn=>btn.addEventListener('click',()=>{
   choose(btn.dataset.id); options.focus({preventScroll:true}); map.scrollIntoView({block:'center'});
 }));
 goto.addEventListener('click',()=>{
   document.getElementById('reset').click();
   location.hash='issue-'+options.value;
   document.getElementById('issue-'+options.value).scrollIntoView({block:'center'});
 });
 window.addEventListener('beforeprint',()=>drawing.setAttribute('viewBox',base));
 window.addEventListener('afterprint',()=>drawing.setAttribute('viewBox',current));
}
"""


def _box(points, margin):
    x, y = zip(*points)
    w, h = max(x)-min(x)+2*margin, max(y)-min(y)+2*margin
    # Keep narrow boards and single-position zooms useful on a phone.
    width = max(w, h*1.35)
    height = max(h, w*.45)
    return ((min(x)+max(x)-width)/2, (min(y)+max(y)-height)/2, width, height)


def _fmt(vals):
    return " ".join(f"{n:.8f}".rstrip("0").rstrip(".") for n in vals)


def render(doc):
    """Use physical coordinates only, never infer a PCB location from a schematic."""
    items = [(i, r) for i, r in enumerate(doc["issues"], 1) if r.get("points_mm")]
    if not items:
        return ""
    mount = doc["details"]["mount"]["positions"]
    axes = doc["details"]["tracks"].get("axes")
    points = [[a["x"], a["y"]] for a in mount.values()]
    points += [p for i, r in items for p in r["points_mm"]]
    points += [p for axis in (axes or []) for p in (axis[:2], axis[2:])]
    if not all(len(p)==2 and all(isinstance(n, (int, float)) and math.isfinite(n)
                                 and abs(n) <= 1e5 for n in p) for p in points):
        raise ValueError("Проверь координаты ориентиров на плате")
    box = _box(points, 5)
    radius = min(max(.3, box[2]/115), 1.65)
    labels, marks, priority = [], [], []
    for i, issue in items:
        group = {"uuid":"uuid", "dnp":"dnp"}.get(issue["code"], "axis")
        pairs = issue["points_mm"]
        coords = " → ".join(_fmt(p) for p in pairs[:2])
        short = {"uuid":"Повтор UUID", "dnp":"Паста на DNP",
                 "coincident":"Совпадение", "partial_overlaps":"Перекрытие"}[issue["code"]]
        text = f'{i} · {short} · {escape(issue["location"])}'
        labels.append(f'<option value="{i}">{text}</option>')
        title = text + (f' · начало посадочного места ({coords}) мм' if group == 'dnp' else '')
        layer = priority if group == "uuid" else marks
        layer.append(f'<g tabindex="0" role="button" class="marker mark-{group}" id="pin-{i}" '
                     f'data-id="{i}" data-view="{_fmt(_box(pairs,8))}" aria-label="{title}"><title>{title}</title>')
        if len(pairs) == 1:
            pairs = pairs * 2
        for a,b in zip(pairs[::2],pairs[1::2]):
            x,y = [(u+v)/2 for u,v in zip(a,b)]
            layer.append(f'<circle cx="{x}" cy="{y}" r="{radius}"/>')
            if a != b:
                layer.append(f'<line x1="{a[0]}" y1="{a[1]}" x2="{b[0]}" y2="{b[1]}"/>')
        layer.append('</g>')
    path = "".join(f'M{_fmt(a[:2])}L{_fmt(a[2:])}' for a in (axes or []))
    context = f'<path d="{path}"/>' if path else ''
    note = ("Серым показаны оси прямых участков всех слоёв." if axes else
            "Оси дорожек не показаны. Видны привязки посадочных мест.")
    refs = []
    for name,p in sorted(mount.items()):
        title = escape(f'{name} · {p["side"]} · ({p["x"]}, {p["y"]}) мм')
        refs.append(f'<circle cx="{p["x"]}" cy="{p["y"]}" r="{radius*.29}" fill="#506879">'
                    f'<title>{title}</title></circle>')
    return f"""<h2>Где проверить плату</h2><figure id="locator">
<nav class="map-nav"><select id="target" aria-label="Замечание на плате">
<option value="">Все привязки · {len(items)}</option>{''.join(labels)}</select>
<label><input id="zoom" style="min-width:auto" type="checkbox" checked> Приблизить</label>
<button id="goto" hidden>К записи</button></nav>
<svg viewBox="{_fmt(box)}" role="group" aria-label="Карта замечаний по координатам платы">
{context}{''.join(refs)}{''.join(marks+priority)}</svg>
<p id="where" aria-live="polite">Выбери запись или отметку на карте. Номер совпадает с номером в журнале.</p>
<figcaption><b class="mark-uuid">Повтор UUID</b> · <b class="mark-axis">Перекрытие дорожек</b> ·
<b class="mark-dnp">Паста на DNP</b>. Вид сверху, ось Y вниз. {note} Точки — начала посадочных мест, включая DNP.
Дуги, зоны, границы платы, ширины и контуры окон пасты не отображаются. Проверь геометрию в САПР и CAM.</figcaption></figure>"""
