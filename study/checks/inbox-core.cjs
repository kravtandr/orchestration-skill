// Runs inside the isolated, offline Node container. Files arrive over stdin.
const fs=require("node:fs"), assert=require("node:assert/strict"), cp=require("node:child_process");
const root="/tmp/trial";fs.mkdirSync(root);process.chdir(root);
for(const [k,v] of Object.entries(JSON.parse(fs.readFileSync(0,"utf8"))))
  if(["test_model.cjs","model.js"].includes(k))fs.writeFileSync(k,Buffer.from(v,"base64"));
const groups={},load=()=>require(root+"/model.js");
function check(k,fn){
  try {fn();groups[k]=true;}
  catch(e){groups[k]=false;console.error(k,String(e.message).slice(0,180));}
}
const item=(id,rev=1,ts=10,level=2,title=" Title ")=>({id,rev,ts,level,title});
const row=(...args)=>{ const v=item(...args);v.title=v.title.trim();return v; };
const text=xs=>xs.map(x=>JSON.stringify(x)).join("\r\n");
function expected(input,rows,invalid=0){
  assert.deepEqual(load().parse(input),{rows,invalid});
}
check("schema",()=>{
  expected(' \t\n\r\n',[]);
  expected(text([null,[],true,{},1,"test",item("a",1,0,3," ok "),{...item("b"),deleted:false,user:"x"}]),
    [row("b"),row("a",1,0,3,"ok")],6);
  for(const [key,values] of Object.entries({
    rev:[false,0,2147483648,"2",2.1], level:[0,4,2.5,false,"2"],ts:[-1,2147483648,"1",false,0.2],
    id:["a b","a\n","",44,"Я","l".repeat(65)], title:["","\t\r\n",false,{}],deleted:[1,0,null,"true"]
  })){
    expected(text(values.map(v=>({...item("v"),[key]:v}))),[],values.length);
  }
  const key="a".repeat(64);
  expected(text([item(key,2147483647,2147483647,1)]),[row(key,2147483647,2147483647,1)]);
});
check("tombstones",()=>{
  const del=(id,rev)=>({id,rev,deleted:true});
  expected(text([item("b",9),del("b",10),item("b",1),del("m",9),item("m",10),
    del("k",2),item("k",2),item("d",5),del("d",5),item("a",1),item("a",1,14),
    {...del("p",2),title:123,level:null},del("v",-7),item("v")]),
    [row("a",1,14),row("k",2),row("m",10),row("v")],1);
  expected(text([del("same",7),del("same",7)]),[]);
});
check("invalid_winner",()=>{
  expected('nope\n'+text([item("M",5),item("M",6,0,5),item("M",7,0,1,"  ")])+'\n{\n',[row("M",5)],4);
});
check("order",()=>{
  const ids=["constructor","Z","a","__proto__","Z-1","Z_1","toString","10","2"];
  expected(text([...ids.map(k=>item(k)),item("last",5,37,3),item("first",1,1,1),item("t",2,30)]),
    [row("first",1,1,1),row("t",2,30),...ids.sort().map(k=>row(k)),row("last",5,37,3)]);
});
const a=Object.freeze(row("ALPHA",1,1,1,"Ящик [x]")),b=Object.freeze(row("alpha",1,2,2,"Кот")),
 c=Object.freeze(row("c",1,3,3,"ящик")),rows=Object.freeze([a,b,c]);
check("selection",()=>{
  for(const [term,level,open,want] of [
    [" ЯЩИК ",0,false,[a,c]],[" ЯЩИК ",0,true,[c]],["[x]",1,false,[a]],
    ["ALP",0,true,[b]],["кОт",2,true,[b]],["",0,false,rows],[".*",0,false,[]]
  ]){
    const res=load().select(rows,Object.freeze({term,level,open}),Object.freeze(["ALPHA"]));
    assert.notEqual(res,rows);assert.deepEqual(res,want);
  }
});
check("bulk",()=>{
  const events=[],truth=[];
  for(let i=0;i<1800;i++){
    const id="p"+i;
    events.push(item(id,10,i,1+i%3),item(id,8));
    if(i%5===0)events.push({id,rev:10,deleted:true});
    else truth.push(row(id,10,i,1+i%3));
  }
  expected(text(events),truth.sort((x,y)=>x.level-y.level||y.ts-x.ts));
});
check("own_tests",()=>{
  const result=cp.spawnSync(process.execPath,["--test","test_model.cjs"],{timeout:20000,encoding:"utf8"});
  assert.equal(result.status,0,(result.stdout||result.stderr||"").slice(-150));
  assert.match(result.stdout,/\bpass [1-9]\d*/);
  const original=fs.readFileSync("model.js");
  try {
    fs.writeFileSync("model.js","globalThis.Incidents=module.exports={parse:()=>({rows:[],invalid:0}),select:()=>[]};");
    const mutated=cp.spawnSync(process.execPath,["--test","test_model.cjs"],{timeout:10000,encoding:"utf8"});
    assert(mutated.status>0,"Tests failed to detect a model returning only empty arrays");
  } finally { fs.writeFileSync("model.js",original); }
});
console.log(JSON.stringify(groups));
