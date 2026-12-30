let assemblyMode="smt";
function assemblyTabs(){
 const tab=(k,t)=>`<button class="${k===assemblyMode?"btn":"ghost"}" data-assembly="${k}" aria-pressed="${k===assemblyMode}">${t}</button>`;
 return `<div class="controls assembly-tabs" role="group" aria-label="Технология монтажа">${tab("smt","Чип до пайки")}${tab("tht","Вывод в отверстии")}</div>`;
}
function assemblyCompute(){if(assemblyMode==="tht")thtCompute();else smtCompute()}
function thtInitial(){
 return {grade:"B",side:"B",exit_deg:"225..245",fill_pct:"78..86",feed_deg:"330..350",
   exit_land_pct:"20",feed_land_pct:"80..88",visible:"yes",projection_mm:"1,3..1,5",diameter:"0,8"};
}
let thtValues=thtInitial();
function tht(){
 const input=(key,title,options)=>`<label>${title}${options?
   `<select id="th-${key}" data-th="${key}">${opts(options,thtValues[key])}</select>`:
   `<input id="th-${key}" data-th="${key}" maxlength="30" inputmode="decimal" autocomplete="off" placeholder="Нет данных" value="${esc(thtValues[key])}">`}</label>`;
 return head("Вывод в сквозном отверстии",`${go(db.tht.standard)} · Прямой вывод в металлизированном отверстии. Обычные требования к выступу.`)+assemblyTabs()+
  `<div class="pcgrid">
   <div class="card">
    <div class="split"><h2>Проверка соединения</h2><button class="link" data-thtask="reset">Вернуть пример</button></div>
    <div class="pcfields">
     ${input("grade","Класс изделия",[["A","Класс A"],["B","Класс B"],["C","Класс C"]])}
     ${input("side","Сторона подачи",[["","Неизвестна"],["F","F · лицевая"],["B","B · обратная"]])}
     ${input("feed_deg","Угол на входе, °")}${input("exit_deg","Угол на выходе, °")}
     ${input("feed_land_pct","Площадка на входе, %")}${input("exit_land_pct","Площадка на выходе, %")}
     ${input("fill_pct","Заполнение, %")}${input("projection_mm","Выступ, мм")}
     ${input("visible","Вывод виден",[["","Не проверено"],["yes","Да"],["no","Нет"]])}
     ${input("diameter","D для формовки, мм")}
    </div>
    <p class="pcnotes">Введи число или диапазон, например 74..76. Если измерения нет, оставь поле пустым. Для смачивания на выходе укажи меньший угол по выводу и стенкам.</p>
    <div class="controls"><button class="ghost" data-thtask="clear">Очистить измерения</button><button class="link" data-do="print">Печать</button></div>
   </div>
   <div class="card sm-output">
    <div id="th-answer" role="status" aria-live="polite"></div>
    <div class="sm-presets no-print" role="group" aria-label="Примеры заполнения">
     <button class="ghost" data-thtask="edge">Ровно 75 %</button><button class="ghost" data-thtask="uncertain">74–76 %</button>
     <button class="ghost" data-thtask="low">Ниже 75 %</button>
    </div>
    <p class="pcnotes"><span class="no-print">Кнопки подставляют учебные данные класса B. </span>Долю вертикального заполнения оценивают с учётом обеих сторон. Определить её по одному снимку наружной галтели нельзя.</p>
    <div id="th-form" class="th-form"></div>
   </div>
  </div><p class="pcwarning">${esc(db.tht.scope)} Для загнутых выводов, особых размеров на СБ, переходных и неметаллизированных отверстий выбери другие критерии.</p>
  <details class="card pcopen"><summary>Условия, пункты и страницы</summary>${db.tht.keys.map(k=>clause(k)).join("")}</details>`;
}
function thtRange(value,high,scalar=false){
 const s=value.trim().replaceAll(",",".");
 if(!s)return null;
 const pair=s.split("..").map(v=>v.trim());
 if(pair.length>2||(scalar&&pair.length>1)||pair.some(v=>! /^(?:\d+|\d*\.\d{1,6})$/.test(v)||Number(v)>high))throw new Error();
 const a=Number(pair[0]),b=Number(pair.at(-1));
 if(a>b||scalar&&a===0)throw new Error();
 return [a,b];
}
function thtAdvice(v){
 const col="ABC".indexOf(v.grade),checks=[];
 const compare=(x,k,maximum=false)=>{
   if(k===null)return "unrated";
   if(x===null)return k===0&&!maximum?"within":"review";
   if(maximum)return x[1]<=k?"within":x[0]>k?"outside":"review";
   return x[0]>=k?"within":x[1]<k?"outside":"review";
 };
 for(const [letter,key,label,unit,values,rule] of db.tht.criteria){
  const k=values[col],reading=v[key];
  let status=compare(reading,k);
  if(!v.side&&key!=="fill_pct"&&status!=="unrated")status="review";
  checks.push({letter,key,label,reading,unit,k,status,rule});
 }
 const k=db.tht.projection[col],x=v.projection_mm;
 checks.push({letter:"",key:"projection_mm",label:"Выступ вывода",reading:x,unit:"мм",k,status:compare(x,k,true),maximum:true});
 checks.push({letter:"",key:"visible",label:"Вывод виден",word:v.visible==="yes"?"Да":v.visible==="no"?"Нет":"—",
             status:v.visible==="yes"?"within":v.visible==="no"?"outside":"review"});
 const status=checks.some(c=>c.status==="outside")?"outside":!v.side||checks.some(c=>c.status==="review")?"review":"within";
 return {checks,status};
}
function thtDraw(v,report){
 const n=x=>String(x).replace(".",","), range=r=>r===null?"—":r[0]===r[1]?n(r[0]):n(r[0])+"–"+n(r[1]);
 const badge=({within:"good",review:"near",outside:"bad"})[report.status],label=db.tht.labels;
 const ring=(key,title,side,cx)=>{
  const c=report.checks.find(x=>x.key===key),r=c.reading;
  const arc=(value,radius,color,width)=>`<circle cx="${cx}" cy="88" r="${radius}" fill="none" stroke="${color}" stroke-width="${width}"
     pathLength="360" stroke-dasharray="${value} ${360-value}" transform="rotate(-90 ${cx} 88)"/>`;
  const color=({within:"#08715d",review:"#ab6500",outside:"#ae3821",unrated:"#6a7683"})[c.status];
  return `<text x="${cx}" y="20">${title} · ${side||"?"}</text>${arc(360,41,"#dbe6e4",13)}
    ${r?arc(r[0],41,color,13):""}${c.k===null?"":arc(c.k,54,"#425467",3)}
    <text x="${cx}" y="93">${r?n(r[0])+"°":"—"}</text>`;
 };
 const grid=report.checks.map(c=>{
   const limit=c.word?"Да":c.k===null?"Не задан":(c.maximum?"≤ ":"≥ ")+n(c.k)+" "+c.unit;
   const val=c.word||range(c.reading),klass=({outside:"sm-miss",review:"th-review",unrated:"th-neutral",within:""})[c.status];
   const sign=({within:"✓",outside:"×",review:"?",unrated:""})[c.status];
   return `<b>${c.letter?c.letter+" · ":""}${c.label}</b><span class="${klass}">${val} ${sign}<span class="th-hidden"> ${label[c.status]}</span></span><b>${limit}</b>`;
 }).join("");
 return `<div class="split"><h2>Класс ${v.grade}</h2><span class="pctag ${badge}">${label[report.status]}</span></div>
  <svg class="th-rings" role="img" aria-label="Нижняя граница измеренного угла смачивания и требуемый минимум" viewBox="0 0 404 155">
    ${ring("feed_deg","Подача",v.side,100)}${ring("exit_deg","Выход",v.side==="F"?"B":v.side==="B"?"F":"",304)}
  </svg>
  <p class="th-legend">Толстая дуга показывает нижнюю границу измерения, тонкая — требуемый минимум.</p>
  <div class="sm-table th-table"><strong>Критерий</strong><strong>Замер</strong><strong>Предел</strong>${grid}</div>
  <p class="pcnotes">${v.side?"":"Установи сторону подачи припоя. "}${v.grade==="A"?"Для класса A в строках A и B нет численного минимума. ":""}Буквы A–E обозначают строки таблицы 1. Знак «?» указывает на недостающие данные или диапазон, пересекающий предел.</p>`;
}
function thtForm(d){
 const x=Math.round(d*1e6);
 return [Math.max(800000,x)/1e6,x*(x<800000?1:x<=1200000?1.5:2)/1e6];
}
function thtCompute(){
 const element=$("th-answer"),form=$("th-form"),parsed={};
 const fields={exit_deg:360,feed_deg:360,exit_land_pct:100,feed_land_pct:100,fill_pct:100,projection_mm:1000,diameter:1000};
 let valid=true;
 for(const [key,value] of Object.entries(thtValues)){
   if(!(key in fields)){parsed[key]=value;continue}
   const node=$("th-"+key);
   try{parsed[key]=thtRange(value,fields[key],key==="diameter");node.setAttribute("aria-invalid","false")}
   catch(error){node.setAttribute("aria-invalid","true");if(key!=="diameter")valid=false}
 }
 if(!valid){
  element.removeAttribute("data-state");
  element.innerHTML="<h2>Проверь измерения</h2><p>Для углов укажи 0–360°, для долей 0–100 %, для выступа 0–1 000 мм. Сначала укажи нижнюю границу. Используй до шести знаков после запятой.</p>";
 }else{
   const result=thtAdvice(parsed);
   element.innerHTML=thtDraw(parsed,result);element.dataset.state=result.status;
 }
 const dim=parsed.diameter;
 form.innerHTML="<h3>Формовка до установки</h3>";
 if(dim){
  const [a,b]=thtForm(dim[0]).map(x=>String(x).replace(".",","));
  form.innerHTML+=`<p>Минимальный прямой участок <b>${a} мм</b>. Минимальный радиус изгиба <b>${b} мм</b>.</p>
    <p>По рисунку 1 за D принимают диаметр или толщину вывода. При допуске возьми верхнюю границу. Результат относится к изгибу у корпуса.</p>`;
 }else form.innerHTML+="<p>Введи положительный диаметр или толщину вывода в мм для отдельного расчёта по рисунку 1.</p>";
}
$("smt").addEventListener("input",e=>{
 const k=e.target.dataset.th;
 if(k){thtValues[k]=e.target.value;thtCompute()}
});
$("smt").addEventListener("click",e=>{
 const b=e.target.closest("button");if(!b)return;
 const action=b.dataset.thtask,mode=b.dataset.assembly;
 if(mode)assemblyMode=mode;
 else if(["clear","reset","edge","uncertain","low"].includes(action)){
   thtValues=thtInitial();
   if(action==="clear")for(const k of Object.keys(thtValues)){if(k!=="grade")thtValues[k]=""}
   if(action==="edge")thtValues.fill_pct="75";
   if(action==="uncertain")thtValues.fill_pct="74..76";
   if(action==="low")thtValues.fill_pct="71..72";
 }else return;
 $("smt").innerHTML=smt();assemblyCompute();
 $("smt").querySelector(mode?`[data-assembly="${mode}"]`:`[data-thtask="${action}"]`)?.focus({preventScroll:true});
});
