import test from "node:test";
import assert from "node:assert/strict";
import { age, summarize, enrich } from "../src/vpn.js";
import { selectServices } from "../web/vpn-metrics.js";

test("annual and free plans never replace monthly traffic",()=>{
  const p=enrich({},[{cycle:"year",amount:12},{cycle:"free",amount:0},{cycle:"month",amount:8,cny:50,traffic_gb:100}],[],[]);
  assert.equal(p.cost_per_100gb,50);
  assert.equal(p.gb_per_yuan,2);
  assert.equal(p.stability,"未知");
  assert.equal(p.score,null);
  assert.equal(p.plans[0].monthly_equivalent,1);
  assert.equal(age("2025-01-24",new Date("2026-01-23")),11);
});
test("website checks and sparse data cannot verify nodes",()=>{
  const checks=Array.from({length:10},(_,i)=>({kind:"website",success:1,checked_at:new Date(Date.now()-i*86400000).toISOString()}));
  assert.equal(summarize(checks,30,"connection").rate,null);
  assert.equal(summarize(checks,7,"website").rate,null);
  assert.equal(summarize(checks,30,"website").rate,100);
});
test("unknown ranks last; exact client names only",()=>{
  const rows=[{name:"A",price_cny:null,direct_clients:["Clash Verge"]},{name:"B",price_cny:5,direct_clients:["Clash"]}];
  assert.equal(selectServices(rows,new URLSearchParams())[0].name,"B");
  for (const q of ["client=Clash","max_price=6"]) assert.equal(selectServices(rows,new URLSearchParams(q)).length,1);
});
