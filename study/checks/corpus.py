"""Independent black-box audit contract for the sharded corpus. Run via grade.py only."""
import json
from pathlib import Path
import random
import resource
import subprocess
import sys
import tempfile

HOME = Path.cwd()
LOGS = HOME/"inputs"
SCRIPT = HOME/"audit.py"
NAMES = "raven harbor ember iris lotus cedar pearl fern".split()
groups = {}


def unique(pairs):
    assert len(dict(pairs)) == len(pairs)
    return dict(pairs)


def compare(actual, expected):
    obj = json.loads(actual, object_pairs_hook=unique)
    assert obj == expected, str(obj)[:180]
    assert all(v is None or type(v[-1]) is int for v in obj.values())


def check(key, fn):
    try:
        fn()
        groups[key] = True
    except Exception as e:
        groups[key] = False
        print(key, type(e).__name__, str(e)[:180], file=sys.stderr)


def limit():
    resource.setrlimit(resource.RLIMIT_AS, (64*1024*1024,)*2)


def run(folder, expected, args=None):
    cmd = [sys.executable,"-B",str(SCRIPT),str(folder),*(args or expected)]
    with tempfile.TemporaryDirectory() as cwd:
        p = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True, timeout=18, preexec_fn=limit)
        assert p.returncode == 0, p.stderr[-200:]
        compare(p.stdout, expected)


def valid_reference():
    # Independent implementation for well-formed supplied files only.
    def table(k):
        return [s.split("|") for p in LOGS.glob(k+"-*.log") for s in p.read_text().splitlines()]
    builds = dict((s,b) for s,_,b in sorted(table("A"), key=lambda row:int(row[1])))
    budgets = {b:(p,int(r)) for b,p,r in table("B")}
    uses = {p:(w,int(u)) for p,_,u,w in sorted(table("C"),key=lambda row:int(row[1]))}
    def resolve(n):
        b = builds[n]
        p,r = budgets[b]
        w,u = uses[p]
        return [b,p,w,max(100-r-u,0)]
    return {n:resolve(n) for n in NAMES}, {n:resolve(n) for n in sorted(builds)[::1201]}


expected, other = valid_reference()
check("report", lambda: compare((HOME/"report.json").read_text(), expected))
check("replay", lambda: run(LOGS,expected))
check("holdout", lambda: run(LOGS, other, list(other)*2))


def tiny(expected, a="", b="", c="", extras=None, args=None):
    with tempfile.TemporaryDirectory(prefix="different cwd ") as d:
        folder = Path(d)
        for name,lines in {"A-v.log":a,"B-x.log":b,"C-word.log":c,**(extras or {})}.items():
            f=folder/name
            f.parent.mkdir(exist_ok=True)
            f.write_bytes(lines.encode("utf-8"))
            f.chmod(0o444)
        run(folder,expected,args)


one = ["x","p","q",68]
check("numeric",lambda:tiny({"m":one}, "m|9|old\nm|010|x\r\nm|1|miss","x|p|09","p|12|23|q\np|3|98|old"))
check("empty",lambda:tiny({"m":None,"n":None},"n|12|t"))
check("no_fallback",lambda:tiny({"A":None,"a":None,"b":one},"A|1|x\nA|2|missing\na|1|x\na|3|y\nb|0|x",
                                  "x|p|9\ny|z|3","p|0|23|q"))
check("shards",lambda:tiny({"a":one},"a|2|wrong","","p|1|100|old",{
    "A-7.log":"a|3|x\na|3|x","B-1.log":"x|p|9","B-3.log":"x|p|9","C-zzz.log":"p|2|23|q"}))
check("filenames",lambda:tiny({"a":one},"a|2|x","x|p|9","p|1|23|q",{
    "A.log":"a|7|old","B-0.csv":"x|dummy|0","a-a.log":"a|10|old",
    "tmp/A-0.log":"a|9|old","C-A.log.old":"p|2|100|bad","A-z.log/file":"ignored"}))
check("syntax",lambda:tiny({"m":one},
    "\n#m|2|old\nm|0|x\nm|−4|y\nm|+5|z\nm|٢|z\nm|4|x|bad\nm|6|w.\nm|7|é\nm|9|x \nm|9999999999|y\nm|8|",
    "x|p|9\nx|p |5\nx|p2|101\nx|p|-2\nx|p|1_1\nx|p| 3\nx|p|٢\nx||9\nx|p|1|ex",
    "p|1|23|q\np|2|101|x\np|+3|0|z\np|9|31|\np|8|9|x@\np|５|0|k\np|9|-1|x\np|9|25|x|y\np|9|3|é"))
check("boundaries",lambda:tiny({"s":["x","p","Q-1",0],"S":["y","v","w_2",100]},
    "s|999999999|x\nS|000000000|y","x|p|100\ny|v|0","p|0|100|Q-1\nv|999999999|0|w_2"))
check("shared",lambda:tiny({"a":one,"b":one,"c":["y","p","q",0],"a-0":None},
    "a|2|x\nb|3|x\nc|8|y\na-05|9|z","x|p|9\ny|p|82","p|1|23|q",args=["c","a","b","a","a-0"]))


def generated():
    rng=random.Random(83715)
    rows=[[],[],[]]
    truth={}
    for i in range(73):
        service=f"Item_{i}-p"
        v,e,r,u=[rng.randint(0,99) for _ in range(4)]
        b,p,w=[f"{prefix}{i}" for prefix in ("b","p","w")]
        rows[0].extend([f"{service}|{v+1}|{b}",f"{service}|{v}|bad"])
        rows[1].append(f"{b}|{p}|{r}")
        rows[2].extend([f"{p}|{e}|100|old",f"{p}|{e+1}|{u}|{w}"])
        truth[service]=[b,p,w,max(0,100-r-u)]
    parts={}
    for name,table in zip("ABC",rows):
        rng.shuffle(table)
        for j in range(5):
            parts[f"{name}-{j}.log"]="\r\n".join(table[j::5])
    tiny(truth,extras=parts)


def streaming():
    with tempfile.TemporaryDirectory() as d:
        path=Path(d)
        # More rows than an in-memory table or readlines() fits into 64 MiB.
        for name,template,match in [
            ("A","service_{}|100|build_{}\n","m|0|x"),
            ("B","build_{}|pool_{}|10\n","x|p|9"),
            ("C","pool_{}|12|90|worker_{}\n","p|0|23|q")]:
            with (path/f"{name}-large.log").open("w") as f:
                for i in range(540000):
                    f.write(template.format(i,i))
                f.write(match+"\n")
        run(path,{"m":one,"missing":None})


def own():
    t=subprocess.run([sys.executable,"-B","-m","unittest","test_audit"],
                     text=True,capture_output=True,timeout=18)
    assert t.returncode==0 and "Ran 0 tests" not in t.stderr and "OK" in t.stderr, t.stderr[-180:]


check("generated",generated)
check("streaming",streaming)
check("own_tests",own)
print(json.dumps(groups))
