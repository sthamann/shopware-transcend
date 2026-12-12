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
  let answers=[],entry,current,revision=0,steps=[];
  const states=new Map(),session=el("div"),status=el("p"),reset=el("button","Neue Sitzung");
  session.className="session";
  reset.onclick=()=>{states.clear();steps=[];list.onchange()};
  function showSession(){
    status.textContent=steps.length+" Schritte · "+states.size+" gespeicherte Objektzustände";
    session.hidden=steps.length===0;
    session.replaceChildren(status,reset);
    if(steps.length)session.append(save(steps,"Sitzung laden ↓"));
  }
  function save(history,title){
    return downloadButton(title,row.id+"-session.json",{schema:"transcend.session/1",owner:row.id,source:row.source,steps:history});
  }
  list.setAttribute("aria-label","Methode");args.setAttribute("aria-label","Parameter als JSON");args.rows=3;
  for(let m of runnable){const option=el("option",m.id+" · "+m.name+(m.writes?" · Zustand":"")+(m.needs.length?" · Shop":""));option.value=m.id;list.append(option)}
  function clear(){
    revision++;answers=[];next.replaceChildren();trace.replaceChildren();result.hidden=true;
  }
  args.oninput=clear;
  list.onchange=()=>{
    clear();
    const m=runnable.find(p=>p.id===list.value)||runnable[0];entry=m.id;current=m;
    showSession();
    const values=Object.fromEntries(m.params.map(k=>[k,null]));if(m.receiver)values.this=states.get(m.scope)??Object.fromEntries((m.fields||[]).map(k=>[k,null]));
    if(row.id==="guarded-fee"&&m.name==="transcend_handling")values.cart="Warenkorb";
    args.value=JSON.stringify(values,null,2);
    hint.textContent=m.needs.length?"Simulierte Shopantworten für "+m.needs.join(", ")+". Jeder Schritt zeigt die tatsächlichen Argumente. Es wird kein Shop angesprochen.":"Parameter als JSON. Ausführung in Rust ohne OpenAI.";
    if(m.fields?.length)hint.textContent+=" Gelesene Objektfelder unter this · "+m.fields.join(", ")+". Setze dort deine Testwerte ein.";
  };
  list.onchange();
  async function run(){
    const version=revision;
    reset.disabled=args.disabled=button.disabled=list.disabled=true;result.hidden=false;result.textContent="Rust läuft …";next.replaceChildren();
    try{
      const data={owner:row.id,source:row.source,entry,args:JSON.parse(args.value),answers};
      if(steps.length>=64)throw Error("Bitte die Sitzung speichern und eine neue beginnen.");
      if(current.scope&&current.receiver&&states.has(current.scope)&&JSON.stringify(data.args.this)!==JSON.stringify(states.get(current.scope)))throw Error("Der Zustand wurde verändert. Starte für andere Ausgangsdaten eine neue Sitzung.");
      const answer=await execute("run",{...payload,...data,mode:"static"});
      if(version!==revision)return;
      result.textContent=JSON.stringify(answer,null,2);
      if(answer.status==="import"){
        const reply=el("textarea"),resume=el("button","Antwort übernehmen und fortsetzen →"),error=el("p",undefined,"warning");
        reply.setAttribute("aria-label","Shopantwort als JSON");reply.value=row.id==="guarded-fee"&&answer.call.symbol==="method:get_subtotal"?"44":"null";reply.rows=3;
        const kind=el("select");kind.setAttribute("aria-label","Antworttyp");
        for(const [text,value] of [["Rückgabewert","value"],["Ausnahme auslösen","error"]]){
          const item=el("option",text);item.value=value;kind.append(item);
        }
        kind.onchange=()=>{reply.value=kind.value==="error"?JSON.stringify({type:"RuntimeException",message:"offline",parents:["Exception"]},null,2):"null"};
        resume.onclick=()=>{
          try{
            const value=JSON.parse(reply.value);
            answers.push({call:answer.call,[kind.value==="error"?"error":"result"]:value});
            const log=fold((answers.length)+" · "+answer.call.symbol);
            log.append(el("pre",JSON.stringify(answers.at(-1),null,2)));trace.append(log);
            run();
          }catch{error.textContent="Bitte gültiges JSON eingeben."}
        };
        next.append(el("p","Welche Antwort liefert dieser Dienst? Als JSON eingeben, bei leerer Rückgabe null."),kind,reply,resume,error);
      }else if(["returned","raised"].includes(answer.status)){
        const step={entry,args:data.args,answers,reply:answer};
        next.append(save([step],"Testfall speichern ↓"));
        if(current.scope&&(current.receiver||Object.hasOwn(answer,"state"))){
          const keep=el("button","Zustand übernehmen →");
          keep.onclick=()=>{
            states.set(current.scope,answer.state??data.args.this??{});
            steps.push(step);list.onchange();
            hint.textContent="Zustand übernommen. Wähle eine weitere Methode derselben Klasse oder führe die Methode erneut aus.";
          };
          next.append(keep);
        }
      }
    }catch(error){result.textContent=error instanceof SyntaxError?"JSON Eingabe prüfen.":error.message}
    finally{reset.disabled=args.disabled=button.disabled=list.disabled=false}
  }
  button.onclick=()=>{clear();return run()};
  const picker=el("input"),check=el("button","Gespeicherten Test prüfen"),feedback=el("p");
  picker.type="file";picker.accept=".json";picker.hidden=true;check.onclick=()=>picker.click();
  picker.onchange=async()=>{
    check.disabled=true;
    try{
      const f=picker.files[0];if(!f||f.size>160000)throw Error("Testdatei fehlt oder ist größer als 160 KB.");
      const session=JSON.parse(await f.text());
      if(session.source!==row.source||session.owner!==row.id)throw Error("Diese Sitzung gehört zu einem anderen Paket.");
      const answer=await execute("run",{...payload,mode:"static",owner:row.id,source:row.source,session});
      feedback.textContent=answer.verified?"Alle aufgezeichneten Ergebnisse stimmen überein.":"Prüfung fehlgeschlagen.";
    }catch(e){feedback.textContent=e.message}
    finally{check.disabled=false;picker.value=""}
  };
  details.append(session,list,hint,args,button,trace,result,next,picker,check,feedback);return details;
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
// Only a closed set of inert elements can be created. Neither source attributes nor raw markup are mounted.
function fragmentPreview(row,payload,fragments){
  const tags=new Set("article section aside header footer nav div span strong b em i p h1 h2 h3 h4 h5 h6 small label ul ol li dl dt dd table thead tbody tr th td code pre br hr figure figcaption blockquote main".split(" "));
  const wrap=el("div",undefined,"fragment"),list=el("select"),lang=el("select"),model=el("textarea"),stage=el("div",undefined,"fragmentStage"),hint=el("p");
  const button=el("button","Ansicht in Rust erzeugen →","primary");
  list.setAttribute("aria-label","Vorlage");lang.setAttribute("aria-label","Sprache");model.setAttribute("aria-label","Vorschaudaten");model.rows=6;
  const items=fragments.slice().sort((x,y)=>Object.keys(y.translations).length-Object.keys(x.translations).length);
  items.forEach((v,i)=>{const o=el("option",v.path);o.value=String(i);list.append(o)});
  const current=()=>items[Number(list.value)||0];
  list.onchange=()=>{
    const v=current();
    model.value=JSON.stringify(v.sample,null,2);stage.replaceChildren();stage.hidden=true;
    lang.replaceChildren();
    const locales=Object.keys(v.translations);
    lang.hidden=!locales.length;
    for(const l of locales){const o=el("option",l);o.value=l;o.selected=JSON.stringify(v.sample["@translations"])===JSON.stringify(v.translations[l]);lang.append(o)}
    hint.textContent="Daten im Editor ändern und neu ausführen. Die Vorschau zeigt den Inhalt der Vorlage. "+(v.omitted.length?"Ausgelassen · "+v.omitted.join(", "):"");
  };
  lang.onchange=()=>{
    try{const data=JSON.parse(model.value);data["@translations"]=current().translations[lang.value];model.value=JSON.stringify(data,null,2);stage.hidden=true}
    catch{stage.hidden=false;stage.textContent="Bitte zuerst die Daten prüfen."}
  };
  model.oninput=()=>{stage.hidden=true};
  button.onclick=async()=>{
    wrap.inert=true;stage.hidden=false;stage.textContent="Rust rendert die Vorlage …";
    try{
      const answer=await execute("run",{...payload,mode:"static",owner:row.id,source:row.source,interface:true,entry:current().entry,args:{context:JSON.parse(model.value)}});
      if(answer.status!=="returned")throw Error("Daten und Vorlage passen nicht zusammen.");
      let count=0;
      function mount(parent,nodes){
        if(!Array.isArray(nodes))throw Error("Ungültige Ansicht.");
        for(const n of nodes){
          if(++count>3000)throw Error("Zu viele Elemente für die Vorschau.");
          if(Array.isArray(n)){mount(parent,n);continue}
          if(Object.hasOwn(n,"text")){
            parent.append(document.createTextNode(n.text==null?"":String(n.text)));continue;
          }
          const child=el(tags.has(n.tag)?n.tag:"span");
          mount(child,n.children);parent.append(child);
        }
      }
      stage.replaceChildren();mount(stage,answer.value);
      if(!stage.textContent.trim())stage.textContent="Kein sichtbarer Inhalt für diese Daten.";
    }catch(e){stage.textContent=e.message}
    finally{wrap.inert=false}
  };
  list.onchange();
  wrap.append(el("strong","Vorlagen in Rust · "+row.interface.counts.fragments+" von "+row.interface.counts.templates),list,lang,hint,model,button,stage);
  return wrap;
}

function interfacePreview(row,payload,workspace){
  const view=row.interface;
  if(!view||!Object.values(view.counts).some(Boolean))return null;
  const box=fold("Oberfläche · "+view.counts.fields+" Einstellungen · "+view.counts.events+" ausführbare Ereignisse",view.events.length>0);
  box.append(el("p",view.counts.screens+" Registrierungen · "+view.counts.templates+" Templates · "+view.counts.resources+" Ressourcen. Vorschau ohne fremde Skripte oder externe Seiten."));
  if(view.fragments?.length)box.append(fragmentPreview(row,payload,view.fragments));
  const state=new Map();
  for(const event of view.events){
    const sample=el("div",undefined,"eventSample"),button=el("button",event.on+" auslösen"),result=el("output","Ausgangszustand");
    sample.append(el("strong",event.target+" · "+event.op+" · "+event.class),button,result);
    button.onclick=async()=>{
      button.disabled=true;
      const scope=event.file+"/"+event.target;
      try{
        const answer=await execute("run",{...payload,mode:"static",owner:row.id,source:row.source,interface:true,entry:event.entry,args:{this:state.get(scope)||{}}});
        if(answer.status!=="returned"||!answer.state)throw Error("Ereignis konnte nicht ausgeführt werden.");
        state.set(scope,answer.state);
        result.textContent=event.class+(answer.value?" aktiv":" inaktiv");
        sample.classList.toggle("on",answer.value===true);
      }catch(e){result.textContent=e.message}
      finally{button.disabled=false}
    };
    box.append(sample);
  }
  if(view.fields.length){
    const settings=el("div",undefined,"settingGrid"),inputs=[];
    box.append(el("p","Lokaler Entwurf. Zugangsdaten sind gesperrt. Werte werden weder gespeichert noch an den Shop gesendet."));
    for(let f of view.fields){
      const label=el("label"),kind=f.type.toLowerCase(),check=["bool","checkbox","boolean"].includes(kind);
      const select=!f.restricted&&Array.isArray(f.options)&&f.options.length>0;
      const control=el(select?"select":"input");
      label.append(el("span",f.label));
      if(f.restricted){
        control.disabled=true;control.placeholder="Geschütztes Feld";
      }else{
        if(select){
          for(let opt of f.options){
            const item=el("option",String(opt?.label??opt?.name??opt?.value??opt));
            item.value=String(opt?.value??opt?.id??opt);control.append(item);
          }
          if(f.default!=null)control.value=String(f.default);
        }else if(check){
          control.type="checkbox";
          control.checked=["true","1","yes","on"].includes(String(f.default));
        }else{
          control.type=["number","int","float"].includes(kind)?"number":"text";
          control.value=f.default??"";
        }
        inputs.push([f.key,()=>check?control.checked:control.type==="number"&&control.value!==""?Number(control.value):control.value]);
      }
      label.append(control);settings.append(label);
    }
    const save=el("button","Einstellungen als JSON laden ↓");
    save.disabled=!inputs.length;
    save.onclick=()=>downloadButton("JSON",row.id+"-settings.json",{schema:"transcend.settings/1",owner:row.id,source:row.source,values:Object.fromEntries(inputs.map(([key,get])=>[key,get()]))}).click();
    box.append(settings,save);
    if(inputs.length&&workspace?.stage){
      const stage=el("button","In Test übernehmen"),status=el("p");
      stage.onclick=()=>{
        try{
          const values=Object.fromEntries(inputs.map(([key,get])=>[row.platform.startsWith("shopware")&&!key.includes(".")?row.id+".config."+key:key,get()]));
          workspace.stage(row.id,values);
          status.textContent="Im Editor übernommen. Beim nächsten Test gehen diese Werte an die Rust Laufzeit im Lab.";
        }catch{status.textContent="Bitte zuerst das JSON im Editor prüfen."}
      };
      box.append(stage,status);
    }
  }
  for(const item of view.screens){
    const record=el("p",[item.kind,item.label||item.id||item.handler,item.parent,item.remote?"Externer Dienst":null].filter(Boolean).join(" · "),"calls");
    box.append(record);
    if(item.columns?.length)box.append(el("p","Spalten · "+item.columns.join(", ")));
  }
  if(["events","screens","fields"].some(k=>view.counts[k]>view[k].length))box.append(el("p","Weitere Einträge stehen in interface.json."));
  return box;
}

function recordingsPanel(payload,pin,panel){
  const area=fold("Dienst aus Testläufen übersetzen"),choose=el("select"),records=el("div"),submit=el("button","Mit OpenAI übersetzen und prüfen"),result=el("div");
  const groups=new Map(),pure=el("input"),approval=el("label");
  pure.type="checkbox";approval.append(pure,document.createTextNode(" Ich habe geprüft, dass diese Funktion ausschließlich von den Eingaben abhängt und keine Nebenwirkungen hat."));
  choose.setAttribute("aria-label","Aufgezeichneter Dienst");
  const group=()=>groups.get(choose.value)||groups.values().next().value;
  function refresh(){
    result.replaceChildren();records.replaceChildren();
    const g=group();if(!g)return;
    for(const [i,sample] of g.samples.entries()){
      const line=el("div",undefined,"transactionActions"),kind=el("button",sample.holdout?"Blindtest":"Lernfall"),del=el("button","Entfernen");
      kind.onclick=()=>{sample.holdout=!sample.holdout;refresh()};
      del.onclick=()=>{g.samples.splice(i,1);refresh()};
      const detail=fold("Lauf "+(i+1));detail.append(el("pre",JSON.stringify(sample.transaction,null,2)));
      line.append(detail,kind,del);records.append(line);
    }
    const blind=g.samples.filter(x=>x.holdout).length;
    submit.disabled=!pure.checked||blind<2||g.samples.length-blind<2;
  }
  choose.onchange=()=>{pure.checked=false;refresh()};
  pure.onchange=refresh;
  submit.onclick=async()=>{
    if(submit.disabled)return;
    const recordings={...group(),pure:true,pin};
    panel.inert=true;result.replaceChildren(el("p","OpenAI leitet die Funktion ab. Rust prüft die Ergebnisse und spielt alle Transaktionen erneut ab …"));
    try{
      const answer=await execute("specialize",{...payload,mode:"static",pin,recordings}),r=answer.report;
      result.replaceChildren(el("p",r.model+" · "+r.calls+" Anfragen · "+r.status),downloadButton("Prüfprotokoll ↓","evidence.json",r));
      if(r.status==="matched_transactions"){
        const bytes=answer.binary||Uint8Array.from(atob(answer.archive),c=>c.charCodeAt(0));
        const get=el("button","Kandidat und Shopware Plugin laden ↓");
        get.onclick=()=>{const a=el("a");a.href=URL.createObjectURL(new Blob([bytes],{type:"application/zip"}));a.download="candidate.zip";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000)};
        result.append(el("p",r.replayed+" Durchläufe mit identischen Ergebnissen, Zuständen und Effekten. Der Kandidat gilt für die getesteten Daten und bleibt getrennt vom Ausgangspaket."),get);
      }
    }catch(error){result.textContent=error.message}
    finally{panel.inert=false}
  };
  area.append(el("p","Erfasse nach einem erfolgreichen Durchlauf die Antwort eines reinen Rechendienstes. Nutze mindestens zwei unterschiedliche Lernfälle und zwei Blindtests. Klicke auf Lernfall, um die Gruppe zu wechseln. Die Prüfung umfasst alle Schritte."),choose,records,el("p","Nur synthetische Daten verwenden. OpenAI erhält die Struktur, Zahlen und maskierte Texte der ausgewählten Lernfälle. Blindtests bleiben im Lab. Maximal drei Anfragen. Keine Zahlungen, Schreibvorgänge oder externen Dienste mit wechselndem Zustand."),approval,submit,result);
  area.hidden=true;panel.append(area);
  return (frame,out)=>{
    for(const {call} of frame.answers||[]){
      if(!/^(function:|method:|static:|js:function:|js:method:)/.test(call.symbol))continue;
      const owner=call.owner,symbol=call.symbol;
      if(frame.answers.filter(a=>a.call.owner===owner&&a.call.symbol===symbol).length!==1)continue;
      const capture=el("button",symbol+" als Testfall erfassen");
      capture.onclick=()=>{
        const key=JSON.stringify([owner,symbol]);
        if(!groups.has(key)){
          groups.set(key,{owner,symbol,samples:[]});
          const o=el("option",owner+" · "+symbol);o.value=key;choose.append(o);
        }
        const g=groups.get(key);
        if(g.samples.length>=32)return;
        g.samples.push({transaction:JSON.parse(JSON.stringify(frame)),holdout:false});
        choose.value=key;pure.checked=false;area.hidden=false;area.open=true;capture.disabled=true;refresh();area.scrollIntoView?.({block:"center"});
      };
      out.append(capture);
    }
  };
}

function applicationTest(data,payload,workspace,restore){
  const app=data.application, topics=Object.keys(app.bindings);
  const preset=payload.demo==="all",panel=el("section",undefined,"panel transaction");
  const heading=el("div",undefined,"panelTop");
  heading.append(el("h3",preset?"Eine Bestellung durch vier Erweiterungen":"Gemeinsame Rust Laufzeit"),el("span","UCIR / 1","chip"));
  const summary=el("p",app.exports+" aufrufbare Funktionen · "+app.events+" Ereignisse · "+app.services+" interne Aufrufstellen · "+(app.providers||0)+" Dienstverbindungen · "+app.unresolved+" offene Bindungen");
  panel.append(heading,summary);
  const editor=fold("Transaktion bearbeiten",!preset),input=el("textarea");
  input.setAttribute("aria-label","Transaktion als JSON");input.rows=12;
  const selectEvent=el("select");selectEvent.setAttribute("aria-label","Ereignis oder Methode");
  const out=el("div",undefined,"outcome"),start=el("button",preset?"Bestellung simulieren →":"Transaktion ausführen →","primary");
  const transaction=steps=>({tenant:app.tenant,steps});
  const methods=data.rows.flatMap(row=>row.methods.filter(m=>m.runnable).map(m=>({row,m})));
  const choices=[];
  function choice(title,steps){
    const option=el("option",title);option.value=String(choices.length);choices.push(steps);selectEvent.append(option);
  }
  for(const name of topics){
    const rows=app.bindings[name],root={};
    for(const handler of rows){
      for(const path of handler.inputs){
        if(path==="@observer")Object.assign(root,{quote:{},order:{}});
        else if(path.startsWith("/"))root[path.slice(1).split("/")[0]]={};
      }
    }
    choice(name+" · "+rows.map(r=>r.owner).join(", "),[{event:name,payload:root}]);
  }
  for(const {row,m} of methods)choice(row.id+" · "+m.name,[{owner:row.id,entry:m.id,args:Object.fromEntries(m.params.map(k=>[k,null]))}]);
  if(!choices.length){panel.append(el("p","Die Pakete enthalten keine öffentlich aufrufbaren Programme."));return panel}
  const actions=el("div",undefined,"transactionActions");
  function resetFrame(frame){
    input.value=JSON.stringify(frame,null,2);out.replaceChildren();grid.replaceChildren();
  }
  selectEvent.onchange=()=>{resetFrame(transaction(choices[Number(selectEvent.value)||0]));editor.open=true};
  const grid=el("div",undefined,"journey");
  resetFrame(transaction(choices[0]));
  const amount=el("input"),delivery=el("input"),outage=el("input");
  amount.type="number";amount.step="0.01";amount.min="0";amount.value="30";
  delivery.type="date";outage.type="checkbox";
  function day(delta){return new Date(Date.now()+delta*86400000).toISOString().slice(0,10)}
  function demoInput(){
    const order={id:"order-1"};
    resetFrame({tenant:app.tenant,today:day(0),now:day(0)+"T10:00:00+00:00",steps:[
      {event:"ui.SwagCompleteApp.E0"},
      {event:"cart.fees",payload:{cart:{subtotal:Number(amount.value)}}},
      {event:"checkout.order.before",payload:{quote:{acme_delivery_date:delivery.value},order}},
      {event:"checkout.order.placed",payload:{order,context:{}}}
    ]});
  }
  if(preset){
    const controls=el("div",undefined,"transactionInputs");
    delivery.value=day(4);
    for(const [field,label] of [[amount,"Warenwert in Euro"],[delivery,"Lieferdatum"],[outage,"ERP Ausfall simulieren"]]){
      const group=el("label",label);group.append(field);controls.append(group);field.oninput=demoInput;
    }
    const resetDemo=el("button","Beispiel einsetzen");resetDemo.onclick=demoInput;
    actions.append(resetDemo);
    panel.append(controls,grid,el("p","Die Laufzeit verwendet Testantworten für die Datenbank und das ERP. Es wird keine Bestellung versendet."));
    demoInput();
  }
  if(restore){resetFrame(restore);editor.open=true}
  workspace.stage=(owner,values)=>{
    const tx=JSON.parse(input.value);
    tx.config={...tx.config,[owner]:{...tx.config?.[owner],...values}};
    delete tx.answers;resetFrame(tx);editor.open=true;
  };
  const routes=fold("Ereignisse und Dienste verbinden"),wiring=el("textarea"),rebuild=el("button","Verbindungen kompilieren"),feedback=el("p");
  wiring.rows=8;wiring.setAttribute("aria-label","Verbindungen als JSON");wiring.value=JSON.stringify(payload.routes||[],null,2);
  const event=el("button","Eigene Ereignisbindung einfügen");
  event.onclick=()=>{
    try{
      const current=choices[Number(selectEvent.value)||0][0];
      const candidate=methods.find(({row,m})=>current.owner===row.id&&current.entry===m.id);
      if(!candidate)throw Error();
      const {row,m}=candidate,items=JSON.parse(wiring.value);
      items.push({owner:row.id,event:"custom."+m.id,name:m.name,inputs:m.params.map(k=>"/"+k)});
      wiring.value=JSON.stringify(items,null,2);feedback.textContent="";
    }catch{feedback.textContent="Bitte im Transaktionseditor eine Methode auswählen und die JSON Liste prüfen."}
  };
  rebuild.onclick=async()=>{
    if(busy)return;
    busy=true;update();panel.inert=true;feedback.textContent="Die Pakete werden neu verbunden …";
    try{
      const links=JSON.parse(wiring.value),tx=JSON.parse(input.value);
      if(!Array.isArray(links))throw Error("Bitte eine Liste von Verbindungen angeben.");
      delete tx.answers;
      const next={...payload,mode:"static",routes:links};
      const release=await execute("compile",next);
      reset();render(release,next,tx);
    }catch(e){feedback.textContent=e.message}
    finally{panel.inert=false;busy=false;update()}
  };
  routes.append(el("p","Im Transaktionseditor eine Methode auswählen und als Ereignis binden. Bei einer offenen Dienstanfrage kannst du direkt eine Methode aus einem anderen Paket zuordnen. Die neue Version wird ohne OpenAI kompiliert. Bisherige Testantworten werden gelöscht."),event,wiring,rebuild,feedback);
  if(payload.routes?.length)routes.append(downloadButton("Verbindungen speichern ↓","routes.json",payload.routes));
  function offerProvider(call){
    const options=methods.filter(({row})=>row.id!==call.owner);
    if(!options.length||call.symbol==="receiver.field")return;
    const provider=el("select"),bind=el("button","Als Dienst zuordnen"),message=el("p");
    provider.setAttribute("aria-label","Anbieter aus anderem Paket");
    for(const [i,{row,m}] of options.entries()){
      const option=el("option",row.id+" · "+m.name+"("+m.params.join(", ")+")");
      option.value=String(i);provider.append(option);
    }
    bind.onclick=()=>{
      try{
        const {row,m}=options[Number(provider.value)||0],items=JSON.parse(wiring.value);
        items.push({owner:call.owner,import:call.symbol,provider:row.id,name:m.name,inputs:m.params.map((_,i)=>"/"+i)});
        wiring.value=JSON.stringify(items,null,2);routes.open=true;
        feedback.textContent="Prüfe die Parameterzuordnung. /0 bezeichnet das erste Argument, bei Methoden das Objekt. Die Bindung gilt für alle offenen Aufrufe dieses Namens im Quellpaket.";
        routes.scrollIntoView?.({block:"center"});
      }catch{message.textContent="Bitte die JSON Liste der Verbindungen prüfen."}
    };
    out.append(el("p","Alternativ kann ein anderes Paket diesen Dienst bereitstellen."),provider,bind,message);
  }
  editor.append(selectEvent,input,el("p","Mehrere Schritte teilen den Objektzustand. Die Datei catalog.json enthält die verfügbaren Funktionen und ihre Parameter."));
  input.oninput=()=>{out.replaceChildren();grid.replaceChildren()};
  if(canLearn){
    const explore=el("button","Mit OpenAI Test entwerfen"),note=el("p");
    const survey=fold("Eigenen Test mit OpenAI entwickeln");
    survey.append(el("p","Sendet gefilterte Namen von Ereignissen, Methoden und Parametern an OpenAI. Maximal drei Anfragen. Die Eingaben aus dem Editor bleiben lokal im Lab."),explore,note);
    panel.append(survey);
    explore.onclick=async()=>{
      panel.inert=true;note.textContent="OpenAI entwirft Testdaten. Rust prüft den Ablauf …";
      try{
        const result=await execute("explore",{...payload,mode:"static",pin:app.pin});
        if(!result.transaction){note.textContent="Kein geeigneter Test gefunden.";return}
        resetFrame(result.transaction);editor.open=true;
        note.textContent=result.calls+" Anfragen · "+result.attempts.map(t=>t.status).join(" → ")+". Die Testdaten sind synthetisch. Die Ausführung beweist keine Gleichwertigkeit.";
      }catch(e){note.textContent=e.message}
      finally{panel.inert=false}
    };
  }
  const capture=canLearn?recordingsPanel(payload,app.pin,panel):null;
  actions.prepend(start);
  panel.append(actions,editor,routes,out);
  let frame;
  function showTrace(reply){
    grid.replaceChildren();
    for(const [i,t] of (reply.trace||[]).entries()){
      const card=el("div",undefined,"leg"), r=data.rows.find(x=>x.id===t.owner), method=r?.methods.find(m=>m.id===t.entry);
      card.append(el("small",String(i+1).padStart(2,"0")+" / "+(r?.platform||"UCIR")),
        el("strong",t.owner),el("span",method?.name.split("::").at(-1)||t.entry));
      grid.append(card);
    }
    if(!preset)out.append(grid);
  }
  async function play(){
    panel.inert=true;
    start.disabled=true;out.replaceChildren(el("p","Rust führt die Transaktion aus …"));
    try{
      let reply;
      for(let attempt=0;attempt<5;attempt++){
        reply=await execute("dispatch",{...payload,mode:"static",pin:app.pin,transaction:frame});
        if(!preset||reply.status!=="import"||reply.call.owner!=="SwagExamplePlugin"||attempt===4)break;
        const call=reply.call;
        if(call.symbol==="method:search")frame.answers.push({call,result:[{id:"bundle-1"}]});
        else if(call.symbol==="method:request")frame.answers.push(outage.checked?
            {call,error:{type:"RuntimeException",message:"ERP offline",parents:["Exception"]}}:{call,result:{status:202}});
        else break;
      }
      out.replaceChildren();showTrace(reply);
      if(reply.status==="import"){
        const replyInput=el("textarea"),resume=el("button","Antwort einsetzen und fortsetzen →"),error=el("p","","warning");
        replyInput.rows=2;replyInput.value="null";replyInput.setAttribute("aria-label","Antwort für die Transaktion");
        out.append(el("p","Die Erweiterung benötigt eine Antwort vom Host. Testwert als JSON eingeben."),el("pre",JSON.stringify(reply.call,null,2)),replyInput,resume,error);
        offerProvider(reply.call);
        resume.onclick=()=>{try{frame.answers.push({call:reply.call,result:JSON.parse(replyInput.value)});return play()}catch{error.textContent="Antwort prüfen."}};
      }else if(reply.status==="committed"){
        out.append(el("strong","Abgeschlossen · "+reply.calls+" Aufrufe · "+reply.effects.length+" vorgeschlagene Änderungen","done"));
        for(const e of reply.effects){
          const d=e.data;
          const text=e.kind==="cart.fee"?d.label+" · "+(d.cents/100).toLocaleString("de-DE",{style:"currency",currency:"EUR"})+" netto":
            d.key?d.key+" → "+JSON.stringify(d.value):JSON.stringify(d);
          out.append(el("p",e.owner+" · "+text,"change"));
        }
        if(preset&&frame.steps.some(s=>s.event==="cart.fees")&&!reply.effects.some(e=>e.kind==="cart.fee"))out.append(el("p","Keine Bearbeitungsgebühr."));
        if(!preset)capture?.(frame,out);
        if(Object.keys(reply.state).length){
          const keep=el("button","Mit diesem Zustand weiterarbeiten");
          keep.onclick=()=>{const next=JSON.parse(input.value);next.state=reply.state;delete next.answers;resetFrame(next);editor.open=true};
          out.append(keep);
        }
      }else out.append(el("p","Abgebrochen. Keine Änderung freigegeben. "+(reply.error?.message||reply.reason||reply.status),"warning"));
      const details=fold("Ausführungsprotokoll");
      details.append(el("pre",JSON.stringify({request:frame,result:reply},null,2)));
      out.append(details,downloadButton("Transaktion speichern ↓","transaction.json",frame));
    }catch(e){out.replaceChildren(el("p",e.message,"warning"))}
    finally{panel.inert=false;start.disabled=false}
  }
  start.onclick=()=>{
    try{frame=JSON.parse(input.value);frame.answers??=[];return play()}
    catch{out.replaceChildren(el("p","Die Transaktion braucht gültiges JSON.","warning"))}
  };
  return panel;
}

function render(data,payload,restore){
  const workspace={};
  let buf=data.binary||Uint8Array.from(atob(data.archive),c=>c.charCodeAt(0));
  resultURL=URL.createObjectURL(new Blob([buf],{type:"application/zip"}));$("download").href=resultURL;
  const rows=data.rows,sum=k=>rows.reduce((s,r)=>s+r[k],0);
  $("summary").replaceChildren();
  for(let [n,label] of [[sum("files"),"Quelldateien"],[sum("count"),"Funktionen"],[rows.reduce((n,r)=>n+r.linkage.closed,0),"Ohne externe Aufrufe"],[rows.reduce((n,r)=>n+r.linkage.interactive,0),"Mit externen Aufrufen"]]){
    const stat=el("div");stat.append(el("strong",n),el("span",label));$("summary").append(stat);
  }
  const info=["Release "+data.sha.slice(0,12),Math.ceil(data.bytes/1000)+" KB",data.ai?data.ai.calls+" API Aufrufe · "+data.ai.model:"Ohne OpenAI"];
  if(data.bundle)info.push("Gemeinsames Plugin "+data.bundle);
  $("meta").textContent=info.join(" · ");
  if(data.failed.length)$("reports").append(el("p","Fehlgeschlagene Teile: "+data.failed.join(", "),"warning"));
  if(data.application)$("reports").append(applicationTest(data,payload,workspace,restore));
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
      const coverage=el("div",undefined,"coverage");
      const labels=el("div",undefined,"pills");
      for(const [amount,label,kind] of [[l.closed,"lokal","free"],[l.interactive,"mit Diensten","linked"],[l.native,"nativ","native"]]){
        const block=el("progress",undefined,kind);
        block.max=r.count||1;block.value=amount;
        const pill=el("span",undefined,"chip");pill.append(block,el("span",amount+" "+label));labels.append(pill);
      }
      coverage.append(labels,el("p",l.stateful+" Methoden mit Zustandsänderung · "+r.calls+" Dienstbindungen · "+r.values+" Wertfunktionen · "+r.hybrid+" hybride Abläufe"));
      if(r.count)box.append(coverage);
      box.append(el("p",l.sites+" Aufrufstellen · "+l.internalCalls+" direkte Verknüpfungen · "+l.constants+" aufgelöste Konstanten · "+l.hostSymbols+" externe Symbole"));
    }
    const test=playground(r,payload);if(test)box.append(test);
    const ui=interfacePreview(r,payload,workspace);if(ui)box.append(ui);
    if(canLearn)box.append(behavior(r,payload));
    if(r.methods.length){
      const methods=fold("Methoden und Ausführung · "+r.methods.length+" von "+r.count);
      const filter=el("input"),results=el("div"),more=el("button","Weitere Methoden anzeigen");
      filter.type="search";filter.placeholder="Methode, Dienst oder Ausführungsmodus suchen";
      filter.setAttribute("aria-label","Methoden durchsuchen");
      let limit=100;
      const display=()=>{
        const q=filter.value.trim().toLowerCase();
        const matches=r.methods.filter(m=>[m.name,m.id,m.mode,m.kind,m.reason,...m.sites,...m.needs].join(" ").toLowerCase().includes(q));
        results.replaceChildren();
        for(let m of matches.slice(0,limit)){
          const line=el("div",undefined,"method");line.append(el("div",m.id+"  "+m.name),el("span",m.language+" / "+m.kind+" / "+m.mode));results.append(line);
          if(m.reason)results.append(el("p","Native Ausführung erforderlich · "+m.reason,"calls"));
          if(m.links?.length)results.append(el("p","Intern → "+m.links.join(", ")));
          if(m.sites?.length)results.append(el("p",m.sites.join(" · "),"calls"));
        }
        more.hidden=matches.length<=limit;
        if(!matches.length)results.append(el("p","Keine Treffer"));
      };
      filter.oninput=()=>{limit=100;display()};more.onclick=()=>{limit+=100;display()};
      methods.append(filter,results,more);
      display();box.append(methods);
    }
    if(r.diagnostics?.length){
      const issues=fold("Parsermeldungen · "+r.diagnostics.length,true);
      for(const d of r.diagnostics)issues.append(el("p",d.area+" · "+d.file+" · "+d.message,"warning"));
      box.append(issues);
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
  if(ready&&typeof location!=="undefined"&&location.search==="?demo=all"&&!files.length&&!demo){
    document.querySelector('input[name=mode][value=static]').checked=true;
    demo="all";update();return compile.onclick();
  }
  update();
}).catch(e=>report(e.message,true));
