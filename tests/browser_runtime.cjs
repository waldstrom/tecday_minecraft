/* Offline behavioral tests for the browser shell, worker and bounded COG bridge.
 * Run after building dist: node tests/browser_runtime.cjs
 * Real WebAssembly and rendering are covered separately by browser smoke tests.
 */
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {webcrypto,createHash} = require("node:crypto");
const root = path.join(__dirname, "..");
const script = name => fs.readFileSync(path.join(root, "browser", name), "utf8");
const file = (name, relative = "") => Object.assign(new Blob(["fixture"]), {name, webkitRelativePath:relative});

class Element {
  constructor(id = "") {
    Object.assign(this, {id, value:"", checked:false, disabled:false, hidden:false, style:{}, dataset:{},
      children:[], files:[], type:"", textContent:"", open:false, scrollTop:0, scrollHeight:1});
    this.classList = {add(){}};
  }
  append(...items) {for (const item of items) {if (typeof item === "object") item.parent=this;this.children.push(item);}}
  replaceChildren(...items) {this.children=[];this.append(...items);}
  get childNodes() {return this.children;}
  get firstChild() {return this.children[0];}
  remove() {this.parent.children=this.parent.children.filter(item=>item!==this);}
  addEventListener() {}
  reportValidity() {return true;}
  focus() {this.focused=true;}
  getBoundingClientRect() {return {left:0,top:0,width:900,height:450};}
  querySelectorAll(selector) {
    const nodes=[];
    const walk=node=>{for(const child of node.children || []) if(typeof child==="object") {if(child.tag==="input" && (selector!=="input:checked" || child.checked)) nodes.push(child);walk(child);}};
    walk(this);return nodes;
  }
}
function shell() {
  const html=fs.readFileSync(path.join(root,"dist/index.html"),"utf8"), nodes=new Map();
  for (const match of html.matchAll(/<([a-z]+)\b([^>]*\bid="([^"]+)"[^>]*)>/g)) {
    const [,tag,attributes,id]=match, node=new Element(id);
    assert(!nodes.has(id),`Duplicate generated element: ${id}`);
    node.tag=tag;node.value=attributes.match(/\bvalue="([^"]*)"/)?.[1] || "";
    node.checked=/\bchecked\b/.test(attributes);node.disabled=/\bdisabled\b/.test(attributes);
    if(tag==="select") {
      const options=html.slice(match.index+match[0].length).split("</select>")[0];
      const choices=Array.from(options.matchAll(/<option\b([^>]*)value="([^"]*)"([^>]*)>/g));
      node.value=(choices.find(choice=>/\bselected\b/.test(choice[1]+choice[3])) || choices[0])?.[2] || "";
    }
    nodes.set(id,node);
  }
  const get=id=>{const node=nodes.get(id) || [...nodes.values()].flatMap(n=>n.querySelectorAll("input")).find(n=>n.id===id);assert(node,`Missing generated element: ${id}`);return node;};
  const timers=new Map();let timer=0;
  const revoked=[], workers=[];
  class Worker {
    constructor(url) {if(Worker.fail) throw Error("Worker blocked");this.url=url;workers.push(this);}
    postMessage(message) {this.message=message;}
    terminate() {this.terminated=true;}
  }
  class ObjectURL extends URL {
    static createObjectURL() {return "blob:fixture/"+ObjectURL.next++;}
    static revokeObjectURL(url) {revoked.push(url);}
  }
  ObjectURL.next=1;
  const document={getElementById:get,createElement:tag=>Object.assign(new Element(),{tag}),createTextNode:text=>Object.assign(new Element(),{textContent:text})};
  const context={document,URL:ObjectURL,URLSearchParams,Blob,console,Worker,Image:class extends Element {},navigator:{},
    setTimeout:callback=>{timers.set(++timer,callback);return timer;},clearTimeout:id=>timers.delete(id)};
  vm.createContext(context);
  vm.runInContext(script("app.js")+"\nglobalThis.qa={options,validateProject,registerRanges};",context);
  return {context,get,workers,Worker,revoked,timers};
}
async function testShell() {
  const h=shell(), {get,context,workers,Worker,revoked}=h;
  const submit=()=>get("project").onsubmit({preventDefault(){}});
  get("source").value="local";get("source").onchange();
  assert.deepEqual(Array.from(context.qa.options().semantic_sources),[],"Local files must not trigger online semantic queries");
  await submit();assert.equal(workers.length,0);assert.equal(get("files-dem").focused,true);
  get("files-dem").files=[file("terrain.tif")];
  get("width").value="1025";await submit();assert.equal(workers.length,0);assert.match(get("status").textContent,/1024/);
  get("width").value="256";Worker.fail=true;await submit();
  assert.equal(get("status").textContent,"Fehler");assert.equal(get("generate").disabled,false);assert.equal(get("configuration").disabled,false);
  Worker.fail=false;await submit();
  const first=workers[0];assert(first.message);assert.equal(get("configuration").disabled,true);
  first.onmessage({data:{type:"file",name:"discard.mcworld",bytes:new Uint8Array([1]).buffer}});
  get("stop").onclick();assert(first.terminated);assert.equal(revoked.length,1);assert.equal(get("status").textContent,"Abgebrochen");
  first.onmessage({data:{type:"done"}});assert.equal(get("status").textContent,"Abgebrochen","Late worker messages must not replace cancellation status");
  await submit();const second=workers[1];
  second.onmessage({data:{type:"file",name:"world.mcworld",bytes:new Uint8Array([2]).buffer}});
  second.onmessage({data:{type:"done"}});
  assert.equal(get("progress").value,100);assert.equal(get("percent").textContent,"100 %");assert.equal(get("status").textContent,"Fertig");
  assert.equal(get("results").children[1].children[0].download,"world.mcworld");
  await submit();workers[2].onmessage({data:{type:"error",message:"fixture failure"}});
  assert.equal(revoked.length,1,"A failed replacement must preserve previous completed downloads");
  get("source").value="online";get("datasets").querySelectorAll("input").find(n=>n.value==="dem").checked=false;get("files-dem").files=[];
  await submit();assert.match(get("status").textContent,/swissALTI3D/);assert.equal(workers.length,3);
  // ServiceWorker.ready never rejects by itself; a stalled installation must recover the form.
  get("datasets").querySelectorAll("input").find(n=>n.value==="dem").checked=true;
  get("datasets").querySelectorAll("input").find(n=>n.value==="vegetation").checked=true;
  context.navigator.serviceWorker={register:async()=>{},ready:new Promise(()=>{})};
  const waiting=submit();h.timers.get(Math.max(...h.timers.keys()))();await waiting;
  assert.equal(get("status").textContent,"Fehler");assert.equal(get("configuration").disabled,false);assert(workers[3].terminated);
}
function workerContext() {
  const messages=[],mounted=[],initialization=[],archives=[],fetches=[],globals=new Map();let loads=0,rasterioLoaded=false,rasterioImported=false,remainingLoaded=false;
  const wheelBytes=new Uint8Array([87,72,76]);
  const wheelChecksum=createHash("sha256").update(wheelBytes).digest("hex");
  const location=new URL("https://example.test/geocraft/worker.js");
  const py={loadPackage:async packages=>{
      // Model genuinely asynchronous package initialization, so removing either
      // await also fails instead of passing against an instantly ready mock.
      await Promise.resolve();await Promise.resolve();
      initialization.push({load:packages});
      if(packages==="rasterio") rasterioLoaded=true;
      else {assert(rasterioImported,"Initialize Rasterio/GDAL before loading Fiona and the remaining packages");remainingLoaded=true;}
    },unpackArchive(bytes,format,options){
      assert(bytes instanceof ArrayBuffer,"Archive body must be fully read before unpacking");
      archives.push({bytes:new Uint8Array(bytes),format,options});
    },globals:{set:(k,v)=>globals.set(k,v)},runPython:source=>{
      if(source==="import rasterio") {
        assert(rasterioLoaded,"The Rasterio wheel must finish loading before its first import");
        initialization.push({import:"rasterio"});rasterioImported=true;
        return undefined;
      }
      assert(rasterioImported,"The GIS engine must run after GDAL initialization");
      assert(remainingLoaded,"All remaining GIS packages must finish loading before generation");
      return JSON.stringify(["/work/output/world.zip"]);
    },
    FS:{filesystems:{WORKERFS:{}},mkdir(){},mount:(_type,data,mount)=>mounted.push({data,mount}),readFile:()=>new Uint8Array([80,75,3,4]),unlink(){}}};
  const context={Blob,URL,Uint8Array,location,console,importScripts(){},GEOCRAFT_RUNTIME:{cdn:"./runtime/",packages:["numpy","rasterio","fiona"],wheels:[{file:"./vendor/fixture.whl",sha256:wheelChecksum}]},
    self:{location,crypto:webcrypto},postMessage:data=>messages.push(data),fetch:async url=>{
      fetches.push(String(url));
      return {ok:true,status:200,arrayBuffer:async()=>{await Promise.resolve();return String(url).endsWith(".whl")?wheelBytes.slice().buffer:new ArrayBuffer(0);}};
    },loadPyodide:async()=>{loads++;return py;}};
  vm.createContext(context);vm.runInContext(script("worker.js")+"\nglobalThis.qa={prepareInputs};",context);
  return {context,messages,mounted,initialization,archives,fetches,globals,loads:()=>loads};
}
async function testWorker() {
  const h=workerContext();
  for (const name of ["../bad.tif","/absolute.tif","dir//empty.tif","dir\\bad.tif","bad\0.tif"]) assert.throws(()=>h.context.qa.prepareInputs({dem:[file(name)]}),/Dateiname/);
  assert.throws(()=>h.context.qa.prepareInputs({dem:[file("same.tif"),file("same.tif")]}),/Doppelter/);
  assert.throws(()=>h.context.qa.prepareInputs({unknown:[file("input.tif")]}),/Datenkategorie/);
  assert.throws(()=>h.context.qa.prepareInputs({buildings:[file("buildings.DXF")]}),/DXF\/DWG/);
  assert.throws(()=>h.context.qa.prepareInputs({dem:[file("dir"),file("file.tif","dir/file.tif")]}),/Datei und Ordner/);
  const files={dem:[file("height.tif"),file("height.tfw"),file("height.tif.msk")],tlm:[file("a.gdbtable","source.gdb/a.gdbtable"),file("b.gdbtablx","source.gdb/b.gdbtablx")]};
  await h.context.self.onmessage({data:{files,project:{name:"fixture"},source:"local"}});
  const payload=JSON.parse(h.globals.get("payload_json"));
  assert.deepEqual(h.initialization,[{load:"rasterio"},{import:"rasterio"},{load:["numpy","rasterio","fiona"]}]);
  assert.deepEqual(h.fetches,["https://example.test/geocraft/vendor/fixture.whl","https://example.test/geocraft/geocraft.zip"]);
  assert.deepEqual(h.archives[0].bytes,new Uint8Array([87,72,76]));assert.equal(h.archives[0].options.extractDir,"/engine");
  assert.deepEqual(payload.paths,{dem:["/inputs/dem/height.tif"],tlm:["/inputs/tlm/source.gdb"]});
  assert.deepEqual(Array.from(h.mounted[0].data.blobs,blob=>blob.name),["height.tif","height.tfw","height.tif.msk"],"Sidecars remain mounted for GDAL without being assigned as extra rasters");
  assert.deepEqual(h.messages.filter(m=>m.type==="file").map(m=>m.name),["world.zip"]);
  assert.equal(h.messages.at(-1).type,"done");
  await h.context.self.onmessage({data:{files:{},project:{},source:"demo"}});assert.equal(h.loads(),1,"A worker handles exactly one generation job");
  const bad=workerContext();await bad.context.self.onmessage({data:{files:{dem:[file("../bad")]}}});
  assert.equal(bad.loads(),0,"Reject malformed uploads before downloading WebAssembly");assert.equal(bad.messages.at(-1).type,"error");
  const corrupt=workerContext();corrupt.context.GEOCRAFT_RUNTIME.wheels[0].sha256="0".repeat(64);
  await corrupt.context.self.onmessage({data:{files:{},project:{},source:"demo"}});
  assert.match(corrupt.messages.at(-1).message,/Prüfsumme/);assert.equal(corrupt.archives.length,0);assert.equal(corrupt.fetches.length,1,"A checksum failure must stop before engine download");
  const missing=workerContext();missing.context.fetch=async()=>({ok:false,status:404});
  await missing.context.self.onmessage({data:{files:{},project:{},source:"demo"}});
  assert.match(missing.messages.at(-1).message,/HTTP 404/);assert.equal(missing.archives.length,0);
  const unavailable=workerContext();unavailable.context.self.crypto={};
  await unavailable.context.self.onmessage({data:{files:{},project:{},source:"demo"}});
  assert.match(unavailable.messages.at(-1).message,/HTTPS/);assert.equal(unavailable.fetches.length,0);
}
function rangeContext(fetcher) {
  const timers=new Map();let timer=0;
  const context={URL,Response,Uint8Array,AbortController,fetch:fetcher,location:{origin:"https://example.test"},
    self:{registration:{scope:"https://example.test/geocraft/"},addEventListener(){}},
    setTimeout:callback=>{timers.set(++timer,callback);return timer;},clearTimeout:id=>timers.delete(id)};
  vm.createContext(context);vm.runInContext(script("ranges.js")+"\nglobalThis.qa={readRange};",context);
  return {read:context.qa.readRange,timers};
}
function rangeRequest(values={}) {return new URL("https://example.test/geocraft/_cog?"+new URLSearchParams({url:"https://data.geo.admin.ch/fixture.tif",start:"0",end:"3",...values}));}
async function testRanges() {
  let calls=0;
  const valid=rangeContext(async(url,options)=>{calls++;assert.equal(options.credentials,"omit");assert.equal(options.redirect,"error");assert.equal(options.headers.Range,"bytes=0-3");return new Response(new Uint8Array([1,2,3,4]),{status:206,headers:{"Content-Range":"bytes 0-3/12"}});});
  assert.deepEqual(new Uint8Array(await (await valid.read(rangeRequest())).arrayBuffer()),new Uint8Array([1,2,3,4]));assert.equal(valid.timers.size,0);
  for(const values of [{url:"http://data.geo.admin.ch/x"},{url:"https://example.com/x"},{url:"https://user@data.geo.admin.ch/x"},{url:"https://data.geo.admin.ch:444/x"},{start:""},{start:"-1"},{start:"1e2"},{end:"262144"},{start:"4",end:"3"}]) {
    assert.equal((await valid.read(rangeRequest(values))).status,400);
  }
  assert.equal(calls,1,"Rejected source/range requests must never reach the network");
  for(const [response,pattern] of [
    [new Response(new Uint8Array([1,2,3,4]),{status:200}),/Teilabruf/],
    [new Response(new Uint8Array([1,2,3,4]),{status:206,headers:{"Content-Range":"bytes 4-7/12"}}),/Bereichsantwort/],
    [new Response(new Uint8Array([1,2]),{status:206}),/Unvollständiger/],
    [new Response(new Uint8Array([1,2,3,4,5]),{status:206}),/zu groß/],
  ]) {
    const h=rangeContext(async()=>response);await assert.rejects(()=>h.read(rangeRequest()),pattern);assert.equal(h.timers.size,0);
  }
  const stalled=rangeContext((_url,{signal})=>new Promise((_resolve,reject)=>signal.addEventListener("abort",()=>reject(Error("timeout")))));
  const pending=stalled.read(rangeRequest());stalled.timers.values().next().value();await assert.rejects(()=>pending,/timeout/);assert.equal(stalled.timers.size,0);
}
(async()=>{await testShell();await testWorker();await testRanges();console.log("PASS: browser job lifecycle, offline input selection, safe WORKERFS uploads, single-job worker, bounded COG range requests.");})().catch(error=>{console.error(error);process.exitCode=1;});
