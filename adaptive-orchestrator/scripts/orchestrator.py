#!/usr/bin/env python3
"""A decision aid for the current frontier agent. stdout is JSON, exit 2 means refusal."""

import argparse
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import acceptance
import assist
import usage
import calibration
import discovery
import dispatch
import experience
import recommendation
import slots
import team_history
import teams
from runtime import require, coordinator
from settings import baselines, card, config, digest, label
from verification import isolated, inspect_local, select_qwen


def route_args(p, required=True):
    p.add_argument("--agent", required=required)
    p.add_argument("--model")
    p.add_argument("--effort")
    p.add_argument("--paid", action="store_true", help="Requires explicit local policy")
    p.add_argument("--uncertain", action="store_true", help="Requires explicit local policy")


def job_args(p):
    p.add_argument("--kind", type=label, default="implementation")
    p.add_argument("--language", type=label, default="mixed")
    p.add_argument("--complexity", type=label, default="bounded")
    p.add_argument("--file", "-f", action="append", default=[])


def start_args(p):
    route_args(p)
    p.add_argument("--run")
    p.set_defaults(plan=False, after=[], planned=None)
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(file=[], target=[], skip_setup=False, keep_open=False, worktree=None, name=None)


def advice_args(p):
    p.add_argument(
        "--brief", action="store_true", help="Advice without catalogues or account windows"
    )
    p.add_argument("--kind", type=label, help="Task family or a project label")
    p.add_argument(
        "--priority",
        choices=recommendation.PRIORITIES,
        default="balanced",
        help="Prefer delivery speed or quota headroom without overriding admission",
    )
    p.add_argument(
        "--mode", choices=("child", "worker"), help="Match only this mode in project history"
    )
    p.add_argument("--language", type=label, default="mixed")
    p.add_argument("--complexity", type=label, default="bounded")
    p.add_argument("--independent", action="store_true", help="Can proceed off the critical path")
    p.add_argument(
        "--external-check", action="store_true", help="Independent acceptance suite available"
    )
    p.add_argument("--urgent", action="store_true")
    p.add_argument("--critical", action="store_true", help="Require an independent parent check")
    p.add_argument("--work-s", type=float, help="Estimated seconds for the whole job before checks")
    p.add_argument(
        "--local-only", action="store_true", help="Narrow to local workers for this decision"
    )
    p.add_argument(
        "--input-bytes", type=int, help="Comparable text size in UTF-8, never a token count"
    )
    p.add_argument(
        "--context-tokens", type=int, help="Required total window including overhead and output"
    )


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="op", required=True)
    p = sub.add_parser("status", help="Summary, recent measurements, load and quota")
    advice_args(p)
    p = sub.add_parser(
        "recommend", help="Compare measured profiles for one task, without launching"
    )
    advice_args(p)
    p.set_defaults(kind="implementation")
    p = sub.add_parser("models")
    p.add_argument("--agent")
    p = sub.add_parser("inspect")
    route_args(p)
    p.add_argument("--isolated", action="store_true")
    p.add_argument(
        "--refresh",
        action="store_true",
        help="Expired Kimi subscription only. Check client metadata and reread Orca",
    )
    p = sub.add_parser("dispatch", help="Start a supervised Orca worker")
    start_args(p)
    job_args(p)
    p.add_argument("--title")
    p.add_argument(
        "--plan",
        action="store_true",
        help="Create a task in the current Run without starting a worker",
    )
    p.add_argument("--after", action="append", default=[], help="Dependency of --plan, repeatable")
    p.add_argument(
        "--planned", help="Ready task ID created with --plan and the same brief, inputs and targets"
    )
    p.add_argument("--target", action="append", default=[])
    p.add_argument("--worktree", choices=("current", "new-child"))
    p.add_argument("--read-only", action="store_true")
    p.add_argument(
        "--long-context",
        action="store_true",
        help="Allow a read-only calibration brief from --spec-file up to 960 KiB",
    )
    p.add_argument("--name")
    p.add_argument("--skip-setup", action="store_true")
    p.add_argument("--keep-open", action="store_true")
    p.add_argument("--spec-file", type=Path)
    p.add_argument("task", nargs="?")
    p = sub.add_parser("ready", help="Show ready tasks without consuming mail")
    p.add_argument("--run")
    p = sub.add_parser("ask", help="Isolated local Qwen, no tools")
    job_args(p)
    p.set_defaults(kind="search")
    p.add_argument("task")
    p.add_argument("--qwen", choices=("auto", "think", "no-think"), default="think")
    p.add_argument("--stdin", action="store_true")
    p = sub.add_parser("direct", help="Optionally log a checked host-only result; no model call")
    p.add_argument("--kind", type=label, default="search")
    p.add_argument("--language", type=label, default="mixed")
    p.add_argument("--complexity", type=label, default="bounded")
    p.add_argument("--outcome", choices=("accepted", "reworked"), required=True)
    p.add_argument("--elapsed-s", type=float, required=True)
    p.add_argument("--checked", action="store_true", required=True)
    usage.host_args(p)
    p = sub.add_parser("assist", help="Optional local file triage; no tools or cloud fallback")
    job_args(p)
    p.set_defaults(kind="search")
    assist.commands(p)
    p = sub.add_parser("verify")
    p.add_argument("ref")
    for op in ("accept", "record"):
        p = sub.add_parser(op)
        p.add_argument("ref")
        p.add_argument(
            "--outcome",
            choices=("accepted", "reworked") if op == "accept" else experience.OUTCOMES,
            default="accepted" if op == "accept" else None,
            required=op == "record",
        )
        for k in experience.METRICS:
            p.add_argument("--" + k.replace("_", "-"), type=float)
        if op == "accept":
            mode = p.add_mutually_exclusive_group()
            mode.add_argument("--keep", action="store_true")
            mode.add_argument(
                "--follow-up",
                metavar="LAST_DISPATCH",
                help="Verify the owner of a corrected child with --outcome reworked",
            )
            p.add_argument("--dry-run", action="store_true")
        else:
            usage.host_args(p)
            p.add_argument(
                "--checked",
                action="store_true",
                help="Independently verified local pointers against the original sources",
            )
            p.add_argument("--confirmed-inactive", action="store_true")
    p = sub.add_parser(
        "cleanup", help="Preview approved child removals in this session and project"
    )
    p.add_argument("ref", nargs="?", help="Only this pending Dispatch")
    action = p.add_mutually_exclusive_group()
    action.add_argument(
        "--apply", action="store_true", help="Recheck and remove unchanged approved children"
    )
    action.add_argument("--keep", action="store_true", help="Cancel cleanup of a specific Dispatch")
    p = sub.add_parser("slots", help="Diagnose local reservations; release only a confirmed orphan")
    p.add_argument("--release", metavar="JOB")
    p.add_argument("--confirmed-inactive", action="store_true")
    p.add_argument("--confirmed-owner-gone", action="store_true")
    p = sub.add_parser("stats")
    for k in ("agent", "model", "kind", "language", "effort", "complexity", "mode", "strategy"):
        p.add_argument("--" + k)
    p.add_argument("--project", action="store_true")
    p.add_argument("--days", type=int)
    p = sub.add_parser("benchmark")
    b = p.add_subparsers(dest="action", required=True)
    teams.commands(sub)
    b.add_parser("list")
    for op in ("start", "report"):
        p = b.add_parser(op)
        p.add_argument("--cohort", type=label, default="default")
        if op == "start":
            start_args(p)
            p.add_argument("--strategy", choices=("frontier", "legacy", "adaptive"), required=True)
    p = b.add_parser("collect")
    p.add_argument("ref")
    p.add_argument("--stdin", action="store_true")
    return cli


def read_stdin():
    s = sys.stdin.read(983041)
    require(len(s.encode()) <= 983040, "Input too large")
    return s


def ask(a, db, conf, team_claim=None):
    if coordinator():
        dispatch.guard_worker()
    prompt = a.task + ("\n" + read_stdin() if a.stdin else "")
    selected = select_qwen(conf, a.qwen, a.kind)
    inspect_local(conf, selected)
    job = experience.reserve(
        db,
        conf,
        "opencode2",
        selected,
        None,
        a.kind,
        a.language,
        a.complexity,
        "isolated",
        inputs=a.file,
        team_claim=team_claim,
    )
    try:
        result, model, tokens = isolated(prompt, a.file, model=selected)
        require(model == selected, "Local route mismatch")
    except Exception:
        experience.update(db, job, "unknown")
        raise
    local = discovery.local_state(conf, time.time())
    tokens.update(
        {
            key: local[source]
            for key, source in (("load", "gpu_pct"), ("queue", "queue"))
            if local[source] is not None
        }
    )
    tokens["execution_s"] = round(time.time() - experience.lookup(db, job)["started"], 3)
    rec = experience.update(db, job, "review", tokens, model=model, proof="verified")
    return dict(rec, answer=result, model=model)


def run(a, db, conf, check):
    days = conf["history_days"]
    if a.op == "slots":
        return slots.handle(a, db, conf)
    if a.op == "team":
        return teams.handle(a, db, conf, check, lambda argv: parser().parse_args(argv), ask)
    if a.op == "inspect" and a.refresh:
        require(
            a.agent == "kimi" and not any((a.isolated, a.paid, a.uncertain, a.effort, a.model)),
            "Use inspect --agent kimi --refresh without overrides",
        )
    if a.op == "inspect" and a.isolated:
        require(
            a.agent == "opencode2" and not a.model and not a.effort,
            "Isolated uses the pinned OpenCode route",
        )
        local = inspect_local(conf)
        return dict(
            local,
            prior=card(a.agent, local["model"]),
            recent=experience.recent(
                db, days, agent=a.agent, model=local["model"], mode="isolated"
            )[:6],
        )
    if a.op in ("status", "models", "inspect", "recommend"):
        # The compact status replaces the model catalogue with counts for display.
        snap = dict(discovery.discover(db, conf, a.op in ("status", "recommend")))
        if (
            a.op == "status"
            and a.kind is None
            and (
                a.brief
                or a.mode
                or a.priority != "balanced"
                or a.language != "mixed"
                or a.complexity != "bounded"
                or a.independent
                or a.urgent
                or a.critical
                or a.work_s is not None
                or a.local_only
                or a.external_check
                or a.input_bytes is not None
                or a.context_tokens is not None
            )
        ):
            a.kind = "implementation"
        if a.op == "recommend" or a.op == "status" and a.kind and a.kind != "calibration":
            history = experience.recent(
                db,
                days,
                project=experience.project(),
                kind=a.kind,
                language=a.language,
                complexity=a.complexity,
            )
            advice = recommendation.recommend(
                conf,
                snap,
                kind=a.kind,
                language=a.language,
                mode=a.mode,
                priority=a.priority,
                complexity=a.complexity,
                history=history,
                independent=a.independent,
                urgent=a.urgent,
                critical=a.critical,
                work_s=a.work_s,
                local_only=a.local_only,
                external_check=a.external_check,
                input_bytes=a.input_bytes,
                context_tokens=a.context_tokens,
            )
            if a.brief:
                advice = recommendation.brief(advice)
            if a.op == "recommend":
                return advice
            snap["advice"] = advice
        if a.op == "status":
            snap.update(slots.warning(db))
        if a.op == "models":
            if a.agent:
                result = {
                    "installed": a.agent in snap["installed"],
                    "models": snap["models"].get(a.agent, []),
                }
                if a.agent == "kimi":
                    result["expected_default"] = conf["routes"]["kimi"].get("configured")
                    result["default_confirmed"] = snap.get("kimi_default_ok", False)
                return result
            return {k: snap["models"].get(k, []) for k in snap["installed"]}
        if a.op == "inspect":
            refresh = None
            if a.refresh:
                snap, refresh = discovery.refresh_kimi(db, conf, snap)
            plan = discovery.route(conf, snap, a.agent, a.model, a.effort, a.uncertain, a.paid)
            if refresh:
                plan["refresh"] = refresh
            model = a.model or conf["routes"].get(a.agent, {}).get("configured")
            return dict(
                plan,
                quota=snap["limits"].get(plan["provider"]),
                prior=card(a.agent, model),
                recent=experience.recent(db, days, agent=a.agent, model=model)[:12],
                available_models=len(snap["models"].get(a.agent, [])),
                missing=snap["missing"],
            )
        if a.brief:
            require("advice" in snap, "Brief status requires a non-calibration task")
            return dict(
                advice=snap["advice"],
                **{k: snap[k] for k in ("stale_local", "inspect") if k in snap},
                cleanup_pending=list(experience.pending_cleanup(db)),
                open_teams=team_history.open_runs(db),
            )
        snap["recent"] = experience.recent(db, days, kind=a.kind)[:8]
        snap["cleanup_pending"] = list(experience.pending_cleanup(db))
        snap["open_teams"] = team_history.open_runs(db)
        snap["baselines"] = baselines(snap["installed"])
        snap["policy"] = {
            k: conf[k]
            for k in (
                "local_only",
                "allow_metered",
                "allow_unverified",
                "max_local",
                "short_work_s",
                "excluded_agents",
            )
        }
        snap["policy"]["max_parallel"] = None
        snap["routes"] = {}
        for agent in snap["installed"]:
            cfg = conf["routes"].get(agent, {})
            model = (cfg.get("included") or [None])[0]
            choice = discovery.route(conf, snap, agent, model)
            snap["routes"][agent] = {
                k: choice[k] for k in ("billing", "provider", "model", "blockers", "warnings")
            }
        snap["models"] = {k: len(v) for k, v in snap["models"].items()}
        return snap
    if a.op == "cleanup":
        return acceptance.cleanup(db, a.ref, a.apply, a.keep)
    if a.op == "stats":
        f = {
            k: getattr(a, k)
            for k in (
                "agent",
                "model",
                "kind",
                "language",
                "effort",
                "complexity",
                "mode",
                "strategy",
            )
        }
        return experience.stats(
            db, a.days or days, project=experience.project() if a.project else None, **f
        )
    if a.op == "ready":
        return dispatch.ready(a.run)
    if a.op == "dispatch":
        require(
            bool(a.task) != bool(a.spec_file), "Provide a task or --spec-file (use - for stdin)"
        )
        task = a.task or (read_stdin() if str(a.spec_file) == "-" else a.spec_file.read_text())
        return dispatch.start(a, db, conf, task)
    if a.op == "direct":
        host = usage.host_totals(a)
        require(
            host and a.elapsed_s > 0 and coordinator(),
            "Require measured totals, time and a coordinator",
        )
        return experience.record_direct(
            db, a.kind, a.language, a.complexity, a.outcome, dict(host, elapsed_s=a.elapsed_s)
        )
    if a.op == "assist":
        return assist.run(a, db, conf)
    if a.op == "ask":
        return ask(a, db, conf)
    if a.op == "verify":
        return dispatch.assess(db, a.ref)
    if a.op in ("record", "accept"):
        row = experience.lookup(db, a.ref)
        require(row["owner"] == digest(coordinator()), "Use the owning Orca session")
        require(
            row["mode"] not in ("native", "coordinator") or a.outcome == "defect",
            "Use team done for host assignments",
        )
        metrics = {k: getattr(a, k) for k in experience.METRICS if getattr(a, k) is not None}
        if a.op == "accept":
            require(bool(check) != a.dry_run, "Use --dry-run or -- followed by a parent check")
            return dispatch.assess(
                db, a.ref, a.outcome, metrics, check, a.dry_run, a.keep, follow_up=a.follow_up
            )
        host = usage.host_totals(a)
        if row["mode"] == "direct":
            require(
                a.outcome == "defect" and not metrics, "Only late defects for direct observations"
            )
        if row["strategy"] in ("assist", "save_tokens"):
            if a.outcome in ("accepted", "reworked"):
                require(a.checked, "Verify original evidence independently and pass --checked")
            require(
                not set(metrics).intersection(
                    ("input_tokens", "output_tokens", "cache_tokens", "execution_s")
                ),
                "Cannot override local measurements",
            )
            metrics.update(host)
        else:
            require(
                not host and not a.checked, "Host totals and --checked here are for assist only"
            )
        if a.outcome == "defect":
            require(row["status"] in ("accepted", "reworked"), "Review the original result first")
            return experience.update(db, a.ref, a.outcome, metrics)
        if row["dispatch"]:
            return dispatch.assess(db, a.ref, a.outcome, metrics)
        require(
            row["status"] == "review"
            or a.confirmed_inactive
            and a.outcome in ("infra", "cancelled")
            and row["owner"] == digest(coordinator()),
            "Resolve the original request first",
        )
        return experience.update(db, a.ref, a.outcome, metrics)
    if a.action == "start":
        require(a.agent not in conf["excluded_agents"], "Excluded agent")
        if coordinator() and (a.agent == "opencode2" or a.strategy == "legacy"):
            dispatch.guard_worker()
        return calibration.launch(a, db, conf)
    if a.action == "collect":
        return calibration.collect(db, a.ref, calibration.answer(read_stdin()) if a.stdin else None)
    if a.action == "report":
        return calibration.report(db, a.cohort)
    return list(calibration.suite())


def main(argv):
    checked = argv[:1] == ["accept"] or argv[:2] == ["team", "finish"]
    cut = argv.index("--") if checked and "--" in argv else len(argv)
    args = parser().parse_args(argv[:cut])
    try:
        db = experience.connect()
        try:
            out = run(args, db, config(), argv[cut + 1 :])
        finally:
            db.close()
        print(json.dumps(out, ensure_ascii=False, allow_nan=False))
        if args.op == "team" and args.action == "launch" and out.get("partial"):
            return 2
    except (
        OSError,
        ValueError,
        TypeError,
        AttributeError,
        KeyError,
        sqlite3.Error,
        RecursionError,
        OverflowError,
        subprocess.SubprocessError,
    ) as e:
        text = (
            str(e)
            if not isinstance(e, subprocess.SubprocessError)
            else "CLI failure. Inspect original operation."
        )
        print(json.dumps({"error": text}, ensure_ascii=False), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
