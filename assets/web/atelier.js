"use strict";
(() => {
const $=id=>document.getElementById(id);
const {meta,profile,blobs}=JSON.parse($("payload").textContent);
$("payload").remove();
const keys=meta.keys, names=["Грудная клетка","Талия","Бёдра","Глубина корпуса","Объём рук","Ширина лица","Линия челюсти","Выступ носа","Размер глаз","Расстояние между глазами","Улыбка","Наклон бровей"];
const storeKey="gd-3d/"+profile.actor+"/"+profile.seed_sha256+"/"+keys.map(k=>profile.values[k]).join(",");
const clamp=(n,lo,hi)=>Math.max(lo,Math.min(hi,n));
const model=$("model");
const actor=({kate:"Кейт",relay:"Релей",lina:"Лина"})[profile.actor]||profile.actor[0].toUpperCase()+profile.actor.slice(1);
$("actor").textContent=actor;
document.title=actor+" · GD-3D";
const zero=Object.fromEntries(keys.map(k=>[k,0]));
let values={...profile.values}, saved={...values}, face=true, wire=false, comparing=false, yaw=0, zoom=1, dy=0;
let refresh=()=>{},render=()=>{};
const sectionTitles={skin:"Тело и лицо",hair:"Причёска",headset:"Гарнитура",
 shirt:"Поло",pants:"Брюки",footwear:"Обувь",dress:"Платье",jewelry:"Украшения"};
const parts=Array.isArray(meta.parts)?[...meta.parts].sort((a,b)=>a.start-b.start):[];
const visible=new Set(parts.map(p=>p.key));
let solo=null, beforeSolo=null, drawSpans=[];

function updateSpans(){
 drawSpans=[];
 for(const part of parts){
  if(!visible.has(part.key))continue;
  const prior=drawSpans.at(-1);
  if(prior&&prior.start+prior.count===part.start)prior.count+=part.count;
  else drawSpans.push({start:part.start,count:part.count});
 }
}

function details(){
 const panel=$("part-groups"), rows=new Map(), sectionControls=[];
 const sections=new Map();
 for(const part of parts){
  if(!sections.has(part.section))sections.set(part.section,[]);
  sections.get(part.section).push(part);
 }
 function update(){
  $("parts-count").textContent="Видно "+visible.size+" из "+parts.length;
  $("show-parts").disabled=visible.size===parts.length;
  for(const [key,{check,button}] of rows){
   check.checked=visible.has(key);
   button.setAttribute("aria-pressed",String(key===solo));
  }
  for(const {items,check,count} of sectionControls){
   const selected=items.filter(part=>visible.has(part.key)).length;
   check.checked=selected===items.length;
   check.indeterminate=selected>0&&selected<items.length;
   count.textContent=selected+" / "+items.length;
  }
  updateSpans();
  render();
 }
 function toggle(items,on){
  solo=beforeSolo=null;
  for(const part of items){
   if(on)visible.add(part.key);
   else visible.delete(part.key);
  }
  update();
 }
 function isolate(key){
  if(key===solo){
   visible.clear();
   for(const previous of beforeSolo)visible.add(previous);
   solo=beforeSolo=null;
  }else{
   if(solo===null)beforeSolo=new Set(visible);
   visible.clear();
   visible.add(key);
   solo=key;
  }
  update();
 }
 function checkRow(title,onchange){
  const row=document.createElement("div");
  row.className="part-row";
  const label=document.createElement("label"),check=document.createElement("input");
  const name=document.createElement("span");
  name.textContent=title;
  check.type="checkbox";
  check.onchange=()=>onchange(check.checked);
  label.append(check,name);
  row.append(label);
  return {row,check};
 }
 for(const [section,items] of sections){
  const box=document.createElement("details"),summary=document.createElement("summary");
  const title=document.createElement("span"),count=document.createElement("small");
  box.className="part-group";
  box.open=section==="headset";
  title.textContent=sectionTitles[section]||section;
  summary.append(count,title);
  const list=document.createElement("div");
  list.className="part-rows";
  const all=checkRow("Вся группа",on=>toggle(items,on));
  all.row.classList.add("part-all");
  all.check.setAttribute("aria-label",title.textContent+", вся группа");
  list.append(all.row);
  sectionControls.push({items,check:all.check,count});
  for(const part of items){
   const {row,check}=checkRow(part.title,on=>toggle([part],on));
   const button=document.createElement("button");
   button.type="button";
   button.textContent="Соло";
   button.setAttribute("aria-label","Режим соло, "+part.title);
   button.onclick=()=>isolate(part.key);
   row.append(button);
   list.append(row);
   rows.set(part.key,{check,button});
  }
  box.append(summary,list);
  panel.append(box);
 }
 $("show-parts").onclick=()=>toggle(parts,true);
 $("details-tab").hidden=false;
 $("details-tab").onclick=()=>{
  face=false;
  tab("details-tab");
  orient(0);
 };
 $("before").title="Удерживайте, чтобы увидеть исходную форму со всеми деталями";
 update();
}
function tell(text,type=""){$("status").textContent=text;$("status").className="message "+type;}
function validate(doc){
 const exact=(a,list)=>a&&typeof a==="object"&&!Array.isArray(a)&&Object.keys(a).length===list.length&&list.every(k=>Object.hasOwn(a,k));
 if(!exact(doc,["actor","format","seed_sha256","values"])||doc.actor!==profile.actor||doc.format!==profile.format||doc.seed_sha256!==profile.seed_sha256)throw Error("Файл от другой модели или версии");
 if(!exact(doc.values,keys)||!keys.every(k=>Number.isInteger(doc.values[k])&&Math.abs(doc.values[k])<=100))throw Error("Нужно 12 целых значений от −100 до 100");
 return {...doc.values};
}
function dirty(){
 const changed=keys.filter(k=>values[k]!==saved[k]).length;
 tell(changed?"Изменено параметров — "+changed:"Параметры без изменений",changed?"warn":"");
}
function setValue(k,n,source){
 values[k]=n;
 const s=$(k),num=$(k+"-num");s.value=String(n);s.style.setProperty("--level",(n+100)/2+"%");
 if(num!==source)num.value=String(n);
 refresh();dirty();
}
function fields(){
 const panel=$("controls");panel.replaceChildren();
 keys.forEach((k,i)=>{
  if((i>=5)!==face)return;
  const group=document.createElement("div");group.className="group";
  group.innerHTML='<div class="row"><label for="'+k+'">'+names[i]+'</label><div class="field"><input id="'+k+'-num" aria-label="'+names[i]+', проценты" type="number" min="-100" max="100" step="1">%</div></div><input id="'+k+'" type="range" min="-100" max="100" step="1">';
  panel.append(group);
  const range=$(k), num=$(k+"-num");
  range.value=num.value=values[k];range.style.setProperty("--level",(values[k]+100)/2+"%");
  range.oninput=()=>setValue(k,range.valueAsNumber);
  range.ondblclick=()=>setValue(k,0);
  num.onfocus=()=>num.select();
  num.oninput=()=>{if(num.value!==""&&num.validity.valid)setValue(k,num.valueAsNumber,num);};
  num.onchange=num.onblur=()=>{if(!num.validity.valid||num.value==="")tell("Введите целое число от −100 до 100","warn");num.value=values[k];};
  num.onkeydown=e=>{if(e.key==="Enter")num.blur();};
 });
}
function camera(next){
 yaw=((next+180)%360+360)%360-180;
 $("degrees").textContent=Math.round(yaw===-180?180:yaw)+"°";
 document.querySelectorAll("[data-yaw]").forEach(b=>b.classList.toggle("active",Math.abs((Number(b.dataset.yaw)-yaw)%360)<.05));
 render();
}
function orient(deg){zoom=1;dy=0;camera(deg);}
function tab(selected){
 for(const id of ["face","body","details-tab"]){
  const on=id===selected;
  $(id).classList.toggle("active",on);
  $(id).setAttribute("aria-pressed",String(on));
 }
 $("controls").hidden=selected==="details-tab";
 $("details-panel").hidden=selected!=="details-tab";
 $("reset").hidden=selected==="details-tab";
}
function page(f){
 face=f;
 tab(face?"face":"body");
 fields();orient(0);
}
$("face").onclick=()=>page(true);$("body").onclick=()=>page(false);
$("reset").onclick=()=>{keys.forEach((k,i)=>{if(face===(i>=5))values[k]=0;});fields();refresh();dirty();};
$("reset").title="Обнулить текущую вкладку";
$("wire").onclick=()=>{wire=!wire;$("wire").setAttribute("aria-pressed",String(wire));render();};
function compare(on){comparing=on;$("before").setAttribute("aria-pressed",String(on));refresh();}
$("before").onpointerdown=e=>{e.currentTarget.setPointerCapture(e.pointerId);compare(true);};
$("before").onlostpointercapture=()=>compare(false);
$("before").onkeydown=e=>{if(e.key===" "||e.key==="Enter")compare(true);};
$("before").onkeyup=$("before").onblur=()=>compare(false);
document.querySelectorAll("[data-yaw]").forEach(b=>b.onclick=()=>orient(Number(b.dataset.yaw)));
function magnify(f){zoom=clamp(zoom*f,.65,3.7);render();}
$("plus").onclick=()=>magnify(1.15);$("minus").onclick=()=>magnify(1/1.15);$("home").onclick=()=>orient(0);
model.onwheel=e=>{e.preventDefault();magnify(Math.exp(-e.deltaY*.0012));};
let drag;
model.onpointerdown=e=>{model.setPointerCapture(e.pointerId);drag=[e.clientX,e.clientY,yaw,dy];};
model.onlostpointercapture=()=>drag=null;
model.onpointermove=e=>{if(!drag)return;dy=clamp(drag[3]+(e.clientY-drag[1])*2/model.clientHeight,-3,3);camera(drag[2]+(e.clientX-drag[0])*.45);};
model.onkeydown=e=>{if(["ArrowLeft","ArrowRight"].includes(e.key)){camera(yaw+(e.key==="ArrowRight"?5:-5));e.preventDefault();}};
function save(){
 document.activeElement?.blur();
 const json=JSON.stringify({...profile,values},null,2)+"\n";
 const href=URL.createObjectURL(new Blob([json],{type:"application/json"}));
 const link=document.createElement("a");link.href=href;link.download=profile.actor+".gd3d.json";link.click();
 setTimeout(()=>URL.revokeObjectURL(href),30000);
 saved={...values};try{localStorage.setItem(storeKey,json);}catch{}
 tell("JSON подготовлен для Godot","info");
}
$("save").onclick=save;
document.addEventListener("keydown",e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="s"){e.preventDefault();save();}});
$("load").onclick=()=>$("profile").click();
async function readFile(file){
 if(!file)return;
 if(["image/png","image/jpeg","image/webp"].includes(file.type)){
  const pic=$("picture").querySelector("img");
  if(pic.src.startsWith("blob:"))URL.revokeObjectURL(pic.src);
  pic.src=URL.createObjectURL(file);$("picture").hidden=false;$("ref").setAttribute("aria-pressed","true");render();return;
 }
 try{
  if(file.size>16384)throw Error("Это не файл настроек");
  const next=validate(JSON.parse(await file.text()));
  values=next;saved={...next};fields();refresh();tell("Загружены все 12 параметров","info");
 }catch(e){tell(e instanceof SyntaxError?"Не удалось прочитать JSON":e.message,"warn");}
}
for(const id of ["profile","image"])$(id).onchange=e=>{readFile(e.target.files[0]);e.target.value="";};
$("ref").onclick=()=>{if(!$("picture").querySelector("img").src)$("image").click();else{$("picture").hidden=!$("picture").hidden;$("ref").setAttribute("aria-pressed",String(!$("picture").hidden));render();}};
$("change").onclick=()=>$("image").click();
document.ondragover=e=>e.preventDefault();document.ondrop=e=>{e.preventDefault();readFile(e.dataTransfer.files[0]);};
try{const prior=localStorage.getItem(storeKey);if(prior){values=validate(JSON.parse(prior));saved={...values};tell("Восстановлен последний экспорт","info");}}catch{}
page(true);
function startGL(){
 const gl=model.getContext("webgl2",{alpha:true,antialias:true,premultipliedAlpha:false,preserveDrawingBuffer:true});
 if(!gl)throw Error("WebGL2");
 const program=gl.createProgram();
 function shader(kind,src){
  const s=gl.createShader(kind);gl.shaderSource(s,src);gl.compileShader(s);
  if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));
  gl.attachShader(program,s);
 }
 shader(gl.VERTEX_SHADER,`#version 300 es
 precision highp float;
 in vec3 pos;in vec2 uv;in vec4 color;in vec3 normal;
 uniform vec2 rot;uniform vec4 lens;uniform float factor;
 out vec2 tc;out vec4 tint;out vec3 n;out vec3 ref;
 vec3 turn(vec3 p){return vec3(rot.x*p.x+rot.y*p.z,p.y,-rot.y*p.x+rot.x*p.z);}
 void main(){
   vec3 v=turn(pos/factor);
   gl_Position=vec4(v.x*lens.x,(v.y-lens.z)*lens.y-lens.w,-v.z*.55,1.);
   tc=uv;tint=color;n=turn(normal);ref=pos/factor;
 }`);
 shader(gl.FRAGMENT_SHADER,`#version 300 es
 precision highp float;
 uniform sampler2D atlas;uniform bool lines;uniform bool nativeHair;
 in vec2 tc;in vec4 tint;in vec3 n;in vec3 ref;
 out vec4 frag;
 vec3 encode(vec3 c){return mix(12.92*c,1.055*pow(max(c,vec3(0)),vec3(1./2.4))-.055,step(vec3(.0031308),c));}
 void main(){
   if(lines){frag=vec4(.045,.22,.21,.68);return;}
   vec3 base=texture(atlas,tc).rgb*tint.rgb;
   vec3 N=normalize(n);vec3 p=ref;
   if(nativeHair){
    if(tint.a>.9){
      float under=(1.-smoothstep(1.522,1.555,p.y))*(1.-smoothstep(.065,.112,p.z));
      base*=1.-.13*under;
    }else if(tint.a>.65){
      float shine=pow(abs(dot(N,normalize(vec3(-.34,.4,.86)))),6.);
      base=mix(vec3(.28,.30,.36),vec3(1.,.98,.94),shine);
    }else if(tint.a>.25){
      float u=tc.x*2630.+p.y*6.+sin(p.y*7.+p.x*15.);
      float fibre=(.066*sin(u)+.049*cos(u*1.7)+.03*sin(u*3.2))*(1.-smoothstep(1.,3.,fwidth(u)));
      float shine=exp(-pow(abs(p.y-1.687+p.x*.25)*20.,2.));
      float shadow=(1.-smoothstep(.018,.092,p.z))*(1.-smoothstep(.060,.128,abs(p.x)))*smoothstep(-.09,-.018,p.z);
      base*=(1.03+fibre+.32*shine-.57*shadow)*mix(.68,1.13,abs(N.z));
    }else{
      float wrap=.71+.27*abs(N.z)+.19*N.y-.115*N.x;
      float neck=(1.-smoothstep(.028,.083,abs(p.x)))*smoothstep(1.396,1.456,p.y)*(1.-smoothstep(1.46,1.515,p.y));
      base*=mix(1.,wrap,smoothstep(1.386,1.432,p.y)+1.-smoothstep(.68,.76,p.y));
      base*=mix(vec3(1.),vec3(1.08,.98,.92),neck);
      float throat=(1.-smoothstep(.046,.078,abs(p.x)))*smoothstep(1.412,1.47,p.y);
      float hollow=exp(-pow(abs(p.x*44.),2.)-pow(abs((p.y-1.446)*76.),2.));
      base*=1.-.38*smoothstep(1.453,1.54,p.y)*throat-.19*hollow;
    }
   }
   frag=vec4(encode(base),1.);
 }`);
 gl.linkProgram(program);
 if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
 gl.useProgram(program);
 const u=name=>gl.getUniformLocation(program,name);
 const data=(name,ctor=Float32Array)=>{
  const str=atob(blobs[name]),bytes=new Uint8Array(str.length);
  for(let i=0;i<str.length;i++)bytes[i]=str.charCodeAt(i);
  delete blobs[name];return new ctor(bytes.buffer);
 };
 const base=data("positions"),shape=data("shapes"),points=base.slice(),tint=data("colors"),tri=data("indices",Uint32Array);
 if(parts.length){
  let end=0;
  for(const part of parts){
   if(part.start!==end||!Number.isSafeInteger(part.count)||part.count<=0||part.count%3!==0)
    throw Error("Invalid part index range");
   end+=part.count;
  }
  if(end!==tri.length||visible.size!==parts.length)throw Error("Invalid part index coverage");
  details();
 }
 const attr=(name,items,n,dynamic=false)=>{
  const buf=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,buf);gl.bufferData(gl.ARRAY_BUFFER,items,dynamic?gl.DYNAMIC_DRAW:gl.STATIC_DRAW);
  const loc=gl.getAttribLocation(program,name);gl.enableVertexAttribArray(loc);gl.vertexAttribPointer(loc,n,gl.FLOAT,false,0,0);return buf;
 };
 const vbo=attr("pos",base,3,true);
 attr("normal",data("normals"),3);attr("uv",data("uv"),2);attr("color",tint,4);
 const index=arr=>{const buf=gl.createBuffer();gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,buf);gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,arr,gl.STATIC_DRAW);return buf;};
 const tris=index(tri),edge=new Uint32Array(tri.length*2);
 for(let i=0;i<tri.length;i+=3)edge.set([tri[i],tri[i+1],tri[i+1],tri[i+2],tri[i+2],tri[i]],2*i);
 const lines=index(edge);
 gl.uniform1f(u("factor"),meta.scale_factor);gl.uniform1i(u("nativeHair"),tint.some((x,i)=>i%4===3&&x===.5)?1:0);
 gl.enable(gl.DEPTH_TEST);gl.depthFunc(gl.LEQUAL);
 gl.enable(gl.BLEND);gl.blendFuncSeparate(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
 const tex=gl.createTexture();gl.bindTexture(gl.TEXTURE_2D,tex);
 for(const param of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER])gl.texParameteri(gl.TEXTURE_2D,param,gl.LINEAR);
 for(const param of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])gl.texParameteri(gl.TEXTURE_2D,param,gl.CLAMP_TO_EDGE);
 const atlas=new Image();
 let ready=false;
 function draw(mode,count,indexMultiplier){
  if(comparing||!parts.length){
   gl.drawElements(mode,count,gl.UNSIGNED_INT,0);
   return;
  }
  for(const span of drawSpans){
   gl.drawElements(mode,span.count*indexMultiplier,gl.UNSIGNED_INT,
                   span.start*indexMultiplier*Uint32Array.BYTES_PER_ELEMENT);
  }
 }
 render=()=>{
   if(!ready)return;
   const ratio=Math.min(2,window.devicePixelRatio||1);
   const w=Math.max(1,Math.round(model.clientWidth*ratio)),h=Math.max(1,Math.round(model.clientHeight*ratio));
   if(model.width!==w||model.height!==h){model.width=w;model.height=h;}
   gl.viewport(0,0,w,h);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
   const angle=yaw*Math.PI/180;
   const frame=Math.max(face ? .469 : 1.99,(face ? .365 : 1.79)*h/w)/zoom;
   gl.uniform2f(u("rot"),Math.cos(angle),Math.sin(angle));
   gl.uniform4f(u("lens"),2*h/(w*frame),2/frame,face?1.584:.888,dy);
   gl.uniform1i(u("lines"),0);gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,tris);
   if(wire){gl.enable(gl.POLYGON_OFFSET_FILL);gl.polygonOffset(1,1);}
   draw(gl.TRIANGLES,tri.length,1);
   if(wire){
    gl.disable(gl.POLYGON_OFFSET_FILL);gl.uniform1i(u("lines"),1);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,lines);draw(gl.LINES,edge.length,2);
   }
 };
 refresh=()=>{
  points.set(base);
  const current=comparing?zero:values;
  keys.forEach((k,j)=>{
   const amount=current[k]/100;
   if(amount!==0)for(let i=0,start=j*points.length;i<points.length;i++)points[i]+=shape[start+i]*amount;
  });
  gl.bindBuffer(gl.ARRAY_BUFFER,vbo);gl.bufferSubData(gl.ARRAY_BUFFER,0,points);render();
 };
 atlas.onload=()=>{
  gl.texImage2D(gl.TEXTURE_2D,0,gl.SRGB8_ALPHA8,gl.RGBA,gl.UNSIGNED_BYTE,atlas);
  ready=true;refresh();model.dataset.ready="true";
 };
 atlas.onerror=()=>$("fallback").hidden=false;
 atlas.src="data:image/png;base64,"+blobs.atlas;
 new ResizeObserver(render).observe(model);
 model.addEventListener("webglcontextlost",()=>{$("fallback").hidden=false;});
}
try{startGL();}catch(e){console.error(e);$("fallback").hidden=false;}
})();
