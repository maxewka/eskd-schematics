// Input stays in the current document. Rounded values are never used as limits.
const P=db.pcb;
const pcbModes={voltage:"Рабочее напряжение",corridor:"Между площадками",dimensions:"Габариты и класс"};
const pcbDemo=()=>({
 voltage:{layer:"outer",material:"glass",environment:"normal",gap_mm:"0,15",working_v:"25"},
 corridor:{accuracy:"4",layer:"outer",diameter1_mm:"1,8",diameter2_mm:"1,8",tracks:"1",trace_mm:"0,2",spacing_mm:"0,2",centres_mm:"2,54"},
 dimensions:{accuracy:"4",layer:"outer",width_mm:"60",height_mm:"40"}
});
let pcbMode="voltage",pcbCases=pcbDemo(),pcbFile=null;
const pf=n=>n.toLocaleString("ru-RU",{maximumFractionDigits:7,useGrouping:false});
const pcbPairs=entries=>Object.keys(P.tables[9]).map(k=>[k,entries[k]]);
function pcb(){
 const v=pcbCases[pcbMode];
 const adjacent=v.layer==="adjacent";
 const control=(name,label,choices=null,wide=false)=>{
  const attrs=`id="pc-${name}" data-pc="${name}"`;
  const field=choices?`<select ${attrs}>${opts(choices,v[name])}</select>`:
     `<input ${attrs} maxlength="20" inputmode="decimal" autocomplete="off" spellcheck="false" value="${esc(v[name])}">`;
  return `<label class="${wide?"full":""}">${label}${field}</label>`;
 };
 const layers=(keys)=>keys.map(k=>[k,P.layers[k]]);
 let inputs="";
 if(pcbMode==="voltage"){
   inputs=control("layer","Расположение",layers(["outer","adjacent"]))+
     control("material","Основа",[["","Выбери материал"],...Object.entries(P.materials).filter(([k])=>!(k==="lavsan"&&adjacent))])+
     (adjacent?`<p class="full small muted">Для соседних слоёв нужна толщина диэлектрика между проводящими элементами. Отдельных граф по внешней среде в табл. 7 нет.</p>`:
       control("environment","Условия",[["","Укажи условия"],...pcbPairs(P.environments)],true))+
     control("gap_mm",adjacent?"Диэлектрик, мин. мм":"Зазор, мин. мм")+control("working_v","Рабочее, макс. В");
 }else{
   inputs=control("accuracy","Класс точности",P.width.map((_,k)=>[String(k+1),String(k+1)]))+
     control("layer","Расположение",layers(["outer","inner"]));
   inputs+=pcbMode==="dimensions"?
     control("width_mm","Ширина, мм")+control("height_mm","Высота, мм"):
     control("diameter1_mm","Первая площадка, Ø мм")+control("diameter2_mm","Вторая площадка, Ø мм")+
     control("tracks","Число проводников")+control("centres_mm","Между центрами, мм")+
     control("trace_mm","Ширина дорожки, мм")+control("spacing_mm","Зазор, мм");
 }
 return head("Печатные платы",`${go(P.standard)} · Проверка введённых параметров по таблицам и формуле 10.`)+
   `<div class="pctabs controls" role="group" aria-label="Вид расчёта">${Object.entries(pcbModes).map(([k,label])=>
     `<button data-mode="${k}" class="${k===pcbMode?"btn":"ghost"}" aria-pressed="${k===pcbMode}">${label}</button>`).join("")}</div>
   <div class="pcgrid">
     <div class="card">
       <div class="split"><h2>Параметры</h2><button class="link" data-pctask="reset">Вернуть пример</button></div>
       <div class="pcfields">${inputs}</div>
       <div class="pcnotes">${{
        voltage:"Для сравнения используй гарантированное расстояние с учётом допусков и наибольшее рабочее напряжение между цепями.",
        corridor:"Для некруглых площадок введи диаметры вписанных окружностей и дополнительно проверь углы в САПР. Ширина дорожек и зазоры приняты одинаковыми.",
        dimensions:"Введи габаритные размеры платы. Класс выбирает разработчик с учётом самого требовательного элемента и допусков."
       }[pcbMode]}</div>
       <div class="controls"><button class="ghost" id="pc-export" data-pctask="save">Скачать задание JSON</button>
       <button class="link" data-do="print">Печать</button></div>
     </div>
     <div id="pc-answer" class="card" role="status" aria-live="polite"></div>
   </div><p class="pcwarning">${esc(P.caution)}</p>
   <details class="card pcopen"><summary>Основания расчёта и ссылки на страницы</summary><div id="pc-cards"></div></details>`;
}
const pcStat=(what,val)=>`<div><span>${what}</span><b>${val}</b></div>`;
const pcMetric=(label,value,color="")=>`<div class="pcmetric ${color}"><span>${label}</span><strong>${value}</strong></div>`;
function pcVolts(v) {
 const adjacent=v.layer==="adjacent", table=adjacent?7:v.material==="paper"?8:9;
 const bounds=adjacent?P.between:P.surface, all=P.tables[table];
 const col=adjacent?v.material:v.environment;
 const gap=Math.round(v.gap_mm*1e6), row=gap<bounds[0]*1000?-1:bounds.findIndex((b,i)=>i>0&&gap<=b*1000)-1;
 const limit=row<0?null:all[col][row];
 const card=table===7?"PC-Dielectric":table===8?"PC-PaperVolts":"PC-GlassVolts";
 const refs=[table===7?"PC-LayerVoltage":"PC-SurfaceVoltage",card];
 const text=`Таблица ${table} · ${P.materials[v.material]} · ${P.layers[v.layer]}`;
 const eq=limit===v.working_v;
 const label=limit===null?"Нет значения":eq?"Без запаса":limit>v.working_v?"В пределах таблицы":"Выше предела";
 const color=limit===null||eq?"near":limit>v.working_v?"good":"bad";
 const band=row<0?"Вне диапазона":(row===0?"От ":"Свыше ")+pf(bounds[row]/1000)+" до "+pf(bounds[row+1]/1000)+" мм включительно";
 const meta=pcStat("Интервал",band)+pcStat("Рабочее напряжение",pf(v.working_v)+" В")+
   pcStat("Разность с пределом",limit===null?"Не определена":pf(limit-v.working_v)+" В");
 let compare, hint;
 if(row<0){
   hint="В таблице нет такого расстояния. Проверь условия и источник. Экстраполяция исключена.";
   compare=`<p class="pcnotes">Область таблицы от ${pf(bounds[0]/1000)} до ${pf(bounds.at(-1)/1000)} мм.</p>`;
 }else{
   hint=limit===null?"В таблице прочерк. Численный предел не указан.":eq?"Предел совпадает с рабочим напряжением. Проверь запас по напряжению и размеру.":
        limit<v.working_v?"Проверь расстояние, условия и наибольшее рабочее напряжение.":"Учти реальные условия применения, допуски изготовления и нагрев.";
   const cols=adjacent?[[col,P.materials[col]]]:pcbPairs(P.environments);
   const max=Math.max(v.working_v,...cols.map(([c])=>all[c][row]||0));
   compare=`<div class="pcbars"><div class="split"><h3>${adjacent?"Между слоями":"Пределы при том же зазоре"}</h3>
   <span class="pclegend">Задано ${pf(v.working_v)} В</span></div>${cols.map(([k,name])=>{
    const ref=all[k][row],active=k===col;
    return `<div class="pcbar ${active?"current":""}"><span>${esc(name)}</span>
    <div><i style="width:${100*(ref||0)/max}%"></i><b style="left:${100*v.working_v/max}%"></b></div>
    <strong>${ref===null?"—":ref+" В"}</strong></div>`;
   }).join("")}</div>`;
 }
 return [`<div class="split"><h2>${text}</h2><span class="pctag ${color}">${label}</span></div>
 ${pcMetric("Допустимое рабочее напряжение",limit===null?"—":pf(limit)+" В",color)}
 <div class="pcgroup">${meta}</div><p class="pcnotes">${hint}</p>${compare}`,refs];
}
function pcGeometry(v) {
 const j=v.accuracy-1,pos=P.position[v.layer][j],min=P.width[j];
 const intro=`Класс ${j+1} · ${P.layers[v.layer]}`;
 const gap=pcStat("Мин. ширина и интервал",pf(min/1000)+" мм");
 if(pcbMode==="dimensions"){
   const sides=[v.width_mm,v.height_mm],max=Math.max(...sides),k=max<=180?0:max<=360?1:2;
   let ok=true;
   const body=sides.map((s,i)=>{
     const step=s<=100?2.5:s<=350?5:10, fit=Math.round(s*1e6)%(step*1e6)===0;
     if(!fit)ok=false;
     return pcStat(`${i===0?"Ширина":"Высота"} · шаг ${pf(step)} мм`,pf(s)+" мм · "+(fit?"кратно":"проверь"));
   }).join("");
   return [`<h2>${intro}</h2>${pcMetric("Кратность габаритов",ok?"Соблюдена":"Проверь размеры",ok?"good":"bad")}
      <div class="pcgroup">${body}${gap}${pcStat("Гарантийный поясок, мин.",pf(P.ring[j]/1000)+" мм")}</div>
      <h3 class="spaced">Позиционные допуски в диаметральном выражении</h3>
      <div class="pcgroup">${pcStat("Ось отверстия",pf(P.hole[k][j]/1000)+" мм")}
      ${pcStat("Центр площадки",pf(P.pad[v.layer][k][j]/1000)+" мм")}${pcStat("Проводник",pf(pos/1000)+" мм")}</div>
      <p class="pcnotes">Проверена только кратность размеров. Допуски и минимумы приведены для отдельной сверки.</p>`,
      ["PC-Outline","PC-Shape","PC-Conductor","PC-Ring","PC-AxesBands","PC-CentersTable","PC-TraceTable"]];
 }
 const n=v.tracks, micro=k=>Math.round(v[k]*1e6), width=micro("trace_mm"),space=micro("spacing_mm");
 const need=(micro("diameter1_mm")+micro("diameter2_mm"))/2+n*width+(n+1)*space+pos*1000;
 const diff=micro("centres_mm")-need,warnings=[];
 if(width<min*1000)warnings.push("Ширина меньше минимума.");
 if(space<min*1000)warnings.push("Зазор меньше минимума.");
 if(diff<0)warnings.push("Между центрами недостаточно места.");
 const w=warnings.length;
 const expr=`(${pf(v.diameter1_mm)} + ${pf(v.diameter2_mm)}) / 2 + ${n} × ${pf(v.trace_mm)} + ${n+1} × ${pf(v.spacing_mm)} + ${pf(pos/1000)}`;
 return [`<div class="split"><h2>${intro}</h2><span class="pctag ${w?"bad":"good"}">${w?"Есть расхождение":"В пределах проверки"}</span></div>
  ${pcMetric("Минимум между центрами",pf(need/1e6)+" мм",w?"bad":"good")}
  <div class="pcgroup">${pcStat("По проекту",pf(v.centres_mm)+" мм")}${pcStat("Разность",pf(diff/1e6)+" мм")}
  ${gap}${pcStat("Допуск T₁",pf(pos/1000)+" мм")}</div>
  <div class="pcformula"><b>Формула 10</b><p>L = (D₁ + D₂) / 2 + tn + S(n + 1) + T₁</p><p>L = ${expr} = ${pf(need/1e6)} мм</p></div>
  <p class="pcnotes">${w?warnings.join(" "):"Перед выпуском проверь реальные контуры площадок, слои и трассу в САПР."}</p>`,
  ["PC-Corridor","PC-Conductor","PC-TraceTable"]];
}
function pcbCompute(){
 const result=$("pc-answer"),v={},form=pcbCases[pcbMode];
 pcbFile=null;
 $("pc-export").disabled=true;
 let valid=true;
 for(const [k,s] of Object.entries(form)){
   const el=$("pc-"+k);
   if(el&&el.tagName==="INPUT"){
     const str=s.replace(",","."), x=Number(str);
     const good=k==="tracks"?/^\d+$/.test(str)&&x>0&&x<=10000:
       /^\d+(?:\.\d{1,6})?$/.test(str)&&x>0&&x<=10000;
     el.setAttribute("aria-invalid",good?"false":"true");
     valid=valid&&good;
     v[k]=x;
   }else v[k]=k==="accuracy"?Number(s):s;
 }
 const missing=pcbMode==="voltage"&&(!v.material||!v.environment);
 if(!valid||missing){
   result.innerHTML=`<h2>Проверь ввод</h2><p class="pcnotes">${missing?"Укажи материал и условия для нового расположения элементов.":"Укажи положительные значения до 10 000. Можно ввести до шести знаков после запятой. Для числа проводников нужно целое число."}</p>`;
   $("pc-cards").replaceChildren();
   return;
 }
 const [html,keys]=pcbMode==="voltage"?pcVolts(v):pcGeometry(v);
 result.innerHTML=html;
 $("pc-cards").innerHTML=keys.map(k=>clause(k)).join("");
 pcbFile={standard:P.standard,checks:[{id:"PCB-01",kind:pcbMode,values:v}]};
 $("pc-export").disabled=false;
}
function pcRender(){
 $("pcb").innerHTML=pcb();
 pcbCompute();
}
$("pcb").addEventListener("input",e=>{
 const k=e.target.dataset.pc;
 if(k&&e.target.tagName==="INPUT"){pcbCases[pcbMode][k]=e.target.value;pcbCompute()}
});
$("pcb").addEventListener("change",e=>{
 const k=e.target.dataset.pc;
 if(!k||e.target.tagName!=="SELECT")return;
 const form=pcbCases[pcbMode];
 form[k]=e.target.value;
 if(pcbMode==="voltage"&&k==="layer"){
   if(form.layer==="adjacent"){
     form.environment="between";
     if(form.material==="lavsan")form.material="";
   }else if(form.environment==="between")form.environment="";
   pcRender();$("pc-layer").focus({preventScroll:true});
 }else pcbCompute();
});
$("pcb").addEventListener("click",e=>{
 const b=e.target.closest("button");if(!b)return;
 const d=b.dataset;
 if(d.mode&&Object.hasOwn(pcbModes,d.mode)){
   pcbMode=d.mode;pcRender();$("pcb").querySelector('[aria-pressed=true]').focus({preventScroll:true});
 }else if(d.pctask==="reset"){
   pcbCases[pcbMode]=pcbDemo()[pcbMode];pcRender();$("pcb").querySelector('[data-pctask=reset]').focus({preventScroll:true});
 }else if(d.pctask==="save"&&pcbFile){
   const link=document.createElement("a");
   link.href=URL.createObjectURL(new Blob([JSON.stringify(pcbFile,null,2)+"\n"],{type:"application/json"}));
   link.download="PCB-"+pcbMode+".json";link.click();
   setTimeout(()=>URL.revokeObjectURL(link.href),30000);
 }
});
