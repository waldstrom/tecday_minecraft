/* The friendly shell changes presentation; the shared controls remain the source
 * of truth for both modes, so switching never resets a carefully tuned world. */
(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const all = selector => [...document.querySelectorAll(selector)];
  const field = id => Number($(id).value);
  const scrollBehavior = () => matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
  let step = 0, mode = "basic", searchController, searchSequence = 0;
  let tlmState = {status:"checking",available:false,progress:0,message:"Landschaft wird geprüft"};
  let cache, supplyWorker, countdown, seconds = 10, previousFocus, dialogHint = "";
  const panels = all("[data-panel]");
  const sliderSpecs = [
    ["forest","forest-density","🌳","Ein Wald zum Verstecken",.25,6,.25,"Ein paar Bäume","Wald-Wunderland"],
    ["understory","understory-density","🍄","Blumen, Farne und Pilze",0,6,.25,"Ganz aufgeräumt","Blütenzauber"],
    ["water","water-density","🐠","Geheimnisse unter Wasser",0,6,.25,"Plitsch, platsch","Tauch-Abenteuer"],
    ["caves","cave-density","💎","Höhlen zum Entdecken",0,6,.25,"Keine Höhlen","Tiefes Geheimnis"],
    ["buildings","building-detail","🏡","Gemütliche Häuschen",0,4,1,"Ganz einfach","Richtig heimelig"],
    ["bridges","bridge-detail","🌉","Brücken mit Funkelfaktor",0,4,1,"Schlicht","Lichterzauber"]
  ];
  const descriptive = (value, maximum) => value === 0 ? "Ausgeschaltet" : value <= 1 ? "Eine kleine Prise" : value < maximum / 2 ? "Noch ein bisschen mehr" : value < maximum ? "Ordentlich Abenteuer" : "Das volle Wunderpaket";
  function sayError(message) {$("wizard-error").textContent=message;$("wizard-error").hidden=!message;}
  function controlChanged() {controls();frame();sync();}
  function makeSliders() {
    for (const [key,target,icon,title,min,max,increment,low,high] of sliderSpecs) {
      const card=document.createElement("div");card.className="slider-card";
      const picture=document.createElement("span");picture.className="slider-icon";picture.setAttribute("aria-hidden","true");picture.textContent=icon;
      const body=document.createElement("div"),label=document.createElement("label"),output=document.createElement("output"),input=document.createElement("input"),captions=document.createElement("div");
      input.type="range";input.id="basic-"+key;input.min=min;input.max=max;input.step=increment;input.value=$(target).value;
      label.htmlFor=input.id;label.textContent=title;output.id=input.id+"-value";output.htmlFor=input.id;
      captions.className="range-captions";
      for(const text of [low,high]){const span=document.createElement("span");span.textContent=text;captions.append(span);}
      input.addEventListener("input",()=>{
        $(target).value=input.value;
        if(["forest","understory","water","caves","buildings"].includes(key)) $("detail-mode").value="adventure";
        if(key==="buildings" && Number(input.value)>0) $("facade-details").checked=true;
        controlChanged();
      });
      body.append(label,output,input,captions);card.append(picture,body);$("basic-sliders").append(card);
    }
  }
  // Keep the original game fields, labels and validation. Move them to their
  // own step instead of duplicating or shadowing their values.
  function groupGameFields() {
    for(const id of ["game-mode","creature-mode"]){const group=$(id).closest(".field-grid");if(group)$("expert-play").append(group);}
    const hint=$("expert-world").querySelector(".generator-game-hint");if(hint)$("expert-play").append(hint);
    const edition=$("edition"),label=document.querySelector('label[for="edition"]');
    if(label)$("expert-play").append(label);$("expert-play").append(edition);
    const rtx=$("rtx-export").closest("label");if(rtx)$("expert-play").append(rtx);
    all("#expert-world .domain-options").forEach(item=>item.open=false);
  }
  function sync() {
    for(const [key,target,,,min,max] of sliderSpecs){
      const proxy=$("basic-"+key),value=field(target);proxy.value=value;
      $(proxy.id+"-value").textContent=descriptive(value,max);
      proxy.setAttribute("aria-valuetext",descriptive(value,max));
    }
    const width=field("width")*field("resolution"),height=field("height")*field("resolution");
    $("basic-area").textContent=`Dein ${width===height?"Quadrat":"Ausschnitt"} ist ${width} × ${height} Meter groß. Ein Block ist ${field("resolution").toLocaleString("de-DE")} Meter breit.`;
    all("[data-size]").forEach(button=>button.setAttribute("aria-pressed",String(width===height && width===Number(button.dataset.size))));
    const creatureMode=$("creature-mode").value,gameMode=$("game-mode").value;
    const peaceful=creatureMode==="peaceful"&&gameMode==="creative",wild=creatureMode==="mixed"&&gameMode==="survival";
    all("[data-play]").forEach(button=>button.setAttribute("aria-pressed",String(button.dataset.play==="peaceful"?peaceful:wild)));
    $("play-custom").hidden=peaceful||wild||mode==="advanced";
    $("basic-creatures").value=Math.min(8,field("creature-density"));
    $("basic-creatures-value").textContent=field("creature-density")===0?"Ganz still":field("creature-density")<=2?"Ein paar":field("creature-density")<=5?"Eine bunte Bande":"Tierisch was los";
    $("basic-creatures").setAttribute("aria-valuetext",$("basic-creatures-value").textContent);
    $("basic-edition").value=$("edition").value;
    $("review-name").textContent=$("name").value.trim()||"Deine Schweizer Welt";
    $("review-place").textContent=$("place-name").textContent;
    $("review-size").textContent=`${width} × ${height} Meter`;
    $("review-play").textContent=peaceful?"Friedlich und kreativ":wild?"Mit Tieren und Monstern":`${gameMode==="creative"?"Kreativ":"Überleben"} · eigene Einstellungen`;
    $("review-edition").textContent={both:"Bedrock & Java",bedrock:"Bedrock / Education",java:"Java Edition"}[$("edition").value];
    $("review-tlm").textContent=tlmState.available?"🎒 Landschaftsdetails sind im Rucksack. Alles bereit!":tlmState.status==="downloading"||tlmState.status==="extracting"?"🎒 Die Landschaft wird noch gepackt. Wenn du jetzt baust, werden erst beim nächsten Bau alle Details dabei sein.":"🎒 Du kannst schon losbauen. Ohne Landschaftspaket hat deine Welt weniger Details.";
  }
  function showStep(next, focus=true) {
    step=Math.max(0,Math.min(3,next));
    panels.forEach((panel,index)=>panel.hidden=index!==step);
    all("[data-step]").forEach(button=>{
      const index=Number(button.dataset.step);
      if(index===step)button.setAttribute("aria-current","step");else button.removeAttribute("aria-current");
      button.classList.toggle("completed",index<step);
    });
    $("wizard-back").disabled=step===0||!!active;
    $("wizard-next").hidden=step===3;$("generate").hidden=step!==3;
    $("step-counter").textContent=`${step+1} von 4`;
    $("wizard-next").textContent=["Weiter zur Wunschwelt →","Weiter zum Spielspaß →","Alles einpacken →"][step]||"Weiter →";
    sync();
    if(focus){panels[step].querySelector("h2").focus({preventScroll:true});panels[step].scrollIntoView({behavior:scrollBehavior(),block:"start"});}
  }
  function setMode(value) {
    mode=value;document.body.dataset.mode=mode;
    $("mode-basic").setAttribute("aria-pressed",String(mode==="basic"));$("mode-advanced").setAttribute("aria-pressed",String(mode==="advanced"));
    $("mode-note").textContent=mode==="basic"?"Vier kleine Schritte. Deine Einstellungen bleiben beim Wechsel erhalten.":"Willkommen an der Werkbank! Klappe genau die Details auf, die du brauchst.";
    sync();renderSupplyMessages();
  }
  function revealInvalid(input) {
    if(input.closest(".advanced-only"))setMode("advanced");
    const panel=input.closest("[data-panel]");if(panel)showStep(Number(panel.dataset.panel),false);
    let parent=input.parentElement;while(parent){if(parent.tagName==="DETAILS")parent.open=true;parent=parent.parentElement;}
    sayError("Hier fehlt noch eine Kleinigkeit. Bitte prüfe das markierte Feld.");
    input.focus();
  }
  function validateStep() {
    for(const input of panels[step].querySelectorAll("input,select")) if(input.willValidate&&!input.checkValidity()){revealInvalid(input);input.reportValidity();return false;}
    if(step===0 && !$("name").value.trim()){sayError("Deine Welt möchte noch einen Namen bekommen.");$("name").focus();return false;}
    sayError("");return true;
  }
  makeSliders();groupGameFields();
  // Initial classroom defaults only. A mode switch never changes these values.
  $("creature-mode").value="peaceful";$("game-mode").value="creative";
  $("mode-basic").onclick=()=>setMode("basic");$("mode-advanced").onclick=()=>setMode("advanced");
  $("wizard-next").onclick=()=>{if(validateStep())showStep(step+1);};$("wizard-back").onclick=()=>showStep(step-1);
  all("[data-step]").forEach(button=>button.onclick=()=>{const next=Number(button.dataset.step);if(next<step||validateStep())showStep(next);});
  all("[data-size]").forEach(button=>button.onclick=()=>{$("resolution").value="1";$("width").value=$("height").value=button.dataset.size;mapSpan=Math.max(1024,Number(button.dataset.size)*2.5);map();sync();});
  all("[data-play]").forEach(button=>button.onclick=()=>{$("creature-mode").value=button.dataset.play;$("game-mode").value=button.dataset.play==="peaceful"?"creative":"survival";controlChanged();});
  $("basic-creatures").oninput=()=>{$("creature-density").value=$("basic-creatures").value;if($("creature-mode").value==="default")$("creature-mode").value="peaceful";controlChanged();};
  $("basic-edition").oninput=$("basic-edition").onchange=()=>{$("edition").value=$("basic-edition").value;controlChanged();};
  $("project").addEventListener("input",sync);$("project").addEventListener("change",sync);
  $("project").addEventListener("invalid",event=>revealInvalid(event.target),true);
  $("project").addEventListener("submit",event=>{
    if(step!==3){event.preventDefault();event.stopImmediatePropagation();if(validateStep())showStep(step+1);return;}
    if(!$("project").checkValidity()){event.preventDefault();event.stopImmediatePropagation();return;}
    $("ausgabe").hidden=false;sayError("");
  },true);
  $("map").addEventListener("keydown",event=>{
    if(active)return;const delta=mapSpan/12;
    const moves={ArrowLeft:[-delta,0],ArrowRight:[delta,0],ArrowUp:[0,delta],ArrowDown:[0,-delta]};
    if(!moves[event.key])return;event.preventDefault();const [dx,dy]=moves[event.key];$("east").value=Math.round(field("east")+dx);$("north").value=Math.round(field("north")+dy);map();
  });
  $("map").addEventListener("click",()=>{$("place-name").textContent="Dein Platz auf der Karte";sync();});
  async function search() {
    const query=$("place-query").value.trim();if(query.length<2){$("place-status").textContent="Verrate uns mindestens zwei Buchstaben deines Ortes.";return;}
    searchController?.abort();searchController=new AbortController();const sequence=++searchSequence;
    $("place-search").disabled=true;$("place-status").textContent="Wir suchen deinen Lieblingsort …";$("place-results").hidden=true;
    const timeout=setTimeout(()=>searchController.abort(),15000);
    try{
      const params=new URLSearchParams({searchText:query,type:"locations",sr:"2056",limit:"8",origins:"gg25,gazetteer,address"});
      const response=await fetch("https://api3.geo.admin.ch/rest/services/api/SearchServer?"+params,{signal:searchController.signal,credentials:"omit"});
      if(!response.ok)throw Error("Ortssuche gerade nicht erreichbar");const data=await response.json();if(sequence!==searchSequence)return;
      $("place-results").replaceChildren();let count=0;
      for(const result of data.results||[]){
        const attrs=result.attrs||{},x=Number(attrs.x),y=Number(attrs.y);
        const east=x>2000000?x:y,north=x>2000000?y:x;
        if(!Number.isFinite(east)||!Number.isFinite(north)||east<2300000||east>3000000||north<900000||north>1500000)continue;
        const item=document.createElement("li"),button=document.createElement("button");button.type="button";
        const parsed=new DOMParser().parseFromString(String(attrs.label||query),"text/html");
        const label=parsed.body.textContent||query;button.textContent="📍 "+label;
        button.onclick=()=>{$("east").value=Math.round(east);$("north").value=Math.round(north);$("place-name").textContent=label;$("place-query").value=label;$("place-results").hidden=true;$("place-status").textContent="Gefunden! Du kannst die Mitte mit einem Klick in die Karte verschieben.";mapSpan=Math.max(1200,field("width")*field("resolution")*2.5);map();sync();$("map").focus();};
        item.append(button);$("place-results").append(item);count++;
      }
      $("place-results").hidden=!count;$("place-status").textContent=count?"Welcher Ort ist deiner? Tippe ihn an.":"Diesen Ort haben wir noch nicht gefunden. Versuch einen Nachbarort oder wähle ihn in der Karte.";
    }catch(error){if(sequence===searchSequence)$("place-status").textContent="Die Ortssuche macht gerade eine Pause. Versuche es noch einmal oder wähle einen Punkt auf der Karte.";}
    finally{clearTimeout(timeout);if(sequence===searchSequence)$("place-search").disabled=false;}
  }
  $("place-search").onclick=search;$("place-query").addEventListener("keydown",event=>{if(event.key==="Enter"){event.preventDefault();event.stopPropagation();search();}if(event.key==="Escape")$("place-results").hidden=true;});
  $("place-query").addEventListener("input",()=>{searchSequence++;searchController?.abort();$("place-search").disabled=false;$("place-results").hidden=true;});
  function jobUI() {
    const busy=!!active,status=$("status").textContent;
    $("stop").hidden=!busy;
    for(const button of all("[data-step],.mode-switch button"))button.disabled=busy;
    $("wizard-next").disabled=busy;$("wizard-back").disabled=busy||step===0;
    if(status!=="Bereit")$("ausgabe").hidden=false;
    const done=status==="Fertig",failed=status==="Fehler";
    $("output-title").textContent=done?"Juhu! Deine Welt ist fertig":failed?"Das Bau-Team braucht kurz Hilfe":status==="Abgebrochen"?"Die Baustelle macht Pause":"Dein Bau-Team legt los";
    $("friendly-progress").textContent=done?"Such dir unten deine Minecraft-Ausgabe aus und nimm deine Welt mit.":failed?"Beim Bauen ist etwas schiefgelaufen. Du kannst es erneut versuchen. Die genaue Meldung findest du im Geo-Meister-Modus.":status==="Abgebrochen"?"Deine Einstellungen sind noch da. Du kannst jederzeit neu anfangen.":field("progress")<40?"Wir sammeln alles für deine Welt zusammen.":field("progress")<85?"Berge, Häuser und Bäume bekommen ihren Platz.":"Jetzt packen wir deine Welt zum Mitnehmen ein.";
    document.querySelector(".import-help").hidden=!done;
    all(".downloads a").forEach(link=>{
      const name=link.download||"";link.classList.toggle("secondary-file",!(/\.(mcworld|zip)$/.test(name)));
      if(name.endsWith(".mcworld"))link.textContent=name.includes("rtx")?"✧ RTX-Welt mitnehmen":"🎒 Bedrock / Education mitnehmen";
      else if(name.endsWith(".zip"))link.textContent="📦 Java-Welt mitnehmen";
    });
  }
  new MutationObserver(jobUI).observe($("status"),{childList:true,characterData:true,subtree:true});
  new MutationObserver(jobUI).observe($("percent"),{childList:true,characterData:true,subtree:true});
  function readPreference(){try{return localStorage.getItem("geocraft-tlm-choice")||sessionStorage.getItem("geocraft-tlm-choice");}catch{return null;}}
  function savePreference(value,persistent=false){try{(persistent?localStorage:sessionStorage).setItem("geocraft-tlm-choice",value);if(!persistent)localStorage.removeItem("geocraft-tlm-choice");}catch{}}
  function stopCountdown(){clearInterval(countdown);countdown=null;$("tlm-countdown").textContent="";}
  function closeDialog(){stopCountdown();$("tlm-dialog").close();previousFocus?.focus?.();}
  function supplyMessage(){
    const diagnostic=[tlmState.message,tlmState.error].filter(Boolean).filter((text,index,items)=>items.indexOf(text)===index).join(" ");
    if(mode==="advanced")return diagnostic;
    if(tlmState.status==="unsupported")return "Auf diesem Gerät können wir den großen Landschaftsrucksack gerade nicht packen. Du kannst mit weniger Details weiterbauen oder ein anderes Gerät verwenden.";
    if(tlmState.status==="failed"){
      if(/Platz|Speicher|Quota/i.test(diagnostic))return "Für das Landschaftspaket fehlt gerade Platz auf diesem Gerät. Du kannst mit weniger Details weiterbauen und es später noch einmal versuchen.";
      if(/fetch|HTTP|network|Verbindung|erreichbar/i.test(diagnostic))return "Das Landschaftspaket konnte gerade nicht geladen werden. Prüfe deine Internetverbindung und versuche es später noch einmal. Mit weniger Details kannst du schon weiterbauen.";
      return "Beim Packen des Landschaftsrucksacks hat etwas nicht geklappt. Versuche es noch einmal oder baue zunächst mit weniger Details weiter.";
    }
    return tlmState.message||"";
  }
  function renderSupplyMessages(){
    $("tlm-progress-message").textContent=supplyMessage();
    const problem=["failed","unsupported"].includes(tlmState.status);
    const detail=mode==="advanced"?(tlmState.error||(problem?tlmState.message:"")||""):(problem?supplyMessage():"");
    $("tlm-dialog-message").textContent=[dialogHint,detail].filter(Boolean).join(" ");
  }
  function showDialog(automatic=true){
    previousFocus=document.activeElement;dialogHint="";renderSupplyMessages();
    $("tlm-now").disabled=tlmState.status==="unsupported";$("tlm-dialog").showModal();
    seconds=10;stopCountdown();
    if(automatic&&!$("tlm-now").disabled){
      $("tlm-countdown").textContent="· in 10 s";
      countdown=setInterval(()=>{if(document.hidden)return;seconds--;$("tlm-countdown").textContent=`· in ${seconds} s`;if(seconds<=0)startDownload();},1000);
    }
  }
  function updateSupply(state){
    tlmState={...tlmState,...state};
    const downloading=["checking","queued","downloading","extracting"].includes(state.status);
    $("tlm-chip").textContent=state.available?"Landschaft im Rucksack":state.status==="missing"?"Landschaftspaket fehlt":state.status==="paused"?"Landschaft pausiert":state.status==="unsupported"?"Landschaft später laden":state.status==="failed"?"Landschaft erneut laden":state.status==="extracting"?"Landschaft wird ausgepackt":"Landschaft wird geladen";
    $("tlm-progress-panel").hidden=state.status==="missing"||state.status==="checking";
    $("tlm-progress-title").textContent=state.available?"Der Landschaftsrucksack ist gepackt":state.status==="failed"||state.status==="unsupported"?"Deine Welt kann auch mit weniger Details starten":state.status==="paused"?"Der Landschaftsdownload pausiert":"Die Landschaft kommt in den Rucksack";
    renderSupplyMessages();
    $("tlm-progress").value=state.progress||0;$("tlm-progress").hidden=!downloading;
    $("tlm-cancel").hidden=!supplyWorker||!downloading;
    sync();
  }
  function startDownload(){
    if(supplyWorker){closeDialog();return;}
    savePreference("download");closeDialog();
    try{
      supplyWorker=new Worker("./tlm-worker.js");
      supplyWorker.onmessage=({data})=>{
        if(data.type==="status")updateSupply(data.state);
        if(data.type==="finished"){supplyWorker?.terminate();supplyWorker=null;$("tlm-cancel").hidden=true;}
      };
      supplyWorker.onerror=event=>{updateSupply({status:"failed",available:false,progress:0,message:"Der Download konnte nicht starten. Du kannst mit weniger Details weiterbauen und es später erneut versuchen.",error:event.message});supplyWorker?.terminate();supplyWorker=null;};
      updateSupply({status:"downloading",available:false,progress:0,message:"Wir suchen das aktuelle Landschaftspaket. Du kannst schon deine Welt aussuchen."});
      supplyWorker.postMessage({type:"start"});
    }catch(error){updateSupply({status:"failed",available:false,message:"Der Download konnte nicht starten. Bitte später erneut versuchen.",error:String(error)});supplyWorker=null;}
  }
  $("tlm-now").onclick=startDownload;
  $("tlm-later").onclick=()=>{savePreference("later");closeDialog();updateSupply({...tlmState,status:"missing",message:"Du kannst den Landschaftsrucksack oben jederzeit öffnen."});};
  $("tlm-skip").onclick=()=>{savePreference("skip",true);closeDialog();updateSupply({...tlmState,status:"missing",message:"Du baust vorerst mit weniger Landschaftsdetails."});};
  $("tlm-dialog").addEventListener("cancel",event=>{event.preventDefault();$("tlm-later").click();});
  $("tlm-open").onclick=async()=>{if(supplyWorker||["downloading","extracting","queued"].includes(tlmState.status)){$("tlm-progress-panel").scrollIntoView({behavior:scrollBehavior()});return;}if(tlmState.available){updateSupply(tlmState);$("tlm-progress-panel").scrollIntoView({behavior:scrollBehavior()});return;}showDialog(false);};
  $("tlm-cancel").onclick=()=>supplyWorker?.postMessage({type:"cancel"});
  // A conscious click on either non-default option is handled before its
  // deadline. Keyboard users may pause the countdown while reading choices.
  $("tlm-dialog").addEventListener("keydown",event=>{if(event.key==="Tab"){stopCountdown();dialogHint="Automatik pausiert. Wähle in Ruhe, wie es weitergeht.";renderSupplyMessages();}});
  async function initSupply(){
    try{
      cache=new GeoCraftTLM.Cache();const state=await cache.status();updateSupply(state);
      if(!state.available&&!readPreference()&&["missing","paused","failed"].includes(state.status))showDialog(true);
    }catch(error){updateSupply({status:"unsupported",available:false,message:"Dieser Browser kann das große Landschaftspaket nicht dauerhaft speichern. Du kannst mit weniger Details bauen oder GeoCraft auf dem Desktop verwenden.",error:String(error)});}
  }
  globalThis.GeoCraftWizard={
    async prepareGeneration(project,files){
      if($("source").value==="demo"||files.tlm?.length||readPreference()==="skip")return;
      if(cache&&tlmState.available){const ready=await cache.getFiles();if(ready.length){files.tlm=ready;if(!project.datasets.includes("tlm"))project.datasets.push("tlm");}}
    },
    revealControl(id,message){if($(id))revealInvalid($(id));if(message)sayError(message);},
    jobUI,showStep,setMode
  };
  // A second tab observes the disk and the origin-wide lock; it never starts
  // another timer or competes for the same national archive.
  setInterval(async()=>{
    if(document.hidden||supplyWorker||!cache||tlmState.status!=="downloading")return;
    try{updateSupply(await cache.status());}catch{/* Keep the last useful status until the next check. */}
  },4000);
  controls();showStep(0,false);initSupply();
})();
