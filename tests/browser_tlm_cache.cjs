/* Offline integration tests of the actual disk-backed SwissTLM implementation.
 * No national data is downloaded. Tiny ZIP/ZIP64 fixtures use real DEFLATE,
 * streams, CRC checks, file contents, and resumable HTTP responses. */
"use strict";
const assert=require("node:assert/strict"),zlib=require("node:zlib"),fs=require("node:fs"),vm=require("node:vm"),path=require("node:path");
const {Cache,crc32,parseDirectory,zipEntry}=require("../browser/tlm-cache.js");
const source="https://data.geo.admin.ch/ch.swisstopo.swisstlm3d/fixture_2056.gpkg.zip";
function gpkg(){const data=Buffer.alloc(4096);data.write("SQLite format 3\0");let n=7139;for(let i=16;i<data.length;i++){n=(1664525*n+1013904223)>>>0;data[i]=n>>>24;}return data;}
function zip(data,{zip64=false,badCrc=false,name="swisstlm3d.gpkg",stored=false}={}){
  const nameBytes=Buffer.from(name),compressed=stored?data:zlib.deflateRawSync(data),crc=crc32(data)^(badCrc?1:0),method=stored?0:8;
  const local=Buffer.alloc(30);local.writeUInt32LE(0x04034b50);local.writeUInt16LE(45,4);local.writeUInt16LE(method,8);local.writeUInt32LE(crc>>>0,14);local.writeUInt32LE(compressed.length,18);local.writeUInt32LE(data.length,22);local.writeUInt16LE(nameBytes.length,26);
  const offset=local.length+nameBytes.length+compressed.length;
  const extra=Buffer.alloc(zip64?28:0);if(zip64){extra.writeUInt16LE(1);extra.writeUInt16LE(24,2);extra.writeBigUInt64LE(BigInt(data.length),4);extra.writeBigUInt64LE(BigInt(compressed.length),12);extra.writeBigUInt64LE(0n,20);}
  const central=Buffer.alloc(46);central.writeUInt32LE(0x02014b50);central.writeUInt16LE(45,4);central.writeUInt16LE(45,6);central.writeUInt16LE(method,10);central.writeUInt32LE(crc>>>0,16);central.writeUInt32LE(zip64?0xffffffff:compressed.length,20);central.writeUInt32LE(zip64?0xffffffff:data.length,24);central.writeUInt16LE(nameBytes.length,28);central.writeUInt16LE(extra.length,30);central.writeUInt32LE(zip64?0xffffffff:0,42);
  const directory=Buffer.concat([central,nameBytes,extra]),end=Buffer.alloc(22);end.writeUInt32LE(0x06054b50);end.writeUInt16LE(zip64?65535:1,8);end.writeUInt16LE(zip64?65535:1,10);end.writeUInt32LE(zip64?0xffffffff:directory.length,12);end.writeUInt32LE(zip64?0xffffffff:offset,16);
  let suffix=Buffer.alloc(0);
  if(zip64){const record=Buffer.alloc(56),locator=Buffer.alloc(20);record.writeUInt32LE(0x06064b50);record.writeBigUInt64LE(44n,4);record.writeUInt16LE(45,12);record.writeUInt16LE(45,14);record.writeBigUInt64LE(1n,24);record.writeBigUInt64LE(1n,32);record.writeBigUInt64LE(BigInt(directory.length),40);record.writeBigUInt64LE(BigInt(offset),48);locator.writeUInt32LE(0x07064b50);locator.writeBigUInt64LE(BigInt(offset+directory.length),8);locator.writeUInt32LE(1,16);suffix=Buffer.concat([record,locator]);}
  return {bytes:Buffer.concat([local,nameBytes,compressed,directory,suffix,end]),directory};
}
class MemoryFile {
  constructor(name){this.name=name;this.data=Buffer.alloc(0);}
  async getFile(){return new File([this.data],this.name);}
  async createWritable({keepExistingData=false}={}){
    const owner=this;let buffer=keepExistingData?Buffer.from(this.data):Buffer.alloc(0),position=0,closed=false;
    return {seek:async offset=>{position=offset;},write:async chunk=>{if(closed)throw Error("closed");const next=typeof chunk==="string"?Buffer.from(chunk):Buffer.from(chunk);if(position+next.length>buffer.length){const expanded=Buffer.alloc(position+next.length);buffer.copy(expanded);buffer=expanded;}next.copy(buffer,position);position+=next.length;},close:async()=>{if(closed)throw Error("closed");closed=true;owner.data=buffer;},abort:async()=>{closed=true;}};
  }
}
class MemoryDirectory {
  constructor(){this.files=new Map();}
  async getDirectoryHandle(){return this;}
  async getFileHandle(name,{create=false}={}){if(!this.files.has(name)){if(!create)throw new DOMException("Missing","NotFoundError");this.files.set(name,new MemoryFile(name));}return this.files.get(name);}
  async removeEntry(name){this.files.delete(name);}
}
function fixture(options={}){
  const data=gpkg(),archive=zip(data,options).bytes,dir=new MemoryDirectory(),requests=[],states=[];
  const storage={getDirectory:async()=>dir,estimate:async()=>({quota:100*1024**3,usage:0}),persist:async()=>true};
  const fetch=async(url,request={})=>{
    requests.push({url,method:request.method,headers:request.headers});
    if(url.includes("/api/stac/"))return Response.json({features:[{properties:{datetime:"2026-02-01"},assets:{"fixture.gpkg.zip":{href:source,"proj:epsg":2056,"file:size":archive.length}}}]});
    if(request.method==="HEAD")return new Response(null,{headers:{"Content-Length":String(archive.length),ETag:'"fixture-v1"'}});
    const range=request.headers?.Range;
    let payload=archive,code=200,headers={"Content-Length":String(archive.length)};
    if(range){const match=/^bytes=(\d+)-(\d*)$/.exec(range),start=Number(match[1]),end=match[2]?Number(match[2]):archive.length-1;payload=archive.subarray(start,end+1);code=206;headers={"Content-Length":String(payload.length),"Content-Range":`bytes ${start}-${end}/${archive.length}`};}
    let cursor=0;
    const body=new ReadableStream({pull(controller){if(request.signal?.aborted){controller.error(new DOMException("Paused","AbortError"));return;}if(cursor>=payload.length){controller.close();return;}controller.enqueue(new Uint8Array(payload.subarray(cursor,cursor+128)));cursor+=128;}});
    if(options.hiddenRange)delete headers["Content-Range"];
    return new Response(body,{status:code,headers});
  };
  const cache=new Cache({fetch,storage,notify:state=>states.push(state)});
  return {data,archive,dir,storage,fetch,requests,states,cache};
}
(async()=>{
  assert.equal(crc32(Buffer.from("123456789")),0xcbf43926);
  assert.equal(crc32(Buffer.from("6789"),crc32(Buffer.from("12345"))),0xcbf43926,"CRC updates must cross streaming chunks correctly");
  for(const options of [{},{zip64:true},{stored:true}]){
    const pack=zip(gpkg(),options);const entry=await zipEntry(async(a,b)=>new Uint8Array(pack.bytes.subarray(a,b+1)),pack.bytes.length);
    assert.equal(entry.size,gpkg().length);assert.equal(entry.crc,crc32(gpkg()));assert.equal(entry.offset,0);
  }
  assert.throws(()=>parseDirectory(zip(gpkg(),{name:"../escape.gpkg"}).directory),/Dateiname/);
  assert.throws(()=>parseDirectory(new Uint8Array([1,2,3])),/beschädigt/);
  const good=fixture({zip64:true});assert.equal((await good.cache.status()).status,"missing");
  await good.cache.start();assert.equal(good.states.at(-1).status,"ready");assert.equal((await good.cache.status()).available,true);
  const files=await good.cache.getFiles();assert.equal(files.length,1);assert.deepEqual(Buffer.from(await files[0].arrayBuffer()),good.data);
  assert(!good.dir.files.has("partial.json"));assert(!good.dir.files.has("landscape.zip.part"),"Remove compressed duplicate only after committing ready data");
  const reload=new Cache({fetch:good.fetch,storage:good.storage});assert.equal((await reload.status()).available,true,"A fresh page must discover verified bytes, not a localStorage flag");
  const calls=good.requests.length;await good.cache.start();assert.equal(good.requests.length,calls,"Ready data must not redownload");
  good.dir.files.get("landscape.gpkg").data=Buffer.from("broken");assert.equal((await reload.status()).available,false,"A stale manifest cannot mark a missing/truncated database ready");
  const paused=fixture();let interrupted=false;
  paused.cache.notify=state=>{paused.states.push(state);if(state.status==="downloading"&&state.progress>0&&!interrupted){interrupted=true;paused.cache.cancel();}};
  await paused.cache.start();assert.equal(paused.states.at(-1).status,"paused");
  const partial=paused.dir.files.get("landscape.zip.part").data.length;assert(partial>0&&partial<paused.archive.length,"Pause must keep already-written bytes");
  paused.storage.estimate=async()=>({quota:paused.archive.length+paused.data.length,usage:partial});
  paused.cache.notify=state=>paused.states.push(state);await paused.cache.start();assert.equal(paused.states.at(-1).status,"ready");
  assert(paused.requests.some(request=>request.headers?.Range===`bytes=${partial}-`),"Resumption requests only missing archive bytes");
  const quota=fixture();quota.storage.estimate=async()=>({quota:20,usage:0});await quota.cache.start();assert.equal(quota.states.at(-1).status,"failed");assert.match(quota.states.at(-1).message,/Platz/);assert(!quota.requests.some(r=>!r.method&&!r.headers&&!r.url.includes("/api/stac/")),"Refuse before full-body download when disk space is insufficient");
  const bad=fixture({badCrc:true});await bad.cache.start();assert.equal(bad.states.at(-1).status,"failed");assert.match(bad.states.at(-1).message,/beschädigt/);assert.equal((await bad.cache.getFiles()).length,0);assert(!bad.dir.files.has("ready.json"));assert(!bad.dir.files.has("landscape.zip.part"),"Corrupt completed archives must not poison every retry");
  const unsafe=fixture();const original=unsafe.fetch;unsafe.cache.fetch=async(url,request)=>url.includes("/api/stac/")?Response.json({features:[{assets:{bad:{href:"https://evil.invalid/fixture_2056.gpkg.zip"}}}]}):original(url,request);await unsafe.cache.start();assert.equal(unsafe.states.at(-1).status,"failed");assert.match(unsafe.states.at(-1).message,/Adresse/);
  const cors=fixture({hiddenRange:true});await cors.cache.start();assert.equal(cors.states.at(-1).status,"ready","Actual swisstopo CORS hides Content-Range:206+exact bytes+ZIP CRC remain required");
  const wrongRange=fixture();const wrongFetch=wrongRange.cache.fetch;wrongRange.cache.fetch=async(url,request)=>{
    const response=await wrongFetch(url,request);if(request?.headers?.Range)response.headers.set("Content-Range","bytes 99-100/101");return response;
  };await wrongRange.cache.start();assert.equal(wrongRange.states.at(-1).status,"failed","Visible mismatched Content-Range must still reject before a full download");
  const otherTab=fixture();otherTab.cache.locks={query:async()=>({held:[{name:"geocraft-tlm-download"}]})};
  assert.equal((await otherTab.cache.status()).status,"downloading","A second tab must detect the active origin-wide download before showing an automatic prompt");
  const workerFixture=fixture(),messages=[];
  const context={fetch:workerFixture.fetch,navigator:{storage:workerFixture.storage},TextDecoder,Uint8Array,DataView,URL,DOMException,AbortController,DecompressionStream,Date,setTimeout,clearTimeout,postMessage:message=>messages.push(message)};
  context.globalThis=context;context.self=context;
  context.importScripts=name=>vm.runInContext(fs.readFileSync(path.join(__dirname,"../browser",name),"utf8"),context);
  vm.createContext(context);vm.runInContext(fs.readFileSync(path.join(__dirname,"../browser/tlm-worker.js"),"utf8"),context);
  await context.self.onmessage({data:{type:"start"}});
  assert.equal(messages.at(-1).type,"finished");assert.equal(messages.filter(m=>m.type==="status").at(-1).state.status,"ready","Actual worker must drive the real cache to completion");
  const readonly=fixture(),originalHandle=readonly.dir.getFileHandle.bind(readonly.dir);
  readonly.dir.getFileHandle=async(name,options)=>{const handle=await originalHandle(name,options);if(name==="write-check")return{getFile:()=>handle.getFile()};return handle;};
  assert.equal((await readonly.cache.status()).status,"unsupported");await readonly.cache.start();assert.equal(readonly.requests.length,0,"Missing OPFS writable capability must fail before network or automatic large download");
  const unsupported=new Cache({fetch:good.fetch,storage:{}});assert.equal((await unsupported.status()).status,"unsupported");
  console.log("PASS: SwissTLM ZIP64, streaming CRC, persistent files, reload, pause/resume, quota, retry, source restriction, unsupported storage.");
})().catch(error=>{console.error(error);process.exitCode=1;});
