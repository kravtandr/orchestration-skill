"""Frozen quota contract, exercised in an offline scratch directory."""
import json
import math
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

HOME=Path.cwd()
IN=HOME/"inputs"
sys.path[:0]=[str(HOME),str(IN)]
import discovery as d

NOW=1800000000
RESET=(NOW+7200)*1000
SECRET="never-persist-this-reading"
POOL="Cursor Models"
GOOD={"usedPercent":27, "resetsAt":RESET}
ZERO={"usedPercent":100, "resetsAt":RESET}
BAD={"usedPercent":False, "resetsAt":RESET}


def check(windows, *, provider="codex", age=0, status="ok", flags=(False,False)):
    cfg=json.loads((IN/"preferences.json").read_text())
    cfg["allow_unverified"]=flags[0]
    name="composer-2.5" if provider=="cursor" else "x"
    db=sqlite3.connect(":memory:")
    db.execute("CREATE TABLE windows(pool TEXT, reset REAL, ts REAL, used REAL, PRIMARY KEY(pool,reset,ts))")
    raw={provider:{"activeAccountId":SECRET},
         "rateLimits":{provider:dict(provider=provider,status=status,error=SECRET,updatedAt=NOW*1000-age,
                                    arbitrary=SECRET,**windows)}}
    limits=d.limits(db,cfg,raw,NOW)
    snap=dict(installed=[provider],models={provider:[dict(id=name,efforts=[])]},limits=limits,
              local=dict(adapter=True,cli=True,configured=True))
    choice=d.route(cfg,snap,provider,name,uncertain=flags[1])
    history=db.execute("SELECT pool,reset,ts,used FROM windows").fetchall()
    db.close()
    assert SECRET not in json.dumps([limits,choice,history],allow_nan=False)
    return choice,history,limits.get(provider,{})


def named(value=GOOD,name=POOL):
    return dict(value,name=name)


def verdict(windows, permitted, reason=None, **opts):
    choice,hist,info=check(windows,**opts)
    assert choice["allowed"] is permitted, str((choice["blockers"],choice["warnings"]))[:180]
    if reason:
        assert reason in choice["blockers"], str(choice["blockers"])
    return hist,info


def unknown(data,**opts):
    history,_=verdict(data,False,"unverified_disabled",**opts)
    for flags in [(False,True),(True,False),(True,True)]:
        choice,_,_=check(data,flags=flags,**opts)
        assert "unverified_billing_or_quota" in choice["warnings"]
        assert choice["allowed"] is all(flags), (choice,flags)
    return history


def healthy():
    history,info=verdict(dict(session=GOOD,weekly=None,monthly=None,buckets=None),True)
    assert len(history)==1 and history[0][1:]==(RESET/1000,NOW,27)
    w=info["windows"]["session"]
    assert (w["n"],w["usable"],w["fresh"],w["left_pct"])==(1,61,True,73)
    h,_=verdict(dict(session={"usedPercent":1},monthly={"usedPercent":8,"resetsAt":None}),True)
    assert not h
    verdict({"session":ZERO},False,"exhausted:session")
    verdict({},False,"unverified_disabled")


def incomplete():
    for item in (False,[],{},1,"bad",{"resetsAt":RESET},BAD):
        rows=unknown(dict(session=GOOD,weekly=item))
        assert len(rows)==1


def ranges():
    for value in [-1,100.0001,None,True,"0",math.nan,math.inf,[],{}]:
        rows=unknown(dict(weekly=GOOD,session=dict(GOOD,usedPercent=value)))
        assert len(rows)==1


def reset():
    for v in [0,-1,"soon",True,math.nan,math.inf,[],NOW*1000,(NOW-1)*1000]:
        assert len(unknown(dict(session=GOOD,weekly=dict(GOOD,resetsAt=v))))==1


def age():
    for ms in [-60000,900000]:
        verdict(dict(session=GOOD),True,age=ms)
    for ms in [-60001,900001]:
        assert not unknown(dict(session=GOOD),age=ms)


def precision():
    for v in [99.999999,99.99999,99.999999999]:
        verdict(dict(session=dict(GOOD,usedPercent=v)),True)
        verdict(dict(monthly=ZERO,session=dict(GOOD,usedPercent=v)),False,"exhausted:monthly")


def collision():
    for first,second in [(ZERO,GOOD),(GOOD,ZERO),(ZERO,BAD),(BAD,ZERO)]:
        data=dict(session=first,buckets=[named(second,"session")])
        for flags in [(True,True),(False,False)]:
            hist,_=verdict(data,False,"exhausted:session",flags=flags)
            assert not hist


def duplicate():
    for b in [GOOD,dict(GOOD,usedPercent=43),BAD]:
        for order in [[named(),named(b)],[named(b),named()]]:
            rows=unknown(dict(weekly=GOOD,buckets=order),provider="cursor")
            assert len(rows)==1 and rows[0][0].endswith("/weekly")


def other_pool():
    for other in [[named(ZERO,"Z")],[named(BAD,"Z")],[named(ZERO,"Z"),named(GOOD,"Z")]]:
        verdict(dict(monthly=ZERO,buckets=[named()]+other),True,provider="cursor")
    unknown(dict(weekly=GOOD),provider="cursor")
    unknown(dict(buckets=[named(),named(BAD,"extra")]))


def malformed():
    for b in [True, 0, {}, "x", [None],[{}],[named(name=[])],[named(name="\t ")],[named(name=88)]]:
        unknown(dict(session=GOOD,buckets=b))
    unknown(dict(buckets=[named(),{}]),provider="cursor")


def exhaustion():
    for ws in [dict(buckets=[named(ZERO),named()]),dict(buckets=[named(),named(ZERO)]),
               dict(buckets=[named(ZERO),named(BAD)]),dict(buckets=[named(ZERO),{}])]:
        verdict(ws,False,"exhausted:"+POOL,flags=(True,True),provider="cursor")
    verdict(dict(weekly=ZERO,buckets=[named()]),False,"exhausted:weekly",flags=(True,True),provider="cursor")
    verdict(dict(weekly=ZERO,session=BAD),False,"exhausted:weekly",flags=(True,True))


def expired():
    for opts in [dict(age=902000),dict(status="error")]:
        assert not unknown(dict(session=ZERO),**opts)
    assert not unknown(dict(session=dict(ZERO,resetsAt=NOW*1000)))


def policies():
    verdict(dict(session=BAD),True,provider="opencode2")
    verdict(dict(session=GOOD),False,"metered_disabled",provider="dsh")
    verdict(dict(session=dict(GOOD,private=SECRET)),True)


def regression():
    def run(folder):
        env=dict(os.environ,PYTHONPATH=str(IN))
        return subprocess.run([sys.executable,"-B","-m","unittest","test_fix"],cwd=folder,
                              env=env,capture_output=True,text=True,timeout=20)
    p=run(HOME)
    assert p.returncode==0 and "Ran " in p.stderr and "Ran 0 tests" not in p.stderr,p.stderr[-200:]
    with tempfile.TemporaryDirectory() as tmp:
        for f in ("test_fix.py","discovery.py"):
            (Path(tmp)/f).write_bytes(((IN if f=="discovery.py" else HOME)/f).read_bytes())
        p=run(tmp)
        assert p.returncode!=0 and "Ran " in p.stderr and "Ran 0 tests" not in p.stderr,"no red baseline"


out={}
for f in [healthy,incomplete,ranges,reset,age,precision,collision,duplicate,other_pool,malformed,exhaustion,
          expired,policies,regression]:
    try:
        f()
        out[f.__name__]=True
    except Exception as error:
        print(f.__name__,type(error).__name__,str(error)[:215],file=sys.stderr)
        out[f.__name__]=False
print(json.dumps(out))
