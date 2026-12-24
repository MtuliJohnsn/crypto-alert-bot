import {test} from "node:test";
import assert from "node:assert/strict";
import {validateTicker,pollMarkets,health,PAIRS} from "./worker.mjs";
const now=Date.parse("2026-12-23T12:00:00Z");
const valid={bid:"100",ask:"101",time:new Date(now).toISOString()};
test("positive fresh quotes",()=>assert.equal(validateTicker(valid,now).bid,100));
test("crossed, stale, future, malformed and zero quotes rejected",()=>{
  for(const row of [{...valid,bid:"102"},{...valid,time:new Date(now-61000).toISOString()},{...valid,time:new Date(now+6000).toISOString()},{...valid,bid:"NaN"},{...valid,ask:"0"},{...valid,bid:""}]) assert.throws(()=>validateTicker(row,now));
});
test("only fixed public GET calls and healthy report",async()=>{
  const seen=[];
  const s=await pollMarkets(async(url,opts)=>{seen.push(url);assert.equal(opts.method,"GET");assert.equal(opts.redirect,"error");return {ok:true,json:async()=>valid};},()=>now);
  assert.deepEqual(seen,PAIRS.map(p=>"https://api.exchange.coinbase.com/products/"+p+"/ticker"));
  assert.equal(health(s,now).status,"healthy");
  assert.equal(health(s,now+151000).status,"stale");
});
test("HTTP timeout and crossed response degrade independently",async()=>{
  const s=await pollMarkets(async(url)=>{if(url.includes("BTC"))throw new Error();if(url.includes("ETH"))return {ok:true,json:async()=>({...valid,bid:"102"})};return {ok:true,json:async()=>valid};},()=>now);
  assert.deepEqual(s.markets.map(m=>m.ok),[false,false,true]);assert.equal(health(s,now).status,"degraded");
});
test("cold monitor reports stale",()=>assert.equal(health(undefined,now).status,"stale"));
