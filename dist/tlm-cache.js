/* National SwissTLM is kept on browser disk, never unpacked into Pyodide RAM.
 * Only a completely extracted, size/CRC-checked GeoPackage becomes available.
 * ZIP64 is required for national archives. No third-party ZIP runtime is used. */
(function (root) {
  "use strict";
  const GIB=1024**3, MAX_ARCHIVE=64*GIB, MAX_DATA=128*GIB, MAX_DIRECTORY=8*1024**2;
  const CATALOG="https://data.geo.admin.ch/api/stac/v1/collections/ch.swisstopo.swisstlm3d/items?limit=100&sortby=-properties.datetime";
  const decoder=new TextDecoder();
  const crcTable=new Uint32Array(256);
  for(let n=0;n<256;n++){let c=n;for(let k=0;k<8;k++)c=c&1?0xedb88320^(c>>>1):c>>>1;crcTable[n]=c>>>0;}
  function crc32(bytes, previous=0){let c=(previous^0xffffffff)>>>0;for(const b of bytes)c=crcTable[(c^b)&255]^(c>>>8);return(c^0xffffffff)>>>0;}
  function number64(view,offset){const value=Number(view.getBigUint64(offset,true));if(!Number.isSafeInteger(value))throw Error("Das Landschaftsarchiv ist zu groß.");return value;}
  function checkAbort(signal){if(signal?.aborted)throw new DOMException("Download pausiert","AbortError");}
  function official(url){const parsed=new URL(url);if(parsed.protocol!=="https:"||parsed.hostname!=="data.geo.admin.ch"||parsed.port||parsed.username||parsed.password)throw Error("Unerwartete Adresse für das Landschaftspaket.");return parsed.href;}
  async function bytes(stream,maximum,signal){
    const reader=stream.getReader(),chunks=[];let size=0;
    try{while(true){checkAbort(signal);let timer;let next;
      try{next=await Promise.race([reader.read(),new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error("Die Verbindung zum Landschaftsserver ist unterbrochen. Bitte erneut versuchen.")),45000);})]);}finally{clearTimeout(timer);}
      if(next.done)break;size+=next.value.byteLength;if(size>maximum)throw Error("Die Datenquelle liefert einen unerwartet großen Abschnitt.");chunks.push(next.value);}}
    catch(error){await reader.cancel().catch(()=>{});throw error;}
    finally{reader.releaseLock();}
    const result=new Uint8Array(size);let offset=0;for(const chunk of chunks){result.set(chunk,offset);offset+=chunk.length;}return result;
  }
  function parseDirectory(input){
    const data=input instanceof Uint8Array?input:new Uint8Array(input),v=new DataView(data.buffer,data.byteOffset,data.byteLength),entries=[];
    let at=0;
    while(at<data.length){
      if(at+46>data.length||v.getUint32(at,true)!==0x02014b50)throw Error("Das Inhaltsverzeichnis des Landschaftspakets ist beschädigt.");
      const flags=v.getUint16(at+8,true),method=v.getUint16(at+10,true),crc=v.getUint32(at+16,true);
      let compressed=v.getUint32(at+20,true),size=v.getUint32(at+24,true),offset=v.getUint32(at+42,true);
      const nl=v.getUint16(at+28,true),xl=v.getUint16(at+30,true),cl=v.getUint16(at+32,true);
      if(at+46+nl+xl+cl>data.length)throw Error("Das Archivverzeichnis ist unvollständig.");
      const name=decoder.decode(data.subarray(at+46,at+46+nl));
      if(name.includes("\\")||name.includes("\0")||name.split("/").some(p=>p===".."||p===".")||name.startsWith("/"))throw Error("Ungültiger Dateiname im Landschaftspaket.");
      const needSize=size===0xffffffff,needCompressed=compressed===0xffffffff,needOffset=offset===0xffffffff;
      let found64=false;
      for(let ex=at+46+nl;ex<at+46+nl+xl;){
        if(ex+4>at+46+nl+xl)throw Error("Ungültige ZIP-Zusatzdaten.");
        const kind=v.getUint16(ex,true),len=v.getUint16(ex+2,true),end=ex+4+len;
        if(end>at+46+nl+xl)throw Error("Unvollständige ZIP-Zusatzdaten.");
        if(kind===1){let pos=ex+4;const read=()=>{if(pos+8>end)throw Error("Unvollständige ZIP64-Daten.");const result=number64(v,pos);pos+=8;return result;};if(needSize)size=read();if(needCompressed)compressed=read();if(needOffset)offset=read();found64=true;}
        ex=end;
      }
      if((needSize||needCompressed||needOffset)&&!found64)throw Error("ZIP64-Größenangaben fehlen.");
      if(name.toLowerCase().endsWith(".gpkg")){
        if(flags&1)throw Error("Ein verschlüsseltes Landschaftspaket wird nicht unterstützt.");
        if(![0,8].includes(method))throw Error("Dieses ZIP-Kompressionsverfahren wird nicht unterstützt.");
        if(!size||size>MAX_DATA||compressed>MAX_ARCHIVE)throw Error("Das Landschaftspaket überschreitet die Speichergrenze.");
        entries.push({name,method,crc,compressed,size,offset});
      }
      at+=46+nl+xl+cl;
    }
    if(entries.length!==1)throw Error("Das Landschaftspaket muss genau ein GeoPackage enthalten.");
    return entries[0];
  }
  async function zipEntry(read,total){
    if(total<22||total>MAX_ARCHIVE)throw Error("Die Größe des Landschaftspakets ist ungültig.");
    const start=Math.max(0,total-65557),tail=await read(start,total-1),view=new DataView(tail.buffer,tail.byteOffset,tail.byteLength);
    let eocd=-1;
    for(let i=tail.length-22;i>=0;i--)if(view.getUint32(i,true)===0x06054b50 && i+22+view.getUint16(i+20,true)===tail.length){eocd=i;break;}
    if(eocd<0)throw Error("Das Landschaftsarchiv ist unvollständig.");
    if(view.getUint16(eocd+4,true)||view.getUint16(eocd+6,true))throw Error("Mehrteilige ZIP-Dateien werden nicht unterstützt.");
    let count=view.getUint16(eocd+10,true),length=view.getUint32(eocd+12,true),offset=view.getUint32(eocd+16,true);
    if(count===65535||length===0xffffffff||offset===0xffffffff){
      const locator=await read(start+eocd-20,start+eocd-1),lv=new DataView(locator.buffer,locator.byteOffset,locator.byteLength);
      if(lv.getUint32(0,true)!==0x07064b50||lv.getUint32(4,true)!==0||lv.getUint32(16,true)!==1)throw Error("Ungültiger ZIP64-Verweis.");
      const location=number64(lv,8),record=await read(location,location+55),rv=new DataView(record.buffer,record.byteOffset,record.byteLength);
      if(rv.getUint32(0,true)!==0x06064b50||rv.getUint32(16,true)||rv.getUint32(20,true))throw Error("Ungültiges ZIP64-Archiv.");
      count=number64(rv,32);length=number64(rv,40);offset=number64(rv,48);
    }
    if(count>20000||!length||length>MAX_DIRECTORY||offset+length>total)throw Error("Das ZIP-Verzeichnis ist ungewöhnlich groß oder unvollständig.");
    const entry=parseDirectory(await read(offset,offset+length-1));
    if(entry.offset+30+entry.compressed>offset)throw Error("Ungültige Datenposition im Landschaftsarchiv.");
    return entry;
  }
  class Cache {
    constructor(options={}){this.fetch=options.fetch||root.fetch.bind(root);this.storage=options.storage||root.navigator?.storage;this.locks=options.locks||root.navigator?.locks;this.notify=options.notify||(()=>{});this.controller=null;this.directory=null;}
    async folder(){
      if(this.directory)return this.directory;
      if(!this.storage?.getDirectory)throw Error("Dieser Browser bietet keinen dauerhaften Platz für das Landschaftspaket. Nutze einen aktuellen Browser über HTTPS oder GeoCraft auf dem Desktop.");
      const dir=await this.storage.getDirectory();this.directory=await dir.getDirectoryHandle("geocraft-tlm-v1",{create:true});return this.directory;
    }
    async json(name){try{const handle=await(await this.folder()).getFileHandle(name);return JSON.parse(await(await handle.getFile()).text());}catch(error){if(error.name==="NotFoundError"||error instanceof SyntaxError)return null;throw error;}}
    async writeJSON(name,value){const handle=await(await this.folder()).getFileHandle(name,{create:true}),writer=await handle.createWritable();try{await writer.write(JSON.stringify(value));await writer.close();}catch(error){await writer.abort().catch(()=>{});throw error;}}
    async getFiles(){
      const record=await this.json("ready.json");if(!record||record.version!==1||!record.file||!Number.isSafeInteger(record.size))return[];
      try{
        const handle=await(await this.folder()).getFileHandle("landscape.gpkg"),file=await handle.getFile();
        if(file.size!==record.size)return[];
        if(decoder.decode(await file.slice(0,16).arrayBuffer())!=="SQLite format 3\0")return[];
        return[file];
      }catch(error){if(error.name==="NotFoundError")return[];throw error;}
    }
    async capabilities(){
      const directory=await this.folder(),probe=await directory.getFileHandle("write-check",{create:true});
      try{
        if(typeof probe.createWritable!=="function")throw Error("Dieser Browser kann das große Landschaftspaket noch nicht auf Browser-Speicher schreiben. Nutze einen aktuellen Browser oder GeoCraft auf dem Desktop.");
        try{new DecompressionStream("deflate-raw");}catch{throw Error("Dieser Browser kann das Landschaftspaket noch nicht auspacken. Bitte einen aktuellen Browser oder GeoCraft auf dem Desktop verwenden.");}
      }finally{await directory.removeEntry("write-check").catch(()=>{});}
    }
    async status(){
      try{
        if((await this.getFiles()).length)return{status:"ready",available:true,progress:100,message:"Die Landschaft liegt auf diesem Gerät bereit und wird beim nächsten Weltbau verwendet."};
        await this.capabilities();
        if(this.locks?.query){
          try{
            const locks=await this.locks.query();
            if(locks.held?.some(lock=>lock.name==="geocraft-tlm-download"))return{status:"downloading",available:false,progress:0,message:"Das Landschaftspaket wird in einem anderen GeoCraft-Tab geladen. Du kannst hier deine Welt vorbereiten."};
          }catch{/* Lock inspection is optional; actual disk contents remain authoritative. */}
        }
        const partial=await this.json("partial.json");
        return{status:partial?"paused":"missing",available:false,progress:0,message:partial?"Ein Download wartet auf Fortsetzung. Öffne den Landschaftsrucksack, wenn es weitergehen soll.":"Das Landschaftspaket ist auf diesem Gerät noch nicht vorhanden."};
      }catch(error){return{status:"unsupported",available:false,progress:0,message:error.message,error:error.message};}
    }
    emit(status,progress,message,error=null){this.notify({status,available:status==="ready",progress,message,error});}
    cancel(){this.controller?.abort();}
    async request(url,options={}){
      checkAbort(this.controller?.signal);
      const timeout=setTimeout(()=>this.controller?.abort(),45000);
      try{return await this.fetch(official(url),{credentials:"omit",redirect:"error",...options,signal:this.controller?.signal});}
      finally{clearTimeout(timeout);}
    }
    async range(url,start,end){
      if(start<0||end<start||end-start+1>MAX_DIRECTORY)throw Error("Ungültiger Archivabschnitt.");
      const response=await this.request(url,{headers:{Range:`bytes=${start}-${end}`}});
      const rangeHeader=response.headers.get("Content-Range");
      const match=/^bytes (\d+)-(\d+)\/(\d+)$/.exec(rangeHeader||"");
      // swisstopo exposes Content-Length through CORS but currently not
      // Content-Range. Still require HTTP206 and an exactly bounded body;
      // validate the range whenever visible, then verify ZIP sizes and CRC.
      if(response.status!==206||(rangeHeader&&(!match||Number(match[1])!==start||Number(match[2])!==end||Number(match[3])<=end))){await response.body?.cancel();throw Error("Der Landschaftsserver liefert gerade keine passenden Teilabschnitte. Bitte später erneut versuchen.");}
      const data=await bytes(response.body,end-start+1,this.controller.signal);if(data.length!==end-start+1)throw Error("Ein Archivabschnitt ist unvollständig.");return data;
    }
    async asset(){
      const response=await this.request(CATALOG);if(!response.ok)throw Error(`Der Landschaftskatalog ist gerade nicht erreichbar (HTTP ${response.status}).`);
      const data=await response.json(),candidates=[];
      for(const item of data.features||[])for(const [key,asset] of Object.entries(item.assets||{})){
        const href=String(asset.href||"");if(!/\.gpkg\.zip(?:\?|$)/i.test(href)||/_21781|_4326/.test(href)||![undefined,null,2056].includes(asset["proj:epsg"]))continue;
        candidates.push({url:official(href),date:String(item.properties?.datetime||item.properties?.start_datetime||item.id||""),size:Number(asset["file:size"]||0),id:key});
      }
      candidates.sort((a,b)=>b.date.localeCompare(a.date)||a.url.localeCompare(b.url));
      const result=candidates[0];if(!result)throw Error("Im Landschaftskatalog wurde gerade kein passendes GeoPackage gefunden.");
      const head=await this.request(result.url,{method:"HEAD"});if(!head.ok)throw Error("Die Größe des Landschaftspakets konnte nicht geprüft werden.");
      result.size=Number(head.headers.get("Content-Length")||result.size);result.etag=head.headers.get("ETag")||"";
      if(!Number.isSafeInteger(result.size)||result.size<22||result.size>MAX_ARCHIVE)throw Error("Für das Landschaftspaket fehlt eine verlässliche Größenangabe.");
      return result;
    }
    async downloadArchive(asset){
      const dir=await this.folder(),existing=await this.json("partial.json"),handle=await dir.getFileHandle("landscape.zip.part",{create:true});
      let offset=0;if(existing?.url===asset.url&&existing.size===asset.size&&existing.etag===asset.etag)offset=(await handle.getFile()).size;
      if(offset>asset.size)offset=0;
      await this.writeJSON("partial.json",{version:1,...asset});
      if(offset===asset.size)return await handle.getFile();
      const headers=offset?{Range:`bytes=${offset}-`,...(asset.etag?{"If-Range":asset.etag}:{})}:{};
      const response=await this.request(asset.url,{headers});
      if(offset&&response.status===200)offset=0;
      const rangeHeader=response.headers.get("Content-Range"),match=/^bytes (\d+)-(\d+)\/(\d+)$/.exec(rangeHeader||"");
      if(!response.ok||(offset&&(response.status!==206||(rangeHeader&&(!match||Number(match[1])!==offset||Number(match[2])!==asset.size-1||Number(match[3])!==asset.size))))){await response.body?.cancel();throw Error(`Der Landschaftsdownload konnte nicht fortgesetzt werden (HTTP ${response.status}).`);}
      if(!offset&&response.status!==200){await response.body?.cancel();throw Error("Die Datenquelle hat kein vollständiges Landschaftspaket geliefert.");}
      const contentLength=Number(response.headers.get("Content-Length")||0);if(contentLength&&contentLength!==asset.size-offset){await response.body?.cancel();throw Error("Die Größe des Landschaftspakets hat sich verändert. Bitte erneut versuchen.");}
      let writer;
      try{writer=await handle.createWritable({keepExistingData:offset>0});}
      catch(error){await response.body?.cancel().catch(()=>{});throw error;}
      const reader=response.body.getReader();let received=offset,last=0;
      try{
        if(offset)await writer.seek(offset);
        while(true){
          checkAbort(this.controller.signal);const timer=setTimeout(()=>this.controller.abort(),45000);let chunk;
          try{chunk=await reader.read();}finally{clearTimeout(timer);}
          if(chunk.done)break;received+=chunk.value.length;if(received>asset.size)throw Error("Das Landschaftspaket ist größer als angekündigt.");
          await writer.write(chunk.value);
          if(Date.now()-last>250){last=Date.now();this.emit("downloading",Math.min(75,received/asset.size*75),`Der Landschaftsrucksack wird gepackt: ${(received/GIB).toFixed(2)} von ${(asset.size/GIB).toFixed(2)} GB. Du kannst schon deine Welt aussuchen.`);}
        }
        await writer.close();if(received!==asset.size)throw Error("Die Verbindung wurde unterbrochen. Der Download kann später fortgesetzt werden.");
      }catch(error){await writer.close().catch(()=>{});await reader.cancel().catch(()=>{});throw error;}
      finally{reader.releaseLock();}
      return await handle.getFile();
    }
    async unpack(archive,entry){
      const header=new DataView(await archive.slice(entry.offset,entry.offset+30).arrayBuffer());
      if(header.getUint32(0,true)!==0x04034b50||header.getUint16(8,true)!==entry.method||(header.getUint16(6,true)&1))throw Error("Die Landschaftsdatei hat einen ungültigen ZIP-Kopf.");
      const start=entry.offset+30+header.getUint16(26,true)+header.getUint16(28,true);
      if(start+entry.compressed>archive.size)throw Error("Die Landschaftsdatei ist unvollständig.");
      let stream=archive.slice(start,start+entry.compressed).stream();
      if(entry.method===8){try{stream=stream.pipeThrough(new DecompressionStream("deflate-raw"));}catch{throw Error("Dieser Browser kann das Landschaftspaket noch nicht auspacken. Bitte einen aktuellen Browser oder GeoCraft auf dem Desktop verwenden.");}}
      const handle=await(await this.folder()).getFileHandle("landscape.gpkg",{create:true}),writer=await handle.createWritable(),reader=stream.getReader();
      let written=0,checksum=0,last=0;
      try{
        while(true){checkAbort(this.controller.signal);const next=await reader.read();if(next.done)break;written+=next.value.length;if(written>entry.size)throw Error("Die Landschaftsdatei ist unerwartet groß.");checksum=crc32(next.value,checksum);await writer.write(next.value);if(Date.now()-last>300){last=Date.now();this.emit("extracting",75+written/entry.size*24,"Die Landschaft wird ausgepackt und geprüft. Gleich sind ihre kleinen Details bereit.");}}
        if(written!==entry.size||checksum!==entry.crc){const error=Error("Das Landschaftspaket ist beschädigt. Bitte den Download erneut starten.");error.invalidArchive=true;throw error;}
        await writer.close();
        const file=await handle.getFile();if(decoder.decode(await file.slice(0,16).arrayBuffer())!=="SQLite format 3\0")throw Error("Die Landschaftsdatei ist kein gültiges GeoPackage.");
        return file;
      }catch(error){await writer.abort().catch(()=>{});await reader.cancel().catch(()=>{});throw error;}
      finally{reader.releaseLock();}
    }
    async run(){
      this.controller=new AbortController();
      try{
        if((await this.getFiles()).length){this.emit("ready",100,"Die Landschaft ist auf diesem Gerät schon vorhanden.");return;}
        await this.capabilities();
        this.emit("downloading",0,"Wir suchen das aktuelle Landschaftspaket der Schweiz.");
        const asset=await this.asset(),entry=await zipEntry((start,end)=>this.range(asset.url,start,end),asset.size);
        const estimate=await this.storage.estimate?.();
        const partial=await this.json("partial.json");let reused=0;
        if(partial?.url===asset.url&&partial.size===asset.size&&partial.etag===asset.etag){
          try{reused=Math.min(asset.size,(await(await(await this.folder()).getFileHandle("landscape.zip.part")).getFile()).size);}catch{/* No reusable bytes remain. */}
        }
        // A writable stream stages a replacement while the old partial file
        // still exists. After commit that duplicate goes away before unpacking.
        const extraNeeded=reused===asset.size?entry.size:Math.max(asset.size,asset.size+entry.size-reused);
        if(estimate?.quota&&extraNeeded>estimate.quota-(estimate.usage||0))throw Error("Für das große Landschaftspaket ist im Browser nicht genug Platz. Gib Speicher frei oder verwende GeoCraft auf dem Desktop. Du kannst auch mit weniger Details weiterbauen.");
        await this.storage.persist?.().catch(()=>false);
        const archive=await this.downloadArchive(asset);
        // Re-read the actual downloaded directory, not just the earlier network
        // view, before validating the decompressed member against its own CRC.
        let actual;
        try { actual=await zipEntry(async(start,end)=>new Uint8Array(await archive.slice(start,end+1).arrayBuffer()),archive.size); }
        catch(error){error.invalidArchive=true;throw error;}
        if(actual.size!==entry.size||actual.crc!==entry.crc||actual.name!==entry.name){const error=Error("Das Landschaftspaket hat sich während des Downloads verändert.");error.invalidArchive=true;throw error;}
        await this.unpack(archive,actual);checkAbort(this.controller.signal);
        await this.writeJSON("ready.json",{version:1,file:"landscape.gpkg",size:actual.size,crc32:actual.crc,url:asset.url,date:asset.date,completed:new Date().toISOString()});
        const directory=await this.folder();await directory.removeEntry("partial.json").catch(()=>{});await directory.removeEntry("landscape.zip.part").catch(()=>{});
        this.emit("ready",100,"Die Landschaft liegt jetzt auf diesem Gerät bereit. Beim nächsten Weltbau kommen ihre Details mit.");
      }catch(error){
        if(error.invalidArchive){const directory=await this.folder();await directory.removeEntry("partial.json").catch(()=>{});await directory.removeEntry("landscape.zip.part").catch(()=>{});}
        const paused=error.name==="AbortError";
        this.emit(paused?"paused":"failed",0,paused?"Der Landschaftsdownload pausiert. Du kannst weiterbauen und ihn später fortsetzen.":error.name==="QuotaExceededError"?"Im Browser ist nicht genug Speicher frei. Du kannst mit weniger Details weiterbauen oder GeoCraft auf dem Desktop verwenden.":error.message,error.message);
      }finally{this.controller=null;}
    }
    async start(){
      if(this.controller)return;
      if(this.locks?.request){await this.locks.request("geocraft-tlm-download",{ifAvailable:true},async lock=>{if(!lock){this.emit("paused",0,"Das Landschaftspaket wird bereits in einem anderen GeoCraft-Tab geladen. Bitte dort fortsetzen.");return;}await this.run();});}
      else await this.run();
    }
  }
  root.GeoCraftTLM={Cache,crc32,parseDirectory,zipEntry,CATALOG};
  if(typeof module!=="undefined"&&module.exports)module.exports=root.GeoCraftTLM;
})(globalThis);
