// Geometric check only. Dimensions in millionths of a mm, with doubled centre
// distances. The 2/3 length threshold is compared without division.
function smtInitial(){
 return {body_length_mm:"2",contact_width_mm:"1,25",contact_length_mm:"0,45",pitch_mm:"2",
  pad_length_mm:"1,4",pad_width_mm:"1,5",shift_x_mm:"0,1",shift_y_mm:"0,15",error_x_mm:"0,05",error_y_mm:"0,05",
  clearance_min_mm:"0,2",clearance_worst_mm:"0,25",process_control:"insufficient",pads_exposed:"yes"};
}
let smtValues=smtInitial(),smtJob=null;
function smt(){
 if(assemblyMode==="tht")return tht();
 const input=(key,title,options)=>`<label class="${options?"full":""}">${title}${options?
   `<select id="sm-${key}" data-sm="${key}">${opts(options,smtValues[key])}</select>`:
   `<input id="sm-${key}" data-sm="${key}" maxlength="18" inputmode="decimal" autocomplete="off" value="${esc(smtValues[key])}">`}</label>`;
 const pair=(a,x,b,y)=>input(a+"_mm",x)+input(b+"_mm",y);
 return head("Посадка чипа до пайки",`${go(db.smt.standard)} · Два прямоугольных торцевых контакта. Все размеры в миллиметрах.`)+
   assemblyTabs()+`<div class="pcgrid">
      <div class="card">
        <div class="split"><h2>Геометрия</h2><button class="link" data-smtask="reset">Вернуть пример</button></div>
        <div class="pcfields">
         ${pair("body_length","Длина корпуса","pitch","Шаг площадок")}
         ${pair("contact_length","Длина контакта","contact_width","Ширина контакта")}
         ${pair("pad_length","Длина площадки","pad_width","Ширина площадки")}
         ${pair("shift_x","Сдвиг вдоль X","shift_y","Сдвиг поперёк Y")}
         ${pair("error_x","Погрешность ±X","error_y","Погрешность ±Y")}
         ${pair("clearance_min","Мин. зазор по КД","clearance_worst","Худший зазор")}
         ${input("process_control","Контроль совмещения по п. 6.3",[
           ["insufficient","Требуется приложение А"],["unknown","Основание пока неизвестно"],["adequate","Достаточный контроль подтверждён"]])}
         ${input("pads_exposed","Маска открывает обе площадки полностью",[
           ["yes","Подтверждено"],["no","Нужно проверить"]])}
        </div>
        <p class="pcnotes">Ось X идёт от первого контакта ко второму. Укажи худший зазор до соседних проводников и металлизированных элементов с учётом погрешностей. Если он неизвестен, оставь поле пустым.</p>
        <div class="controls"><button class="btn" data-smtask="save" id="sm-export">Скачать задание JSON</button>
        <button class="link" data-do="print">Печать</button></div>
      </div>
      <div class="card sm-output">
       <div id="sm-answer" role="status" aria-live="polite"></div>
       <div class="sm-presets no-print" role="group" aria-label="Примеры совмещения">
        <button class="ghost" data-smtask="centre">По центру</button><button class="ghost" data-smtask="edge">На границе</button>
        <button class="ghost" data-smtask="slip">Сдвиг за предел</button><button class="ghost" data-smtask="narrow">Узкие площадки</button>
       </div>
       <p class="pcnotes">Примеры заменяют все введённые значения. После пайки проверь оба соединения по пп. 7.3.6 и 7.4. Перекос оценивают по состоянию всех соединений.</p>
      </div>
    </div><p class="pcwarning">${esc(db.smt.scope)}</p>
    <details class="card pcopen"><summary>Условия, пункты и страницы</summary>${db.smt.keys.map(k=>clause(k)).join("")}</details>`;
}
function smtAdvice(v){
 const unit=k=>Math.round(v[k+"_mm"]*1e6);
 const B=unit("body_length"),T=unit("contact_length"),W=unit("contact_width"),
       Lp=unit("pad_length"),P=unit("pad_width"),pitch=unit("pitch"),
       x=unit("shift_x"),y=unit("shift_y"),ex=unit("error_x"),ey=unit("error_y");
 if(B<=2*T || pitch<=Lp)throw new Error("Проверь геометрию. Длина корпуса должна превышать две длины контакта, а шаг площадок должен быть больше длины площадки.");
 const width=Math.max(0,Math.min(W,P,(W+P)/2-Math.abs(y)-ey));
 const minWidth=Math.min(P,W*.75),minLength=T*2/3;
 const ends=[-1,1].map((sign,i)=>{
   const delta=x+sign*(B-T-pitch)/2;
   const length=Math.max(0,Math.min(T,Lp,(T+Lp)/2-Math.abs(delta)-ex));
   return {sign,pin:String(i+1),width:width/1e6,length:length/1e6,
           widthOK:width>=minWidth,lengthOK:3*length>=2*T};
 });
 const pass=ends.every(e=>e.widthOK&&e.lengthOK);
 const gap=v.clearance_worst_mm===null?null:unit("clearance_worst")>=unit("clearance_min");
 const binding=v.process_control==="insufficient"&&v.pads_exposed;
 const tone=gap===false || (!pass&&binding)?"bad":!binding || gap===null?"near":"good";
 const job={designation:"ПРИМЕР СБ",board_revision:"A",parts:[{ref:"R1",side:"F",profile:"two-end-rect",
            source:"Ручной ввод в справочнике. Уточнить размеры по документации компонента и плате.",...v}]};
 return {ends,tone,gap,job,limitW:minWidth/1e6,limitL:minLength/1e6};
}
function smtPicture(v){
 const {body_length_mm:b,contact_length_mm:t,contact_width_mm:w,pad_length_mm:l,
   pad_width_mm:p,pitch_mm:d,shift_x_mm:x,shift_y_mm:y,error_x_mm:ex,error_y_mm:ey}=v;
 const k=Math.min(244/Math.max((d+l)/2,Math.abs(x)+b/2+ex),99/Math.max(p/2,Math.abs(y)+w/2+ey));
 // Body width is illustrative. The two terminal rectangles use the entered width.
 const box=(cx,cy,a,h,c)=>`<rect class="${c}" x="${280+(cx-a/2)*k}" y="${133+(cy-h/2)*k}" width="${k*a}" height="${k*h}"/>`;
 let pads="",tips="",common="";
 for(const i of [-1,1]){
  const m=d*i/2,n=x+i*(b-t)/2;
  pads+=box(m,0,l,p,"sm-pad");
  tips+=box(n,y,t,w,"sm-tip");
  const x0=Math.max(m-l/2,n-t/2),x1=Math.min(m+l/2,n+t/2);
  const y0=Math.max(-p/2,y-w/2),y1=Math.min(p/2,y+w/2);
  if(x1>x0&&y1>y0)common+=box((x0+x1)/2,(y0+y1)/2,x1-x0,y1-y0,"sm-area");
 }
 return `<svg class="sm-drawing" viewBox="0 0 560 268" role="img" aria-label="Изображение при введённом сдвиге. Контакт 1 слева, контакт 2 справа. Зелёным показано текущее перекрытие.">
 <path d="M12 133H548 M280 10V258" stroke="#90a5a9" stroke-dasharray="4 5"/>
 <path d="M541 129L549 133L541 137 M276 250L280 258L284 250" fill="none" stroke="#68828a"/>
 <g fill="#49626e" font-size="15" font-weight="550"><text x="533" y="121">X</text><text x="290" y="258">Y</text>
 <text x="14" y="23">1</text><text x="536" y="23">2</text></g>
 ${pads}${box(x,y,b,w,"sm-body")}${tips}${common}${ex||ey?box(x,y,b+ex*2,w+ey*2,"sm-tol"):""}
 </svg>`;
}
function smtSummary(v,r){
 const format=x=>pf(+x.toFixed(7));
 const value=(n,ok)=>`<span class="${ok?"":"sm-miss"}">${format(n)} ${ok?"✓":"↓"}</span>`;
 let notes=[];
 if(!v.pads_exposed)notes.push("Уточни фактическое раскрытие маски.");
 if(v.process_control==="adequate")notes.push("По входным данным процесс обеспечивает совмещение. Числа приложения А показаны для справки.");
 if(v.process_control==="unknown")notes.push("Проверь условия применения приложения А по п. 6.3.");
 if(r.gap===null)notes.push("Неизвестен зазор до соседних элементов.");
 if(r.gap===false)notes.push("Худший зазор меньше минимального по проекту.");
 return `<div class="split"><h2>Вид сверху</h2><span class="pctag ${r.tone}">${{bad:"Есть расхождение",near:"Нужно уточнить",good:"В пределах проверки"}[r.tone]}</span></div>
   ${smtPicture(v)}
   <div class="sm-keys"><span>Площадка</span><span>Контакт</span><span>Перекрытие</span><span>Погрешность</span></div>
   <p class="pcnotes">На рисунке показано заданное смещение. Таблица учитывает худший случай в пределах ±X и ±Y.</p>
   <div class="sm-table">
    <strong>Контакт</strong><strong>Ширина</strong><strong>Длина</strong>
    ${r.ends.map(e=>`<b>${e.pin}</b>${value(e.width,e.widthOK)}${value(e.length,e.lengthOK)}`).join("")}
    <b>Минимум</b><b>${format(r.limitW)}</b><b>${format(r.limitL)}</b>
   </div>
   <p class="pcnotes">Для ширины берём ${v.pad_width_mm<.75*v.contact_width_mm?"всю ширину площадки":"75 % ширины контакта"}. Для длины — две трети длины контакта. В таблице показаны округлённые размеры в мм.</p>
   ${notes.map(t=>`<p class="lonote">${t}</p>`).join("")}`;
}
function smtCompute(){
 const element=$("sm-answer"), button=$("sm-export");
 button.disabled=true;smtJob=null;
 element.removeAttribute("data-state");
 const data={};let valid=true;
 for(const [k,s] of Object.entries(smtValues)){
   const input=$("sm-"+k);
   if(k==="process_control"){data[k]=s;continue}
   if(k==="pads_exposed"){data[k]=s==="yes";continue}
   const norm=s.trim().replace(",",".").replace("−","-"),n=Number(norm);
   const shift=k.startsWith("shift_"),nonneg=k.startsWith("error_")||k==="clearance_worst_mm";
   const blank=k==="clearance_worst_mm"&&norm==="";
   const ok=blank||(/^-?(?:\d+|\d*\.\d{1,6})$/.test(norm)&&Math.abs(n)<=1000&&(shift||n>0||(nonneg&&n===0)));
   valid=valid&&ok;input.setAttribute("aria-invalid",ok?"false":"true");data[k]=blank?null:n;
 }
 if(!valid){
  element.innerHTML="<h2>Проверь размеры</h2><p class='pcnotes'>До 1 000 мм с точностью до шести знаков после запятой. Отрицательным может быть только смещение.</p>";return;
 }
 try{
  const result=smtAdvice(data);
  element.innerHTML=smtSummary(data,result);element.dataset.state=result.tone;
  smtJob=result.job;button.disabled=false;
 }catch(error){element.innerHTML=`<h2>Проверь размеры</h2><p class="pcnotes">${esc(error.message)}</p>`}
}
$("smt").addEventListener("input",e=>{
 const k=e.target.dataset.sm;
 if(k){smtValues[k]=e.target.value;smtCompute()}
});
$("smt").addEventListener("click",e=>{
 const b=e.target.closest("button");if(!b)return;
 const action=b.dataset.smtask;
 if(action==="save"&&smtJob){
   const link=document.createElement("a");
   link.href=URL.createObjectURL(new Blob([JSON.stringify(smtJob,null,2)+"\n"],{type:"application/json"}));
   link.download="smt-fit.json";link.click();setTimeout(()=>URL.revokeObjectURL(link.href),30000);
 }else if(["reset","edge","centre","slip","narrow"].includes(action)){
   smtValues=smtInitial();
   if(action==="centre")Object.assign(smtValues,{shift_x_mm:"0",shift_y_mm:"0"});
   if(action==="edge"||action==="slip")Object.assign(smtValues,{shift_x_mm:action==="edge"?"0,35":"0,36",shift_y_mm:"0"});
   if(action==="narrow")Object.assign(smtValues,{pad_width_mm:"0,75",shift_y_mm:"0,2"});
   $("smt").innerHTML=smt();smtCompute();
   $("smt").querySelector(`[data-smtask="${action}"]`)?.focus({preventScroll:true});
 }
});
