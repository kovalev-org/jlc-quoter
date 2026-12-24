// The pricing engine runs locally. Only validated component IDs may leave this page.
const worker = new Worker("engine-worker.js");
const requests = new Map();
let serial = 0;
function invoke(method,data) {
  return new Promise((resolve,reject)=>{
    const id=++serial;
    requests.set(id,{resolve,reject});
    worker.postMessage({id,method,data});
  });
}
worker.onmessage = ({data:{id,result,error}})=>{
  const task=requests.get(id);
  requests.delete(id);
  if(error)task.reject(Error(error));
  else task.resolve(result);
};
worker.onerror = event=>{
  for(const task of requests.values())task.reject(Error(event.message||"Cannot load pricing engine. Reload this page."));
  requests.clear();
};

const partCache=new Map();
async function supplier(url){
  const res=await fetch(url,{credentials:"omit",redirect:"error",referrerPolicy:"no-referrer",signal:AbortSignal.timeout(12000)});
  if(!res.ok)throw Error("Supplier lookup failed");
  return res.json();
}
// A dated JLC detail response fills gaps for known assembly exceptions.
// Inventory expires separately from the part's assembly requirements.
const referenceParts={
  C18212911:{std_only:true,xray:false,jlc_loss:0,jlc_least:2,jlc_stock:0,
    jlc_ladder:[[1,.0397],[100,.0205]],mfr:"KS-2P02B01-02"},
  C356849:{std_only:true,xray:true,jlc_loss:0,jlc_least:1,jlc_stock:469,
    jlc_ladder:[[1,7.7712],[10,7.6013],[16,7.1716]],mfr:"E73-2G4M08S1C"}
};
const referenceDate="2026-12-12T03:07:18Z";
const freshStock=stamp=>{
  const age=Date.now()-Date.parse(stamp);
  return age>=0&&age<72*3600000;
};
function mergePart(code,mirror={},local={}){
  // A cached record holds empty values for whatever its lookups did not find.
  // Without JLC's part detail a false flag is unknown too.
  local=Object.fromEntries(Object.entries(local).filter(([,value])=>
    value!=null&&value!==""&&!(Array.isArray(value)&&!value.length)&&(value!==false||local.jlc_detail)));
  if(local.jlc_stock==null)delete local.stock_checked_at;
  if(local.jlc_stock==null&&local.jlc_price==null&&!local.ladder)delete local.fetched_at;
  if(mirror.type)delete local.errors; // the online lookup found the part since
  const reference=referenceParts[code];
  const part={...mirror,lcsc:code};
  if(reference){
    const {jlc_stock,jlc_ladder,...rules}=reference;
    Object.assign(part,rules,{jlc_detail:true,type:"extended",detail_checked_at:referenceDate});
    if(!part.jlc_price || Date.parse(part.price_checked_at||"")<Date.parse(referenceDate)){
      Object.assign(part,{source:"JLC snapshot",jlc_ladder,jlc_price:jlc_ladder[0][1],price_checked_at:referenceDate});
    }
    if(freshStock(referenceDate) && (part.jlc_stock==null || Date.parse(part.stock_checked_at)<Date.parse(referenceDate))){
      Object.assign(part,{jlc_stock,stock_checked_at:referenceDate});
    }
  }
  if(local.jlc_price!=null && !local.jlc_ladder)delete part.jlc_ladder;
  if(local.jlc_stock!=null && (!Number.isSafeInteger(local.jlc_stock)||local.jlc_stock<0))
    throw Error("Invalid stock count for "+code);

  if(local.jlc_stock!=null)part.stock_checked_at=local.stock_checked_at||
    (local.fetched_at?new Date(local.fetched_at*1000).toISOString():null);
  Object.assign(part,local,{lcsc:code});
  if(local.jlc_price!=null||local.jlc_ladder?.length)part.source="Local catalog";
  if(part.stock_checked_at&&!freshStock(part.stock_checked_at))part.jlc_stock=null;
  return part;
}
function priceBreaks(text){
  const ladder=[];
  for(const range of String(text||"").split(",")){
    const match=/^(\d+)-\d*:(\d+(?:\.\d+)?)$/.exec(range.trim());
    if(!match||+match[1]<1||+match[2]<=0)return [];
    ladder.push([+match[1],+match[2]]);
  }
  return ladder.sort((a,b)=>a[0]-b[0]);
}
async function partInfo(code){
  if(typeof code!=="string"||!/^C[1-9][0-9]{0,11}$/.test(code))return null;
  const cached=partCache.get(code);
  if(cached && Date.now()/1000-cached.fetched_at<900)return mergePart(code,cached);
  const exact=data=>data?.components?.find(c=>String(c.lcsc)===code.slice(1));
  const [summary,detail]=await Promise.all([
    supplier("https://jlcsearch.tscircuit.com/api/search?q="+code+"&limit=5").then(exact).catch(()=>null),
    supplier("https://jlcsearch.tscircuit.com/components/list?search="+code+"&json=true").then(exact).catch(()=>null)
  ]);
  const m=summary||detail;
  if(!m&&!referenceParts[code])return null;
  const ladder=priceBreaks(detail?.price);
  const count=summary?.stock;
  const info=mergePart(code,{source:"JLCSearch",mfr:m?.mfr||"",description:m?.description||"",package:m?.package||"",
    type:m?.is_basic?"basic":m?.is_preferred?"preferred":m?"extended":"",std_only:m?.is_standard_only,
    jlc_price:ladder[0]?.[1]??(Number.isFinite(+summary?.price)&&summary.price>0?Number(summary.price):null),
    jlc_ladder:ladder,price_checked_at:detail?.price_checked_at,tht:/^plugin/i.test(m?.package),jlc_detail:false,
    jlc_stock:Number.isSafeInteger(count)&&count>=0&&freshStock(summary.stock_checked_at)?count:null,
    mirror_stock:count,stock_checked_at:summary?.stock_checked_at,fetched_at:Date.now()/1000});
  partCache.set(code,info);
  return info;
}
async function lookupCodes(codes){
  const catalog={}, queue=[...new Set(codes)];
  async function consume(){
    while(queue.length){
      const code=queue.shift(), info=await partInfo(code);
      if(info)catalog[code]=info;
    }
  }
  await Promise.all(Array.from({length:Math.min(4,queue.length)},consume));
  return catalog;
}
function encodeFiles(files){
  return Promise.all(Object.entries(files).map(async ([key,file])=>{
    if(typeof file==="string")return [key,file];
    const value=await new Promise((resolve,reject)=>{
      const reader=new FileReader();
      reader.onload=()=>resolve(reader.result.split(",")[1]);
      reader.onerror=()=>reject(reader.error);
      reader.readAsDataURL(file);
    });
    return [key,value];
  })).then(Object.fromEntries);
}
let lastInput=null, chain=Promise.resolve();
function enqueue(fn){
  const promise=chain.then(fn);
  chain=promise.catch(()=>{});
  return promise;
}
async function runQuote(options={}){
  const staged=options.files||options.example?null:window.jlcqFiles?.();
  const prior=options.files||options.example||staged?.files?{}:lastInput;
  const input={...prior,...staged,...options};
  if(!input.files&&!input.example)throw Error("Select a design or pass files.");
  if(input.files)input.files=await encodeFiles(input.files);
  if(input.quantity!==undefined)input.qty=input.quantity;
  delete input.quantity;
  const ids=input.files?.bom?await invoke("codes",{bom:input.files.bom}):[];
  const online=input.lookupParts?await lookupCodes(ids):{};
  const catalog={};
  for(const code of ids){
    if(online[code]||referenceParts[code]||input.catalog?.[code]){
      catalog[code]=mergePart(code,online[code],input.catalog?.[code]);
    }
  }
  const result=await invoke("report",{...input,catalog});
  if(!input.example)lastInput=input;
  return result;
}
window.browserQuote=(method,data)=>enqueue(()=>method==="report"?runQuote(data):invoke(method,data));
window.jlcq={
  quote:options=>enqueue(async()=>{
    const result=await runQuote(options);
    window.jlcqShow?.(result);
    return JSON.parse(JSON.stringify(result));
  }),
  batch:designs=>enqueue(async()=>{
    const results=[];
    for(const design of designs){
      try{
        if(!design.files)throw Error("Each design needs files.");
        results.push(await runQuote(design));
      }catch(error){results.push({name:design?.name,status:"error",error:error.message})}
    }
    const good=results.filter(r=>r.status!=="error");
    if(good.length)window.jlcqShow?.(good.at(-1));
    return JSON.parse(JSON.stringify(results));
  }),
  current:()=>JSON.parse(JSON.stringify(window.jlcqCurrent?.()||null)),
  parts:codes=>lookupCodes(codes)
};

// A fragment stays client-side. Keep a file fallback for chat clients that trim long links.
async function prepareReview(){
  const current=window.jlcqCurrent?.();
  if(!current)throw Error("Open a quote first.");
  const {packed,name,total}=await invoke("snapshot",{changes:current.changes});
  if(name!==current.name||total!==current.total)throw Error("Quote changed. Reopen the design and try again.");
  const viewer=new URL("review.html",location.href);
  const url=viewer.href+"#"+packed;
  const filename=(name.replace(/[^a-z0-9_-]+/gi,"-").slice(0,70)||"trace")+".quote.html";
  async function download(){
    const res=await fetch(viewer,{referrerPolicy:"no-referrer"});
    if(!res.ok)throw Error("Could not load the report viewer.");
    const html=await res.text(), marker='id="packed"></script>';
    if(!html.includes(marker))throw Error("Report viewer unavailable. Reload Trace and try again.");
    const file=html.replace(marker,'id="packed">'+packed+'</script>');
    const a=document.createElement("a");
    a.href=URL.createObjectURL(new Blob([file],{type:"text/html;charset=utf-8"}));
    a.download=filename;
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),60000);
  }
  return {url:url.length<=64000?url:null,filename,download};
}
window.jlcq.share=({download=false}={})=>enqueue(async()=>{
  const review=await prepareReview();
  if(download)await review.download();
  return {url:review.url,filename:review.filename,downloaded:download};
});
window.jlcqReview=()=>enqueue(prepareReview);
