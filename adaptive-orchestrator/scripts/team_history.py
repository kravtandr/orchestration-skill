"""Team ledger. Jobs remain the only source of truth for approval and worker identity."""

import json
import math
import time
import uuid
from collections import Counter, defaultdict
from graphlib import TopologicalSorter
from pathlib import Path
from statistics import median

import experience
import usage as token_usage
import team_plan as planner
from runtime import coordinator, require
from settings import digest
from team_metrics import summarize

GOOD = ("accepted", "reworked")


def owner():
    require(coordinator(), "Need Orca coordinator")
    return digest(coordinator())


def decode(row):
    data = dict(row)
    for key in ("doc", "plan"):
        data[key] = json.loads(data[key])
    return data


def load(db, team, states=("open",)):
    row = db.execute(
        "SELECT * FROM team_runs WHERE id=? AND project=? AND owner=?",
        (team, experience.project(), owner()),
    ).fetchone()
    require(row, "Unknown team for this project and session")
    require(not states or row["status"] in states, "Team is " + row["status"])
    run = decode(row)
    # The project key intentionally spans Git worktrees. A final test must not.
    root = run["plan"].get("workspace")
    require(
        root is None or root == digest(Path.cwd().resolve()), "Use the original parent workspace"
    )
    return run


def jobs(db, team):
    return [
        dict(row)
        for row in db.execute(
            """SELECT j.*, t.rowid AS seq, t.block, t.revision, t.ready, t.ended, t.approved, t.integrating,
                  r.provider, r.pool, r.billing, r.account, r.backend
             FROM team_jobs t JOIN jobs j ON j.id=t.job JOIN routes r ON r.job=t.job
            WHERE t.team=? ORDER BY t.rowid""",
            (team,),
        )
    ]


def latest(db, team):
    return {j["block"]: j for j in jobs(db, team)}


def open_runs(db):
    if not coordinator():
        return []
    return [
        dict(row)
        for row in db.execute(
            """SELECT id, strategy, revision, started, status FROM team_runs
           WHERE project=? AND owner=? AND status IN ('open','checking') ORDER BY started""",
            (experience.project(), owner()),
        )
    ]


def create(db, doc, strategy, plan):
    team = uuid.uuid4().hex
    plan["workspace"] = digest(Path.cwd().resolve())
    plan["initial"] = dict(strategy=strategy, expected_s=plan["expected_s"])
    with db:
        db.execute(
            """INSERT INTO team_runs
                    (id,project,owner,started,status,revision,doc,strategy,plan)
                    VALUES(?,?,?,?,'open',1,?,?,?)""",
            (
                team,
                experience.project(),
                owner(),
                time.time(),
                json.dumps(doc),
                strategy,
                json.dumps(plan),
            ),
        )
    return team


def claim(run, block, native_slots=0):
    """Inserted atomically with the actual job. No orphan slot if another start wins."""

    def link(db, job):
        current = load(db, run["id"])
        require(current["revision"] == run["revision"], "Plan changed")
        latest_jobs = latest(db, run["id"])
        require(block not in latest_jobs or retryable(run, latest_jobs[block]), "Already attempted")
        require(not unresolved(run, block, latest_jobs), "Predecessor not accepted")
        assignment = run["plan"]["assignment"][block]
        actual = dict(
            db.execute(
                "SELECT j.*, r.provider,r.account,r.pool,r.billing FROM jobs j JOIN routes r ON j.id=r.job WHERE j.id=?",
                (job,),
            ).fetchone()
        )
        b = run["doc"]["blocks"][block]
        require(
            actual["project"] == current["project"]
            and actual["owner"] == current["owner"]
            and json.loads(actual["targets"]) == {"write": b["targets"], "read": b["inputs"]},
            "Workspace or declared files changed",
        )
        mode = "isolated" if assignment["via"] == "ask" else assignment["via"]
        require(
            actual["mode"] == mode
            and actual["agent"] == assignment["agent"]
            and actual["model"] == assignment["model"]
            and actual["effort"] == assignment.get("effort", "default"),
            "Assignment changed",
        )
        if mode != "coordinator":
            require(
                assignment["route_key"] == planner.route_key(actual),
                "Billing identity changed; replan",
            )
        if assignment["via"] == "native":
            count = sum(
                r["mode"] == "native" and r["owner"] == owner() for r in experience.running(db)
            )
            require(count <= native_slots, "Native capacity reserved")
        db.execute(
            "INSERT INTO team_jobs(job,team,block,revision) VALUES(?,?,?,?)",
            (job, run["id"], block, run["revision"]),
        )

    return link


def retryable(run, job):
    return job["status"] in experience.OUTCOMES and (job["id"] in run["plan"].get("retry", []))


def stale(run, last):
    """A previously accepted downstream result cannot validate a newer upstream attempt."""
    graph = {k: b["after"] for k, b in run["doc"]["blocks"].items()}
    invalid = set()
    for key in TopologicalSorter(graph).static_order():
        if key in last and any(
            p not in last
            or last[p]["status"] not in GOOD
            or p in invalid
            or retryable(run, last[p])
            or last[p]["seq"] > last[key]["seq"]
            for p in graph[key]
        ):
            invalid.add(key)
    return invalid


def unresolved(run, key, last, invalid=None):
    # A wave shares one snapshot. A new transaction must check its own, current snapshot.
    if invalid is None:
        invalid = stale(run, last)
    return [
        p
        for p in run["doc"]["blocks"][key]["after"]
        if p not in last or last[p]["status"] not in GOOD or p in invalid or retryable(run, last[p])
    ]


def replace(db, run, doc, strategy, plan, retries):
    with db:
        db.execute("BEGIN IMMEDIATE")
        current = load(db, run["id"])
        require(run["revision"] == current["revision"], "Concurrent replan")
        last = latest(db, run["id"])
        old = current["doc"]["blocks"]
        require(set(old) <= set(doc["blocks"]), "Keep original blocks when replanning")
        require(
            all(not b["local_only"] or doc["blocks"][k]["local_only"] for k, b in old.items()),
            "Cannot relax local-only",
        )
        require(not current["doc"]["local_only"] or doc["local_only"], "Cannot relax local-only")
        require(not current["doc"]["require_review"] or doc["require_review"], "Cannot drop review")
        require(not current["doc"].get("critical") or doc.get("critical"), "Cannot drop critical")
        require(
            doc.get("guard_count", 0) >= current["doc"].get("guard_count", 0),
            "Cannot drop required guards",
        )
        require(set(retries) <= set(last), "Unknown retry")
        plan["workspace"] = digest(Path.cwd().resolve())
        if "initial" in current["plan"]:
            plan["initial"] = current["plan"]["initial"]
        elif current["revision"] == 1:
            plan["initial"] = dict(
                strategy=current["strategy"], expected_s=current["plan"]["expected_s"]
            )
        invalid = stale(current, last)
        plan["retry"] = []
        for k, job in last.items():
            if k in retries or retryable(current, job):
                require(
                    job["status"] in experience.OUTCOMES
                    and (job["status"] not in GOOD or k in invalid or retryable(current, job)),
                    "Only settled unsuccessful attempts may be retried",
                )
                require(
                    old[k]["role"] == doc["blocks"][k]["role"]
                    and old[k]["targets"] == doc["blocks"][k]["targets"],
                    "Keep retry role and targets",
                )
                plan["retry"].append(job["id"])
            else:
                require(old[k] == doc["blocks"][k], "Preserve attempted blocks or retry explicitly")
                require(
                    plan["assignment"][k] == current["plan"]["assignment"][k],
                    "Attempt changed during replan",
                )
        db.execute(
            """UPDATE team_runs SET doc=?,plan=?,strategy=?,revision=revision+1
                      WHERE id=?""",
            (json.dumps(doc), json.dumps(plan), strategy, run["id"]),
        )


def integrate(db, team, key):
    with db:
        db.execute("BEGIN IMMEDIATE")
        load(db, team)
        job = latest(db, team).get(key)
        require(
            job and job["mode"] == "child" and job["status"] == "active" and not job["integrating"],
            "Need an active child before transfer",
        )
        db.execute("UPDATE team_jobs SET integrating=? WHERE job=?", (time.time(), job["id"]))
    return dict(
        job=job["id"], dispatch=job["dispatch"], next="Transfer approved changes, then accept"
    )


def summarize_run(db, run):
    """Use report time for overlap, final approval for gates. Unknown usage stays missing."""
    rows = jobs(db, run["id"])
    attempts, handoffs, usage, proofs = [], [], {}, Counter()
    timeline, approvals = [], []

    def offset(t):
        return round(t - run["started"], 3) if t is not None else None

    for r in rows:
        if r["ended"] is None:
            continue
        role = run["doc"]["blocks"][r["block"]]["role"]
        rec = dict(
            id=r["id"],
            agent=r["agent"],
            started=r["started"],
            ended=r["ended"],
            outcome=r["status"],
            kind="work" if role == "tests" else role,
        )
        if r["ready"] is not None and r["ready"] <= r["ended"]:
            rec["ready"] = r["ready"]
        attempts.append(rec)
        if r["mode"] not in ("coordinator", "native") and r["approved"] is not None:
            approvals.append(
                dict(
                    id=r["id"],
                    agent=r["agent"],
                    started=r["ended"],
                    ended=r["approved"],
                    kind="review",
                    outcome=r["status"],
                )
            )
        timeline.append(
            dict(
                block=r["block"],
                revision=r["revision"],
                mode=r["mode"],
                agent=r["agent"],
                model=r["model"],
                proof=r["proof"],
                outcome=r["status"],
                start_s=offset(r["started"]),
                ready_s=offset(rec.get("ready")),
                end_s=offset(r["ended"]),
                approved_s=offset(r["approved"]),
            )
        )
        vals = json.loads(r["metrics"])
        if r["integrating"] and r["approved"]:
            handoffs.append(
                dict(
                    id="merge:" + r["id"],
                    agent="coordinator",
                    started=r["integrating"],
                    ended=r["approved"],
                    kind="integration",
                    outcome=r["status"],
                )
            )
        elif vals.get("integration_s") is not None and r["approved"]:
            handoffs.append(
                dict(
                    id="merge:" + r["id"],
                    agent="coordinator",
                    started=max(r["started"], r["approved"] - vals["integration_s"]),
                    ended=r["approved"],
                    kind="integration",
                    outcome=r["status"],
                )
            )
        proofs[r["proof"]] += 1
        # Never aggregate percentages across different providers/accounts. Counts expose missing telemetry.
        bucket = (r["agent"], r["provider"], r["account"], r["pool"], r["billing"], r["backend"])
        totals = usage.setdefault(
            bucket,
            dict(
                agent=r["agent"],
                provider=r["provider"],
                pool=r["pool"],
                billing="current" if r["mode"] == "coordinator" else r["billing"],
                backend=r["backend"],
                attempts=0,
                observed={},
                samples=Counter(),
            ),
        )
        totals["attempts"] += 1
        if token_usage.units(vals) is None:
            totals["incomplete_tokens"] = True
        for key in ("input_tokens", "output_tokens", "cache_tokens", "cost", "quota_used_pct"):
            if key in vals:
                totals["samples"][key] += 1
                totals["observed"][key] = round(totals["observed"].get(key, 0) + vals[key], 6)
    checks = [
        dict(r)
        for r in db.execute("SELECT * FROM team_checks WHERE team=? ORDER BY rowid", (run["id"],))
    ]
    verify = [
        dict(
            id="test:" + str(i),
            agent="coordinator",
            started=c["started"],
            ended=c["ended"],
            kind="verification",
            outcome="accepted" if c["passed"] else "rejected",
        )
        for i, c in enumerate(checks)
        if c["ended"] is not None
    ]
    result = summarize(attempts, run["started"], run["ended"])
    union = summarize(attempts + handoffs + verify, run["started"], run["ended"])
    for k in ("idle_s", "verify_s", "integration_s"):
        result[k] = union[k]
    if not handoffs:
        result["integration_s"] = None
    if approvals:
        waits = summarize(approvals, run["started"], run["ended"])
        result["approval_wait_s"] = round(waits["wall_s"] - waits["idle_s"], 3)
    else:
        result["approval_wait_s"] = None
    last = {j["block"]: j for j in rows}
    successful = run["status"] == "accepted" and all(r["status"] in GOOD for r in last.values())
    retries = len(rows) - len(last)
    corrections = sum(json.loads(j["metrics"]).get("corrections", 0) for j in rows)
    first = (
        successful
        and retries == 0
        and result["reworked"] == 0
        and not corrections
        and len(checks) == 1
    )
    unchanged = run["revision"] == 1
    initial = run["plan"].get("initial")
    assignment = run["plan"]["assignment"]
    return dict(
        result,
        id=run["id"],
        strategy=run["strategy"],
        single_child=len(assignment) == 1 and next(iter(assignment.values()))["via"] == "child",
        revision=run["revision"],
        status="defect" if not successful and run["status"] == "accepted" else run["status"],
        expected_s=run["plan"]["expected_s"] if unchanged else None,
        initial=initial,
        estimate_error_s=round(result["wall_s"] - initial["expected_s"], 3)
        if unchanged and successful and initial
        else None,
        last_guards=run["plan"].get("last_guards"),
        critical=run["doc"].get("critical", False),
        guard_count=run["doc"].get("guard_count", 0),
        comparable=unchanged and successful,
        timeline=timeline,
        first_pass=first,
        retries=retries,
        reported_corrections=corrections,
        checks=len(checks),
        integration_n=len(handoffs),
        usage=list(usage.values()),
        host_usage=run["plan"].get("host_usage"),
        uncached_plus_output=token_usage.breakdown(
            run["plan"].get("host_usage", {}), usage.values()
        ),
        proofs=dict(proofs),
    )


def completed(db, days, team=None):
    rows = db.execute(
        """SELECT * FROM team_runs WHERE project=? AND ended IS NOT NULL
                         AND (id=? OR (? IS NULL AND ended>=?)) ORDER BY ended DESC""",
        (experience.project(), team, team, time.time() - 86400 * days),
    )
    for row in rows:
        run = decode(row)
        yield run, summarize_run(db, run)


def prior(db, days):
    groups = defaultdict(list)
    defects = Counter()
    for run, metrics in completed(db, days):
        # A later confirmed defect must lower quality, never teach a fast time.
        key = run["plan"]["signature"]
        if metrics.get("status") == "defect" and run["revision"] == 1:
            defects[key] += 1
        elif metrics["comparable"] and run["plan"]["duration_s"] > 0:
            groups[key].append((metrics, run["plan"]["duration_s"]))
    result = {}
    for key in groups.keys() | defects.keys():
        items = groups[key]
        quality_n = len(items) + defects[key]
        ratios = sorted(m["wall_s"] / s for m, s in items)
        row = dict(
            n=len(items),
            first_pass_pct=round(100 * sum(m["first_pass"] for m, _ in items) / quality_n, 1),
            median_ratio=median(ratios) if ratios else None,
            p80_ratio=ratios[math.ceil(0.8 * len(ratios)) - 1] if ratios else None,
        )
        samples = [m.get("uncached_plus_output", {}).get("total") for m, _ in items]
        samples = [v for v in samples if v is not None]
        if samples:
            row.update(token_n=len(samples), median_tokens=median(samples))
        if defects[key]:
            row.update(quality_n=quality_n, defects=defects[key])
        result[key] = row
    return result


def stats(db, days, team=None):
    groups = defaultdict(list)
    for run, metrics in completed(db, days, team):
        if team:
            return metrics
        d = run["doc"]
        # The same strategy can send all files to one child or split them across authors.
        key = (
            run["strategy"],
            d["kind"],
            d["language"],
            d["complexity"],
            run["revision"] > 1,
            metrics["single_child"],
            # A DAG can also schedule several children strictly in sequence.
            metrics["peak"] > 1,
            d.get("critical", False),
            d.get("guard_count", 0),
        )
        groups[key].append(metrics)
    require(not team, "Unknown completed team")
    summary = []
    for key, items in groups.items():
        (
            strategy,
            kind,
            language,
            complexity,
            replanned,
            single_child,
            overlapped,
            critical,
            guards,
        ) = key
        good = [m for m in items if m["status"] == "accepted"]
        errors = [abs(m["estimate_error_s"]) for m in good if m["estimate_error_s"] is not None]
        measured = [
            m["uncached_plus_output"]["total"]
            for m in good
            if m.get("uncached_plus_output", {}).get("total") is not None
        ]
        summary.append(
            dict(
                strategy=strategy,
                single_child=single_child,
                overlapped=overlapped,
                critical=critical,
                guard_count=guards,
                token_n=len(measured),
                median_tokens=median(measured) if measured else None,
                forecast_n=len(errors),
                median_abs_error_s=round(median(errors), 3) if errors else None,
                kind=kind,
                language=language,
                complexity=complexity,
                n=len(items),
                outcomes=dict(Counter(i["status"] for i in items)),
                first_pass=sum(m["first_pass"] for m in items),
                replanned=replanned,
                first_pass_pct=round(100 * sum(m["first_pass"] for m in items) / len(items), 1),
                median_s=median(i["wall_s"] for i in good) if good else None,
                runs=[m["id"] for m in items],
            )
        )
    return summary
