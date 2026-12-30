// One measured round section with equal wires. All interval comparisons use
// fixed units of a millionth of a mm. Formula Б.1 is an independent estimate.
const L=db.loom;
const loomModes={clamp:"Скоба или хомут",glue:"Клей или компаунд",binding:"Шаг вязки",bend:"Изгиб при укладке"};
function loomExamples(){
 const base={count:"10",outside_mm:"1,5",section_mm2:"0,35",diameter_mm:"6"};
 return {
   clamp:{...base,interval_mm:"180",cover:"liner",overhang_mm:"2"},
   glue:{...base,interval_mm:"65",seam_mm:"9",fix:"none"},
   binding:{...base,straight_mm:"18",curve_mm:"10"},
   bend:{...base,inner_mm:"18",cover:"tube",tied_here:"no"}
 };
}
let loomMode="clamp",loomCases=loomExamples(),loomJob=null;
function loom(){
 const form=loomCases[loomMode];
 const control=(name,label,choices=null,wide=false)=>{
  const attrs=`id="lo-${name}" data-lo="${name}"`;
  const field=choices?`<select ${attrs}>${opts(choices,form[name])}</select>`:
    `<input ${attrs} maxlength="20" inputmode="${name==="count"?"numeric":"decimal"}" autocomplete="off" spellcheck="false" value="${esc(form[name])}">`;
  return `<label class="${wide?"full":""}">${label}${field}</label>`;
 };
 let fields=control("count","Число проводов")+control("outside_mm","Ø по изоляции, мм")+
   control("section_mm2","Сечение жилы, мм²")+control("diameter_mm","Ø жгута по КД, мм");
 const gap=()=>control("interval_mm","Между креплениями, мм");
 const clamp=[["liner","Металл, обёртка жгута"],["tube","Металл, трубка на крепеже"],
   ["none","Металл без изоляции"],["other","Неметаллическое крепление"]];
 const special={
  clamp:()=>gap()+(form.cover==="liner"?control("overhang_mm","Выступ изоляции, мм"):"")+
    control("cover","Крепление и защита",clamp,true),
  glue:()=>gap()+control("seam_mm","Ширина шва, мм")+control("fix","Фиксация",[
     ["none","Без дополнительного крепления"],["auxiliary","Через отверстия"],["groove","В пазу блока"]],true),
  binding:()=>control("straight_mm","На прямой, мм")+control("curve_mm","На кривой, мм"),
  bend:()=>control("inner_mm","Внутренний радиус, мм")+
    control("tied_here","Вязка в месте изгиба",[["no","Отсутствует"],["yes","Есть"]])+
    control("cover","Защита участка",[["tube","Электроизоляционная трубка"],["tape","Обмотка лентой"],["none","Без защиты"]],true)
 };
 return head("Внутренний жгут",`${go(L.standard)} · Один круглый участок с проводами одного типа.`)+
   `<div class="pctabs controls" role="group" aria-label="Что сверить">${Object.entries(loomModes).map(([k,label])=>
    `<button data-loom="${k}" class="${k===loomMode?"btn":"ghost"}" aria-pressed="${k===loomMode}">${label}</button>`).join("")}</div>
    <div class="pcgrid">
      <div class="card">
        <div class="split"><h2>Параметры</h2><button class="link" data-lotask="reset">Вернуть пример</button></div>
        <div class="pcfields">${fields}${special[loomMode]()}</div>
        <p class="pcnotes">${{
         clamp:"На прямом участке проверь самый длинный интервал. Для металлического крепежа выбери способ изоляции.",
         glue:"Для каждого промежутка проверь обе границы таблицы 4. При смене диаметра выбери строку заново.",
         binding:"Петли по рисунку 6. Укажи шаг на прямом и заранее сформированном криволинейном участках. Место будущего изгиба при укладке не вяжут.",
         bend:"Радиус измеряют по внутренней поверхности. Проверь ограничения на изгиб каждого провода и защитной трубки."
        }[loomMode]}</p>
        <div class="controls"><button id="lo-export" class="ghost" data-lotask="save">Скачать задание JSON</button>
        <button class="link" data-do="print">Печать</button></div>
      </div>
      <div class="card" role="status" aria-live="polite" id="lo-answer"></div>
    </div><p class="pcwarning">${esc(L.scope)}</p>
    <details class="card pcopen"><summary>Основания расчёта и ссылки на страницы</summary><div id="lo-cards"></div></details>`;
}
function loomScale(value,lo,hi,open=false){
 const end=Math.max(hi??0,value,lo??0,0.01)*1.12;
 const pct=v=>Math.max(0,Math.min(100,v*100/end));
 const x=pct(lo||0), y=hi===null?100:pct(hi);
 const limits=(lo===null?"До "+pf(hi)+" включительно":hi===null?"От "+pf(lo):
    (open?"Свыше ":"От ")+pf(lo)+" до "+pf(hi)+" включительно");
 return `<div class="loscale"><div><span>${limits} мм</span><strong>${pf(value)} мм</strong></div>
  <div aria-hidden="true"><i style="left:${x}%;width:${y-x}%"></i><b style="left:${pct(value)}%"></b></div></div>`;
}
function loomAdvice(mode,v){
 const unit=n=>Math.round(n*1e6), d=v.diameter_mm;
 const keys=["Loom-Formula"],notes=[],errors=[],reviews=[];
 const segment={a:"A",b:"B",shape:"round",diameter_mm:d,
   wires:[{count:v.count,section_mm2:v.section_mm2,outside_mm:v.outside_mm}]};
 let metric="",stats="",reason="",caption=loomModes[mode];
 const within=(t,x)=>{
   const [,low,hi,closed]=L.ranges[t].find(([last])=>last===null||d<=last);
   caption="Таблица "+t;
   keys.push(L.table[t]);
   if(hi===null){
     metric="Строка отсутствует";
     reviews.push("Для диаметра свыше 20 до 25 мм включительно таблица 4 в этой копии пропускает интервал. Не интерполируй значение.");
     return;
   }
   metric=low===null?"До "+pf(hi)+" мм":(closed?"[":"(")+pf(low)+" … "+pf(hi)+"] мм";
   stats+=loomScale(x,low,hi,!closed);
   if(x>hi || (low!==null&&(x<low||(!closed&&x===low))))errors.push(t>2?"Расстояние между креплениями выходит за пределы.":"Шаг на прямой выходит за пределы.");
 };
 if(mode==="binding"){
   segment.binding={straight_mm:v.straight_mm,curve_mm:v.curve_mm};
   reason="Шаг вязки на прямой";
   within(v.section_mm2>=0.35?1:2,v.straight_mm);
   keys.push("Loom-Pitch","Loom-NoBind");
   const pitch=unit(v.straight_mm),curve=unit(v.curve_mm);
   stats+=`<h3>На криволинейном участке</h3>`+loomScale(v.curve_mm,pitch*5/1e7,pitch*7/1e7);
   if(curve*10<pitch*5 || curve*10>pitch*7)errors.push("Уменьшение шага должно составлять от 30 до 50 %.");
   notes.push("Ответвления, выходы, материал изоляции и способ вязки проверь отдельно.");
 }else if(mode==="bend"){
   segment.bend={inner_mm:v.inner_mm,at_installation:true,tied_here:v.tied_here==="yes",protection:v.cover};
   keys.push("Loom-Round","Loom-NoBind");
   caption="Пункт 9.1";reason="Минимальный внутренний радиус";
   if(d<=20){
     const req=3*unit(d);
     metric=pf(req/1e6)+" мм";
     stats+=loomScale(v.inner_mm,req/1e6,null);
     if(unit(v.inner_mm)<req)errors.push("Увеличь внутренний радиус изгиба.");
   }else if(v.section_mm2<=0.2){
     keys.push("Loom-Prohibit");metric="Изгиб запрещён";
     errors.push("При диаметре больше 20 мм жгут с проводом до 0,2 мм² нельзя изгибать при укладке.");
   }else{
     metric="Требуется уточнение";
     reviews.push("При диаметре свыше 20 мм правило трёх диаметров здесь неприменимо.");
   }
   if(v.tied_here==="yes")errors.push("На месте будущего изгиба убери вязку.");
   if(v.cover==="none")errors.push("Предусмотри трубку либо вариант обмотки по п. 9.1.");
   if(v.cover==="tape"){keys.push("Loom-BendTape");reviews.push("Сверь вручную число слоёв, направление и способ обмотки по п. 9.1.")}
 }else{
   keys.push("Loom-Straight");
   reason="Между креплениями на прямой";
   within(mode==="clamp"?3:4,v.interval_mm);
   if(mode==="clamp"){
     const metal=v.cover!=="other",protection=metal?v.cover:"none";
     segment.mount={method:"clamp",intervals_mm:[v.interval_mm],metal,protection,overhang_mm:v.cover==="liner"?v.overhang_mm:null};
     if(metal)keys.push("Loom-Metal");
     if(v.cover==="none")errors.push("Металлический крепёж требует изоляции.");
     if(v.cover==="liner"){
       stats+=`<h3>Выступ изоляции за край</h3>`+loomScale(v.overhang_mm,1,3);
       if(v.overhang_mm<1||v.overhang_mm>3)errors.push("Выступ обёртки жгута должен быть от 1 до 3 мм.");
     }
   }else{
     keys.push("Loom-Seam","Loom-Double");
     segment.mount={method:"glue",intervals_mm:[v.interval_mm],groove:v.fix==="groove",auxiliary:v.fix==="auxiliary",seam_mm:v.seam_mm};
     const seam=14*unit(d);
     stats+=`<h3>Ширина склеивающего шва</h3>`+loomScale(v.seam_mm,seam/1e7,null);
     if(unit(v.seam_mm)*10<seam)errors.push("Нужен шов шириной не менее 1,4 диаметра жгута.");
     if(d>=10&&v.fix==="none")errors.push("Вне паза блока при диаметре от 10 мм нужна дополнительная фиксация через отверстия.");
   }
 }
 if(unit(d)<2*unit(v.outside_mm)){
   keys.push("Loom-DRef");
   (d<v.outside_mm?errors:reviews).push("Проверь геометрию. Два недеформированных круглых провода не помещаются в заданном сечении.");
 }else if(BigInt(v.count)*BigInt(unit(v.outside_mm))**2n>=BigInt(unit(d))**2n){
   keys.push("Loom-DRef");
   reviews.push("Проверь геометрию. Сумма площадей круглых проводов по изоляции не оставляет места для зазоров в сечении.");
 }
 const tone=errors.length?"bad":reviews.length?"near":"good";
 const text={bad:"Есть расхождение",near:"Нужно уточнить",good:"В пределах проверки"}[tone];
 const base=Math.sqrt(v.count)*v.outside_mm;
 const html=`<div class="split"><h2>${caption}</h2><span class="pctag ${tone}">${text}</span></div>
    ${pcMetric(reason,metric,tone)}${stats}
    ${[...errors,...reviews,...notes].map((s,i)=>`<p class="${i<errors.length+reviews.length?"lonote":"pcnotes"}">${s}</p>`).join("")}
    <div class="loestimate"><span>Оценка диаметра по формуле Б.1</span>
      <strong>${pf(+((1.2*base).toFixed(3)))} … ${pf(+((1.3*base).toFixed(3)))} мм</strong>
      <p>Коэффициент 1,2–1,3 × √${v.count} × ${pf(v.outside_mm)} мм. Для выбора строки использован введённый диаметр ${pf(d)} мм.</p></div>`;
 return {html,keys,tone,job:{designation:"ПРИМЕР.012",revision:"1",segments:[segment]}};
}
function loomCompute(){
 loomJob=null;$("lo-export").disabled=true;
 const v={},el=$("lo-answer"); let valid=true;
 for(const [k,s] of Object.entries(loomCases[loomMode])){
   const field=$("lo-"+k);
   if(!field)continue;
   if(field.tagName==="SELECT"){v[k]=s;continue}
   const normalized=s.replace(",","."), n=Number(normalized);
   const ok=k==="count"?/^\d+$/.test(normalized)&&n>=2&&n<=10000:
           /^\d+(?:\.\d{1,6})?$/.test(normalized)&&n<=100000&&(n>0||k==="overhang_mm");
   valid=valid&&ok;field.setAttribute("aria-invalid",ok?"false":"true");v[k]=n;
 }
 if(!valid){
   el.innerHTML="<h2>Проверь ввод</h2><p class='pcnotes'>Для одного типа нужно от 2 до 10 000 проводов. Укажи положительные размеры до 100 000 с точностью до шести знаков после запятой.</p>";
   $("lo-cards").replaceChildren();el.removeAttribute("data-state");return;
 }
 const result=loomAdvice(loomMode,v);
 el.innerHTML=result.html;el.dataset.state=result.tone;
 $("lo-cards").innerHTML=result.keys.map(k=>clause(k)).join("");
 loomJob=result.job;$("lo-export").disabled=false;
}
function loomRender(focus){
 $("loom").innerHTML=loom();loomCompute();
 $("loom").querySelector(focus)?.focus({preventScroll:true});
}
$("loom").addEventListener("input",e=>{
 const k=e.target.dataset.lo;
 if(k&&e.target.tagName==="INPUT"){loomCases[loomMode][k]=e.target.value;loomCompute()}
});
$("loom").addEventListener("change",e=>{
 const k=e.target.dataset.lo;
 if(!k||e.target.tagName!=="SELECT")return;
 loomCases[loomMode][k]=e.target.value;
 if(loomMode==="clamp"&&k==="cover")loomRender("#lo-cover");
 else loomCompute();
});
$("loom").addEventListener("click",e=>{
 const b=e.target.closest("button");if(!b)return;
 const d=b.dataset;
 if(d.loom&&Object.hasOwn(loomModes,d.loom)){
   loomMode=d.loom;loomRender("[aria-pressed=true]");
 }else if(d.lotask==="reset"){
   loomCases[loomMode]=loomExamples()[loomMode];loomRender("[data-lotask=reset]");
 }else if(d.lotask==="save"&&loomJob){
   const link=document.createElement("a");
   link.href=URL.createObjectURL(new Blob([JSON.stringify(loomJob,null,2)+"\n"],{type:"application/json"}));
   link.download="loom-"+loomMode+".json";link.click();
   setTimeout(()=>URL.revokeObjectURL(link.href),30000);
 }
});
