"""Inspect local reservations. Age is a warning, never evidence of termination."""

import os
import time

import discovery
import dispatch
import aim
import experience
from runtime import coordinator, require
from settings import digest

STALE_S = 3600


def local_rows(db):
    return [
        r
        for r in experience.running(db)
        if r["agent"] == "opencode2" and r["billing"] in (None, "local")
    ]


def warning(db):
    cutoff = time.time() - STALE_S
    n = sum(r["updated"] <= cutoff for r in local_rows(db))
    return {"stale_local": n, "inspect": "slots"} if n else {}


def client_state(pid):
    if pid is None:
        return "untracked"
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return "gone"
    except OSError:
        return "unknown"
    return "present"  # PID reuse also vetoes recovery.


def session_state(owner, agents):
    if coordinator() and digest(coordinator()) == owner:
        return "current"
    if (
        not isinstance(agents, dict)
        or not isinstance(agents.get("agents"), list)
        or agents.get("truncated")
    ):
        return "unknown"
    for a in agents["agents"]:
        if not isinstance(a, dict) or not a.get("orcaSessionId"):
            return "unknown"
        if digest(a["orcaSessionId"]) == owner:
            return "done" if a.get("state") == "done" else "present"
    # The inventory is worktree-scoped, not proof of a dead owner.
    return "not_listed"


def inspect(db, r, local, agents, now):
    lease = db.execute("SELECT pid FROM local_clients WHERE job=?", (r["id"],)).fetchone()
    client = client_state(lease["pid"] if lease else None)
    owner = session_state(r["owner"], agents)
    idle = now - r["updated"]
    reasons = []
    if idle < STALE_S:
        reasons.append("recent")
    if (
        r["mode"] != "isolated"
        or r["dispatch"]
        or r["billing"] != "local"
        or r["status"] not in ("starting", "unknown")
    ):
        reasons.append("not_isolated")
    team = db.execute(
        """SELECT t.status,t.owner,t.project,j.ended,j.approved FROM team_jobs j
                         LEFT JOIN team_runs t ON j.team=t.id WHERE j.job=?""",
        (r["id"],),
    ).fetchone()
    if team and (
        team["status"] != "open"
        or team["owner"] != r["owner"]
        or team["project"] != r["project"]
        or team["ended"] is not None
        or team["approved"] is not None
    ):
        reasons.append("team_mismatch")
    if owner not in ("not_listed", "done"):
        reasons.append("owner_" + owner)
    if client not in ("gone", "untracked"):
        reasons.append("client_" + client)
    if local["active"] != 0 or local["queue"] != 0 or local.get("sampled_at", 0) <= r["updated"]:
        reasons.append("need_fresh_idle_server")
    engine = db.execute("SELECT instance FROM engines WHERE job=?", (r["id"],)).fetchone()
    restarted = None
    if local.get("engine"):
        restarted = local["engine_started"] > r["updated"] + 5 and (
            not engine or engine["instance"] != local["engine"]
        )
        if r["model"] not in (aim.THINK, aim.QUICK):
            reasons.append("different_model")
        if client == "untracked" and not restarted:
            reasons.append("untracked_without_restart")
    if engine and not local.get("engine"):
        reasons.append("need_platform_identity")
    return dict(
        engine_restarted=restarted,
        id=r["id"],
        status=r["status"],
        mode=r["mode"],
        team=bool(team),
        idle_s=int(idle),
        client=client,
        owner=owner,
        blockers=reasons,
    )


def handle(a, db, conf):
    if a.release:
        require(
            a.confirmed_inactive and a.confirmed_owner_gone,
            "Confirm client and inference stopped, and owner gone",
        )
        dispatch.guard_worker()
    agents = discovery.fetch("agent", "list", "--worktree", "current")
    project = experience.project()
    platform = (
        experience.local_telemetry(conf, time.time(), fresh=True)
        if conf.get("platform_ssh")
        else None
    )
    with db:
        # Never perform Orca calls inside a write transaction. Check job identity,
        # process and telemetry again here, not against the last preview.
        if a.release:
            db.execute("BEGIN IMMEDIATE")
        now = time.time()
        local = platform or experience.local_telemetry(conf, now)
        if platform and a.release:
            require(
                local.get("engine") and now - local["sampled_at"] <= aim.TTL, "Need live platform"
            )
        rows = local_rows(db)
        items = [inspect(db, r, local, agents, now) for r in rows if r["project"] == project]
        if not a.release:
            return dict(
                reservations=items,
                other_projects=len(rows) - len(items),
                server=local,
                capacity=aim.capacity(conf, local),
                telemetry_configured=bool(conf.get("telemetry_file") or conf.get("platform_ssh")),
                slots_left=max(0, aim.capacity(conf, local) - experience.local_active(rows, local)),
            )
        item = next((i for i in items if i["id"] == a.release), None)
        require(item, "No matching live local reservation in this project")
        require(not item["blockers"], "Recovery blocked: " + ",".join(item["blockers"]))
        db.execute("UPDATE jobs SET status='infra', updated=? WHERE id=?", (now, a.release))
        db.execute("UPDATE team_jobs SET ended=?,approved=? WHERE job=?", (now, now, a.release))
        db.execute("DELETE FROM local_clients WHERE job=?", (a.release,))
        return dict(id=a.release, status="infra", released=True)
