import {test} from 'node:test';
import assert from 'node:assert/strict';
import worker from '../src/index.js';

test('failed refresh hides diagnostics and keeps cooldown',async()=>{
  const request=new Request('https://example.invalid/api/refresh');
  const env={ASSETS:{fetch(){throw Error('private-marker')}}};
  const reply=await worker.fetch(request,env);
  const text=await reply.text();
  assert.match(text,/REFRESH_FAILED/);
  assert.doesNotMatch(text,/private-marker/);
  assert.equal((await worker.fetch(request,env)).status,429);
});

test('invalid filters and unknown paths return explicit errors',async()=>{
  for (const [path,status] of [['ai-benefits?status=bogus',400],['ai-benefits?page=invalid',400],['missing',404]]) {
    const r=await worker.fetch(new Request('https://example.invalid/api/'+path),{});
    assert.equal(r.status,status);
  }
});
