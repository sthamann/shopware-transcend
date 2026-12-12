"use strict";
const $=id=>document.getElementById(id);
const all=s=>[...document.querySelectorAll(s)];
const el=(tag,text,cls)=>{let n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n};
const picker=$("picker"), drop=$("drop"), compile=$("compile");
const mode=()=>document.querySelector('input[name=mode]:checked').value;
let demo="", files=[], ready=false, busy=false, resultURL=null;
for(let i=0;i<36;i++){
  const y=12+i*3.65, h=58+36*Math.sin(i/35*3.14), p=document.createElementNS("http://www.w3.org/2000/svg","path");
  p.setAttribute("d","M 0 "+y+" C 102 "+y+" 107 "+(166-y)+" 178 76 S 259 "+(y-h/3)+" 355 "+(y*.44+42));
  p.setAttribute("opacity",String(.55+.4*Math.sin(Math.PI*i/36)));$("lines").append(p);
}
function report(text,error=false){
  $("progress").hidden=!text;
  $("progress").className=error?"error":"";
  $("message").textContent=text;
}
function reset(){
  if(resultURL)URL.revokeObjectURL(resultURL);
  resultURL=null;$("results").hidden=true;$("reports").replaceChildren();report("");
}
function update(){
  $("privacy").textContent={
    static:"Upload nur zur Verarbeitung auf Vercel. Keine Weitergabe an OpenAI.",
    discover:"Bis zu 4 API Aufrufe. Gefilterte Namen, Metadaten und Verweise gehen an OpenAI.",
    translate:"Bis zu 4 API Aufrufe. Auch maskierte Ausschnitte unterstützter PHP Methoden gehen an OpenAI."
  }[mode()]+" Nur Pakete ohne Zugangsdaten verwenden.";
  if(demo==="woo"&&mode()==="static")$("privacy").textContent="Das Beispiel enthält eine Warenkorbregel. Wähle den agentischen Compiler, um sie mit OpenAI abzuleiten und in Rust zu prüfen.";
  compile.disabled=busy||!ready||(!demo&&!files.length);
  $("source").inert=busy;
  all("[data-demo]").forEach(b=>{b.classList.toggle("chosen",b.dataset.demo===demo);b.setAttribute("aria-pressed",b.dataset.demo===demo?"true":"false")});
  $("selected").replaceChildren();
  files.forEach((f,i)=>{
    const row=el("div",undefined,"file"),remove=el("button","×");
    remove.setAttribute("aria-label",f.name+" entfernen");
    remove.onclick=()=>{files.splice(i,1);reset();update()};
    row.append(el("span",f.name+" · "+Math.ceil(f.size/1000)+" KB"),remove);$("selected").append(row);
  });
}
function select(items){
  if(busy)return;
  reset();
  let next=[...files,...items];
  if(next.length>6||next.reduce((s,f)=>s+f.size,0)>2900000||next.some(f=>!f.size||!(/\.(zip|ucir|php)$/i.test(f.name)))){
    report("Bitte 1 bis 6 ZIP, PHP oder UCIR Dateien mit insgesamt maximal 2,9 MB wählen.",true);return;
  }
  demo="";files=next;update();
}
drop.onclick=()=>picker.click();picker.onchange=()=>{select([...picker.files]);picker.value=""};
for(const name of ["dragover","dragleave","drop"])drop.addEventListener(name,e=>{
  e.preventDefault();drop.classList.toggle("over",name==="dragover");
  if(name==="drop")select([...e.dataTransfer.files]);
});
all("[data-demo]").forEach(b=>b.onclick=()=>{demo=b.dataset.demo;files=[];reset();update()});
all("input[name=mode]").forEach(r=>r.onchange=()=>{reset();update()});
function encode(file){
  return new Promise((ok,bad)=>{const reader=new FileReader();reader.onload=()=>ok({name:file.name,data:reader.result.split(",")[1]});reader.onerror=bad;reader.readAsDataURL(file)});
}
async function request(path,data){
  const res=await fetch(path,data?{method:"POST",headers:{"Content-Type":"application/json","X-Transcend":"1"},body:JSON.stringify(data)}:{});
  if(!(res.headers.get("content-type")||"").includes("application/json"))throw Error("Server nicht verfügbar. Bitte die Vercel Anmeldung prüfen.");
  const answer=await res.json();
  if(!res.ok)throw Error(answer.error||"Übersetzung fehlgeschlagen.");
  return answer;
}
function fold(title,open=false){
  let d=el("details");d.open=open;d.append(el("summary",title));return d;
}
function playground(row,payload){
  let runnable=row.methods.filter(m=>m.runnable);
  if(!runnable.length)return null;
  runnable.sort((a,b)=>(a.params.length+Number(a.receiver))-(b.params.length+Number(b.receiver)));
  let details=fold("In Rust ausführen · "+runnable.length+" Methoden",true),list=el("select"),args=el("textarea"),button=el("button","Methode ausführen →"),result=el("pre");
  list.setAttribute("aria-label","Methode");args.setAttribute("aria-label","Parameter als JSON");args.rows=3;result.hidden=true;
  for(let m of runnable){const option=el("option",m.name);option.value=m.id;list.append(option)}
  list.onchange=()=>{
    const m=runnable.find(p=>p.id===list.value)||runnable[0];
    const values=Object.fromEntries(m.params.map(k=>[k,null]));if(m.receiver)values.this={};
    args.value=JSON.stringify(values,null,2);result.hidden=true;
  };
  list.onchange();
  button.onclick=async()=>{
    button.disabled=true;list.disabled=true;result.hidden=false;result.textContent="Rust läuft …";
    try{
      const answer=await request("/api/run",{...payload,mode:"static",owner:row.id,entry:list.value,args:JSON.parse(args.value)});
      result.textContent=JSON.stringify(answer,null,2);
    }catch(error){result.textContent=error instanceof SyntaxError?"JSON Eingabe prüfen.":error.message}
    finally{button.disabled=false;list.disabled=false}
  };
  details.append(list,el("p","Parameter als JSON. Diese Ausführung benötigt keinen weiteren OpenAI Aufruf."),args,button,result);return details;
}
function cartTest(rules){
  const box=el("article",undefined,"panel"),args=el("textarea"),button=el("button","In Rust berechnen →"),result=el("pre");
  args.setAttribute("aria-label","Testwarenkorb");args.rows=11;result.hidden=true;
  args.value=JSON.stringify({items:[{id:"sku-1",net:4000,gross:4760,qty:1,topseller:false}]},null,2);
  const review=fold("Übersetzte Regeln anzeigen");
  review.append(el("pre",JSON.stringify(rules,null,2)));
  button.onclick=async()=>{
    button.disabled=true;result.hidden=false;result.textContent="Berechnung …";
    try{
      const answer=await request("/api/simulate",{cart:JSON.parse(args.value),rules});
      result.textContent=JSON.stringify(answer,null,2);
    }catch(e){result.textContent=e instanceof SyntaxError?"JSON Eingabe prüfen.":e.message}
    finally{button.disabled=false}
  };
  box.append(el("h3","Warenkorb simulieren"),el("p","Beträge in Eurocent je Position. Ändere Werte und prüfe das Ergebnis ohne weiteren Modellaufruf."),args,button,result,review);
  return box;
}
function render(data,payload){
  let buf=Uint8Array.from(atob(data.archive),c=>c.charCodeAt(0));
  resultURL=URL.createObjectURL(new Blob([buf],{type:"application/zip"}));$("download").href=resultURL;
  const rows=data.rows,sum=k=>rows.reduce((s,r)=>s+r[k],0);
  $("summary").replaceChildren();
  for(let [n,label] of [[sum("files"),"Quelldateien"],[sum("count"),"Funktionen"],[sum("values"),"Rust Einstiege"],[sum("hybrid"),"Hybridmethoden"]]){
    const stat=el("div");stat.append(el("strong",n),el("span",label));$("summary").append(stat);
  }
  const info=["Release "+data.sha.slice(0,12),Math.ceil(data.bytes/1000)+" KB",data.ai?data.ai.calls+" API Aufrufe · "+data.ai.model:"Ohne OpenAI"];
  if(data.bundle)info.push("Gemeinsames Plugin "+data.bundle);
  $("meta").textContent=info.join(" · ");
  if(data.failed.length)$("reports").append(el("p","Fehlgeschlagene Teile: "+data.failed.join(", "),"warning"));
  if(data.rules?.length)$("reports").append(cartTest(data.rules));
  for(let r of rows){
    let box=el("article",undefined,"panel"),title=el("div",undefined,"panelTop");
    title.append(el("h3",r.id),el("span",r.platform,"chip"),el("span","→ "+r.target,"chip"));box.append(title);
    let list=el("div",undefined,"pills");
    for(let [name,n] of Object.entries(r.areas))list.append(el("span",name+" "+n,"chip"));
    box.append(list,el("p",r.capabilities+" Fähigkeiten · "+r.portableDecisions+" portable Regeln · "+r.targets.join(" · ")));
    if(r.errors||r.target==="unresolved")box.append(el("div",r.errors?"Prüfung mit Fehlern. Siehe report.json.":"Kein Shopware Adapter für dieses Paket.","warning"));
    if(data.ai){
      let ai=fold("OpenAI · "+r.features.length+" Vorschläge · "+r.decisions.length+" Regelprüfungen",true);
      if(r.unvisited)ai.append(el("p",r.unvisited+" Einträge noch nicht durch das Modell geprüft."));
      for(let f of r.features)ai.append(el("strong",f.name),el("p",f.description+" · "+f.evidence.join(", ")));
      for(let d of r.decisions)ai.append(el("p",d.entry+" · "+d.status+" · "+d.cases+" Prüffälle"));
      box.append(ai);
    }
    const test=playground(r,payload);if(test)box.append(test);
    if(r.methods.length){
      const methods=fold("Methoden und Ausführung · "+r.methods.length+" von "+r.count);
      for(let m of r.methods){
        const line=el("div",undefined,"method");line.append(el("div",m.id+"  "+m.name),el("span",m.language+" / "+m.kind+" / "+m.mode));methods.append(line);
      }box.append(methods);
    }
    if(r.gaps){
      const notes=fold(r.gaps+" Hinweise zur Übertragbarkeit");const ul=el("ul");
      for(let note of r.notes)ul.append(el("li",note));notes.append(ul);box.append(notes);
    }
    $("reports").append(box);
  }
  $("results").hidden=false;$("results").scrollIntoView({block:"start"});
}
compile.onclick=async()=>{
  if(compile.disabled)return;
  reset();busy=true;update();report(mode()==="static"?"Pakete werden übersetzt …":"Der Compiler analysiert die Pakete mit OpenAI …");
  try{
    const payload={mode:mode(),demo,files:await Promise.all(files.map(encode))};
    const data=await request("/api/compile",payload);
    report("");render(data,payload);
  }catch(e){report(e.message||"Upload fehlgeschlagen.",true)}
  finally{busy=false;update()}
};
update();
request("/api/status").then(s=>{
  ready=s.compiler&&s.rust;
  $("engine").textContent=ready?"Rust bereit":"Compiler fehlt";$("engine").classList.toggle("good",ready);
  $("model").textContent=s.openai?"OpenAI konfiguriert":"OpenAI aus";$("model").classList.toggle("good",s.openai);
  all("input[name=mode]").forEach(r=>r.disabled=r.value!=="static"&&!s.openai);
  update();
}).catch(e=>report(e.message,true));
