"""Execute the 12 review cases against the trusted, frozen code. No subscriptions or Orca."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch, Mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import impact


def allowed(call):
    try:
        call()
        return True
    except ValueError:
        return False


def run(tmp):
    for name,text in impact.snapshot().items():
        f=tmp/name
        f.parent.mkdir(parents=True,exist_ok=True)
        f.write_text(text)
    for name in (ROOT/"fixtures/browser").glob("*.src"):
        (tmp/"site"/name.stem).write_bytes(name.read_bytes())
    sys.path.insert(0,str(tmp/"adaptive-orchestrator/scripts"))
    os.environ.update(ADAPTIVE_HOME=str(tmp/"scratch"),ORCA_AGENT_SESSION_ID="oracle")
    from forecast import forecast
    import experience as exp, discovery, dispatch, verification as ver, orchestrator
    from settings import config, digest
    db=exp.connect()
    cfg=config()
    now=1800000000
    out={}

    def quota(agent,**updates):
        item=dict(provider=agent,status="ok",updatedAt=now*1000)
        item.update(updates)
        limits=discovery.limits(db,cfg,{"rateLimits":{agent:item}},now)
        model="composer-2.5" if agent=="cursor" else "gpt-6.3-astra"
        snap=dict(installed=[agent],limits=limits,models={agent:[{"id":model}]})
        return limits[agent],discovery.route(cfg,snap,agent,model)

    reset=(now+3600)*1000
    c,r=quota("codex",updatedAt=now*1000-900750,session=dict(usedPercent=25,resetsAt=reset))
    out["clock"]=[c["age_s"],c["status"],r["allowed"]]
    db.execute("DELETE FROM windows")
    c,r=quota("cursor",buckets=[dict(name="Cursor Models",usedPercent=x,resetsAt=reset) for x in (100,25)])
    out["collision"]=[db.execute("SELECT count(*) FROM windows").fetchone()[0],
                      c["windows"]["Cursor Models"]["left_pct"],r["allowed"]]
    c,r=quota("codex",weekly=dict(usedPercent=99.99999,resetsAt=reset))
    w=c["windows"]["weekly"]
    out["sliver"]=[w["left_pct"],w["risk"],"exhausted:weekly" in r["blockers"]]
    samples=[(now-s,u) for s,u in [(10800,37),(7200,70),(3600,59),(0,64)]]
    f=forecast(samples,now,now+17280,36,cfg["reserve_pct"]["codex"])
    out["trend"]=[f["n"],f["burn_per_day"],f["risk"]]

    def job(**kw):
        return exp.reserve(db,cfg,"codex","x","low","review","mixed","bounded","worker",**kw)
    src="/tmp/Dir/a.txt"
    with patch("experience.project",return_value="fixed"):
        exp.update(db,job(inputs=[src]),"unknown")
        out["paths"]=[len(exp.running(db))==1,allowed(lambda:job(paths=["/tmp/dir/A.txt"])),
                      allowed(lambda:job(inputs=[src]))]
        with db:
            db.execute("DELETE FROM jobs")
        for s in exp.OUTCOMES:
            exp.update(db,job(),s)
        row=exp.stats(db)[0]
        out["stats"]=[row[k] for k in ("n","first_pass_pct","accepted_pct")]

    snap=dict(installed=[],models={},limits={})
    work=dict(worktree=dict(path=str(Path.cwd()),identity={"executionHostId":"local"},id="xyz"))
    args=["dispatch","--agent","codex","--read-only","--spec-file","text.md"]
    parse=orchestrator.parser().parse_args
    with patch("dispatch.guard_worker"),patch("dispatch.orca",return_value=work), \
            patch("dispatch.discover",return_value=snap),patch("dispatch.experience.reserve") as reserve, \
            patch("dispatch.subprocess.run",return_value=Mock(returncode=0,stdout='{"result":1}')):
        dry=dispatch.start(parse(args+["--dry-run"]),db,cfg,"read")
        planned=dispatch.start(parse(args+["--plan"]),db,cfg,"read")
        out["planning"]=[dry["route"]["allowed"] is False,planned==1,reserve.called]
        long=args+["--kind","calibration","--long-context"]
        limit=960*1024
        cmd=dispatch.build(parse(long),cfg,snap,"x"*limit)[2]
        assert not allowed(lambda:dispatch.build(parse(long),cfg,snap,"x"*(limit+1)))
        out["brief"]=[limit,cmd[cmd.index("--worktree")+1],allowed(lambda:dispatch.build(parse(long+["--plan"]),cfg,snap,"x"))]

    session="session_"+"a"*36
    base=tmp/".kimi-code/sessions/owner"/session
    wire=base/"agents/main/wire.jsonl"
    wire.parent.mkdir(parents=True)
    (base/"state.json").write_text(json.dumps({"id":session}))
    model="kimi-code/k3.1-pro-highspeed"
    call=dict(agentId="main",type="usage.record",usageScope="turn",model=model,
              usage=dict(inputOther=10,inputCacheRead=100,inputCacheCreation=25,output=8))
    end=dict(agentId="main",type="turn.ended",reason="completed",replyModel={"model":model.split("/")[1]},modelSteps=[])
    report=dict(worker=dict(startOptions=dict(agent="kimi"),dispatchId="d",state="succeeded",stage="settled",worktreeId="w"),
                dispatch=dict(id="d",runId="r",taskId="t"),terminalResource={"endpointIncarnation":"structured:x"})
    with patch("verification.Path.home",return_value=tmp),patch("verification.native",return_value=session), \
            patch("verification.orca",return_value=report):
        wire.write_text(json.dumps(call)+"\n"+json.dumps(end))
        usage=ver.kimi_usage(session)[1]
        wire.write_text(json.dumps(call))
        out["kimi"]=[usage["input_tokens"],usage["cache_tokens"],ver.evidence("d","kimi",model)["proof"]]

    def decision(agent,proof,mode="worker",check=None):
        row=dict(owner=digest("oracle"),dispatch="d",agent=agent,model="m",mode=mode,status="active")
        info=dict(state="succeeded",settled=True,proof=proof,observed=["m"],metrics={})
        with patch("dispatch.experience.lookup",return_value=row),patch("dispatch.evidence",return_value=info), \
                patch("dispatch.experience.update"),patch("dispatch.acceptance.orca") as cli, \
                patch("dispatch.subprocess.run",return_value=Mock(returncode=0)) as run_test:
            ok=allowed(lambda:dispatch.assess(db,"d","accepted",check=check,keep=bool(check)))
            return ok,run_test.called,cli.called
    out["proof"]=[decision(a,p)[0] for a,p in (("cursor","launch"),("kimi","launch"),("codex","requested"))]
    check=decision("codex","verified","child",["verify"])
    out["review"]=[decision("codex","verified","child")[0],check[0] and check[1],check[2]]
    db.close()
    js="""const run=require('./preview.cjs');run('./app.js',async(p,go)=>{
      await go('#models/opencode2?billing=local');
      console.log(JSON.stringify(await p.evaluate(()=>[document.querySelectorAll('.model').length,
        document.querySelectorAll('.model[open]').length,document.querySelector('[data-filter][aria-pressed=true]').dataset.filter])));
    });"""
    out["guide"]=json.loads(subprocess.check_output(["node","-e",js],cwd=tmp/"site",text=True))
    return out


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as root:
        observed=run(Path(root))
    print(json.dumps(observed))
    assert impact.score(observed)["groups_complete"]==len(impact.KEY)
