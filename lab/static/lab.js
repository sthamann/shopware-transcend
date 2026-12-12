"use strict";
const $=id=>document.getElementById(id);
const all=s=>[...document.querySelectorAll(s)];
const el=(tag,text,cls)=>{let n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n};
const picker=$("picker"), drop=$("drop"), compile=$("compile");
const mode=()=>document.querySelector('input[name=mode]:checked').value;
let canLearn=false,demo="", files=[], ready=false, busy=false, resultURL=null;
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
  if(next.length>6||next.reduce((s,f)=>s+f.size,0)>32*1024*1024||next.some(f=>!f.size||!(/\.(zip|ucir|php)$/i.test(f.name)))){
    report("Bitte 1 bis 6 ZIP, PHP oder UCIR Dateien mit insgesamt maximal 32 MiB wählen.",true);return;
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
// Files stay in this tab. The server sees a single bounded stream per operation.
function streamRequest(action,payload){
  const files=payload.files, chunk=256*1024;
  return new Promise((resolve,reject)=>{
    const socket=new WebSocket((location.protocol==="https:"?"wss":"ws")+"://"+location.host+"/api/stream","transcend.v1");
    socket.binaryType="arraybuffer";
    let header=null,parts=[],length=0,target=0,done=false;
    const timeout=setTimeout(()=>fail("Zeitlimit der Übertragung erreicht."),280000);
    function fail(message){
      if(done)return;
      done=true;clearTimeout(timeout);socket.close();reject(Error(message));
    }
    socket.onerror=()=>fail("Verbindung unterbrochen. Bitte Vercel Anmeldung und WebSocket Zugang prüfen.");
    socket.onclose=()=>{if(!done)fail("Übertragung vorzeitig beendet.")};
    socket.onopen=async()=>{
      try{
        socket.send(JSON.stringify({...payload,action,files:files.map(f=>({name:f.name,size:f.size}))}));
        for(const file of files)for(let pos=0;pos<file.size;pos+=chunk){
          while(socket.bufferedAmount>4*chunk&&!done)await new Promise(r=>setTimeout(r,20));
          if(done)return;
          socket.send(file.slice(pos,pos+chunk));
        }
      }catch{fail("Datei konnte nicht übertragen werden.")}
    };
    socket.onmessage=async({data})=>{
      try{
        if(typeof data==="string"){
          const msg=JSON.parse(data);
          if(msg.error)return fail(msg.error);
          if(msg.accepted)return;
          if(!Number.isInteger(msg.metadata)||msg.metadata<=0||msg.metadata>8*1024*1024)throw Error();
          target=msg.metadata;return;
        }
        parts.push(new Uint8Array(data));length+=data.byteLength;
        if(length>target)throw Error();
        if(length!==target)return;
        const buffer=new Uint8Array(length);
        let offset=0;for(let part of parts){buffer.set(part,offset);offset+=part.length}
        if(!header){
          header=JSON.parse(new TextDecoder().decode(buffer));
          if(!Number.isInteger(header.size)||header.size<0||header.size>128*1024*1024)throw Error();
          if(header.size){target=header.size;length=0;parts=[];return}
        }
        done=true;clearTimeout(timeout);
        if(header.size){
          const digest=new Uint8Array(await crypto.subtle.digest("SHA-256",buffer));
          const hex=[...digest].map(n=>n.toString(16).padStart(2,"0")).join("");
          if(hex!==header.digest)return reject(Error("Prüfsumme der Übertragung stimmt nicht."));
          header.result.binary=buffer;
        }
        resolve(header.result);
      }catch{done=false;fail("Übertragung unvollständig oder ungültig.")}
    };
  });
}
function execute(action,payload){
  return payload.files?.[0]?.size?streamRequest(action,payload):request("/api/"+action,payload);
}
function downloadButton(label,name,obj){
  const save=el("button",label);
  save.onclick=()=>{
    const a=el("a");
    a.href=URL.createObjectURL(new Blob([JSON.stringify(obj,null,2)],{type:"application/json"}));
    a.download=name;document.body.append(a);a.click();a.remove();
    setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  };
  return save;
}
function playground(row,payload){
  let runnable=row.methods.filter(m=>m.runnable);
  if(!runnable.length)return null;
  runnable.sort((a,b)=>a.needs.length-b.needs.length||(a.params.length+Number(a.receiver))-(b.params.length+Number(b.receiver)));
  let details=fold("In Rust ausführen · "+runnable.length+" Methoden",true),list=el("select"),args=el("textarea"),button=el("button","Methode ausführen →"),result=el("pre");
  const hint=el("p"),next=el("div"),trace=el("div");
  let answers=[],entry,revision=0;
  list.setAttribute("aria-label","Methode");args.setAttribute("aria-label","Parameter als JSON");args.rows=3;
  for(let m of runnable){const option=el("option",(m.needs.length?"Mit Shopantwort · ":"")+m.name);option.value=m.id;list.append(option)}
  function clear(){
    revision++;answers=[];next.replaceChildren();trace.replaceChildren();result.hidden=true;
  }
  args.oninput=clear;
  list.onchange=()=>{
    clear();
    const m=runnable.find(p=>p.id===list.value)||runnable[0];entry=m.id;
    const values=Object.fromEntries(m.params.map(k=>[k,null]));if(m.receiver)values.this={};
    if(row.id==="guarded-fee"&&m.name==="transcend_handling")values.cart="Warenkorb";
    args.value=JSON.stringify(values,null,2);
    hint.textContent=m.needs.length?"Simulierte Shopantworten für "+m.needs.join(", ")+". Jeder Schritt zeigt die tatsächlichen Argumente. Es wird kein Shop angesprochen.":"Parameter als JSON. Ausführung in Rust ohne OpenAI.";
  };
  list.onchange();
  async function run(){
    const version=revision;
    args.disabled=button.disabled=list.disabled=true;result.hidden=false;result.textContent="Rust läuft …";next.replaceChildren();
    try{
      const data={owner:row.id,source:row.source,entry,args:JSON.parse(args.value),answers};
      const answer=await execute("run",{...payload,...data,mode:"static"});
      if(version!==revision)return;
      result.textContent=JSON.stringify(answer,null,2);
      if(answer.status==="import"){
        const reply=el("textarea"),resume=el("button","Antwort übernehmen und fortsetzen →"),error=el("p",undefined,"warning");
        reply.setAttribute("aria-label","Shopantwort als JSON");reply.value=row.id==="guarded-fee"&&answer.call.symbol==="method:get_subtotal"?"44":"null";reply.rows=3;
        resume.onclick=()=>{
          try{
            const value=JSON.parse(reply.value);
            answers.push({call:answer.call,result:value});
            const log=fold((answers.length)+" · "+answer.call.symbol);
            log.append(el("pre",JSON.stringify(answers.at(-1),null,2)));trace.append(log);
            run();
          }catch{error.textContent="Bitte gültiges JSON eingeben."}
        };
        next.append(el("p","Welche Antwort liefert dieser Dienst? Als JSON eingeben, bei leerer Rückgabe null."),reply,resume,error);
      }else if(answer.status==="returned"){
        next.append(downloadButton("Testfall speichern ↓",row.id+"-"+entry+".json",{schema:"transcend.scenario/1",...data,expected:answer.value}));
      }
    }catch(error){result.textContent=error instanceof SyntaxError?"JSON Eingabe prüfen.":error.message}
    finally{args.disabled=button.disabled=list.disabled=false}
  }
  button.onclick=()=>{clear();return run()};
  details.append(list,hint,args,button,trace,result,next);return details;
}
function behavior(row,payload){
  const box=fold("Verhalten aus Beispielen übersetzen · OpenAI"),cases=el("textarea"),probe=el("textarea"),go=el("button","Aus Beispielen lernen und prüfen →"),out=el("div");
  cases.rows=9;probe.rows=2;cases.setAttribute("aria-label","Beobachtete Fälle");probe.setAttribute("aria-label","Neue Eingabe");
  cases.placeholder='[{"args":{"x":1},"expected":2,"holdout":false}, …]';
  probe.placeholder='{"x":42}';
  if(row.id==="guarded-fee"){
    box.append(el("p","WooCommerce Beispiel · Gebühr in Cent. Unter 4.500 Cent beträgt sie 250 Cent. Die Beispiele stammen aus der Regel im Demo Plugin."));
    cases.value=JSON.stringify([0,1200,3200,4499,4500,4560,5000,9700,4299,7800,11,4600].map((n,i)=>({args:{subtotal:n},expected:n<4500?250:0,holdout:i>=8})),null,2);
    probe.value='{"subtotal":4488}';
  }
  box.append(el("p","Für Funktionen in beliebigen Sprachen. Erfasse mindestens vier verschiedene Eingaben mit den tatsächlichen Ausgaben der Erweiterung. Pro Gruppe müssen mindestens zwei unterschiedliche Ergebnisse vorliegen."),
    el("p","Lernfälle (holdout false) gehen mit maskierten Namen und Texten an OpenAI. Zahlen bleiben sichtbar. Blindfälle (holdout true) bleiben im Compiler. Bis zu drei API Aufrufe. Nur synthetische Daten verwenden."),
    cases,el("p","Zusätzliche Eingabe für den ersten Test in Rust"),probe,go,out);
  go.onclick=async()=>{
    go.disabled=true;out.replaceChildren(el("p","Kandidat wird übersetzt und in Rust geprüft …"));
    try{
      const response=await execute("learn",{...payload,mode:"static",owner:row.id,source:row.source,cases:JSON.parse(cases.value),probe:JSON.parse(probe.value)});
      const item=response.report.entries.behavior;
      out.replaceChildren(el("p",response.model+" · "+response.calls+" API Aufrufe · "+item.status));
      if(response.module){
        out.append(el("p",item.public+" Lernfälle und "+item.holdout+" Blindfälle bestanden. Ergebnis der zusätzlichen Eingabe. Die Übereinstimmung gilt für die getesteten Fälle."),
          el("pre",JSON.stringify(response.probe,null,2)),
          downloadButton("Rust Modul laden ↓","inferred.module.json",response.module));
      }else out.append(el("p","Kein geprüfter Kandidat. Die Originalerweiterung bleibt unverändert.","warning"));
      out.append(downloadButton("Prüfbericht laden ↓","inference.json",response.report));
    }catch(e){out.replaceChildren(el("p",e instanceof SyntaxError?"JSON Eingabe prüfen.":e.message,"warning"))}
    finally{go.disabled=false}
  };
  return box;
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
  let buf=data.binary||Uint8Array.from(atob(data.archive),c=>c.charCodeAt(0));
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
    if(r.linkage){
      const l=r.linkage;
      box.append(el("p",l.sites+" Aufrufstellen · "+l.internalCalls+" direkte Verknüpfungen · "+l.constants+" aufgelöste Konstanten · "+l.hostSymbols+" externe Symbole"));
    }
    const test=playground(r,payload);if(test)box.append(test);
    if(canLearn)box.append(behavior(r,payload));
    if(r.methods.length){
      const methods=fold("Methoden und Ausführung · "+r.methods.length+" von "+r.count);
      for(let m of r.methods){
        const line=el("div",undefined,"method");line.append(el("div",m.id+"  "+m.name),el("span",m.language+" / "+m.kind+" / "+m.mode));methods.append(line);
        if(m.links?.length)methods.append(el("p","Intern → "+m.links.join(", ")));
        if(m.sites?.length)methods.append(el("p",m.sites.join(" · "),"calls"));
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
    const payload={mode:mode(),demo,files:files.reduce((n,f)=>n+f.size,0)>2600000?[...files]:await Promise.all(files.map(encode))};
    const data=await execute("compile",payload);
    report("");render(data,payload);
  }catch(e){report(e.message||"Upload fehlgeschlagen.",true)}
  finally{busy=false;update()}
};
update();
request("/api/status").then(s=>{
  canLearn=s.learn;ready=s.compiler&&s.rust;
  $("engine").textContent=ready?"Rust bereit":"Compiler fehlt";$("engine").classList.toggle("good",ready);
  $("model").textContent=s.openai?"OpenAI konfiguriert":"OpenAI aus";$("model").classList.toggle("good",s.openai);
  all("input[name=mode]").forEach(r=>r.disabled=r.value!=="static"&&!s.openai);
  update();
}).catch(e=>report(e.message,true));
