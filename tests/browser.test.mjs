import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";

const script = readFileSync(new URL("../src/jlcq/web/browser.js",import.meta.url),"utf8");

function browser(fetch) {
  class Worker {
    postMessage({id,method,data}) {
      const result=method==="codes"?["C123","C123","invalid"]:data.catalog;
      this.onmessage({data:{id,result}});
    }
  }
  const window={};
  vm.runInNewContext(script,{window,Worker,fetch,AbortSignal});
  return window.jlcq;
}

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
