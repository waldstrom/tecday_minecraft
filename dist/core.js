/* GeoCraft Browser: deterministic synthetic terrain and shared Java/Bedrock voxel source.
 * All coordinates are Minecraft block coordinates, not Swiss national coordinates.
 * No server requests, native packages or randomness without the supplied world seed.
 */
export const MIN_Y=-64, MAX_Y=319, SEA=58;
export const B={
  air:0,grass:1,dirt:2,stone:3,bedrock:4,water:5,sand:6,gravel:7,
  oak_log:8,oak_leaves:9,spruce_log:10,spruce_leaves:11,
  bricks:12,glass:13,planks:14,stone_bricks:15,glowstone:16,
  seagrass:17,kelp:18,sea_lantern:19,iron_ore:20,coal_ore:21,
  diamond_ore:22,fern:23,mushroom:24,azalea:25,ice:26,
  snow:27,amethyst:28,cobblestone:29,clay:30,red_terracotta:31
};
export const PALETTE=[
  ["air",{}],["grass_block",{snowy:"false"}],["dirt",{}],["stone",{}],
  ["bedrock",{}],["water",{level:"0"}],["sand",{}],["gravel",{}],
  ["oak_log",{axis:"y"}],["oak_leaves",{distance:"1",persistent:"true",waterlogged:"false"}],
  ["spruce_log",{axis:"y"}],["spruce_leaves",{distance:"1",persistent:"true",waterlogged:"false"}],
  ["bricks",{}],["white_stained_glass",{}],["spruce_planks",{}],
  ["stone_bricks",{}],["glowstone",{}],["seagrass",{}],
  ["kelp",{age:"20"}],["sea_lantern",{}],["iron_ore",{}],
  ["coal_ore",{}],["diamond_ore",{}],["fern",{}],
  ["red_mushroom",{}],["azalea",{}],["ice",{}],["snow_block",{}],
  ["amethyst_block",{}],["cobblestone",{}],["clay",{}],["red_terracotta",{}]
];
const clamp=(n,lo,hi)=>Math.max(lo,Math.min(hi,n));
export function hash(x,z,y=0,seed=7139) {
  let v=(Math.imul(x|0,0x9e3779b1)^Math.imul(z|0,0x85ebca77)^Math.imul(y|0,0xc2b2ae3d)^(seed|0))|0;
  v=Math.imul(v^(v>>>16),0x7feb352d);
  v=Math.imul(v^(v>>>15),0x846ca68b);
  return (v^(v>>>16))>>>0;
}
export function rnd(x,z,y,seed){return hash(x,z,y,seed)/4294967296;}
function smooth(t){return t*t*(3-2*t);}
export function noise(x,z,size,seed){
  const ix=Math.floor(x/size), iz=Math.floor(z/size),tx=smooth(x/size-ix),tz=smooth(z/size-iz);
  const a=rnd(ix,iz,12,seed),b=rnd(ix+1,iz,12,seed);
  const c=rnd(ix,iz+1,12,seed),d=rnd(ix+1,iz+1,12,seed);
  return (a+(b-a)*tx)*(1-tz)+(c+(d-c)*tx)*tz;
}
export function riverX(z,seed){return Math.round(Math.sin((z+seed%180)*0.017)*42+Math.sin(z*0.004)*18);}
export function heightAt(x,z,s){
  if (s.heightmap?.pixels?.length) {
    const hm=s.heightmap,w=s.width,h=s.depth;
    const col=clamp(x+Math.floor(w/2),0,w-1),row=clamp(z+Math.floor(h/2),0,h-1);
    const ix=Math.floor(col*hm.width/w),iz=Math.floor(row*hm.height/h);
    return clamp(Math.round(38+hm.pixels[iz*hm.width+ix]*0.37),-48,270);
  }
  const seed=s.seed|0;
  const v=(noise(x,z,170,seed)-0.5)*62+(noise(x,z,56,seed+91)-0.5)*29+
    (noise(x,z,18,seed+293)-0.5)*8;
  let h=68+v;
  if (s.landscape==="islands") h-=20+15*(1-noise(x,z,260,seed+191));
  if (s.landscape==="mountains") h+=18+55*(noise(x,z,290,seed+723)-0.3);
  if (s.landscape==="plains") h=65+v*0.31;
  const offset=Math.abs(x-riverX(z,seed));
  if (offset<11) h=Math.min(h,SEA-3+(offset/11)*5);
  return clamp(Math.round(h),-40,260);
}
export function biomeAt(x,z,s){
  const h=heightAt(x,z,s);
  if(h<SEA) return "water";
  if(h>115) return "alpine";
  const n=noise(x,z,100,s.seed+777);
  return n<0.32?"grassland":n<0.76?"forest":"flowerland";
}
export function dimensions(s){
  const width=Number(s.width),depth=Number(s.depth);
  if(!Number.isInteger(width)||!Number.isInteger(depth)||width<16||depth<16||
      width>1024||depth>1024||width%16||depth%16) throw new RangeError("World must be 16–1024 blocks on each side, in multiples of 16.");
  if(!Number.isInteger(s.seed)||s.seed<0||s.seed>2147483647) throw new RangeError("Invalid world seed.");
  for(const k of ["wildlife","underwater","underground","buildings","bridges"]){
    if(!Number.isFinite(s[k])||s[k]<0||s[k]>6)throw new RangeError("Invalid domain intensity: "+k);
  }
  if(!Number.isInteger(s.mobs)||s.mobs<0||s.mobs>64)throw new RangeError("Creatures per chunk must be 0–64.");
  return {width,depth,chunks:width*depth/256};
}
export function mobBudget(s){
  const d=dimensions(s),wanted=d.chunks*s.mobs;
  const cap=clamp(Number(s.mobCap)||4096,0,262144);
  return {wanted,actual:Math.min(wanted,cap),cap,chunks:d.chunks};
}
function terrainBlock(y,top,under,s,x,z){
  if(y===MIN_Y || y===under)return B.bedrock;
  if(y<top-3)return B.stone;
  if(y<top)return B.dirt;
  if(top<SEA)return B.sand;
  if(top>115)return B.snow;
  return B.grass;
}
function hollow(x,y,z,s,top) {
  if(s.underground===0 || y>=top-6)return false;
  const n1=noise(x+y*.33,z-y*.21,23,s.seed+203);
  const n2=noise(x-y*.13,z+y*.29,15,s.seed+205);
  const tunnel=Math.abs(noise(x+y*.75,z-y*.32,60,s.seed+33)-0.5)<0.028*s.underground;
  return tunnel || (n1>0.83-0.032*s.underground&&n2>0.59);
}
export function buildChunk(cx,cz,s){
  dimensions(s);
  const x0=-Math.floor(s.width/2),z0=-Math.floor(s.depth/2);
  const sections=new Map(),tops=new Int16Array(256),biomes=new Uint8Array(256);
  const put=(x,y,z,id)=>{
    if(x<cx*16||x>=cx*16+16||z<cz*16||z>=cz*16+16||y<MIN_Y||y>MAX_Y)return;
    const sy=Math.floor(y/16),ly=y-sy*16;
    let chunk=sections.get(sy);
    if(!chunk){chunk=new Uint8Array(4096);sections.set(sy,chunk);}
    chunk[ly*256+(z-cz*16)*16+(x-cx*16)]=id;
  };
  const read=(x,y,z)=>{
    if(x<cx*16||x>=cx*16+16||z<cz*16||z>=cz*16+16)return B.air;
    const arr=sections.get(Math.floor(y/16));
    return arr?arr[((y%16)+16)%16*256+(z-cz*16)*16+(x-cx*16)]:B.air;
  };
  const seed=s.seed|0;
  for(let dz=0;dz<16;dz++)for(let dx=0;dx<16;dx++){
    const x=cx*16+dx,z=cz*16+dz;
    const index=dz*16+dx;
    if(x<x0||x>=x0+s.width||z<z0||z>=z0+s.depth)continue;
    const top=heightAt(x,z,s),floor=s.fullDepth?MIN_Y:Math.max(MIN_Y,top-14-Math.floor(s.underground*2));
    tops[index]=Math.max(top,top<SEA?SEA:top);
    const biome=biomeAt(x,z,s);biomes[index]={water:0,grassland:1,forest:2,flowerland:3,alpine:4}[biome];
    for(let y=floor;y<=top;y++){
      let block=terrainBlock(y,top,floor,s,x,z);
      if(block===B.stone && hollow(x,y,z,s,top))block=B.air;
      else if(block===B.stone&&y<top-6){
        const r=rnd(x,z,y,seed+720);
        if(r<0.0018)block=B.diamond_ore;
        else if(r<0.017)block=B.iron_ore;
        else if(r<0.038)block=B.coal_ore;
      }
      put(x,y,z,block);
    }
    if(top<SEA){
      if(s.underwater>0){
        if(rnd(x,z,17,seed)<s.underwater/14)put(x,top,z,B.clay);
        const r=rnd(x,z,19,seed);
        if(r<s.underwater/9)for(let y=top+1;y<Math.min(SEA,top+5);y++)put(x,y,z,y===top+1?B.kelp:B.seagrass);
        if(r>1-s.underwater/130)put(x,top+1,z,B.sea_lantern);
      }
      for(let y=top+1;y<=SEA;y++)if(read(x,y,z)===B.air)put(x,y,z,B.water);
    }else if(biome!=="alpine"&&s.wildlife>0){
      const r=rnd(x,z,20,seed);
      if(r<s.wildlife*0.07)put(x,top+1,z,r<0.06?B.fern:(r<0.12?B.mushroom:B.azalea));
    }
  }
  // Trees are generated by global 7-block cells including a halo. Trunks and
  // leaves that cross a chunk boundary are clipped and re-generated next door.
  if(s.wildlife>0) {
    const xa=Math.floor((cx*16-5)/7),xb=Math.floor((cx*16+20)/7);
    const za=Math.floor((cz*16-5)/7),zb=Math.floor((cz*16+20)/7);
    for(let iz=za;iz<=zb;iz++)for(let ix=xa;ix<=xb;ix++){
      const x=ix*7+1+hash(ix,iz,4,seed)%5,z=iz*7+1+hash(ix,iz,5,seed)%5;
      if(x<x0||x>=x0+s.width||z<z0||z>=z0+s.depth)continue;
      if(biomeAt(x,z,s)!=="forest"||rnd(ix,iz,6,seed)>Math.min(.96,s.wildlife*.155))continue;
      const top=heightAt(x,z,s),spruce=top>82||hash(ix,iz,7,seed)%3===0,ht=4+hash(ix,iz,8,seed)%5;
      for(let dy=1;dy<=ht;dy++)put(x,top+dy,z,spruce?B.spruce_log:B.oak_log);
      for(let dy=ht-2;dy<=ht+2;dy++){
        const rr=spruce?Math.max(1,3-Math.abs(dy-(ht-1))):2;
        for(let dx=-rr;dx<=rr;dx++)for(let dz=-rr;dz<=rr;dz++)
          if(dx*dx+dz*dz<=rr*rr+1 && (dx||dz||dy>ht))
            if(read(x+dx,top+dy,z+dz)===B.air)put(x+dx,top+dy,z+dz,spruce?B.spruce_leaves:B.oak_leaves);
      }
    }
  }
  // Self-contained village templates: interiors, floors, windows, roof, cellar.
  if(s.buildings>0){
    const size=52;
    for(let iz=Math.floor((cz*16-20)/size);iz<=Math.floor((cz*16+35)/size);iz++)
      for(let ix=Math.floor((cx*16-20)/size);ix<=Math.floor((cx*16+35)/size);ix++){
        if(rnd(ix,iz,40,seed)>Math.min(.94,s.buildings/7))continue;
        const x=ix*size+10+hash(ix,iz,41,seed)%30,z=iz*size+10+hash(ix,iz,42,seed)%30;
        if(x<x0+8||z<z0+8||x>=x0+s.width-8||z>=z0+s.depth-8)continue;
        const ground=heightAt(x,z,s);
        if(ground<SEA+2||ground>102)continue;
        const radius=4+hash(ix,iz,43,seed)%4,storeys=1+Math.min(4,Math.floor(s.buildings*0.75));
        const wallHeight=4*storeys,stone=hash(ix,iz,44,seed)%3===0;
        for(let dx=-radius;dx<=radius;dx++)for(let dz=-radius;dz<=radius;dz++){
          const edge=Math.abs(dx)===radius||Math.abs(dz)===radius;
          for(let dy=0;dy<=wallHeight+1;dy++){
            const yy=ground+dy,xx=x+dx,zz=z+dz;
            if(dy===0||dy%4===0&&dy<wallHeight)put(xx,yy,zz,B.planks);
            else if(dy===wallHeight+1)put(xx,yy,zz,stone?B.stone_bricks:B.red_terracotta);
            else if(edge){
              const window=(dy%4===2&&((Math.abs(dx)===radius&&dz%3===0)||(Math.abs(dz)===radius&&dx%3===0)));
              const doorway=(dz===radius&&dx===0&&dy<=2);
              put(xx,yy,zz,doorway?B.air:window?B.glass:stone?B.stone_bricks:B.bricks);
            }else put(xx,yy,zz,B.air);
          }
        }
        for(let dy=1;dy<wallHeight;dy++)if(dy%4!==0)put(x-radius+1,ground+dy,z-radius+1,B.planks);
        for(let k=-radius+1;k<=radius-1;k+=3)put(x+k,ground+3,z-radius+1,B.glowstone);
        if(s.fullDepth&&s.buildings>=3){
          for(let dx=-radius+1;dx<radius;dx++)for(let dz=-radius+1;dz<radius;dz++)
            for(let dy=-5;dy<0;dy++)put(x+dx,ground+dy,z+dz,dy===-5?B.stone_bricks:B.air);
        }
      }
  }
  // A cross-river bridge every 128 blocks, with pedestrian deck and lamps.
  if(s.bridges>0) {
    for(let iz=Math.floor((cz*16-16)/128);iz<=Math.floor((cz*16+31)/128);iz++){
      if(hash(iz,0,51,seed)%6 >= s.bridges)continue;
      const z=iz*128+20,cxRiver=riverX(z,seed),yy=SEA+4;
      for(let dx=-17;dx<=17;dx++)for(let dz=-2;dz<=2;dz++){
        const xx=cxRiver+dx,zz=z+dz;
        put(xx,yy,zz,B.planks);
        if(Math.abs(dz)===2){put(xx,yy+1,zz,B.stone_bricks);
          if(dx%6===0)put(xx,yy+2,zz,B.glowstone);}
        if(dx%9===0&&Math.abs(dz)===2)for(let y=SEA-4;y<yy;y++)put(xx,y,zz,B.stone_bricks);
      }
    }
  }
  return {cx,cz,sections,tops,biomes};
}
export function creaturesForChunk(cx,cz,s){
  const {actual,chunks}=mobBudget(s);
  if(actual===0)return [];
  const chunkIndex=(cz+Math.floor(s.depth/32))*(s.width/16)+cx+Math.floor(s.width/32);
  const count=Math.floor((chunkIndex+1)*actual/chunks)-Math.floor(chunkIndex*actual/chunks);
  const mobs=[],peace=s.creatureMode==="peaceful",danger=s.creatureMode==="hostile";
  const friend=["cow","sheep","pig","chicken","rabbit","fox","wolf","bee"];
  const foe=["zombie","skeleton","spider","creeper","witch","husk"];
  const fish=["cod","salmon","tropical_fish"];
  for(let n=0;n<count;n++){
    const x=cx*16+1+hash(cx,cz,n+60,s.seed)%14,z=cz*16+1+hash(cx,cz,n+80,s.seed)%14;
    const t=heightAt(x,z,s),water=t<SEA;
    const hostile=danger||(!peace&&rnd(x,z,n+90,s.seed)<0.26);
    const list=water?fish:hostile?foe:friend;
    const kind=list[hash(cx,cz,n+91,s.seed)%list.length];
    const y=water?Math.max(t+1,SEA-2):t+2;
    mobs.push({type:kind,x,y,z});
  }
  return mobs;
}
