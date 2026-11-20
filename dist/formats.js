/* Binary formats: Java Anvil, little-endian Bedrock NBT, LevelDB WAL and ZIP STORE.
 * Native browser APIs only. The Bedrock world database uses an original LevelDB
 * journal and manifest, not a Java conversion. Pure functions for testability.
 */
import {PALETTE,B,MIN_Y,MAX_Y} from "./core.js";
const TE=new TextEncoder();
const u16=(v,le=false)=>{const a=new Uint8Array(2);new DataView(a.buffer).setUint16(0,v,le);return a;};
const u32=(v,le=false)=>{const a=new Uint8Array(4);new DataView(a.buffer).setUint32(0,v>>>0,le);return a;};
const i32=(v,le=false)=>{const a=new Uint8Array(4);new DataView(a.buffer).setInt32(0,v|0,le);return a;};
const i64=(v,le=false)=>{const a=new Uint8Array(8);const x=BigInt(v);new DataView(a.buffer).setBigInt64(0,x,le);return a;};
const f32=(v,le=false)=>{const a=new Uint8Array(4);new DataView(a.buffer).setFloat32(0,v,le);return a;};
const f64=(v,le=false)=>{const a=new Uint8Array(8);new DataView(a.buffer).setFloat64(0,v,le);return a;};
function concat(parts){const len=parts.reduce((s,p)=>s+p.length,0),out=new Uint8Array(len);let n=0;for(const p of parts){out.set(p,n);n+=p.length;}return out;}
export const T={
 byte:v=>[1,v],int:v=>[3,v],long:v=>[4,v],float:v=>[5,v],double:v=>[6,v],
 string:v=>[8,v],list:(kind,data)=>[9,[kind,data]],compound:v=>[10,v],intArray:v=>[11,v],longArray:v=>[12,v]
};
function utf8(v,le){const b=TE.encode(v);return concat([u16(b.length,le),b]);}
function javaString(v){
  // NBT uses modified UTF-8, also encoding NUL and surrogate code units.
  const out=[];for(let i=0;i<v.length;i++){const c=v.charCodeAt(i);
    if(c>0&&c<128)out.push(c);
    else if(c<2048)out.push(0xc0|(c>>6),0x80|(c&63));
    else out.push(0xe0|(c>>12),0x80|((c>>6)&63),0x80|(c&63));
  }
  return concat([u16(out.length),Uint8Array.from(out)]);
}
function payload(tag,le=false){
  const [type,v]=tag;
  switch(type){
    case 1:return Uint8Array.of(v&255);
    case 2:return u16(v,le);
    case 3:return i32(v,le);
    case 4:return i64(v,le);
    case 5:return f32(v,le);
    case 6:return f64(v,le);
    case 7:return concat([i32(v.length,le),Uint8Array.from(v)]);
    case 8:return le?utf8(v,true):javaString(v);
    case 9:return concat([Uint8Array.of(v[0]),i32(v[1].length,le),...v[1].map(x=>payload([v[0],x],le))]);
    case 10:return concat([...Object.entries(v).map(([k,item])=>
      concat([Uint8Array.of(item[0]),le?utf8(k,true):javaString(k),payload(item,le)])),Uint8Array.of(0)]);
    case 11:return concat([i32(v.length,le),...v.map(n=>i32(n,le))]);
    case 12:return concat([i32(v.length,le),...v.map(n=>i64(n,le))]);
    default:throw Error("NBT tag "+type);
  }
}
export function nbt(root,le=false){return concat([Uint8Array.of(10,0,0),payload(T.compound(root),le)]);}
export function levelJava(name,spawn,s){
  const over={
    type:T.string("minecraft:overworld"),
    generator:T.compound({type:T.string("minecraft:flat"),settings:T.compound({
      biome:T.string("minecraft:plains"),lakes:T.byte(0),features:T.byte(0),
      layers:T.list(10,[{height:T.int(1),block:T.string("minecraft:air")}]),
      structure_overrides:T.list(8,[])
    })})
  };
  const noise=(dimension)=>({
    type:T.string("minecraft:"+dimension),
    generator:T.compound({type:T.string("minecraft:noise"),settings:T.string("minecraft:"+dimension),
      biome_source:T.compound(dimension==="the_end"?
        {type:T.string("minecraft:the_end")}:
        {type:T.string("minecraft:multi_noise"),preset:T.string("minecraft:nether")})})
  });
  const survival=s.gameMode==="survival";
  const dimensions={
    "minecraft:overworld":T.compound(over),
    "minecraft:the_nether":T.compound(noise("nether")),
    "minecraft:the_end":T.compound(noise("the_end"))
  };
  const data={
    DataVersion:T.int(3700),version:T.int(19133),
    Version:T.compound({Id:T.int(3700),Name:T.string("1.20.4"),Series:T.string("main"),Snapshot:T.byte(0)}),
    LevelName:T.string(name),LastPlayed:T.long(0),Time:T.long(6000),DayTime:T.long(6000),
    GameType:T.int(survival?0:1),hardcore:T.byte(0),Difficulty:T.byte(survival?1:0),
    DifficultyLocked:T.byte(0),allowCommands:T.byte(survival?0:1),initialized:T.byte(1),
    SpawnX:T.int(spawn[0]),SpawnY:T.int(spawn[1]),SpawnZ:T.int(spawn[2]),SpawnAngle:T.float(0),
    raining:T.byte(0),thundering:T.byte(0),rainTime:T.int(0),thunderTime:T.int(0),clearWeatherTime:T.int(1200000),
    WasModded:T.byte(0),ServerBrands:T.list(8,["vanilla"]),
    GameRules:T.compound({
      doDaylightCycle:T.string(String(survival)),doWeatherCycle:T.string(String(survival)),
      doMobSpawning:T.string(String(survival)),doFireTick:T.string("false"),
      randomTickSpeed:T.string(survival?"3":"0"),spawnRadius:T.string("0"),
      keepInventory:T.string(survival?"false":"true")
    }),
    WorldGenSettings:T.compound({seed:T.long(s.seed),generate_features:T.byte(0),
      bonus_chest:T.byte(0),dimensions:T.compound(dimensions)}),
    DataPacks:T.compound({Enabled:T.list(8,["vanilla"]),Disabled:T.list(8,[])})
  };
  return nbt({Data:T.compound(data)});
}
function paletteState(id){
  const [name,props]=PALETTE[id];
  const result={Name:T.string("minecraft:"+name)};
  if(Object.keys(props).length)result.Properties=T.compound(Object.fromEntries(
    Object.entries(props).map(([k,v])=>[k,T.string(v)])));
  return result;
}
function sectionData(chunk,sy){
  const data=chunk.sections.get(sy);
  return data||new Uint8Array(4096);
}
function sectionPalette(data){
  const entries=[...new Set(data)].sort((a,b)=>a-b);
  return {entries,indices:entries.length===1?null:data.map(n=>entries.indexOf(n))};
}
function packed64(indices,bits){
  const per=Math.floor(64/bits),words=Array(Math.ceil(indices.length/per)).fill(0n);
  for(let i=0;i<indices.length;i++)words[Math.floor(i/per)]|=BigInt(indices[i])<<BigInt((i%per)*bits);
  return words.map(n=>BigInt.asIntN(64,n));
}
export function javaChunk(chunk){
  const sections=[];
  for(let sy=-4;sy<=19;sy++){
    const {entries,indices}=sectionPalette(sectionData(chunk,sy));
    const states={palette:T.list(10,entries.map(paletteState))};
    if(indices)states.data=T.longArray(packed64(indices,Math.max(4,Math.ceil(Math.log2(entries.length)))));
    sections.push({
      Y:T.byte(sy),block_states:T.compound(states),
      biomes:T.compound({palette:T.list(8,["minecraft:plains"])})
    });
  }
  // Standard heightmap is packed 9-bit values, measured from -64.
  const heights=packed64(Array.from(chunk.tops,n=>Math.max(0,n-MIN_Y)),9);
  return nbt({
    DataVersion:T.int(3700),xPos:T.int(chunk.cx),zPos:T.int(chunk.cz),yPos:T.int(-4),
    Status:T.string("minecraft:full"),LastUpdate:T.long(0),InhabitedTime:T.long(0),isLightOn:T.byte(0),
    sections:T.list(10,sections),
    Heightmaps:T.compound({WORLD_SURFACE:T.longArray(heights),MOTION_BLOCKING:T.longArray(heights)}),
    block_entities:T.list(10,[]),block_ticks:T.list(10,[]),fluid_ticks:T.list(10,[]),
    PostProcessing:T.list(9,Array.from({length:24},()=>[2,[]])),
    structures:T.compound({starts:T.compound({}),References:T.compound({})})
  });
}
async function zlib(data){
  if(typeof CompressionStream==="undefined")throw Error("This browser has no CompressionStream support.");
  return new Uint8Array(await new Response(new Blob([data]).stream().pipeThrough(new CompressionStream("deflate"))).arrayBuffer());
}
export class AnvilRegion {
  constructor(rx,rz){this.rx=rx;this.rz=rz;this.locations=new Uint8Array(4096);this.sectors=2;this.parts=[new Uint8Array(8192)];}
  async add(cx,cz,data) {
    const compressed=await zlib(data),length=compressed.length+1;
    const raw=concat([u32(length),Uint8Array.of(2),compressed]);
    const n=Math.ceil(raw.length/4096);
    if(n>255)throw Error("Chunk exceeds 255 Anvil sectors.");
    const slot=((cx&31)+((cz&31)*32))*4;
    this.locations.set([(this.sectors>>>16)&255,(this.sectors>>>8)&255,this.sectors&255,n],slot);
    const aligned=new Uint8Array(n*4096);aligned.set(raw);this.parts.push(aligned);this.sectors+=n;
  }
  finish(){
    const header=new Uint8Array(8192);header.set(this.locations);this.parts[0]=header;
    return new Blob(this.parts,{type:"application/octet-stream"});
  }
}
function entityTag(mob,seed,n){
  const uid=[hash32(mob.x,mob.z,n,seed),hash32(mob.x,mob.z,n+100,seed),hash32(mob.x,mob.z,n+200,seed),hash32(mob.x,mob.z,n+300,seed)];
  return {id:T.string("minecraft:"+mob.type),UUID:T.intArray(uid),
    Pos:T.list(6,[mob.x+0.5,mob.y,mob.z+0.5]),
    Motion:T.list(6,[0,0,0]),Rotation:T.list(5,[0,0]),
    Health:T.float(20),OnGround:T.byte(1),Invulnerable:T.byte(0),
    NoAI:T.byte(0),PersistenceRequired:T.byte(1)};
}
function hash32(x,z,n,seed){
  let v=(Math.imul(x,0x9e3779b1)^Math.imul(z,0x85ebca77)^Math.imul(n,0xc2b2ae3d)^seed)|0;
  v=Math.imul(v^(v>>>16),0x7feb352d);return (v^(v>>>15))|0;
}
export function javaEntities(cx,cz,mobs,seed){
  return nbt({DataVersion:T.int(3700),Position:T.intArray([cx,cz]),
    Entities:T.list(10,mobs.map((m,i)=>entityTag(m,seed,i)))});
}
// Bedrock block compatibility mapping from the existing Python exporter.
const ALIAS={
 grass_block:["grass",{}],bricks:["brick_block",{}],
 snow_block:["snow",{}],dirt:["dirt",{dirt_type:T.string("normal")}],
 stone_bricks:["stonebrick",{stone_brick_type:T.string("default")}],
 sand:["sand",{sand_type:T.string("normal")}],
 bedrock:["bedrock",{infiniburn_bit:T.byte(0)}],
 water:["water",{liquid_depth:T.int(0)}],
 oak_log:["oak_log",{pillar_axis:T.string("y")}],
 spruce_log:["spruce_log",{pillar_axis:T.string("y")}],
 oak_leaves:["leaves",{old_leaf_type:T.string("oak"),persistent_bit:T.byte(1),update_bit:T.byte(0)}],
 spruce_leaves:["leaves",{old_leaf_type:T.string("spruce"),persistent_bit:T.byte(1),update_bit:T.byte(0)}],
 fern:["tallgrass",{tall_grass_type:T.string("fern")}],
 seagrass:["seagrass",{sea_grass_type:T.string("default")}],
 kelp:["kelp",{kelp_age:T.int(20)}]
};
function bedrockState(id){
  const name=PALETTE[id][0],entry=ALIAS[name]||[name,{}];
  return nbt({name:T.string("minecraft:"+entry[0]),states:T.compound(entry[1]),version:T.int(18100737)},true);
}
function pack32(indices,bits){
  const per=Math.floor(32/bits),words=new Uint32Array(Math.ceil(indices.length/per));
  for(let i=0;i<indices.length;i++)words[Math.floor(i/per)]|=indices[i]<<((i%per)*bits);
  return new Uint8Array(words.buffer);
}
export function bedrockSection(chunk,sy){
  const source=sectionData(chunk,sy);
  // Bedrock order: X, Z, Y.
  const reordered=new Uint8Array(4096);
  for(let y=0;y<16;y++)for(let z=0;z<16;z++)for(let x=0;x<16;x++)
    reordered[(x*16+z)*16+y]=source[(y*16+z)*16+x];
  const {entries,indices}=sectionPalette(reordered);
  const wet=entries.some(id=>id===B.seagrass||id===B.kelp);
  const storage=()=>{
    if(entries.length===1)return concat([Uint8Array.of(0),bedrockState(entries[0])]);
    const bits=[1,2,3,4,5,6,8,16].find(n=>entries.length<=2**n);
    return concat([Uint8Array.of(bits*2),pack32(indices,bits),i32(entries.length,true),
      ...entries.map(bedrockState)]);
  };
  if(!wet)return concat([Uint8Array.of(9,1,sy&255),storage()]);
  const fluid=reordered.map(n=>n===B.seagrass||n===B.kelp?1:0);
  const second=concat([Uint8Array.of(2),pack32(fluid,1),i32(2,true),bedrockState(B.air),bedrockState(B.water)]);
  return concat([Uint8Array.of(9,2,sy&255),storage(),second]);
}
export function bedrockChunkRecords(chunk){
  const prefix=concat([i32(chunk.cx,true),i32(chunk.cz,true)]);
  const heights=new Uint8Array(512),dv=new DataView(heights.buffer);
  for(let i=0;i<256;i++)dv.setInt16(i*2,chunk.tops[i],true);
  const biome=concat(Array.from({length:24},()=>concat([Uint8Array.of(0),i32(1,true)])));
  const records=[
    [concat([prefix,Uint8Array.of(44)]),Uint8Array.of(40)],
    [concat([prefix,Uint8Array.of(118)]),Uint8Array.of(7)],
    [concat([prefix,Uint8Array.of(43)]),concat([heights,biome])],
    [concat([prefix,Uint8Array.of(54)]),i32(2,true)],
    [concat([prefix,Uint8Array.of(61)]),Uint8Array.of(0)],
    [concat([prefix,Uint8Array.of(64)]),Uint8Array.of(0,0)]
  ];
  for(let sy=-4;sy<=19;sy++)records.push([concat([prefix,Uint8Array.of(47,sy&255)]),bedrockSection(chunk,sy)]);
  return records;
}
function varint(v){const out=[];do{let b=v&127;v=Math.floor(v/128);if(v)b|=128;out.push(b);}while(v);return Uint8Array.from(out);}
function lengthPrefixed(data){return concat([varint(data.length),data]);}
const CRC_TABLE=Array.from({length:256},(_,i)=>{let c=i;for(let j=0;j<8;j++)c=(c>>>1)^((c&1)?0x82f63b78:0);return c>>>0;});
export function crc32c(data){
  let c=0xffffffff;for(const b of data)c=CRC_TABLE[(c^b)&255]^(c>>>8);
  return (c^0xffffffff)>>>0;
}
function maskedCRC(data){const v=crc32c(data);return ((((v>>>15)|(v<<17))>>>0)+0xa282ead8)>>>0;}
export class LogWriter{
  constructor(){this.parts=[];this.offset=0;this.size=0;}
  add(bytes){
    let pos=0,first=true;
    while(first||pos<bytes.length){
      let remain=32768-this.offset;
      if(remain<7){this.parts.push(new Uint8Array(remain));this.size+=remain;this.offset=0;remain=32768;}
      const n=Math.min(remain-7,bytes.length-pos);
      const last=(pos+n===bytes.length),kind=first&&last?1:first?2:last?4:3;
      const fragment=bytes.subarray(pos,pos+n),header=concat([u32(maskedCRC(concat([Uint8Array.of(kind),fragment])),true),u16(n,true),Uint8Array.of(kind)]);
      this.parts.push(header,fragment);this.size+=header.length+fragment.length;
      this.offset=(this.offset+header.length+fragment.length)%32768;
      pos+=n;first=false;
    }
  }
  finish(){return new Blob(this.parts,{type:"application/octet-stream"});}
}
export class BedrockDB {
  constructor(){this.log=new LogWriter();this.sequence=0;}
  add(records){
    const parts=[i64(this.sequence+1,true),u32(records.length,true)];
    for(const [key,value] of records)parts.push(Uint8Array.of(1),lengthPrefixed(key),lengthPrefixed(value));
    this.log.add(concat(parts));this.sequence+=records.length;
  }
  finish(){
    const manifest=new LogWriter();
    manifest.add(concat([
      Uint8Array.of(1),lengthPrefixed(TE.encode("leveldb.BytewiseComparator")),
      Uint8Array.of(2),varint(2),Uint8Array.of(3),varint(3),
      Uint8Array.of(4),varint(this.sequence)
    ]));
    return {"db/000002.log":this.log.finish(),"db/MANIFEST-000001":manifest.finish(),
      "db/CURRENT":TE.encode("MANIFEST-000001\n")};
  }
}
export function bedrockLevel(name,spawn,s){
  const survival=s.gameMode==="survival";
  const flat={biome_id:1,block_layers:[{block_name:"minecraft:air",count:1}],encoding_version:6,structure_options:null,world_version:"version.post_1_18"};
  const level={
    LevelName:T.string(name),StorageVersion:T.int(10),
    lastOpenedWithVersion:T.list(3,[1,20,50,0,0]),
    MinimumCompatibleClientVersion:T.list(3,[1,20,50,0,0]),
    baseGameVersion:T.string("1.20.50"),InventoryVersion:T.string("1.20.50"),
    LastPlayed:T.long(0),RandomSeed:T.long(s.seed),
    Generator:T.int(2),FlatWorldLayers:T.string(JSON.stringify(flat)),
    GameType:T.int(survival?0:1),ForceGameType:T.byte(1),
    Difficulty:T.int(survival?1:0),
    SpawnX:T.int(spawn[0]),SpawnY:T.int(spawn[1]),SpawnZ:T.int(spawn[2]),
    Time:T.long(6000),currentTick:T.long(0),WorldStartCount:T.long(1),
    commandsEnabled:T.byte(survival?0:1),hasBeenLoadedInCreative:T.byte(survival?0:1),
    immutableWorld:T.byte(0),isFromLockedTemplate:T.byte(0),
    isWorldTemplateOptionLocked:T.byte(0),educationFeaturesEnabled:T.byte(0),eduOffer:T.int(0),
    dodaylightcycle:T.byte(survival?1:0),doweathercycle:T.byte(survival?1:0),
    domobspawning:T.byte(survival?1:0),dofiretick:T.byte(0),
    randomtickspeed:T.int(survival?3:0),keepinventory:T.byte(survival?0:1),
    spawnradius:T.int(0),rainLevel:T.float(0),lightningLevel:T.float(0),
    spawnMobs:T.byte(survival?1:0),MultiplayerGame:T.byte(1),MultiplayerGameIntent:T.byte(1),
    isSingleUseWorld:T.byte(0),isCreatedInEditor:T.byte(0),NetherScale:T.int(8),
    prid:T.string(""),worldPolicies:T.compound({})
  };
  const binary=nbt(level,true);
  return concat([i32(10,true),i32(binary.length,true),binary]);
}
export class ZipBuilder{
  constructor(){this.files=[];this.offset=0;}
  add(path,data){
    const bytes=TE.encode(path),size=data instanceof Blob?data.size:data.byteLength;
    if(size>0xffffffff)throw Error("ZIP entry exceeds 4 GiB; reduce world size.");
    const local=concat([u32(0x04034b50,true),u16(20,true),u16(0,true),
      u16(0,true),u16(0,true),u16(0,true),u32(0,true),u32(size,true),u32(size,true),
      u16(bytes.length,true),u16(0,true),bytes]);
    this.files.push({path,bytes,size,data,local,offset:this.offset});
    this.offset+=local.length+size;
    if(this.offset>=0xffffffff)throw Error("Standard ZIP limit (4 GiB) exceeded. Reduce world size.");
  }
  async finish(){
    // Stored ZIP entries require CRC before local header, so calculate each here.
    let crcMap=[];
    for(const file of this.files)crcMap.push(await crc32(file.data));
    const local=[],central=[];
    for(let i=0;i<this.files.length;i++){
      const f=this.files[i],crc=crcMap[i];
      f.local.set(u32(crc,true),14);
      local.push(f.local,f.data);
      central.push(concat([u32(0x02014b50,true),u16(20,true),u16(20,true),u16(0,true),
        u16(0,true),u16(0,true),u16(0,true),u32(crc,true),u32(f.size,true),u32(f.size,true),
        u16(f.bytes.length,true),u16(0,true),u16(0,true),u16(0,true),u16(0,true),
        u32(0,true),u32(f.offset,true),f.bytes]));
    }
    const directory=new Blob(central),count=this.files.length;
    if(count>65535)throw Error("Too many ZIP files.");
    const footer=concat([u32(0x06054b50,true),u16(0,true),u16(0,true),
      u16(count,true),u16(count,true),u32(directory.size,true),u32(this.offset,true),u16(0,true)]);
    return new Blob([...local,directory,footer],{type:"application/zip"});
  }
}
const IEEE_CRC_TABLE=Array.from({length:256},(_,i)=>{let c=i;for(let j=0;j<8;j++)c=(c>>>1)^((c&1)?0xedb88320:0);return c>>>0;});
async function crc32(data){
  let c=0xffffffff;
  const bytes=data instanceof Blob?new Uint8Array(await data.arrayBuffer()):data;
  for(const b of bytes)c=IEEE_CRC_TABLE[(c^b)&255]^(c>>>8);
  return (c^0xffffffff)>>>0;
}
