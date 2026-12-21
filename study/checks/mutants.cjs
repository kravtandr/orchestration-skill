// Exploratory test-suite diagnostics. Only run inside the offline Node container.
"use strict";
const assert = require("node:assert/strict");
const {spawnSync} = require("node:child_process");
const fs = require("node:fs");

// The same API is used with and without a single named fault in all trials.
function model(fault) {
  const integer = (value,min,max=2147483647) => Number.isInteger(value) && value>=min && value<=max;
  const validID = fault==="id_size" ? /^[a-zA-Z0-9_-]{1,65}$/
    : fault==="id_chars" ? /^.{1,64}$/u : /^[a-zA-Z0-9_-]{1,64}$/;
  function valid(e){
    if(!e || typeof e.id!=="string" || !validID.test(e.id)) return false;
    if(fault==="coerce_rev")e.rev=Number(e.rev);
    if(!integer(e.rev,1,fault==="rev_max"?2147483648:2147483647))return false;
    if(e.deleted===true || (fault==="delete_type" && !!e.deleted)) return true;
    return (e.deleted===undefined || e.deleted===false) && integer(e.ts,0) &&
      integer(e.level,fault==="level_min"?0:1,3) && typeof e.title==="string" &&
      (fault==="blank_title" ? e.title.length>0 : e.title.trim().length>0);
  }
  function parse(text){
    const current=new Map();
    let invalid=0;
    for(const line of text.split(/\r?\n/)){
      if(!line.trim())continue;
      let event;
      try {event=JSON.parse(line);} catch {
        if(fault!=="bad_json") invalid++;
        continue;
      }
      if(!valid(event)){invalid++;continue;}
      const old=current.get(event.id);
      if(fault==="ignore_delete" && event.deleted)continue;
      if(fault==="no_restore" && old?.deleted)continue;
      if(old && fault!=="last_rev" && (old.rev>event.rev || (old.rev===event.rev && fault==="first_tie"))) continue;
      current.set(event.id,event);
    }
    const rows=[];
    for(const {id,rev,ts,level,title,deleted} of current.values()){
      if(!deleted)rows.push({id,rev,ts,level,title:fault==="trim_title"?title:title.trim()});
    }
    rows.sort((a,b)=>(fault==="severity"?b.level-a.level:a.level-b.level)
      ||(fault==="time"?a.ts-b.ts:b.ts-a.ts)
      ||(fault==="id_sort"?a.id.localeCompare(b.id):Number(a.id>b.id)-Number(a.id<b.id)));
    return {rows,invalid};
  }
  function select(rows,{term,level,open},acked) {
    const lower=s=>fault==="term_case"?s:s.toLowerCase();
    const termKey=lower(fault==="term_trim"?term:term.trim());
    const identity=s=>fault==="ack_case"?s.toLowerCase():s;
    const omit=new Set(acked.map(identity));
    const result=rows.filter(r=>
      (!level || level===r.level || fault==="ignore_level") &&
      (!open || !omit.has(identity(r.id)) || fault==="ignore_ack") &&
      (!termKey || (fault!=="no_id" && lower(r.id).includes(termKey))
        || (fault!=="no_title" && lower(r.title).includes(termKey))));
    return fault==="alias" && result.length===rows.length ? rows : result;
  }
  return {parse,select};
}
const event=(id,rev=1,ts=0,level=2,title="Report")=>({id,rev,ts,level,title});
const base=event("A");
const parse=(...events)=>api=>api.parse(events.map(e=>JSON.stringify(e)).join("\n"));
const select=(options,acked=[])=>api=>{
  const rows=[base];
  const result=api.select(rows,{term:"",open:false,level:0,...options},acked);
  return [result,rows===result];
};
const examples={
  id_size:parse(event("a".repeat(65))), id_chars:parse(event("a.b")),
  coerce_rev:parse(event("A","1")), rev_max:parse(event("A",2147483648)),
  level_min:parse(event("A",1,0,0)), delete_type:parse({...base,deleted:"false"}),
  blank_title:parse({...base,title:" "}), bad_json:api=>api.parse("{"),
  last_rev:parse(event("A",2),base), first_tie:parse(base,event("A",1,3)),
  ignore_delete:parse(base,{id:"A",rev:2,deleted:true}),
  no_restore:parse({id:"A",rev:1,deleted:true},event("A",2)),
  trim_title:parse({...base,title:" x "}),severity:parse(base,event("B",1,0,1)),
  time:parse(base,event("B",1,3)),id_sort:parse(event("Z"),event("a")),
  no_id:select({term:"A"}),no_title:select({term:"Report"}),term_case:select({term:"REPORT"}),
  term_trim:select({term:" Report "}),ignore_level:select({level:1}),
  ignore_ack:select({open:true},["A"]),ack_case:select({open:true},["a"]),alias:select({}),
};
const template=fault=>`globalThis.Incidents=(${model.toString()})(${JSON.stringify(fault)});\nif(typeof module!=="undefined")module.exports=globalThis.Incidents;\n`;

function run(){
  assert.equal(Object.keys(examples).length,24);
  for(const [id,witness] of Object.entries(examples))
    assert.notDeepEqual(witness(model(id)),witness(model("")),id);
  const {suites,control}=JSON.parse(fs.readFileSync(0,"utf8"));
  fs.mkdirSync("/tmp/cases");
  process.chdir("/tmp/cases");
  const files={"model.js":Buffer.from(template("")).toString("base64"),"test_model.cjs":Object.values(suites)[0]};
  const baseline=spawnSync(process.execPath,["-e",control],{input:JSON.stringify(files),encoding:"utf8",timeout:30000});
  assert.equal(baseline.status,0,baseline.stderr);
  const groups=JSON.parse(baseline.stdout);
  assert.equal(Object.keys(groups).length,7);
  assert.ok(Object.values(groups).every(Boolean),baseline.stderr);
  const scores={};
  for(const [name,tests] of Object.entries(suites)){
    fs.writeFileSync("test_model.cjs",Buffer.from(tests,"base64"));
    scores[name]={};
    for (const id of ["",...Object.keys(examples)]){
      fs.writeFileSync("model.js",template(id));
      const r=spawnSync(process.execPath,["--test","--test-reporter=tap","test_model.cjs"],
                        {encoding:"utf8",timeout:13000});
      assert.ok(!r.error && !r.signal && [0,1].includes(r.status),name+" "+id);
      const n=Number(r.stdout.match(/# tests (\d+)\b/)?.[1]);
      const fails=Number(r.stdout.match(/# fail (\d+)\b/)?.[1]);
      assert.ok(n>0 && fails>=0 && (fails>0)===(r.status===1),name+" "+id);
      if(!id){
        assert.equal(fails,0,name+" failed control "+r.stdout.slice(-450));
        scores[name].tests=n;
        scores[name].detected={};
      } else {
        assert.equal(n,scores[name].tests,name);
        scores[name].detected[id]=fails>0;
      }
    }
  }
  console.log(JSON.stringify(scores));
}
run();
