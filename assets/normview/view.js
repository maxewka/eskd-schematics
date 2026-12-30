"use strict";
(() => {
const $ = id => document.getElementById(id);
const db = JSON.parse($("records").textContent);
const a = db.audit;
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const clean = s => String(s ?? "").toLowerCase().replace(/ё/g,"е").replace(/[−‑—–‐]/g,"-").trim().replace(/\s+/g," ");
const words = s => clean(s).split(" ").filter(Boolean);
const fmt = n => Number(n).toLocaleString("ru-RU").replace(/(\d)(?=(\d{3})+$)/g,"$1 ");
const day = val => val ? val.split("-").reverse().join(".") : "";
const collate = new Intl.Collator("ru", {numeric:true, sensitivity:"base"});
const paths = {
  search:"M16 16l5 5M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0",
  book:"M4 20a2 2 0 0 1 2-2h14V3H6a2 2 0 0 0-2 2v15a2 2 0 0 0 2 2h14M8 3v15",
  check:"M4 12l5 5L20 6", next:"M5 12h14m-6-6 6 6-6 6", back:"M19 12H5m6-6-6 6 6 6",
  pages:"M5 4h13v13H5zM9 8h5m-5 4h3M8 21h14V7",
  list:"M4 6h1m4 0h11M4 12h1m4 0h11M4 18h1m4 0h11",
  star:"M6 3h12v18l-6-4-6 4z", close:"M6 6l12 12M6 18 18 6", plus:"M12 5v14M5 12h14",
  out:"M5 4h7M4 4v16h16v-8M14 4h6v6M20 4 9 15",
  down:"M12 2v13m-5-5 5 5 5-5M4 16v5h16v-5",
  board:"M3 4h18v16H3zM4 9h6l4 4h7M5 16h4m7-8h2",
  wire:"M3 5h4v5H3zM17 14h4v5h-4zM7 7h3q2 0 2 2v5q0 2 2 2h3",
  power:"M13 2 4 14h7l-1 8 10-13h-7z",
  lab:"M3 4h18v13H3zM9 21h6m-3 0v-4M5 11h3l2-4 3 7 2-4h4",
  icons:"M2 12h5m10 0h5M7 9h10v6H7zM12 2v4m0 12v4",
  print:"M6 9V3h12v6M7 17H3V9h18v8h-4M7 14h10v7H7zM17 11h1"
};
const icon = (name, s=17) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[name]}"/></svg>`;
function external(url, title) {
  try {
    const u = new URL(url);
    if(u.protocol==="https:" && !u.username && !u.password && !u.port &&
       ["nd.gostinfo.ru","protect.gost.ru","github.com","rags.ru"].includes(u.hostname))
      return `<a href="${esc(u.href)}" target="_blank" rel="noopener noreferrer">${esc(title)}&nbsp;${icon("out",13)}</a>`;
  } catch {}
  return esc(title);
}
const groups = Object.fromEntries(Object.entries(db.statuses).flatMap(([k, values])=>values.map(v=>[v,k])));
const rows = db.entries.map(([name,title,status,id,oks,series]) => {
  const x = db.details[name] || {};
  const cards = [...(x.rules || []), ...(x.printed || [])].sort((a,b) => {
    const r=db.cards[a], s=db.cards[b];
    return Number((r.pages||r.print_pages).split(" ")[0])-Number((s.pages||s.print_pages).split(" ")[0]) || collate.compare(r.clause,s.clause);
  });
  const text = cards.map(k => {
    const r = db.cards[k];
    return [k,r.subject,r.rule,r.check,r.clause,r.scope].join(" ");
  }).join(" ");
  return {name,title,status,id,oks,series,x,cards,category:groups[status],hay:clean([name,title,x.section,...oks,text].join(" "))};
});
const byName = new Map(rows.map(r => [r.name,r]));
const tabs = {home:"Обзор",list:"Стандарты",profiles:"По изделию",symbols:"УГО",pcb:"Платы",smt:"Монтаж",loom:"Жгуты",chosen:"Выбранное"};
const state = {tab:"home", profile:"board", chosen:new Set(), page:0, size:40, modal:"", history:[]};
const fresh = () => ({q:"",scope:"all",oks:"",level:"all",status:"active",pnst:false,profile:""});
let f = fresh();
const statusTag = r => `<span class="tag ${r.category}">${esc(r.status)}</span>`;
const tag = (x,k="") => `<span class="tag ${k}">${esc(x)}</span>`;
const go = (x) => `<button type="button" class="detail-link" data-doc="${esc(x)}">${esc(x)}${byName.get(x).category!=="active" ? statusTag(byName.get(x)) : ""}</button>`;
const opts = (entries,value) => entries.map(([k,label])=>`<option value="${esc(k)}"${k===value?" selected":""}>${esc(label)}</option>`).join("");
const btn = (act,label,sym,klass="ghost") => `<button class="${klass}" data-do="${act}">${sym?icon(sym):""}${label}</button>`;
const head = (title, text, controls="") => `<div class="top"><div><h1>${esc(title)}</h1><p>${text}</p></div>${controls}</div>`;
const pick = (r,wide=false) => {
 const on = state.chosen.has(r.name);
 const label = (on?"Убрать из выбранного":"Добавить в выбранное");
 return `<button class="${wide?"ghost":"icon"}" aria-pressed="${on}" aria-label="${label} · ${esc(r.name)}" title="${label}" data-save="${esc(r.name)}">${icon(on?"check":"star")}${wide?(on?"В выбранном":"Сохранить"):""}</button>`;
};
const subset = k => db.compare.find(r=>r.key===k);
const ref = (k,label,others="") => `<button class="link" data-scope="${k}" ${others}>${label}</button>`;
function nav(){
  $("tabs").innerHTML=Object.entries(tabs).map(([k,label])=>`<button data-tab="${k}" ${k===state.tab?'aria-current="page"':""}>${label}${k==="chosen"?` <span class="count">${state.chosen.size}</span>`:""}</button>`).join("");
  $("date").textContent="Срез на "+day(a.date);
}
function home(){
 const before = Object.values(db.old);
 const count = a.rules+a.print_rules;
 const oldRules = before.reduce((n,x)=>n+x,0);
 const oldReviewed = before.filter(Boolean).length;
 const stats = [
   ["book","В реестре навыка",a.registered,before.length,"registered"],
   ["check","С разбором пунктов",a.reviewed,oldReviewed,"rules"],
   ["pages","Карточки пунктов",count,oldRules,"clauses"],
   ["icons","Образцы УГО",a.symbols,0,"symbols"]
 ];
 const first = subset("eskd");
 const later = rows.filter(r=>r.series==="ЕСКД" && r.category==="future");
 const dates = new Set(later.map(r=>r.x.effective));
 const quick = [["board","board"],["harness","wire"],["power","power"],["lab","lab"]];
 return head("ЕСКД и смежные ГОСТ", "Электроника и электротехника · Изменения относительно версии 5.2.0-dev",
   `<button class="btn" data-do="reset">${icon("search")} Найти стандарт</button>`)+
 `<div class="statgrid">${stats.map(([sym,label,n,prev,action])=>`<button class="stat" data-do="${action}">
 <span class="label">${icon(sym)}${label}</span><strong>${fmt(n)}</strong><small>${action==="symbols"?`${fmt(db.verified.links)} связей с пунктами`:`<b>${n>prev?"+":""}${fmt(n-prev)}</b> было ${fmt(prev)}`}</small></button>`).join("")}</div>
 <div class="board"><div class="pad">
 <div class="card">
   <div class="headrow"><h2>Охват действующих редакций</h2>${btn("method","Как считали","","link small")}</div>
   <div class="legend"><span><i></i>Есть разборы</span><span><i></i>В реестре без разборов</span><span><i></i>Вне реестра</span></div>
   ${db.compare.slice(0,4).map(r=>`<button class="chart" data-scope="${r.key}">
      <span class="labelrow"><b>${esc(r.title)}</b><strong>${fmt(r.registered)} из ${fmt(r.total)}</strong></span>
      <span class="track"><i style="width:${100*r.reviewed/r.total}%"></i><i style="width:${100*(r.registered-r.reviewed)/r.total}%"></i></span>
      <small><span>В реестре ${fmt(r.before)} → ${fmt(r.registered)}</span><span>С разборами ${r.prior} → ${r.reviewed}</span>${r.gap?`<span>Вне реестра ${fmt(r.gap)}</span>`:""}</small></button>`).join("")}
 </div>
 <div class="card"><div class="headrow"><h2>По направлениям ОКС</h2>${ref("electronics","ОКС 29 и 31")}</div>
 <p class="below small">Числа до и после доработки. Группы пересекаются. Выбери строку для перехода к стандартам.</p>
 <div class="data spaced"><table class="compact"><thead><tr><th>Направление</th><th>Всего</th><th>В реестре</th><th>С разбором</th></tr></thead><tbody>
 ${db.compare.slice(4).map(r=>`<tr><td><button data-scope="${r.key}"><span>${r.key}</span> · ${esc(r.title)}</button></td><td>${fmt(r.total)}</td><td class="n">${r.before} → ${r.registered}</td><td class="n">${r.prior} → ${r.reviewed}</td></tr>`).join("")}
 </tbody></table></div></div></div>
 <aside class="pad">
  <div class="card"><h2>Подбор по изделию</h2>
  <p class="below small">${a.profiles} профиль · ${a.questions} вопросов для проверки</p>
  ${quick.map(([k,i])=>`<button class="row" data-prof="${k}">${icon(i,20)}<span>${esc(db.topics[k].title)}</span>${icon("next")}</button>`).join("")}
  <button class="link spaced" data-tab="profiles">Открыть все направления</button></div>
  <div class="card"><div class="headrow"><h2>Что ещё сверить</h2></div>
  <p class="note">В ЕСКД у <b>${first.registered-first.reviewed}</b> действующих редакций пока нет разбора отдельных пунктов.
  <br>${ref("eskd","Показать пробелы",'data-level="unread"')}</p>
  <p class="note">${later.length} редакция ЕСКД принята на будущее. ${dates.size===1?"Дата введения — "+day([...dates][0])+".":""}
  <br>${ref("eskd","Проверить переходы",'data-status="future"')}</p>
  <p class="note">Статус требует уточнения для ${a.unconfirmed.length+a.conflicts.length} обозначений.
  <br>${ref("all","Открыть записи",'data-status="unknown"')}</p></div>
  <div class="notice">В поиске ${fmt(a.names)} редакций, включая архивные. Карточка пункта содержит пересказ и способ проверки. Применимость к конкретному изделию устанавливает разработчик.</div>
 </aside></div>`;
}

const scopes={all:"Все области",eskd:"ЕСКД по названию",series:"Серия 2 по номеру",schemes:"Схемы и знаки 2.7",ugo:"УГО электротехники",electronics:"ОКС 29 + 31",registry:"Реестр навыка"};
const levels={all:"Любой уровень",registered:"Есть в реестре",rules:"Есть разборы",unread:"В реестре без разборов",gap:"Вне реестра",symbols:"Есть образцы УГО",pdf:"Есть хеш PDF",noOfficial:"Нет снимка Росстандарта",parallel:"Несколько действующих лет",added:"Новые записи реестра",improved:"Добавлены разборы"};
const statuses={active:"Действуют",future:"Приняты на будущее",history:"Архив",unknown:"Требуют уточнения",all:"Любой статус"};
const groupNames = { "01":"Общие положения", "03":"Организация", "13":"Безопасность", "17":"Метрология", "19":"Испытания", "25":"Машиностроение", "27":"Энергетика", "29":"Электротехника", "31":"Электроника", "33":"Телекоммуникации", "35":"Информационные технологии", "91":"Строительство" };
const oklist = Object.keys(db.groups);
const okOptions = [["","Все группы ОКС"],...[...new Set(oklist.map(k=>k.slice(0,2)))].flatMap(k=>[
 [k, k+" · "+(groupNames[k]||"Весь раздел")+" в выборке"],
 ...oklist.filter(v=>v.startsWith(k+".")).map(v=>[v, v+" · "+db.groups[v][0].split("*")[0]])
])];
function matches(r, filter) {
 const catalogue = !!r.x.basis;
 if((r.name.startsWith("ПНСТ ")&&!filter.pnst) || filter.status!=="all" && r.category!==filter.status) return false;
 if(filter.oks && !r.oks.some(k=>k===filter.oks || k.startsWith(filter.oks+"."))) return false;
 switch(filter.scope){
 case "eskd": if(r.series!=="ЕСКД")return false;break;
 case "series": if(!r.series)return false;break;
 case "schemes": if(r.series!=="ЕСКД"||!r.name.split(" ").at(-1).startsWith("2.7"))return false;break;
 case "ugo": if(r.x.section!=="УГО электротехники")return false;break;
 case "electronics": if(!r.oks.some(k=>["29","31"].includes(k.slice(0,2))))return false;break;
 case "registry": if(!catalogue)return false;break;
 }
 switch(filter.level) {
 case "rules":return !!r.cards.length;
 case "unread":return catalogue && !r.cards.length;
 case "gap":return !catalogue;
 case "registered":return catalogue;
 case "symbols":return !!r.x.symbols;
 case "pdf":return !!r.x.sha256;
 case "noOfficial":return !r.x.official;
 case "parallel":return !!r.x.parallel;
 case "added":return catalogue && !(r.name in db.old);
 case "improved":return r.cards.length>(db.old[r.name]||0);
 default:return true;
 }
}
function filterRows() {
 if(state.tab==="chosen")return [...state.chosen].map(n=>byName.get(n));
 const tokens=words(f.q);
 const profile = f.profile && new Set(db.routes[f.profile].flatMap(r=>r.editions));
 const found = rows.filter(r=>(!profile||profile.has(r.name)) && matches(r,f) && tokens.every(t=>r.hay.includes(t)));
 const pref = clean(f.q);
 const score = r => {
   let v=r.cards.length?3:r.x.basis?5:6;
   if(!pref)return v;
   const name=clean(r.name), number=name.split(" ").at(-1);
   if([name, number, name.replace(/-\d+$/,""), number.replace(/-\d+$/,"")].includes(pref))return 0;
   if(name.includes(pref))return 1;
   if(clean(r.title).includes(pref))return 2;
   return v;
 };
 const scored = found.map(r=>[r,score(r)]);
 scored.sort(([a,i],[b,j])=>i-j || collate.compare(a.name,b.name));
 return scored.map(pair=>pair[0]);
}
function catalog(){
 const control = (key,title,all) => `<label>${title}<select id="f-${key}" data-filter="${key}">${opts(all,f[key])}</select></label>`;
 return head("Стандарты",`Поиск по обозначению, названию, предмету проверки и тексту карточки. В выборке ${a.groups} групп ОКС.`,btn("reset","Сбросить фильтры"))+
 `<div class="card"><div class="filters">
 <label>Номер или слова<input type="search" id="query" placeholder="Например, 2.417, жгут, отверстия или ЭМС" autocomplete="off" value="${esc(f.q)}"></label>
 ${control("oks","Классификатор",okOptions)}
 ${control("scope","Область",Object.entries(scopes))}
 ${control("status","Статус",Object.entries(statuses))}
 ${control("level","Что есть в навыке",Object.entries(levels))}
 </div><div class="split spaced">
 <label class="check"><input type="checkbox" id="prelim" ${f.pnst?"checked":""}>Включить предварительные стандарты</label>
 ${f.profile?`<button class="pill" data-do="allProfiles">${esc(db.topics[f.profile].title)} ${icon("close",14)}</button>`:""}</div></div>
 <div id="results"></div>`;
}
const sourceUrl = r => r.id ? "https://nd.gostinfo.ru/document/"+r.id+".aspx":"";
function tableRow(r){
 const x=r.x;
 return `<tr><td><button data-doc="${esc(r.name)}">${esc(r.name)}</button><small>${esc(r.oks.join(" · ") || r.series)}</small></td>
 <td>${esc(r.title)}${x.parallel?'<small>Проверь действующие редакции разных лет</small>':""}</td>
 <td>${statusTag(r)}<small>${x.effective?"с "+day(x.effective):""}</small></td>
 <td>${r.cards.length?tag("Пункты · "+r.cards.length,"green"):x.basis?tag("В реестре"):'<small>Вне реестра</small>'}
 ${x.symbols?`<small>УГО · ${x.symbols.length}</small>`:""}</td><td>${pick(r)}</td></tr>`;
}
function results(){
 const hits=filterRows();
 const m=hits.length, pages=Math.ceil(m/state.size), chosen=state.tab==="chosen";
 state.page=Math.max(0, Math.min(state.page,pages-1));
 const start=state.page*state.size;
 const dest=$(chosen?"selection":"results");
 if(!m){
   dest.innerHTML=`<div class="card spaced empty"><h2>${chosen?"Список пока пуст":"Ничего не найдено"}</h2><p class="muted">${chosen?"Отмечай нужные редакции кнопкой со значком закладки.":"Проверь номер, год и фильтры. Для будущих редакций и архива выбери «Любой статус»."}</p>${chosen?'<button class="btn" data-tab="list">Выбрать стандарт</button>':btn("expand","Искать по всем фильтрам","","btn")}</div>`;
   return;
 }
 const current=hits.slice(start,start+state.size);
 const reviewed=hits.filter(r=>r.cards.length).length, known=hits.filter(r=>r.x.basis).length;
 dest.innerHTML=`<div class="controls"><div role="status"><b>Найдено ${fmt(m)}</b> <span class="muted small"> · В реестре ${fmt(known)} · С разборами ${fmt(reviewed)}</span></div>
 <div class="tools">${btn("export","Скачать CSV","down")}</div></div>
 <div class="card nopad"><table class="gridtable"><thead><tr><th>Обозначение</th><th>Наименование</th><th>Статус</th><th>В навыке</th><th aria-label="Закладка"></th></tr></thead>
 <tbody>${current.map(tableRow).join("")}</tbody></table>
 <div class="split pages"><span>${fmt(start+1)}–${fmt(start+current.length)} из ${fmt(m)}</span>
 <div class="tools"><button class="icon" aria-label="Предыдущая страница" data-page="-1" ${!start?"disabled":""}>${icon("back")}</button>
 ${fmt(state.page+1)} / ${fmt(pages)}
 <button class="icon" aria-label="Следующая страница" data-page="1" ${state.page+1===pages?"disabled":""}>${icon("next")}</button></div></div></div>`;
}
function chosen(){
 return head("Выбранные редакции","Отметки хранятся до закрытия страницы. Скачай CSV, чтобы сохранить список и вписать обоснования.",btn("clear","Очистить список"))+'<div id="selection"></div>';
}
function csvCell(value) {
 let s=String(value??"").replace(/[\x00-\x1f]+/g," ");
 if(/^\s*[=+@\-]/.test(s))s="'"+s;
 return '"'+s.replace(/"/g,'""')+'"';
}
function exportCsv(){
 const rows=filterRows();
 const out=[["Обозначение","Наименование","ОКС","Статус в срезе","Введение","Ограничение","Срез","Реестр","Число карточек","Карточки","Институт","Росстандарт","Применимость","Основание решения","Ответственный"]];
 for(const r of rows)out.push([r.name,r.title,r.oks.join(", "),r.status,r.x.effective,r.x.detail?.until,a.date,r.x.basis||"Вне реестра",r.cards.length,r.cards.join(" "),sourceUrl(r),r.x.official?.url,"","",""]);
 const csv="\ufeff"+out.map(r=>r.map(csvCell).join(";")).join("\r\n")+"\r\n";
 const link=document.createElement("a");
 link.href=URL.createObjectURL(new Blob([csv],{type:"text/csv;charset=utf-8"}));
 link.download="ESKD-"+a.date+"-"+rows.length+".csv";
 link.click();
 setTimeout(()=>URL.revokeObjectURL(link.href),30000);
}

function profiles(){
 const k=state.profile, p=db.topics[k], steps=db.routes[k];
 const options=Object.entries(db.topics).map(([v,d])=>[v,d.title]);
 const names=new Set(steps.flatMap(s=>s.editions));
 return head("Подбор по изделию","Сначала проверь назначение и границы изделия. Каждый вопрос подсказывает, какой документ открыть и что в нём сверить.",btn("print","Печать","print"))+
 `<div class="duo">
 <label class="narrow">Направление<select id="chooseProfile">${opts(options,k)}</select></label>
 <div class="card rail">${options.map(([v,label])=>`<button data-prof="${v}" aria-current="${k===v}">${esc(label)}</button>`).join("")}</div>
 <div class="pad"><div class="card profile">
 <div class="headrow"><h2>${esc(p.title)}</h2><button class="link small" data-route="${k}">Все редакции · ${names.size}</button></div>
 <p class="below">${esc(p.purpose)}</p><p class="notice spaced">Это вопросы для отбора. Перечень включает смежные документы, отдельные принятые и прежние редакции. Открой обозначение, чтобы уточнить статус и основание.</p>
 <div class="spaced">${steps.map((s,i)=>`<div class="step"><h3><strong>${String(i+1).padStart(2,"0")}</strong>${esc(s.topic)}</h3>
 <p class="muted">${esc(s.condition)}</p><p>${esc(s.review)}</p><div class="tags">${s.editions.map(go).join("")}</div></div>`).join("")}</div>
 </div><div class="card"><h3>Смежные направления</h3><div class="tags spaced">${p.related.map(v=>`<button class="pill" data-prof="${v}">${esc(db.topics[v].title)}</button>`).join("")}</div></div>
 </div></div>`;
}
const img = x => `<img loading="lazy" src="data:image/svg+xml;base64,${x.image}" alt="${esc(x.title)}">`;
const symTile = (k) => {
 const x=db.library[k];
 return `<button class="sym" data-sym="${esc(k)}">${img(x)}<span>${esc(x.title)}<small>${esc(x.standard)} · ${esc(k)}</small></span></button>`;
};
function symbols(){
 const sets=[...new Set(Object.values(db.library).map(x=>x.standard))].sort(collate.compare);
 return head("Условные графические обозначения","Учебные образцы. Открой знак, чтобы увидеть роли выводов и основание для проверки геометрии.")+
 `<div class="card filters"><label>Элемент, вывод или ключ<input type="search" id="symbolQuery" autocomplete="off" placeholder="Например, конденсатор, c_el, диод или NC"></label>
 <label>Основная редакция<select id="symbolDoc">${opts([["","Все редакции"],...sets.map(v=>[v,v])],"")}</select></label></div>
 <div id="gallery"></div>`;
}
function gallery(){
 const terms=words($("symbolQuery").value), doc=$("symbolDoc").value;
 const found=Object.entries(db.library).filter(([k,x])=>{
   const text=clean([k,x.title,x.roles,x.standard,x.basis,x.criterion].join(" "));
   return (!doc || x.standard===doc) && terms.every(t=>text.includes(t));
 }).map(([k])=>k);
 $("gallery").innerHTML=`<div class="controls"><b>Найдено ${found.length} из ${a.symbols}</b>${btn("symreset","Сбросить фильтры","","link small")}</div><div class="grid">${found.map(symTile).join("")}</div>`;
}
function linkEdition(text){
 const labels=String(text).split(/(ГОСТ (?:Р )?(?:(?:МЭК|IEC|ИСО|ISO|CISPR|СИСПР) )?[\d.А-ЯA-Z-]+-\d{2,4})/g);
 return labels.map(t=>byName.has(t)?`<button class="link" data-doc="${esc(t)}">${esc(t)}</button>`:esc(t)).join("");
}
function clause(key, singled=false){
 const r=db.cards[key];
 const print=r.print_pages;
 const loc=/^\d/.test(r.clause)?"п. "+r.clause:r.clause.replace(/(табл\.|поз\.|п\.|прил\.)(?=\d)/g,"$1 ").replace(", п. ",", поз. ");
 const more=(r.revisions||[]).map(x=>`<div class="small">${external(x.url,x.label)} · с ${day(x.effective)} · с. ${x.page}</div>`).join("")
   +Object.entries(r.amendment_sources||{}).map(([label,v])=>`<div class="small">Поправка · ${external(v.source,label)}</div>`).join("");
 return `<article class="clause ${singled?"highlight":""}" data-card="${esc(key)}">
 <span class="kicker">${esc(r.standard)} · ${esc(loc)} · ${esc(r.modality)}</span>
 <h3>${esc(r.subject)}</h3><p>${esc(r.rule)}</p>
 <p class="muted"><b>Проверка</b> · ${esc(r.check)}</p>
 <div class="tags">${tag(r.scope)}${tag(key)}
 <span class="small muted">${print?`Печатные страницы · ${Object.entries(r.page_sources).map(([n,s])=>external(s.source,n)).join(", ")}`:`Страницы PDF · ${esc(r.pages.split(" ").join(", "))}`}</span></div>${more}</article>`;
}
function edition(r, key=""){
 const x=r.x, o=x.official||{}, d=x.detail||{};
 const m=Object.entries({rf:"Для РФ",replacement:"Заменяющий документ",supersedes:"Взамен",partial:"Частичная замена",withdrawn:"Ограничение",note:"Примечание"});
 const fields=m.filter(([k])=>o[k] && o[k]!=="-" || k==="rf" && d.rf).map(([k,label])=>`<p class="spaced"><b>${label}</b> · ${linkEdition(o[k] && o[k]!=="-"?o[k]:d.rf)}</p>`);
 const sources=Object.entries(o.sources||{});
 const notices=o.amendments||[];
 const related=Object.entries(db.routes).filter(([k,arr])=>arr.some(q=>q.editions.includes(r.name)));
 const current=x.effective?tag("Введение "+day(x.effective)):"";
 const historical=r.category==="history"?'<p class="notice spaced">Архивная редакция. Уточни основания её применения и действующие замены.</p>':"";
 const future=r.category==="future"?'<p class="notice spaced">Принята на будущее. До введения отдельно проверь возможность и основание досрочного применения.</p>':"";
 const old=db.old[r.name];
 const before=old===undefined?"В исходном реестре отсутствует":"Разборов в 5.2.0-dev · "+old;
 return `<div class="card">
   <h2 id="heading">${esc(r.name)}</h2>
   <p class="spaced">${esc(r.title)}</p>
   <div class="tags spaced">${statusTag(r)}${current}${d.until?tag("Ограничение "+day(d.until),"amber"):""}${x.basis?tag(x.basis):tag("Вне реестра")}</div>
   ${historical}${future}
   ${x.parallel?`<div class="notice spaced">Есть другие действующие редакции с этим номером. Сопоставь части, состав и область применения.<div class="tags spaced">${x.parallel.map(go).join("")}</div></div>`:""}
   ${fields.join("")}
   <div class="tags spaced">${r.oks.map(k=>`<button class="pill" title="${esc(db.groups[k][0])}" data-scope="${k}" data-status="all">ОКС ${esc(k)}</button>`).join("")}
   ${related.map(([k])=>`<button class="pill" data-prof="${k}">${esc(db.topics[k].title)}</button>`).join("")}</div></div>
   <div class="card"><h3>Основания и источники</h3>
   <p class="spaced">${o.url?`${external(o.url,"Росстандарт")} · ${esc(o.status)} · ${day(o.checked)}`:"В снимке нет карточки Росстандарта."}</p>
   <p>${r.id?`${external(sourceUrl(r),"Институт стандартизации")} · ${esc(x.institute||r.status)} · ${day(a.date)}${d.detail==="выдача"?" · только строка выдачи":""}`:"В выборке института статус не найден."}</p>
   ${x.pdf?`<details class="spaced small"><summary>Копия PDF и контрольная сумма</summary><p>${external(x.pdf,"Ссылка на копию")}</p><p class="hash">SHA-256 · ${esc(x.sha256)}</p></details>`:""}
   ${x.printed?`<p class="spaced small">${external(db.cards[x.printed[0]].source,"Печатная копия")} · ${esc(db.cards[x.printed[0]].copy_note)}</p>`:""}
   ${notices.length?`<details class="spaced small"><summary>Изменения и поправки · ${notices.length}</summary><ul>${notices.map(note=>{
      const found=sources.find(([u,label])=>label===note);
      return "<li>"+(found?external(found[0],note):esc(note))+"</li>";
    }).join("")}</ul></details>`:""}
   <p class="muted small spaced">${before}. Статус относится к срезу. Перед выпуском сверь область применения, актуальный текст и поправки.</p>
   </div>
   ${x.symbols?`<details class="card"><summary>Учебные УГО · ${x.symbols.length}</summary><div class="grid spaced">${x.symbols.map(symTile).join("")}</div></details>`:""}
   <div class="card"><h3>Разобранные пункты · ${r.cards.length}</h3>
   ${r.cards.length?`<label class="spaced no-print">Поиск по карточкам этой редакции<input type="search" id="clauseQuery" autocomplete="off" placeholder="Номер, термин или предмет проверки"></label>
   <div id="clauses" class="spaced">${r.cards.map(k=>clause(k,k===key)).join("")}</div><p id="noClause" class="spaced" hidden>Подходящих карточек нет.</p>`:`<p class="spaced muted">Для этой редакции пока не составлены карточки с привязкой к страницам. Открой первоисточник и проверь нужные пункты.</p>`}</div>`;
}

function sample(k){
 const x=db.library[k];
 return `<div class="card"><div class="sample">${img(x)}<div>
 <h2 id="heading">${esc(x.title)}</h2><p class="muted spaced">${esc(k)} · ${esc(x.basis)}</p><p>${esc(x.criterion)}</p>
 <p class="spaced">${go(x.standard)}</p></div></div>
 <div class="notice spaced">Роли выводов · ${esc(x.roles)}
 ${x.connections!=="-"?`<br>Прямые соединения в исходном состоянии · ${esc(x.connections)}`:""}
 ${x.numbers!=="-"?`<br>Выводы исполнения · ${esc(x.numbers)}`:""}</div><p class="muted small spaced">Учебный образец. Перед выпуском сверь геометрию, вариант и назначение выводов по первоисточникам.</p></div>
 <div class="card">${x.cards.split(" ").map(k=>clause(k)).join("")}</div>`;
}
function method(){
 return `<div class="card"><h2 id="heading">Границы сравнения</h2>
 <p class="spaced">${day(a.date)} · Сравнивается один и тот же набор точных обозначений на одну дату. Исходная версия 5.2.0-dev содержит ${Object.keys(db.old).length} записей. Изменения отражают работу над навыком.</p>
 <ul><li><b>ЕСКД</b> учитывает ГОСТ и ГОСТ Р серии 2 с названием «Единая система конструкторской документации». Серия 2 по номеру дополнительно захватывает карту технического уровня продукции и горную графику.</li>
 <li><b>УГО электротехники</b> — внутренняя группа реестра. Один стандарт может служить основанием для нескольких учебных изображений.</li>
 <li><b>ОКС</b> — ${a.groups} выбранных групп классификатора, ${fmt(a.oks)} разных обозначений. Вместе с серией 2 и реестром получается ${fmt(a.names)} редакций. Вне этих рубрик также могут находиться применимые стандарты.</li>
 <li><b>Графики</b> охватывают действующие ГОСТ и ГОСТ Р, включая действующие только в РФ. ПНСТ, архив, будущие и неподтверждённые редакции исключены. Одна редакция может входить в разные строки. Внутри каждой выборки она считается один раз.</li></ul></div>
 <div class="card"><h3>Как читать результат</h3>
 <ul><li><b>В реестре</b> означает, что есть отдельная запись в справочнике навыка. Ссылка на копию или карточку ещё не даёт правила для проекта.</li>
 <li><b>С разбором</b> означает, что проверен минимум один пункт, рисунок или строка таблицы. Для PDF указывается физическая страница файла, для отдельных сканов — печатная. Текст проверки — инженерная интерпретация.</li>
 <li><b>Статус</b> передаёт сведения ${external("https://protect.gost.ru/","Росстандарта")} и ${external("https://nd.gostinfo.ru/","Института стандартизации")}. У новых редакций проверяй переходные условия. Для конкретного изделия сверь назначение, договор, страну, обязательные требования, полный текст и изменения.</li>
 <li><b>Приватность.</b> Внутри файла поиск и отбор работают локально. Только явный переход по внешней ссылке открывает сайт. Выбранные редакции сохраняются в памяти открытой страницы. Для работы в таблице выгрузи их в CSV.</li></ul></div>`;
}
function openModal(kind,key="",back=false){
 const dialog=$("detail");
 if(!back && dialog.open && state.modal) state.history.push({...state.modal,scroll:dialog.scrollTop});
 state.modal={kind,key};
 const row=kind==="doc"?byName.get(key):null;
 $("body").innerHTML=`<div class="bar">${state.history.length?btn("back","Назад","back"):""}<strong>${kind==="doc"?"Редакция":kind==="sym"?"Образец УГО":"Методика"}</strong>
 ${row?pick(row,true):""}<button class="icon" data-do="print" aria-label="Печать" title="Печать">${icon("print")}</button>
 <button class="icon" data-do="close" aria-label="Закрыть" autofocus>${icon("close",21)}</button></div>
 <div class="inside">${row?edition(row):kind==="sym"?sample(key):method()}</div>`;
 if(!dialog.open)dialog.showModal();
 dialog.scrollTop=0;
 dialog.querySelector("[autofocus]").focus({preventScroll:true});
}
/* pcb-tools */
/* loom-tools */
/* smt-tools */
/* tht-tools */

function changeTab(k, hash=false){
 if($("detail").open)$("detail").close();
 state.tab=k;
 nav();
 for(const t of Object.keys(tabs)){
   $(t).hidden=t!==k;
   if(t!==k)$(t).replaceChildren();
 }
 $(k).innerHTML=({home,list:catalog,profiles,symbols,pcb,smt,loom,chosen})[k]();
 if(k==="pcb")pcbCompute();
 if(k==="loom")loomCompute();
 if(k==="smt")assemblyCompute();
 if(k==="list"||k==="chosen")results();
 if(k==="symbols")gallery();
 if(k==="profiles"){
   const active=$("profiles").querySelector("[aria-current=true]");
   const rail=active.parentNode;
   rail.scrollTop=active.offsetTop-rail.clientHeight/2;
 }
 if(!hash)$("main").focus({preventScroll:true});
 window.scrollTo(0,0);
}
function filterReset(){state.page=0;results()}
function say(t){
 $("alert").textContent=t;
 clearTimeout(state.flash);
 state.flash=setTimeout(()=>$("alert").textContent="",2200);
}
function toggle(n){
 if(state.chosen.has(n))state.chosen.delete(n);else state.chosen.add(n);
 const selected=state.chosen.has(n);
 for(const b of document.querySelectorAll("[data-save]")){
  if(b.dataset.save!==n)continue;
  const isActive=b===document.activeElement;
  const tmp=document.createElement("div");tmp.innerHTML=pick(byName.get(n),b.classList.contains("ghost"));
  const c=tmp.firstElementChild;b.replaceWith(c);
  if(isActive)c.focus({preventScroll:true});
 }
 $("tabs").querySelector(".count").textContent=state.chosen.size;
 if(state.tab==="chosen")results();
 if(!$("detail").open)say((selected?"Добавлено · ":"Убрано · ")+n);
}
const doIt={
 method:()=>openModal("method"),close:()=>$("detail").close(),print:()=>window.print(),
 back:()=>{const r=state.history.pop();if(r){openModal(r.kind,r.key,true);$("detail").scrollTop=r.scroll}},
 registered:()=>browse({level:"registered",status:"all"}),
 rules:()=>browse({level:"rules",status:"all"}),clauses:()=>browse({level:"rules",status:"all"}),
 symbols:()=>changeTab("symbols"),reset:()=>browse({}),
 expand:()=>browse({status:"all",pnst:true,q:f.q}),
 allProfiles:()=>browse({...f,profile:""}),symreset:()=>changeTab("symbols"),
 clear:()=>{if(state.chosen.size && window.confirm("Очистить выбранные редакции?")){state.chosen.clear();changeTab("chosen")}},
 export:exportCsv
};
function browse(p){
 f={...fresh(),...p};state.page=0;changeTab("list");
}
document.addEventListener("click",event=>{
 const b=event.target.closest("button");if(!b)return;
 const d=b.dataset;
 if(d.tab)changeTab(d.tab);
 else if(d.doc)openModal("doc",d.doc);
 else if(d.sym)openModal("sym",d.sym);
 else if(d.save)toggle(d.save);
 else if(d.prof){state.profile=d.prof;changeTab("profiles")}
 else if(d.route)browse({profile:d.route,status:"all"});
 else if(d.scope){
   const subset=d.scope in scopes ? {scope:d.scope} : {oks:d.scope};
   browse({...subset,status:d.status||"active",level:d.level||"all",pnst:!!d.status && d.status==="all"});
 }else if(d.page){
   state.page+=Number(d.page);results();$(state.tab==="chosen"?"selection":"results").scrollIntoView();
 }else if(d.do && Object.hasOwn(doIt,d.do))doIt[d.do]();
});
document.addEventListener("change",e=>{
 const t=e.target;
 if(t.dataset.filter){f[t.dataset.filter]=t.value;filterReset()}
 if(t.id==="prelim"){f.pnst=t.checked;filterReset()}
 if(t.id==="chooseProfile"){state.profile=t.value;changeTab("profiles")}
 if(t.id==="symbolDoc")gallery();
});
document.addEventListener("input",e=>{
 const t=e.target;
 if(t.id==="query"){f.q=t.value;filterReset()}
 if(t.id==="symbolQuery")gallery();
 if(t.id==="clauseQuery"){
  const terms=words(t.value);
  const items=Array.from($("clauses").children);
  for(const item of items)item.hidden=!terms.every(v=>clean(item.textContent).includes(v));
  $("noClause").hidden=items.some(el=>!el.hidden);
 }
});
$("detail").addEventListener("click",e=>{if(e.target===$("detail")&&e.clientX<$("detail").getBoundingClientRect().left)$("detail").close()});
$("detail").addEventListener("close",()=>{state.modal=null;state.history=[]});
changeTab("home",true);
})();
