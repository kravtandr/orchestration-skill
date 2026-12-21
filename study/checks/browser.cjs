// Independent navigation contract. A fresh Document for each group, no persistent user profile.
const assert = require("node:assert/strict"), path = require("node:path");
const root = process.argv[2], candidate=process.argv[3];
const preview = require(path.resolve(root,"preview.cjs"));
const groups={};
const engine = process.argv[4] || "chromium";
const fragment = p => new URL(p.url()).hash;
const filter = v => '[data-filter="'+v+'"]';
const agent = k => '[data-agent="'+k+'"]';
const settle = p => p.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>setTimeout(r,20)))));
const counts = {all:9,local:1,metered:1,unknown:1,subscription:6};

async function verify(p,hash,v,open="") {
  await settle(p);
  assert.equal(fragment(p),hash,"hash");
  const r=await p.evaluate(()=>({
    pressed:[...document.querySelectorAll("[data-filter][aria-pressed=true]")].map(n=>n.dataset.filter),
    cards:document.querySelectorAll(".model").length,
    opened:[...document.querySelectorAll(".model[open]")].map(n=>n.dataset.agent)
  }));
  assert.deepEqual(r,{pressed:[v],cards:counts[v],opened:open?[open]:[]});
}

async function main() {
 await preview(candidate,async(p,go)=>{
  const errors=[];
  p.on("pageerror",e=>errors.push(e.message));
  async function test(key,start,fn) {
    errors.length=0;
    await p.goto("about:blank");
    await go(start);
    await settle(p);
    try {
      await fn();
      assert.deepEqual(errors,[]);
      groups[key]=true;
    } catch(error) {
      groups[key]=false;
      console.error(key, String(error.message).slice(0,110),errors.slice(0,2));
    }
  }
  const click=async v=>{await p.click(filter(v));await settle(p)};
  const toggle=async k=>{await p.click(agent(k)+" summary");await settle(p)};
  const length=()=>p.evaluate(()=>history.length);
  await test("default","#models",async()=>verify(p,"#models","all"));
  await test("direct","#models/kimi?billing=subscription",async()=>{
    await verify(p,"#models/kimi?billing=subscription","subscription","kimi");
    await p.reload();await verify(p,"#models/kimi?billing=subscription","subscription","kimi");
  });
  await test("all_filters","#models",async()=>{
    for(const name of ["local","subscription","metered","unknown","all"]) {
      await click(name);
      await verify(p,"#models"+(name==="all"?"":"?billing="+name),name);
      assert.equal(await p.evaluate(()=>document.activeElement.dataset.filter),name);
    }
  });
  await test("reload","#models",async()=>{
    await click("local");await toggle("opencode2");await p.reload();
    await verify(p,"#models/opencode2?billing=local","local","opencode2");
    await toggle("opencode2");await verify(p,"#models?billing=local","local");
  });
  await test("history","#models",async()=>{
    const l=await length();
    await click("subscription");await toggle("kimi");assert.equal(await length(),l+1);
    await click("local");assert.equal(await length(),l+2);
    await verify(p,"#models?billing=local","local");
    await p.goBack();await verify(p,"#models/kimi?billing=subscription","subscription","kimi");
    await p.goForward();await verify(p,"#models?billing=local","local");
  });
  await test("noop","#models",async()=>{
    await click("local");await toggle("opencode2");const l=await length();
    await click("local");assert.equal(await length(),l);
    await verify(p,"#models/opencode2?billing=local","local","opencode2");
  });
  await test("accordion","#models",async()=>{
    await toggle("kimi");await toggle("codex");await verify(p,"#models/codex","all","codex");
    await toggle("codex");await verify(p,"#models","all");
  });
  await test("quick","#models",async()=>{
    await p.evaluate(()=>["codex","kimi","cursor"].forEach(k=>document.querySelector('[data-agent="'+k+'"] summary').click()));
    await verify(p,"#models/cursor","all","cursor");
    await p.evaluate(()=>{document.querySelector('[data-agent="kimi"] summary').click();document.querySelector('nav a[href="#resources"]').click()});
    await settle(p);assert.equal(fragment(p),"#resources");
  });
  await test("mismatch","#models/cursor?billing=local",async()=>verify(p,"#models/cursor","all","cursor"));
  await test("unknown","#models/ghost?billing=local&unused=1",async()=>verify(p,"#models?billing=local","local"));
  await test("invalid","#models/kimi?billing=%E0%A4%A&unused=2",async()=>verify(p,"#models/kimi","all","kimi"));
  await test("prototype","#models/__proto__?billing=constructor",async()=>verify(p,"#models","all"));
  await test("direct_hash","#models?billing=local",async()=>{
    await p.evaluate(()=>{location.hash="models/cursor?billing=subscription"});
    await verify(p,"#models/cursor?billing=subscription","subscription","cursor");
  });
  await test("search","#models",async()=>{
    await click("local");await p.click("#find");await p.fill("#query","K3.1");await p.keyboard.press("Enter");
    await verify(p,"#models/kimi","all","kimi");
  });
  await test("commands","#commands/benchmark%20report",async()=>{
    assert.equal(await p.locator("[data-command][open]").getAttribute("data-command"),"benchmark report");
    await p.click('[data-command="inspect"] summary');await settle(p);
    assert.equal(await p.locator("[data-command][open]").count(),2);
    await p.click('nav a[href="#overview"]');await p.click('[data-node="resources"]');
    assert.equal(await p.locator(".inspector h2").innerText(),"Ресурсы");
  });
  await p.setViewportSize({width:360,height:760});
  await test("mobile","#models",async()=>{
    await click("local");await toggle("opencode2");await verify(p,"#models/opencode2?billing=local","local","opencode2");
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  });
 },engine);
 console.log(JSON.stringify(groups));
}
main().catch(e=>{ console.error(e);process.exitCode=1; });
