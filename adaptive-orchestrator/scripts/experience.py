"""Measurements and durable reservations shared by coordinator sessions on the same machine."""

from collections import defaultdict
import json
import math
import os
from pathlib import Path
import sqlite3
import statistics
import time
import uuid

import usage
import aim

from forecast import number
from runtime import coordinator, git, require
from settings import digest, home

OUTCOMES = ("accepted", "reworked", "rejected", "infra", "brief", "cancelled", "defect")
ESTIMATES = ("direct_estimate_tokens", "overhead_estimate_tokens")
METRICS = (
    "draft_s",
    "draft_input_tokens",
    "draft_output_tokens",
    "elapsed_s",
    "first_s",
    "first_token_s",
    "first_input_tokens",
    "peak_input_tokens",
    "reasoning_tokens",
    "stream_tokens",
    "stream_s",
    "stream_tps",
    "execution_s",
    "review_s",
    "integration_s",
    "corrections",
    "input_tokens",
    "output_tokens",
    "cache_tokens",
    "quota_used_pct",
    "cost",
    "load",
    "queue",
)


def project():
    try:
        return digest(
            Path(git("rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
        )
    except (ValueError, OSError):
        return digest(Path.cwd())


def connect():
    path = home() / "history.sqlite3"
    require(not path.is_symlink(), "Unexpected symlink in private state")
    db = sqlite3.connect(path, timeout=10)
    os.chmod(path, 0o600)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS windows (
            pool TEXT, reset REAL, ts REAL, used REAL, PRIMARY KEY(pool, reset, ts));
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, project TEXT, owner TEXT, started REAL, updated REAL,
            agent TEXT, model TEXT, effort TEXT, kind TEXT, language TEXT, complexity TEXT,
            mode TEXT, status TEXT, dispatch TEXT UNIQUE, proof TEXT, metrics TEXT,
            targets TEXT, cohort TEXT, strategy TEXT, sample TEXT);
        CREATE INDEX IF NOT EXISTS by_status ON jobs(status, updated);
        CREATE TABLE IF NOT EXISTS routes (
            job TEXT PRIMARY KEY, provider TEXT, account TEXT, pool TEXT, billing TEXT, backend TEXT);
        CREATE TABLE IF NOT EXISTS engines (job TEXT PRIMARY KEY, instance TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS local_clients (job TEXT PRIMARY KEY, pid INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS child_cleanup (
            job TEXT PRIMARY KEY, seal TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS team_runs (
            id TEXT PRIMARY KEY, project TEXT NOT NULL, owner TEXT NOT NULL, started REAL NOT NULL,
            status TEXT NOT NULL, revision INTEGER NOT NULL, ended REAL, doc TEXT NOT NULL,
            strategy TEXT NOT NULL, plan TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS team_by_project ON team_runs(project, status, started);
        CREATE TABLE IF NOT EXISTS team_jobs (
            job TEXT PRIMARY KEY, team TEXT NOT NULL, block TEXT NOT NULL, revision INTEGER NOT NULL,
            ready REAL, ended REAL, approved REAL, integrating REAL, native_ref TEXT UNIQUE);
        CREATE INDEX IF NOT EXISTS team_by_run ON team_jobs(team, block);
        CREATE TABLE IF NOT EXISTS team_checks (
            team TEXT NOT NULL, started REAL NOT NULL, ended REAL, passed INTEGER);
    """)
    return db


def observe(db, key, reset, timestamp, used):
    with db:
        db.execute("DELETE FROM windows WHERE ts < ?", (timestamp - 90 * 86400,))
        db.execute("INSERT OR REPLACE INTO windows VALUES (?,?,?,?)", (key, reset, timestamp, used))
        return [
            tuple(r)
            for r in db.execute(
                "SELECT ts, used FROM windows WHERE pool=? AND reset=? AND ts>=? ORDER BY ts",
                (key, reset, timestamp - 7 * 86400),
            )
        ]


def running(db, include_coordinator=False):
    rows = db.execute("""SELECT j.*, r.billing FROM jobs j LEFT JOIN routes r ON r.job=j.id
                         WHERE j.status IN ('starting','active','unknown')""")
    return [r for r in rows if include_coordinator or r["mode"] != "coordinator"]


def local_telemetry(conf, now, fresh=False):
    """Use the same optional, fresh server measurements for planning and admission."""
    if conf.get("platform_ssh"):
        return aim.sample(conf, now, fresh)
    status = {"gpu_pct": None, "queue": None, "active": None}
    setting = conf.get("telemetry_file")
    if setting:
        try:
            p = Path(setting).expanduser()
            require(
                p.is_absolute() and p.is_file() and p.stat().st_size < 16384, "Invalid telemetry"
            )
            data = json.loads(p.read_text())
            require(number(data["ts"]) and 0 <= now - data["ts"] <= 60, "Expired telemetry")
            for k in ("gpu_pct", "queue", "active"):
                if number(data.get(k)) and 0 <= data[k] and (k != "gpu_pct" or data[k] <= 100):
                    status[k] = data[k]
            status["sampled_at"] = data["ts"]
            status["age_s"] = int(now - data["ts"])
        except (KeyError, OSError, ValueError, TypeError, OverflowError):
            status["metrics"] = "unavailable"
    return status


def local_active(reserved, local=None):
    """Count new reservations on top of work visible at the time of the sample."""
    local = local or {}
    sample = local.get("sampled_at")
    observed = math.ceil(local.get("active") or 0)
    held = newer = 0
    for row in reserved:
        if row["agent"] != "opencode2":
            continue
        # Older inventories lack billing. Treat those OpenCode reservations as local.
        if "billing" in row.keys() and row["billing"] not in (None, "local"):
            continue
        held += 1
        if sample is not None and "started" in row.keys() and row["started"] > sample:
            newer += 1
    # Older jobs may already appear in the server count. Later jobs cannot.
    return max(held, observed + newer)


def record_direct(db, kind, language, complexity, outcome, metrics):
    """An opt-in completed observation, never a reservation or a worker profile."""
    valid_metrics(metrics)
    now = time.time()
    job = uuid.uuid4().hex
    with db:
        db.execute(
            """INSERT INTO jobs (id,project,owner,started,updated,agent,model,effort,kind,language,
               complexity,mode,status,proof,metrics,targets,strategy)
               VALUES (?,?,?,?,?,'coordinator','host','default',?,?,?,'direct',?,'reported',?,'[]','direct')""",
            (
                job,
                project(),
                digest(coordinator()),
                now - metrics["elapsed_s"],
                now,
                kind,
                language,
                complexity,
                outcome,
                json.dumps(metrics),
            ),
        )
    return dict(id=job, status=outcome, host_tokens=usage.units(metrics, "host_"))


def reserve(
    db,
    conf,
    agent,
    model,
    effort,
    kind,
    language,
    complexity,
    mode,
    paths=(),
    inputs=(),
    route=None,
    team_claim=None,
    **bench,
):
    job = uuid.uuid4().hex

    def hashes(names):
        return sorted(digest(Path(p).resolve().as_posix().casefold()) for p in names)

    writes, reads = hashes(paths), hashes(inputs)
    route = route or conf["routes"].get(agent, {})
    repo = project()
    is_local = agent == "opencode2" and route.get("billing") == "local"
    # Never wait for SSH while holding SQLite's write lock.
    sample = (
        local_telemetry(conf, time.time(), fresh=True)
        if is_local and conf.get("platform_ssh")
        else None
    )
    now = time.time()
    with db:
        db.execute("BEGIN IMMEDIATE")
        active = running(db, include_coordinator=True)
        host = mode in ("coordinator", "native")
        require(not host or team_claim is not None, "Host slots need a team claim")
        if mode == "coordinator":
            require(
                not any(r["mode"] == mode and r["owner"] == digest(coordinator()) for r in active),
                "Coordinator already working",
            )
        if is_local:
            local = sample or local_telemetry(conf, time.time())
            if sample:
                require(
                    model in (aim.THINK, aim.QUICK)
                    and sample.get("engine")
                    and time.time() - sample["sampled_at"] <= aim.TTL,
                    "Local platform unavailable",
                )
                db.execute("INSERT INTO engines VALUES (?,?)", (job, sample["engine"]))
            if bench.get("strategy") in ("assist", "save_tokens"):
                require(
                    local["queue"] == 0 and local["active"] is not None,
                    "Local load unavailable or queued",
                )
            require(
                local_active(active, local) < aim.capacity(conf, local), "Local capacity reserved"
            )
        for r in active:
            other = json.loads(r["targets"])
            if isinstance(other, list):
                other = {"write": other, "read": []}
            require(
                not (
                    set(writes).intersection(other["write"] + other["read"])
                    or set(reads).intersection(other["write"])
                ),
                "Conflicting paths in job " + r["id"],
            )
        db.execute(
            "INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                job,
                repo,
                digest(coordinator()),
                now,
                now,
                agent,
                model or "configured",
                effort or "default",
                kind,
                language,
                complexity,
                mode,
                "active" if host else "starting",
                None,
                "reported" if host else "requested",
                "{}",
                json.dumps({"write": writes, "read": reads}),
                bench.get("cohort"),
                bench.get("strategy"),
                bench.get("sample"),
            ),
        )
        db.execute(
            "INSERT INTO routes VALUES (?,?,?,?,?,?)",
            (
                job,
                route.get("provider"),
                route.get("account"),
                route.get("pool"),
                route.get("billing"),
                mode
                if host
                else "isolated"
                if mode in ("isolated", "draft") or (mode == "benchmark" and agent == "opencode2")
                else "orca",
            ),
        )
        if is_local and mode == "isolated":
            db.execute("INSERT INTO local_clients VALUES (?,?)", (job, os.getpid()))
        if team_claim:
            team_claim(db, job)
    return job


def lookup(db, ref):
    row = db.execute("SELECT * FROM jobs WHERE id=? OR dispatch=?", (ref, ref)).fetchone()
    require(row is not None and row["project"] == project(), "Unknown job for this project")
    return dict(row)


def valid_metrics(vals):
    require(
        all(
            k in METRICS + usage.HOST + ESTIMATES
            and type(v) in (float, int)
            and math.isfinite(v)
            and v >= 0
            for k, v in vals.items()
        ),
        "Invalid metrics",
    )


def update(
    db, ref, status, metrics=None, cleanup_seal=None, worker_ended=None, native_ref=None, **info
):
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = lookup(db, ref)
        require(set(info) <= {"dispatch", "proof", "model"}, "Invalid job fields")
        require(
            row["status"] not in OUTCOMES
            or status == "defect"
            and row["status"] in ("accepted", "reworked"),
            "Job already evaluated",
        )
        vals = json.loads(row["metrics"])
        vals.update(metrics or {})
        valid_metrics(vals)
        now = time.time()
        if status in OUTCOMES and status != "defect":
            vals.setdefault("elapsed_s", round(now - row["started"], 3))
        row.update(info)
        db.execute(
            "UPDATE jobs SET updated=?, status=?, metrics=?, dispatch=?, proof=?, model=? WHERE id=?",
            (now, status, json.dumps(vals), row["dispatch"], row["proof"], row["model"], row["id"]),
        )
        if status in OUTCOMES or status == "review":
            db.execute("DELETE FROM local_clients WHERE job=?", (row["id"],))
        if worker_ended is not None:
            worker_ended = min(now, max(row["started"], worker_ended))
        db.execute(
            """UPDATE team_jobs SET ready=COALESCE(ready,?), ended=COALESCE(ended,?),
               approved=COALESCE(approved,?), native_ref=COALESCE(native_ref,?) WHERE job=?""",
            (
                now if status == "active" else None,
                worker_ended
                if worker_ended is not None
                else now
                if status in OUTCOMES or status == "review"
                else None,
                now if status in OUTCOMES else None,
                native_ref,
                row["id"],
            ),
        )
        if cleanup_seal is not None:
            require(
                row["mode"] == "child" and row["dispatch"] and status in ("accepted", "reworked"),
                "Cleanup requires an accepted child",
            )
            db.execute("INSERT INTO child_cleanup VALUES (?,?)", (row["id"], cleanup_seal))
        if status == "defect":
            db.execute("DELETE FROM child_cleanup WHERE job=?", (row["id"],))
    return {"id": row["id"], "status": status, "proof": row["proof"], "metrics": vals}


def pending_cleanup(db):
    if not coordinator():
        return {}
    rows = db.execute(
        """SELECT dispatch, seal FROM jobs JOIN child_cleanup ON job=id
           WHERE project=? AND owner=? AND mode='child' AND status IN ('accepted','reworked')
           ORDER BY updated""",
        (project(), digest(coordinator())),
    )
    return {r["dispatch"]: r["seal"] for r in rows}


def recent(db, days=45, **filters):
    """Calibration is a different workload. Do not let it displace real jobs in a short list."""
    return [
        row
        for row in stats(db, days, **filters)
        if filters.get("kind") == "calibration" or row["kind"] != "calibration"
    ]


def stats(db, days=45, **filters):
    allowed = {
        "agent",
        "model",
        "project",
        "kind",
        "effort",
        "language",
        "mode",
        "complexity",
        "cohort",
        "strategy",
    }
    require(set(filters) <= allowed, "Unknown filter")
    groups = defaultdict(list)
    for row in db.execute(
        "SELECT * FROM jobs LEFT JOIN routes ON job=id WHERE updated>=? ORDER BY updated DESC",
        (time.time() - days * 86400,),
    ):
        if (
            row["mode"] in ("native", "coordinator")
            or row["status"] not in OUTCOMES
            or any(v and row[k] != v for k, v in filters.items())
        ):
            continue
        key = (
            "agent",
            "model",
            "effort",
            "kind",
            "complexity",
            "language",
            "mode",
            "proof",
            "strategy",
            "provider",
            "account",
            "pool",
            "backend",
        )
        groups[tuple((k, row[k]) for k in key)].append(row)
    result = []
    for key, rows in groups.items():
        scored = [r for r in rows if r["status"] not in ("brief", "infra", "cancelled")]
        counts = {s: sum(r["status"] == s for r in rows) for s in OUTCOMES}
        n = len(scored)
        med = {}
        for k in METRICS:
            values = [json.loads(r["metrics"]).get(k) for r in scored]
            values = [v for v in values if v is not None]
            if values:
                med[k] = round(statistics.median(values), 3)
        host = [
            usage.units(json.loads(r["metrics"]), "host_")
            for r in scored
            if r["status"] != "defect"
        ]
        host = [v for v in host if v is not None]
        measured = (
            dict(host_samples=len(host), median_host_tokens=statistics.median(host)) if host else {}
        )
        result.append(
            dict(
                key,
                **measured,
                n=n,
                last=int(rows[0]["updated"]),
                counts={k: v for k, v in counts.items() if v},
                first_pass_pct=round(100 * counts["accepted"] / n, 1) if n else None,
                accepted_pct=round(100 * (counts["accepted"] + counts["reworked"]) / n, 1)
                if n
                else None,
                median=med,
            )
        )
    return result
