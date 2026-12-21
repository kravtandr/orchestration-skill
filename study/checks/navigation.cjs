// Exploratory transfer check for stale intent across direct navigation and history.
const path=require('node:path'), assert=require('node:assert/strict');
const preview=require(path.resolve(process.argv[2],'preview.cjs'));
const outputs={};
const pause=p=>p.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>setTimeout(r,90)))));
async function main(){
  await preview(process.argv[3],async(p,go)=>{
    const errors=[];p.on("pageerror",e=>errors.push(e.message));
    const toggle=k=>p.click('[data-agent="'+k+'"] summary');
    async function verify(hash,agent){
      await pause(p);
      assert.equal(new URL(p.url()).hash,hash);
      assert.deepEqual(await p.locator('.model[open]').evaluateAll(xs=>xs.map(x=>x.dataset.agent)),agent?[agent]:[]);
      assert.deepEqual(errors,[]);
    }
    async function test(name,fn){
      await p.goto("about:blank");errors.length=0;
      try{
        await go("#models");await toggle("codex");await verify("#models/codex","codex");
        await fn(); outputs[name]=true;
      }catch(e){outputs[name]=false;console.error(name,e.message.slice(0,155));}
    }
    await test("click_link",async()=>{
      await p.evaluate(()=>location.hash="models/kimi");await verify("#models/kimi","kimi");
    });
    await test("click_search",async()=>{
      await p.click("#find");await p.fill("#query","K3.1");await p.keyboard.press("Enter");
      await verify("#models/kimi","kimi");
    });
    await test("interleaved_history",async()=>{
      await p.click('[data-filter="subscription"]');await toggle("kimi");
      await verify("#models/kimi?billing=subscription","kimi");
      await p.goBack();await verify("#models/codex","codex");
      await p.goForward();await verify("#models/kimi?billing=subscription","kimi");
    });
    await test("key_toggle",async()=>{
      await p.locator('[data-agent="kimi"] summary').press("Enter");
      await verify("#models/kimi","kimi");
      await p.locator('[data-agent="kimi"] summary').press("Space");
      await verify("#models","");
    });
  },process.argv[4]);
  console.log(JSON.stringify(outputs));
}
main().catch(e=>{console.error(e);process.exitCode=1;});
