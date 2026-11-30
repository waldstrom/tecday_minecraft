"use strict";
const el = id => document.getElementById(id);
const num = id => Number(el(id).value);
const labels = {dem:"swissALTI3D · Gelände", orthophoto:"SWISSIMAGE · Luftbildfarben", buildings:"swissBUILDINGS3D · Gebäude", vegetation:"LFI · Vegetationshöhe", forest_mix:"LFI · Waldmischung", habitat:"Lebensraumkarte Schweiz", surface:"swissSURFACE3D · Oberfläche", bathymetry:"swissBATHY3D · Seeboden"};
const other = {tlm:"swissTLM3D · GeoPackage / FileGDB", landcover:"Bodenbedeckung", roads:"Straßen", railways:"Eisenbahnen", water:"Gewässer", trees:"Bäume", structures:"Bauwerke"};
const semantics = {osm_waterways:"OpenStreetMap · Gewässer und Querungen", wetlands:"Feuchtgebiete", dry_grasslands:"Trockenwiesen und Weiden", public_transport:"ÖV-Haltestellen"};
function checks(parent, items, defaults) {
  for (const [key, text] of Object.entries(items)) {
    const label = document.createElement("label"), input = document.createElement("input");
    input.type = "checkbox"; input.value = key; input.checked = defaults.includes(key);
    label.append(input, text); el(parent).append(label);
  }
}
checks("datasets", labels, ["dem", "orthophoto", "buildings", "vegetation", "forest_mix", "habitat"]);
checks("semantics", semantics, ["osm_waterways"]);
for (const [key,name] of Object.entries({...labels, ...other})) {
  const label = document.createElement("label"), input = document.createElement("input");
  input.type = "file"; input.multiple = true; input.dataset.kind = key; input.id = "files-" + key;
  label.classList.add("file-row"); label.append(name, input); el("inputs").append(label);
  if (key === "tlm" || key === "buildings") {
    const dir = document.createElement("input"), line = document.createElement("label");
    dir.type = "file"; dir.webkitdirectory = true; dir.dataset.kind = key;
    line.append("Oder FileGDB-Ordner auswählen", dir); el("inputs").append(line);
  }
}
function selected(parent) {
  return [...el(parent).querySelectorAll("input:checked")].map(input => input.value);
}
function options() {
  const source = el("source").value;
  const project = {name:el("name").value, demo:source==="demo", datasets:selected("datasets"), semantic_sources:source==="online"?selected("semantics"):[]};
  const numbers = "resolution vertical-scale base-y terrain-depth world-seed forest-density understory-density water-density cave-density building-detail bridge-detail creature-density floor-height max-storeys photo-area-m2".split(" ");
  const flags = "color-roofs photo-sports photo-large-areas facade-details full-depth building-cave-links rtx-export".split(" ");
  const strings = "color-mode material-palette game-mode detail-mode relief-mode creature-mode".split(" ");
  for (const id of [...numbers, ...flags, ...strings]) {
    project[id.replaceAll("-","_")] = numbers.includes(id) ? num(id) : flags.includes(id) ? el(id).checked : el(id).value;
  }
  const edition = el("edition").value;
  project.export_formats = edition === "both" ? ["java","bedrock"] : [edition];
  project.orthophoto_year = el("orthophoto-year").value ? num("orthophoto-year") : null;
  const hx = num("width")*project.resolution/2, hy = num("height")*project.resolution/2;
  project.bbox_lv95 = [num("east")-hx,num("north")-hy,num("east")+hx,num("north")+hy];
  return project;
}
function validateProject(project) {
  const invalid=(message,field)=>{const error=Error(message);error.field=field;throw error;};
  const dimensions = [num("width"), num("height")];
  if (dimensions.some(value => !Number.isInteger(value) || value < 2 || value > 1024)) {
    invalid("Bitte eine Breite und Länge von 2 bis 1024 ganzen Blöcken wählen.", "width");
  }
  const [x0,y0,x1,y1] = project.bbox_lv95;
  if (!project.bbox_lv95.every(Number.isFinite) || x0 < 2300000 || x1 > 3000000 || y0 < 900000 || y1 > 1500000) {
    invalid("Bitte einen Ausschnitt innerhalb der Schweizer LV95-Koordinaten wählen.", "east");
  }
  if (project.base_y - project.terrain_depth < -64) invalid("Untergrund würde unter Minecraft Y=−64 reichen. Basishöhe oder Tiefe anpassen.", "base-y");
  if (el("source").value === "online" && !project.datasets.includes("dem") && !el("files-dem").files.length) {
    invalid("Bitte swissALTI3D auswählen oder ein lokales Höhenmodell zuweisen.", "source");
  }
}
let mapSpan = 1280, displayedMap, refreshTimer;
function frame() {
  const w = num("width")*num("resolution"), h = num("height")*num("resolution");
  el("bounds").style.width = Math.min(100,100*w/mapSpan)+"%";
  el("bounds").style.height = Math.min(100,200*h/mapSpan)+"%";
  el("extent").textContent = `${num("width")} × ${num("height")} Blöcke · ${w} × ${h} m · ${(w*h/1e6).toLocaleString("de-CH",{maximumFractionDigits:3})} km²`;
}
function map() {
  frame();
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(() => {
    const x=num("east"), y=num("north"), span=mapSpan;
    const query = new URLSearchParams({SERVICE:"WMS",REQUEST:"GetMap",VERSION:"1.3.0",LAYERS:"ch.swisstopo.swissimage",STYLES:"",CRS:"EPSG:2056",BBOX:[x-span/2,y-span/4,x+span/2,y+span/4],WIDTH:900,HEIGHT:450,FORMAT:"image/jpeg"});
    const img = el("photo");
    displayedMap = null;
    img.onload = () => {displayedMap={x,y,span};el("map-note").textContent="";};
    img.onerror = () => {el("map-note").textContent="Luftbild derzeit nicht verfügbar. Der Ausschnitt lässt sich über die LV95-Koordinaten festlegen.";};
    img.src = "https://wms.geo.admin.ch/?" + query;
  },150);
}
el("map").onclick = event => {
  if (active || !displayedMap) return;
  const box = el("map").getBoundingClientRect(), {x,y,span} = displayedMap;
  el("east").value=Math.round(x+((event.clientX-box.left)/box.width-.5)*span);
  el("north").value=Math.round(y+(.5-(event.clientY-box.top)/box.height)*span/2);
  map();
};
el("in").onclick=()=>{mapSpan=Math.max(128,mapSpan/2);map();};
el("out").onclick=()=>{mapSpan=Math.min(800000,mapSpan*2);map();};
for (const id of ["east","north"]) el(id).addEventListener("change",map);
for (const id of ["width","height","resolution"]) el(id).addEventListener("input",frame);
function controls(){
  const source=el("source").value;
  el("online").hidden=source!=="online";el("local").hidden=source==="demo";
  if(source==="local") el("local").open=true;
  el("photo-area-field").hidden=!el("photo-large-areas").checked;
  el("creature-density").disabled=el("creature-mode").value==="default";
  el("rtx-export").disabled=el("edition").value==="java";
  if(el("rtx-export").disabled) el("rtx-export").checked=false;
  el("imagery-options").hidden=el("color-mode").value!=="orthophoto";
}
for(const id of ["source","photo-large-areas","creature-mode","edition","color-mode"]) el(id).onchange=controls;
controls();map();

let active, pending=[], previous=[];
function terminal(message){
  const node=el("terminal");
  node.append(document.createTextNode(new Date().toLocaleTimeString("de-CH")+"  "+message+"\n"));
  while(node.childNodes.length>1200) node.firstChild.remove();
  node.scrollTop=node.scrollHeight;
}
function release(files){for(const file of files) URL.revokeObjectURL(file.url);}
function finish(status){
  if(active) active.terminate();
  active=null;release(pending);pending=[];el("status").textContent=status;
  el("configuration").disabled=false;
  el("generate").disabled=false;el("stop").disabled=true;
}
function results(){
  release(previous);previous=pending;pending=[];
  const target=el("results");target.replaceChildren();
  const title=document.createElement("h3");title.textContent="Downloads";
  const links=document.createElement("div");links.className="downloads";target.append(title,links);
  for(const file of previous){
    const a=document.createElement("a");a.href=file.url;a.download=file.name;a.textContent=file.name;
    if(/\.(zip|mcworld)$/.test(file.name)) a.className="primary";
    links.append(a);
    if(file.name==="isometric.png"){const img=new Image();img.alt="Isometrische Vorschau der erzeugten Welt";img.src=file.url;target.append(img);}
  }
}
el("stop").onclick=()=>{terminal("Auftrag abgebrochen.");finish("Abgebrochen");};
let serviceReady;
async function withTimeout(promise, milliseconds, message) {
  let timer;
  try {
    return await Promise.race([promise,new Promise((resolve,reject)=>{
      timer=setTimeout(()=>reject(Error(message)),milliseconds);
    })]);
  } finally {clearTimeout(timer);}
}
function registerRanges(){
  if (!serviceReady) serviceReady = (async()=>{
    if(!navigator.serviceWorker) throw Error("HTTPS ist für nationale LFI-Ausschnitte erforderlich.");
    await withTimeout((async()=>{
      await navigator.serviceWorker.register("./ranges.js");
      await navigator.serviceWorker.ready;
    })(),20000,"LFI-Dienst konnte nicht gestartet werden. Bitte Verbindung und HTTPS prüfen.");
    if(!navigator.serviceWorker.controller) await new Promise((resolve,reject)=>{
      const changed=()=>{if(navigator.serviceWorker.controller){cleanup();resolve();}};
      const cleanup=()=>{clearTimeout(timer);navigator.serviceWorker.removeEventListener("controllerchange",changed);};
      const timer=setTimeout(()=>{cleanup();reject(Error("LFI-Dienst noch nicht aktiv. Bitte Seite neu laden."));},10000);
      navigator.serviceWorker.addEventListener("controllerchange",changed);
      changed();
    });
  })().catch(error=>{serviceReady=null;throw error;});
  return serviceReady;
}
el("project").onsubmit=async event=>{
  event.preventDefault();if(active) return;
  if(!el("project").reportValidity()) return;
  let project;
  try {project=options();validateProject(project);}
  catch(error){el("status").textContent=String(error.message || error);globalThis.GeoCraftWizard?.revealControl(error.field,String(error.message||error));return;}
  const source=el("source").value, files={};
  for(const input of el("inputs").querySelectorAll("input")) if(input.files.length) (files[input.dataset.kind]??=[]).push(...input.files);
  if(source==="local" && !files.dem?.length){el("status").textContent="Bitte ein lokales Höhenmodell wählen.";el("local").open=true;globalThis.GeoCraftWizard?.revealControl("files-dem","Bitte ein lokales Höhenmodell wählen.");el("files-dem").focus();return;}
  el("terminal").replaceChildren();el("percent").textContent="";el("progress").value=0;
  el("generate").disabled=true;el("stop").disabled=false;el("status").textContent="Wird verarbeitet";
  el("configuration").disabled=true;
  let worker;
  try {worker=new Worker("./worker.js");}
  catch(error){terminal(String(error.message || error));finish("Fehler");return;}
  active=worker;
  worker.onerror=event=>{if(active===worker){terminal(event.message);finish("Fehler");}};
  worker.onmessage=({data})=>{
    if(active!==worker) return;
    if(data.message) terminal(data.message);
    if(data.type==="progress"){el("progress").value=data.value;el("percent").textContent=Math.round(data.value)+" %";}
    if(data.type==="file"){
      const mime=data.name.endsWith(".png")?"image/png":data.name.endsWith(".json")?"application/json":"application/octet-stream";
      pending.push({name:data.name,url:URL.createObjectURL(new Blob([data.bytes],{type:mime}))});
    }
    if(data.type==="done"){results();el("progress").value=100;el("percent").textContent="100 %";finish("Fertig");}
    if(data.type==="error") finish("Fehler");
  };
  try{
    if(globalThis.GeoCraftWizard) await globalThis.GeoCraftWizard.prepareGeneration(project,files);
    if(active!==worker) return;
    if(source==="online" && project.datasets.some(k=>["vegetation","forest_mix"].includes(k)&&!files[k])) await registerRanges();
    if(active===worker) worker.postMessage({source,project,files:source==="demo"?{}:files});
  }catch(error){if(active===worker){terminal(String(error));finish("Fehler");}}
};
