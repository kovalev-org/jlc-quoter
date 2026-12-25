import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";

const script = ["engine.js","browser.js"].map(f=>readFileSync(new URL("../src/jlcq/web/"+f,import.meta.url),"utf8")).join("\n");

function browser(fetch) {
  class Worker {
    postMessage({id,method,data}) {
      const result=method==="codes"?["C123","C123","invalid"]:data.catalog;
      this.onmessage({data:{id,result}});
    }
  }
  const window={};
  vm.runInNewContext(script,{window,Worker,fetch,AbortSignal,setTimeout});
  return window.jlcq;
}

function printPage(hash="") {
  const asked=[], on={};
  const invoke=async(method,data)=>{
    asked.push(method);
    if(method==="materials")return {technologies:{sla:"SLA"},countries:["US"],
      materials:{m:{name:"Resin <1>",technology:"sla",colors:{White:{finishes:{sanding:[],dyeing:[]},required:[]}}}}};
    if(method==="measure"){
      if(data.file.name==="broken.stl")throw Error("broken.stl: not a complete STL file");
      return {name:data.file.name,volume_cm3:1,area_cm2:6,size:"10x10x10",problems:["The mesh isn't closed"]};
    }
    if(data.parts.some(part=>part.size==="10x10"))throw Error("size must look like 40x30x20");
    return {total:data.parts.length,complete:true,items:data.parts.map(part=>({kind:"print",title:part.name,qty:1,unit:"piece",total:1,
      lines:[],warnings:part.problems??[],material:"m",color:"White",finish:[part.finish??[]].flat().filter(f=>f!=="none"),spec:{size:[10,10,10],volume_cm3:1,area_cm2:6},sent:part,
      materials:[{material:"m",name:"Resin",technology:"sla",colors:["White"],standard:{total:1,hours:24},expedited:{total:null,why:"no"}}]}))};
  };
  const elements={}, element=()=>({textContent:"",innerHTML:"",hidden:false});
  const listen=(name,f)=>{const others=on[name]; on[name]=e=>{others?.(e); f(e)}};
  const document={getElementById:id=>elements[id]??=element(),addEventListener:listen};
  const window={addEventListener:listen}, location={href:"https://example.com/prints.html",pathname:"/prints.html",hash,reload(){asked.push("reload")}};
  const page=readFileSync(new URL("../src/jlcq/web/prints.js",import.meta.url),"utf8");
  const draw="\nrender=(box,html)=>{box.innerHTML=html};";       // there are no real elements here
  const context={window,document,location,history:{replaceState(){}},invoke,setTimeout,clearTimeout};
  vm.runInNewContext(page.replace('"use strict";',"")+draw,context);
  return {window,elements,asked,on,become:context.become,settled:()=>new Promise(done=>setTimeout(done,5))};
}

// As much of an element as `become` touches
class Element {
  constructor(nodeName,attributes={},...children){
    this.nodeName=nodeName; this.map=new Map(Object.entries(attributes)); this.childNodes=[];
    for(const child of children)this.insertBefore(child,null);
  }
  get attributes(){return [...this.map].map(([name,value])=>({name,value}))}
  get dataset(){return {key:this.map.get("data-key")}}
  hasAttribute(name){return this.map.has(name)}
  getAttribute(name){return this.map.get(name)??null}
  setAttribute(name,value){this.map.set(name,value)}
  removeAttribute(name){this.map.delete(name)}
  remove(){
    const all=this.parentNode?.childNodes;
    all?.splice(all.indexOf(this),1);
    this.parentNode=null;
  }
  insertBefore(child,before){
    child.remove();
    this.childNodes.splice(before?this.childNodes.indexOf(before):this.childNodes.length,0,child);
    child.parentNode=this;
  }
  get value(){                       // of a menu
    const all=this.childNodes;
    return (all.includes(this.picked)?this.picked:all.find(o=>o.map.has("selected"))??all[0])?.map.get("value")??"";
  }
  set value(value){this.picked=this.childNodes.find(o=>o.map.get("value")===value)}
}

test("printed parts: a menu shows what is chosen by now, and rows stay the same elements in a new order",()=>{
  const {become}=printPage();
  const option=(value,selected)=>new Element("OPTION",{value,...selected&&{selected:""}});
  const menu=new Element("SELECT",{},option("oil-spraying",true));
  assert.equal(become(menu,new Element("SELECT",{},option(""),option("oil-spraying",true))),menu);
  assert.equal(menu.value,"oil-spraying");
  menu.value="";                     // picked by hand, and refused
  become(menu,new Element("SELECT",{},option(""),option("oil-spraying",true)));
  assert.equal(menu.value,"oil-spraying");
  const row=key=>new Element("TR",{"data-key":key}), rows=(...keys)=>new Element("TBODY",{},...keys.map(row));
  const table=rows("a","b","c"), [a,,c]=table.childNodes;
  become(table,rows("c","d","a"));
  assert.deepEqual(table.childNodes.map(r=>r.dataset.key),["c","d","a"]);
  assert.ok(table.childNodes[0]===c&&table.childNodes[2]===a);
});

test("printed parts: a model file is measured once and leaves the page as numbers only",async()=>{
  const {window,elements,asked}=printPage();
  const file={name:"a.stl"};
  const order=await window.jlcq.print([{file},{file,material:"m",qty:2}],{to:"US"});
  assert.deepEqual(asked.toSorted(),["materials","measure","print"]);
  assert.deepEqual({...order.items[1].sent},{name:"a.stl",volume_cm3:1,area_cm2:6,size:"10x10x10",problems:["The mesh isn't closed"],material:"m",qty:2});
  assert.ok(elements.parts.innerHTML.includes("The mesh isn&#39;t closed")&&elements.parts.innerHTML.includes("10 × 10 × 10 mm"));
  const link=JSON.parse(decodeURIComponent(order.url.split("#")[1]));
  assert.equal(link.to,"US");
  assert.deepEqual(link.parts[0].problems,["The mesh isn't closed"]);
  assert.equal(elements.total.textContent,"$2.00");
  assert.ok(elements.parts.innerHTML.includes("Resin &lt;1&gt;")&&!elements.parts.innerHTML.includes("Resin <1>"));
  const later={name:"broken.stl"};
  await assert.rejects(window.jlcq.print([{file:later}]),/not a complete STL/);
  later.name="b.stl";                        // it failed for a reason that is gone by now
  assert.equal((await window.jlcq.print([{file:later}])).items[0].title,"b.stl");
  await window.jlcq.print([{volume_cm3:1}]);
  assert.ok(elements.parts.innerHTML.includes('name="size" value=""'));
});

test("printed parts: clicks on cards that are about to change, and parts without a price",async()=>{
  const {window,elements,asked,on,settled}=printPage();
  const names=()=>[...elements.parts.innerHTML.matchAll(/<h2>(.*?)<\/h2>/g)].map(m=>m[1]).join();
  const id=name=>elements.parts.innerHTML.split(`<h2>${name}</h2>`)[1].match(/data-remove="(\d+)"/)[1];
  await window.jlcq.print(["a","b","c"].map(name=>({name,size:"10x10x10",volume_cm3:1})));
  assert.equal(names(),"a,b,c");
  const first={target:{dataset:{remove:id("a")}}}, last={target:{dataset:{part:id("c"),material:"m"}}};
  on.click(first); on.click(first); on.click(last);
  await settled();
  assert.equal(names(),"b,c");
  await assert.rejects(window.jlcq.print([{name:"bad",size:"10x10",volume_cm3:1}]),/must look like/);
  assert.match(elements.notice.textContent,/must look like/);
  on.click({target:{dataset:{remove:id("b")}}});
  await settled();
  assert.equal(names(),"c");
  assert.equal(elements.notice.textContent,"");
  on.hashchange();
  assert.equal(asked.at(-1),"reload");
});

test("printed parts: a changed finish keeps the others as they are by then, not as the form shows them",async()=>{
  const {window,elements,on,settled}=printPage();
  await window.jlcq.print([{name:"a",size:"10x10x10",volume_cm3:1,finish:["sanding"]}]);
  const part=/data-part="(\d+)"/.exec(elements.parts.innerHTML)[1];
  const chosen=()=>[...elements.parts.innerHTML.matchAll(/name="finish\/\w+">.*?value="(\w*)" selected/g)].map(m=>m[1]).join();
  const choose=(name,value)=>on.change({target:{name,value,form:{className:"controls",dataset:{part}}}});
  assert.equal(chosen(),"sanding,");
  choose("finish/dyeing","dyeing"); choose("finish/sanding",""); choose("qty","3"); choose("finish/dyeing","dyeing");
  await settled();
  assert.equal(chosen(),",dyeing");
  choose("finish/dyeing","");
  await settled();
  assert.equal(chosen(),",");
});

test("printed parts: nothing is drawn between the press of a button and its click, and no press stops the page",async()=>{
  const {window,elements,on,settled}=printPage();
  const press={target:{closest:()=>true}}, shown=()=>/<h2>(.*?)<\/h2>/.exec(elements.parts.innerHTML)[1];
  const print=name=>window.jlcq.print([{name,size:"10x10x10",volume_cm3:1}]);
  await print("a");
  assert.equal(shown(),"a");
  on.pointerdown(press);
  await print("b");
  await settled();
  assert.equal(shown(),"a");
  on.pointerup({}); on.click({target:{dataset:{}}});
  await settled();
  assert.equal(shown(),"b");
  on.pointerdown(press); on.pointerdown(press); on.pointerup({});           // two fingers, and one slips off
  await print("c");
  assert.equal(shown(),"b");
  await new Promise(done=>setTimeout(done,450));
  assert.equal(shown(),"c");
});

test("printed parts: a link can't bring markup into the page, and a broken one says so",async()=>{
  const evil='"><img src=x onerror=alert(1)>';
  const {elements,settled}=printPage("#"+encodeURIComponent(JSON.stringify({parts:[{id:evil,name:evil,size:evil,problems:[evil]}],to:"US"})));
  await settled();
  assert.ok(elements.parts.innerHTML.includes("&lt;img")&&!elements.parts.innerHTML.includes("<img"));
  for(const broken of ["#null","#%7B","#{}","#5"]){
    const page=printPage(broken);
    await page.settled();
    assert.equal(page.elements.notice.textContent,"This link is incomplete.");
    assert.equal(page.elements.offer.textContent,"1 materials");
  }
});

test("only exact component IDs go to JLCSearch, with in-page caching",async()=>{
  const calls=[];
  const api=browser(async(url,options)=>{
    calls.push({url,options});
    return Response.json({components:[{lcsc:1234,price:3},{lcsc:123,price:.02,is_basic:true}]});
  });
  const files={bom:"private",gerbers:"private"};
  const result=await api.quote({files,lookupParts:true});
  assert.equal(result.C123.type,"basic");
  assert.equal(result.C123.jlc_price,.02);
  assert.equal(result.C123.jlc_stock,null);
  await api.quote({quantity:10});
  assert.equal(calls.length,2);
  assert.equal(calls[1].url,"https://jlcsearch.tscircuit.com/components/list?search=C123&json=true");
  assert.equal(calls[0].url,"https://jlcsearch.tscircuit.com/api/search?q=C123&limit=5");
  assert.equal(calls[0].options.credentials,"omit");
  assert.equal(calls[0].options.referrerPolicy,"no-referrer");
  assert.equal(calls[0].options.body,undefined);
});

test("offline quotes skip catalog requests and failed lookups preserve local inputs",async()=>{
  let calls=0;
  const api=browser(async()=>{calls++; throw Error("offline")});
  const input={files:{bom:"private"},catalog:{C123:{jlc_price:.75}}};
  assert.equal((await api.quote(input)).C123.jlc_price,.75);
  assert.equal(calls,0);
  assert.equal((await api.quote({...input,lookupParts:true})).C123.jlc_price,.75);
  assert.equal(calls,2);
});

test("changes of a board add up, those made on the page included",async()=>{
  const asked=[];
  class Worker {
    postMessage({id,method,data}) {
      asked.push(data.changes);
      this.onmessage({data:{id,result:{changes:data.changes}}});
    }
  }
  let shown={changes:{color:"black"}};
  // The page shows an answer a little later, as after its own requests
  const window={jlcqCurrent:()=>shown,jlcqShow:result=>Promise.resolve().then(()=>{}).then(()=>{shown=result})};
  vm.runInNewContext(script,{window,Worker,setTimeout});
  await Promise.all([window.jlcq.reprice({finish:"enig"}),window.jlcq.reprice({qty:10}),window.jlcq.reprice({finish:"osp"})]);
  assert.equal(JSON.stringify(asked),JSON.stringify([{color:"black",finish:"enig"},{color:"black",finish:"enig",qty:10},
    {color:"black",finish:"osp",qty:10}]));
});

test("empty fields of a cached part keep online and reference data",async()=>{
  const online={lcsc:123,is_basic:true,is_standard_only:true,stock:900,stock_checked_at:new Date().toISOString()};
  const api=browser(async url=>Response.json({components:[
    {...online,price:url.includes("/list")?"1-9:0.5,10-:0.35":.5}]}));
  const failed={type:"",package:"",ladder:[],jlc_price:null,jlc_ladder:[],jlc_loss:null,jlc_least:null,jlc_stock:null,
    stock_checked_at:"2000-01-01T00:00:00Z",fetched_at:946684800,xray:false,std_only:false,jlc_detail:false,
    errors:["JLC library: timed out"]};
  const input={files:{bom:"private"},lookupParts:true};
  const quote=async(...parts)=>(await api.quote({...input,catalog:Object.fromEntries(parts)})).C123;
  const plain=await quote();
  assert.equal(plain.jlc_stock,900);
  assert.deepEqual(await quote(["C123",failed]),plain);
  const local=await quote(["C123",{...failed,jlc_price:.75}]);
  assert.equal(local.jlc_price,.75);
  assert.equal(local.fetched_at,946684800);
  assert.equal(local.jlc_ladder,undefined);
  assert.equal(local.std_only,true);
  assert.equal((await quote(["C123",{std_only:false,jlc_detail:true}])).std_only,false);
});

test("dated mirror stock, tiers and exact assembly exceptions",async()=>{
  const api=browser(async url=>Response.json({components:[
    {lcsc:123,stock:0,stock_checked_at:new Date().toISOString(),price:url.includes("/list")?"1-9:0.5,10-:0.35":.5},
    {lcsc:124,stock:5,stock_checked_at:"2000-01-01T00:00:00Z",price:.1}
  ]}));
  const result=await api.parts(["C123","C124","C18212911","C356849"]);
  assert.equal(result.C123.jlc_stock,0);
  assert.equal(result.C123.jlc_ladder[1][1],.35);
  assert.equal(result.C124.jlc_stock,null);
  assert.equal(result.C18212911.std_only,true);
  assert.equal(result.C356849.xray,true);
});
