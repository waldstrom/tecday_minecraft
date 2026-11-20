import {heightAt,biomeAt,dimensions,mobBudget,SEA} from "./core.js";
const form=document.getElementById("settings");
const canvas=document.getElementById("preview");
const status=document.getElementById("status"),term=document.getElementById("terminal");
const bar=document.getElementById("bar"),start=document.getElementById("start"),cancel=document.getElementById("cancel"),downloads=document.getElementById("downloads");
let worker=null,previewTick=0;
const log=(text)=>{const now=new Date().toLocaleTimeString("de-CH");term.textContent+="["+now+"] "+text+"\n";term.scrollTop=term.scrollHeight;};
function settings(){
 const d=new FormData(form);
 const values={};
 for(const [k,v]of d)values[k]=v;
 for(const k of ["width","depth","seed","wildlife","underwater","underground","buildings","bridges","mobs","mobCap"])values[k]=Number(values[k]);
 values.fullDepth=d.has("fullDepth");
 return values;
}
function paint(){
 const s=settings(),ctx=canvas.getContext("2d");
 const size=256,img=ctx.createImageData(size,size),w=s.width||256,h=s.depth||256;
 for(let i=0;i<size;i++)for(let j=0;j<size;j++){
   const x=Math.floor((j+.5)*w/size-w/2),z=Math.floor((i+.5)*h/size-h/2);
   const elev=heightAt(x,z,s),biome=biomeAt(x,z,s);
   let rgb;
   if(elev<SEA)rgb=[37,110,156];
   else if(biome==="alpine")rgb=[230,234,237];
   else if(biome==="forest")rgb=[47,103,69];
   else if(biome==="flowerland")rgb=[176,152,85];
   else rgb=[130,161,91];
   const shade=Math.max(.69,Math.min(1.18,.99+(elev-heightAt(x+2,z+2,s))*.027));
   const idx=(i*size+j)*4;
   for(let k=0;k<3;k++)img.data[idx+k]=rgb[k]*shade;
   img.data[idx+3]=255;
 }
 const off=document.createElement("canvas");off.width=size;off.height=size;
 off.getContext("2d").putImageData(img,0,0);
 ctx.imageSmoothingEnabled=false;ctx.clearRect(0,0,512,512);ctx.drawImage(off,0,0,512,512);
 const counter=mobBudget(s);
 document.getElementById("preview-info").textContent=
  w+" × "+h+" Blöcke · "+counter.chunks.toLocaleString("de-CH")+" Chunks · "+
  counter.actual.toLocaleString("de-CH")+" geplante Kreaturen (Java)";
}
function refresh(){
 try{
  const s=settings();dimensions(s);start.disabled=Boolean(worker);
  const counter=mobBudget(s);
  if(counter.wanted>counter.actual)status.textContent="Besatz limitiert: "+counter.actual.toLocaleString("de-CH")+" statt "+counter.wanted.toLocaleString("de-CH")+" Kreaturen.";
  else if(!worker)status.textContent="Bereit für deine Welt.";
  for(const key of ["wildlife","underwater","underground","buildings","bridges"])
    document.getElementById(key+"-out").textContent=s[key];
  const ticket=++previewTick;
  // Do not recompute a 256² preview on every range drag event.
  setTimeout(()=>{if(ticket===previewTick)try{paint();}catch(e){status.textContent=e.message;}},150);
 }catch(e){if(!worker)start.disabled=true;status.textContent=e.message;}
}
function busy(on){
 start.disabled=on;cancel.disabled=!on;form.querySelectorAll("input,select").forEach(e=>e.disabled=on);
}
function downloadFile(name,blob){
 const href=URL.createObjectURL(blob);
 const a=document.createElement("a");a.href=href;a.download=name;
 a.textContent="↓ "+name+" · "+(blob.size/1048576).toFixed(1)+" MiB";
 downloads.append(a);
}
function finish(){worker?.terminate();worker=null;busy(false);}
form.addEventListener("input",refresh);
form.addEventListener("change",refresh);
form.addEventListener("submit",event=>{
 event.preventDefault();
 if(worker)return;
 let s;try{s=settings();dimensions(s);}catch(e){status.textContent=e.message;return;}
 downloads.replaceChildren();term.textContent="";bar.style.width="0%";
 const progress=document.querySelector('[role="progressbar"]');progress.setAttribute("aria-valuenow","0");
 busy(true);
 worker=new Worker("./worker.js",{type:"module"});
 worker.onerror=(e)=>{log("Fehler im Worker: "+e.message);status.textContent="Generierung fehlgeschlagen";finish();};
 worker.onmessage=({data})=>{
   if(data.type==="progress"){
     status.textContent=data.message;bar.style.width=data.pct+"%";
     progress.setAttribute("aria-valuenow",String(data.pct));
     log(String(data.pct).padStart(3)+" % · "+data.message);
   }else if(data.type==="file"){
     downloadFile(data.name,data.blob);
     log("Ausgabe verfügbar: "+data.name);
   }else if(data.type==="done"){
     const report=data.report;
     status.textContent="Export fertig · "+report.chunks+" Chunks · "+report.mobs+" vorplatzierte Java-Kreaturen";
     log("Spawnpunkt: "+report.spawn.join(", "));
     log("Hinweis: Minecraft-Client-Import noch nicht getestet.");
     bar.style.width="100%";progress.setAttribute("aria-valuenow","100");finish();
   }else if(data.type==="error"){
     status.textContent="Export fehlgeschlagen. Details im Protokoll.";
     log(data.message);finish();
   }
 };
 log("Lokaler Browser-Worker startet; kein Backend benötigt.");
 worker.postMessage({type:"generate",settings:s});
});
cancel.addEventListener("click",()=>{
 if(!worker)return;
 worker.terminate();worker=null;
 log("Vom Benutzer abgebrochen.");status.textContent="Abgebrochen.";finish();
});
refresh();
