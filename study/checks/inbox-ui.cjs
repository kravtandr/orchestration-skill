// Independent user journeys, fresh offline origin per group, no access to host files from pages.
const path=require("node:path"),fs=require("node:fs"),assert=require("node:assert/strict");
const pw=require(process.env.STUDY_PLAYWRIGHT || path.join(require("node:os").homedir(),".npm/_npx/e41f203b7505f1fb/node_modules/playwright"));
const dir=process.argv[2],engine=process.argv[3]||"chromium";
const types={"index.html":"text/html","model.js":"text/javascript","styles.css":"text/css","app.js":"text/javascript"};
const base="https://offline.invalid/project/";
const groups={};
const one=(id,rev=1,level=3,title="Запрос",ts=10)=>({id,rev,ts,level,title});
const events=[one("Z",1,2,"Новый"),one("old",3),one("Z",2,1,"Холодный"),one("q",1,2,"Дверь"),one("old",2,1)];
const data=xs=>xs.map(x=>JSON.stringify(x)).join("\n"), source=data(events);
async function main(){
 const b=await pw[engine].launch({headless:true});
 try{
  async function test(key,fn,{deny=false,narrow=false}={}){
    const context=await b.newContext({serviceWorkers:"block",acceptDownloads:false,
      viewport:{width:narrow?360:1250,height:narrow?780:930}});
    const errors=[];
    try{
      await context.route("**/*",async r=>{
        const url=r.request().url(),name=url.slice(base.length);
        if(!url.startsWith(base)||!Object.hasOwn(types,name)){
          if(!url.endsWith("/favicon.ico"))errors.push("Unexpected request");
          return r.abort();
        }
        return r.fulfill({body:fs.readFileSync(path.join(dir,name)),contentType:types[name]+"; charset=utf-8",
          headers:{"content-security-policy":"default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src data:"}});
      });
      if(deny)await context.addInitScript(()=>Object.defineProperty(window,"localStorage",{get(){throw new Error("Denied")}}));
      const p=await context.newPage();p.setDefaultTimeout(1800);
      p.on("pageerror",e=>errors.push(e.message));
      const pause=()=>p.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>setTimeout(r,40)))));
      const row=k=>p.locator('#list [data-id="'+k+'"]');
      const ack=k=>row(k).locator('button[data-action="ack"]');
      const apply=async(raw=source)=>{await p.fill("textarea#draft",raw);await p.click("button#apply");await pause();};
      const expect=async(ids,summary)=>{
        await pause();
        assert.deepEqual(await p.locator("#list [data-id]").evaluateAll(els=>els.map(e=>e.dataset.id)),ids);
        assert.equal((await p.innerText("#summary")).trim(),summary);
      };
      const state={p,expect,row,ack,apply,pause};
      await p.goto(base+"index.html");
      await fn(state);
      assert.deepEqual(errors,[]); groups[key]=true;
    }catch(e){groups[key]=false;console.error(key,String(e.message).slice(0,155),errors.slice(0,2));}
    finally{await context.close();}
  }
  await test("start",async({p,expect})=>{
    await expect([],"0/0/0");
    assert(await p.isDisabled("button#undo"));assert.equal(await p.getAttribute("#notice","role"),"status");
    assert.equal(await p.inputValue("input#search"),"");assert.equal(await p.inputValue("select#level"),"0");
    assert.equal(await p.isChecked("input#open"),false);
    for(const ctrl of ["draft","search","level","open"])
      assert(await p.locator("#"+ctrl).evaluate(el=>el.labels?.length>0||!!el.getAttribute("aria-label")||!!el.getAttribute("aria-labelledby")));
    assert(await p.evaluate(()=>typeof Incidents.parse==="function"&&typeof Incidents.select==="function"));
  });
  await test("import",async({p,apply,expect,row,ack})=>{
    await apply(source+"\nnot-json\n {} \n\n");await expect(["Z","q","old"],"3/3/3");
    assert.match(await p.innerText("#notice"),/2/);
    const msg=await row("Z").textContent();
    for(const v of ["Z","Холодный","1"])assert(msg.includes(v));
    assert.equal(await ack("Z").getAttribute("aria-pressed"),"false");
  });
  await test("filters",async({p,apply,expect,ack})=>{
    await apply();await ack("q").click();await expect(["Z","q","old"],"3/3/2");
    await p.fill("#search"," двЕ ");await expect(["q"],"1/3/2");
    await p.selectOption("#level","2");await p.check("#open");await expect([],"0/3/2");
    await p.fill("#search","");await p.uncheck("#open");await expect(["q"],"1/3/2");
    await p.selectOption("#level","0");await p.fill("#search","z");await expect(["Z"],"1/3/2");
  });
  await test("undo",async({p,apply,expect,ack})=>{
    await apply();await p.check("#open");await ack("Z").press("Enter");await ack("old").click();await expect(["q"],"1/3/1");
    await p.fill("#search","Z");await p.click("#undo");await expect([],"0/3/2");
    await p.click("#undo");await expect(["Z"],"1/3/3");
    assert(await p.isDisabled("#undo"));assert(await p.isChecked("#open"));
  });
  await test("replace",async({p,apply,expect,ack})=>{
    await apply();await ack("Z").click();await ack("q").click();await p.selectOption("#level","2");
    await apply(data([one("Z",2,2),one("q",2,1)]));await expect(["Z"],"1/2/1");
    assert(await p.isDisabled("#undo"));assert.equal(await ack("Z").getAttribute("aria-pressed"),"true");
    await p.selectOption("#level","1");assert.equal(await ack("q").getAttribute("aria-pressed"),"false");
    await apply(data([{id:"Z",rev:2,deleted:true}]));await expect([],"0/0/0");
    await apply();await apply(" \n  ");await expect([],"0/0/0");
  });
  await test("reject",async({p,apply,expect,ack})=>{
    await apply();await ack("Z").click();await p.check("#open");
    await apply("bad\n[]");await expect(["q","old"],"2/3/2");
    assert((await p.innerText("#notice")).trim());await p.click("#undo");await expect(["Z","q","old"],"3/3/3");
    await p.reload();await expect(["Z","q","old"],"3/3/3");
  });
  await test("reload",async({p,apply,expect,ack})=>{
    await apply();await ack("Z").click();await p.check("#open");await p.fill("#search","дв");await p.selectOption("#level","2");
    await expect(["q"],"1/3/2");await p.reload();await expect(["q"],"1/3/2");
    assert.equal(await p.inputValue("#search"),"дв");assert.equal(await p.inputValue("#level"),"2");
    assert(await p.isChecked("#open"));assert(await p.isDisabled("#undo"));
  });
  await test("recover",async({p,apply,expect})=>{
    await apply();
    await p.evaluate(()=>{for(const k of Object.keys(localStorage))localStorage.setItem(k,"{");});
    await p.reload();await expect([],"0/0/0");await apply();await expect(["Z","q","old"],"3/3/3");
  });
  await test("denied",async({apply,expect,ack})=>{
    await apply();await ack("Z").click();await expect(["Z","q","old"],"3/3/2");
  },{deny:true});
  await test("narrow",async({p,apply,expect,ack,row})=>{
    const long="d".repeat(64),literal="<b>текст</b> "+"я".repeat(350);
    await apply(data([one("__proto__",3,1,literal),one(long)]));await expect(["__proto__",long],"2/2/2");
    assert((await row("__proto__").textContent()).includes(literal));
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await ack("__proto__").click();await expect(["__proto__",long],"2/2/1");
  },{narrow:true});
 }finally{await b.close();}
 console.log(JSON.stringify(groups));
}
main().catch(e=>{console.error(e);process.exitCode=1;});
