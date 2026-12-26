// Reviewed archived answers only. No network, timers controlled by the harness.
const assert = require('node:assert/strict');
const pool = require(process.argv[2]);
const tick = () => new Promise(resolve => setImmediate(resolve));
(async () => {
  for (const bad of [0,-1,2.1,Infinity,'3',null,NaN]) {
    let calls=0;
    await assert.rejects(async () => pool([1],bad,()=>++calls), RangeError);
    assert.equal(calls,0);
  }
  assert.deepEqual(await pool([],5,()=>0), []);
  const calls=[], releases=[], cause = {reason:'x'};
  let active=0, peak=0;
  const result=pool(['a','b','c','d','e'],2,(x,i)=>{
    calls.push([x,i]);
    if(i===2) throw cause;
    peak=Math.max(peak,++active);
    return new Promise((resolve,reject)=>{releases[i]=()=>{
      active--;
      if(i===3) reject(cause); else resolve(x+i);
    }});
  });
  await tick(); assert.deepEqual(calls, [['a',0],['b',1]]);
  releases[1](); await tick(); assert.equal(calls.length,4);
  releases[3](); await tick(); assert.equal(calls.length,5);
  releases[4](); releases[0](); await tick();
  const rows=await result;
  assert.equal(peak,2); assert.equal(active,0);
  assert.deepEqual(calls,Array.from('abcde',(x,i)=>[x,i]));
  assert.deepEqual(rows,[{ok:true,value:'a0'},{ok:true,value:'b1'},
      {ok:false,error:cause},{ok:false,error:cause},{ok:true,value:'e4'}]);
  assert.equal(rows[2].error,cause); assert.equal(rows[3].error,cause);
  assert.deepEqual(await pool([9],4,x=>x),[{ok:true,value:9}]);
  console.log('ok');
})().catch(e=>{console.error(e);process.exitCode=1});
