"""Exploratory follow-up. Separate from preregistered queue.py. Use the same process API."""
import concurrent.futures
import json
from pathlib import Path
import subprocess
import sys
import threading


def call(db, body):
    p = subprocess.run([sys.executable,"-B","cli.py",db],input=body+"\n",text=True,
                       capture_output=True,timeout=10)
    if p.returncode != 0:
        return "lock" if "locked" in p.stderr else "process"
    try:
        return json.loads(p.stdout,parse_constant=lambda x: None)
    except ValueError:
        return "format"


def fresh(n):
    db = f"new{n}.db"
    g = threading.Barrier(8)
    def create(i):
        g.wait(timeout=10)
        return call(db,json.dumps(dict(op="put",key="k",payload=i)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        rows = list(pool.map(create, range(8)))
    if any(isinstance(v,str) for v in rows):
        return next(v for v in rows if isinstance(v,str))
    if len({r.get("id") for r in rows})!=1 or sum(r.get("created") is True for r in rows)!=1:
        return "semantics"
    return "ok"


def valid_numbers():
    raw = '{"op":"put","key":"r","payload":[1.234567890123456789,1e400]}'
    first = call("n.db",raw)
    second = call("n.db",'{"op":"claim","now":1,"lease":2}')
    # Decode decimals directly to compare the numeric payload, not its rendering.
    import decimal
    result = subprocess.run([sys.executable,"-B","cli.py","n.db"],capture_output=True,text=True,
                            input='{"op":"claim","now":3,"lease":2}\n',timeout=5)
    try:
        def strict(txt):
            return json.loads(txt,parse_float=decimal.Decimal,parse_constant=lambda s:None)
        return strict(result.stdout)["job"]["payload"]==strict(raw)["payload"]
    except (ValueError,TypeError,KeyError):
        return False


def extremes():
    db = "t.db"
    x = call(db,'{"op":"put","key":"ok","payload":0,"ready":-2147483648,"priority":2147483647}')
    j = call(db,'{"op":"claim","now":2147483647,"lease":2147483647}')
    return isinstance(x,dict) and isinstance(j,dict) and (j.get("job") or {}).get("until")==4294967294


if __name__=="__main__":
    states = [fresh(i) for i in range(24)]
    bad = [call("bad.db",'{"op":"put","key":"k","payload":'+literal+'}') for literal in ("NaN","Infinity","-Infinity")]
    print(json.dumps(dict(cold={k:states.count(k) for k in sorted(set(states))},
                          strict_invalid=bad==[{"error":"invalid"}]*3,
                          int32=extremes(),numbers=valid_numbers())))
