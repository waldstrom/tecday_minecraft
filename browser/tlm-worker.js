/* Independent from the world-generation worker: downloading never locks the
 * wizard or consumes the Python engine's in-memory extraction budget. */
importScripts("./tlm-cache.js");
const landscapeCache=new GeoCraftTLM.Cache({notify:state=>postMessage({type:"status",state})});
let running=false;
self.onmessage=async({data})=>{
  if(data.type==="cancel"){landscapeCache.cancel();return;}
  if(data.type!=="start"||running)return;
  running=true;
  try{await landscapeCache.start();}
  catch(error){postMessage({type:"status",state:{status:"failed",available:false,progress:0,message:String(error.message||error)}});}
  finally{running=false;postMessage({type:"finished"});}
};
