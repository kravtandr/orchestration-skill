"""Compare measured routes for one job. No workers, account changes or paid fallbacks."""

from collections import Counter

import discovery
import aim
import experience
import settings
from field_signals import signal
from runtime import require

MIN_HISTORY = 3
PRIORITIES = ("balanced", "speed", "quota")
# These describe kinds of work. Names in the first column are also the study keys.
FAMILIES = {
    "queue": ("concurrency", "race", "sqlite"),
    "quota": ("limits", "billing"),
    "browser": ("ui", "navigation", "frontend"),
    "inbox": ("app", "greenfield"),
    "corpus": ("logs", "batch", "audit"),
    "context": ("long-context", "document"),
    "code": ("review", "diagnostic"),
    "tests": ("test", "regression"),
    "cli": ("command-line",),
    "javascript": ("js",),
    "sql": (),
}
CHECKS = {
    "queue": ["concurrent_first_use", "lease_expiry", "numeric_roundtrip"],
    "quota": ["freshness_boundary", "pool_scope", "duplicate_exhaustion"],
    "browser": ["rapid_actions", "history_reload", "keyboard_focus", "panel_bounds"],
    "inbox": ["restore_state", "keyboard_focus", "panel_bounds", "mutations"],
    "corpus": ["stream_and_verify", "changed_inputs", "memory_bound"],
    "context": ["context_budget", "cite_exact_sources", "verify_numbers_in_code"],
    "code": ["trace_conditions", "reproduce_on_snapshot"],
    "tests": [
        "red_before_green_after",
        "known_fault",
        "independent_expected_values",
        "integrated_run",
        "mutation_survivors",
    ],
    "cli": [
        "integrated_run",
        "raw_vs_computed_precision",
        "invalid_types_and_bounds",
        "zero_vs_missing",
        "exit_status_and_redaction",
        "target_runtime_and_line_endings",
    ],
    "javascript": ["safe_integers_per_field", "sparse_inputs", "unicode_and_sort_ties"],
    "sql": ["latest_before_filter", "nulls_and_ties", "scale_and_query_plan"],
}

SHORT_FAMILIES = ("cli", "tests", "implementation", "javascript", "sql")
WORKER_CHECKS = {
    "cli": "Check the target runtime and round-trip special characters in delimited output.",
    "javascript": "Check numeric constraints on each field, invalid inputs and ordering ties.",
    "sql": "Check the order of filtering and ranking, NULL semantics and scaling of joins.",
    "tests": "Use independent expectations. Check at least one realistic fault or boundary.",
}


def family_of(kind):
    return next((f for f, aliases in FAMILIES.items() if kind in aliases), kind)


def scope_family(kind, language):
    family = family_of(kind)
    stack = family_of(language.lower())
    if family == "implementation" and stack in ("javascript", "sql"):
        return stack
    return family


def short_work(family, complexity, work_s, threshold):
    return (
        family in SHORT_FAMILIES
        and complexity == "bounded"
        and work_s is not None
        and 0 < work_s <= threshold
    )


def paired_evidence(family, language):
    """Only a matching contract gets a reference. These are not per-worker timings."""
    case = {"cli": "usage", "javascript": "widgets", "sql": "sql", "tests": "tests"}.get(family)
    if not case or case in ("usage", "tests") and language.lower() not in ("python", "py", "mixed"):
        return None
    data = settings.outcomes()
    return dict(
        case=case,
        date=data["date"],
        boundary=data["boundary"],
        advisory_only=True,
        **data["cases"][case],
    )


def acceptance_checks(family, route=None):
    """Use the proof of the route actually assigned, including explicit pins."""
    checks = list(CHECKS.get(family, ["independent_regression"]))
    if route and route["proof"] == "launch" and "independent_regression" not in checks:
        checks.append("independent_regression")
    return checks


def project_history(history, choice, effort, kind, language, complexity, mode):
    """Never spend the same calibration twice, or pool dissimilar evidence."""
    if kind == "calibration":
        return None
    match = {k: choice[k] for k in ("agent", "model", "provider", "account", "pool")}
    match.update(effort=effort, kind=kind, language=language, complexity=complexity, backend="orca")
    rows = [
        r
        for r in history
        if r.get("mode") == mode
        and r.get("proof") in ("verified", "launch")
        and r.get("n", 0) > 0
        and not r.get("strategy")
        and all(r.get(k) == v for k, v in match.items())
    ]
    if not rows:
        return None
    # Keep a single comparable group, never average medians or blend levels of proof.
    row = max(rows, key=lambda r: (r["proof"] == "verified", r["n"], r["last"]))
    return dict(
        n=row["n"],
        proof=row["proof"],
        mode=row["mode"],
        first_pass_pct=row["first_pass_pct"],
        accepted_pct=row["accepted_pct"],
        median_s=row["median"].get("elapsed_s"),
    )


def budget(conf, snap, route):
    """Keep different pools separate. A short reset never hides a long-window constraint."""
    quota = snap["limits"].get(route["provider"], {})
    windows = {}
    for key, w in quota.get("windows", {}).items():
        if route["pool"] and key not in ("session", "weekly", route["pool"]):
            continue
        if not w.get("fresh"):
            continue
        reserve = conf["reserve_pct"].get(route["provider"], 0)
        left = w["left_pct"]
        usable = max(0, left - reserve)
        risk = "reserve" if not usable else w.get("risk", "unknown")
        windows[key] = dict(
            left_pct=left,
            usable=round(usable, 4),
            risk=risk,
            reset_at=w.get("reset_at"),
            budget_per_day=w.get("budget_per_day"),
        )
    return windows


def tradeoffs(row, family, independent, external_check):
    """Separate acceptance, identity, load and spending. These signals are advisory."""
    obs, history = row["evidence"], row["history"]
    warnings = row["warnings"]
    if row["proof"] == "launch" and not (independent and external_check):
        warnings.append("needs_independent_block_and_check")
    if obs.get("beyond"):
        warnings.append("beyond_measured_input")
    if obs.get("accepted") is False or (
        obs and family in ("code", "context") and obs["passed"] < obs["total"]
    ):
        warnings.append("check_previous_failure")
    if family == "tests" and obs and obs["passed"] < 0.9 * obs["total"]:
        warnings.append("weak_mutation_coverage")
    if history and history["n"] >= MIN_HISTORY and history["accepted_pct"] < 80:
        warnings.append("recent_rejections")
    windows = row["windows"].values()
    risks = {w["risk"] for w in windows}
    row["pressure"] = "reserve" if "reserve" in risks else "fast" if "fast" in risks else "normal"
    if windows and all(w["budget_per_day"] is not None for w in windows):
        # Weak tie breaker only. A percentage point is specific to its own subscription.
        row["pace_pct_day"] = min(w["budget_per_day"] for w in windows)
    else:
        row["pace_pct_day"] = None
    row["needs_review"] = any(
        w in warnings
        for w in (
            "check_previous_failure",
            "beyond_measured_input",
            "recent_rejections",
            "weak_mutation_coverage",
        )
    )


def comparable_times(rows, family):
    """Elapsed times include approval. Use them only to compare like-for-like routes."""
    histories = [row.get("history") for row in rows]
    return (
        family not in ("context", "code")
        and len(histories) >= 2
        and all(h and h["n"] >= MIN_HISTORY and h["median_s"] is not None for h in histories)
        and len({h["mode"] for h in histories}) == 1
    )


def rank(
    row,
    family,
    urgent,
    independent,
    external_check,
    use_project_times,
    priority="balanced",
    whole=False,
):
    """Prefer comparable evidence. Never score other work from an average across tasks."""
    agent, obs, history = row["agent"], row["evidence"], row["history"]
    learned = history and history["n"] >= MIN_HISTORY
    conditional = "needs_independent_block_and_check" in row["warnings"]
    base = (conditional, row["needs_review"])
    slowdown = row["queued"] or "local_load_unknown" in row["warnings"] or row["pressure"] == "fast"
    prefer_whole = whole and priority != "quota"
    reserve = row["pressure"] == "reserve" and not (
        urgent or priority == "speed" or prefer_whole and agent == "codex"
    )
    rework = max(0, 80 - history["first_pass_pct"]) if learned else 0
    # Compare medians only across matching project groups. Field duration and
    # parent acceptance times have different boundaries, so never mix them.
    speed = history["median_s"] if use_project_times else obs.get("s")
    if speed is None or obs.get("beyond"):
        speed = float("inf")
    pace = -(row["pace_pct_day"] or 0)
    critical = (
        urgent
        or prefer_whole
        or priority == "speed"
        or use_project_times
        or not independent
        or family in ("queue", "quota", "browser", "code", "context", "cli")
    )
    if priority == "quota" and not urgent:
        # Compare each pool to its own budget. Never add percentages or infer a cost.
        return base + (
            rework,
            speed if use_project_times or not independent else 0,
            reserve,
            slowdown,
            agent == "codex",
            max(row["active"], row["workspace_live"]),
            row["billing"] != "local",
            pace,
            speed,
        )
    if critical:
        # Preserve the best verified implementation when quality is at stake.
        return base + (
            rework,
            reserve,
            prefer_whole and not use_project_times and agent != "codex",
            speed,
            # One verified whole CLI run and the previous development series support
            # a tie-break, not a seconds-per-file multiplier for unrelated tasks.
            agent != "codex" if family in ("cli", "implementation", "tests") else False,
            slowdown and not urgent,
            agent != "codex",
            row["active"],
            pace,
        )
    if family in ("tests", "search") or family == "implementation" and not external_check:
        preferred = ("opencode2",)
    elif external_check and family in ("implementation", "corpus", "inbox"):
        preferred = ("cursor", "kimi")
    else:
        preferred = ("opencode2", "kimi")
    return base + (
        rework,
        reserve,
        slowdown,
        max(row["active"], row["workspace_live"]),
        agent not in preferred,
        pace,
        speed,
        agent != "codex",
    )


def reference_size(profiles, family, requested):
    if family != "context" or requested:
        return requested
    # A common target prevents the largest *per-model* inputs (195 vs 849 KB)
    # from looking as if they were the same test.
    return max(
        (
            r["bytes"]
            for p in profiles.values()
            for r in p.get(family, {}).values()
            if not r.get("excluded") and not r.get("infra")
        ),
        default=None,
    )


def strategy_evidence(study, family):
    """Evidence on splitting work belongs to the contract, not to a universal model score."""
    compare = study["comparisons"]
    if family == "cli":
        return settings.parallelism()
    if family == "inbox":
        return dict(
            source="inbox",
            solo_s=compare["solo"]["median_s"],
            pair_s=compare["pair"]["median_s"],
            solo_n=len(compare["solo"]["wall_s"]),
            pair_n=len(compare["pair"]["wall_s"]),
            check="compare_longest_branch_plus_integration",
        )
    if family == "browser":
        nav = compare["navigation"]
        direct = next(
            (
                p["development"]["browser"]["s"]
                for key, p in study["profiles"].items()
                if key.startswith("codex/")
            ),
            None,
        )
        return dict(
            source="navigation",
            direct_s=direct,
            with_draft_s=round(nav["draft_s"] + nav["after_draft_s"], 3),
            repair_extra_passed=nav["extra_passed"],
            repair_extra_total=nav["extra_total"],
            check="retest_adjacent_actions",
        )
    if family in ("context", "corpus"):
        return dict(
            source="corpus",
            bytes=study["meta"]["corpus_bytes"],
            check="prefer_streaming_script_if_tools_allowed",
        )
    return {}


def recommend(
    conf,
    snap,
    *,
    kind="implementation",
    language="mixed",
    complexity="bounded",
    mode=None,
    history=(),
    urgent=False,
    independent=False,
    external_check=False,
    local_only=False,
    input_bytes=None,
    context_tokens=None,
    priority="balanced",
    work_s=None,
    critical=False,
):
    """No text or file contents are required. Tokens are a caller-supplied total budget."""
    require(priority in PRIORITIES, "Unknown priority")
    if urgent:
        priority = "speed"
    for value in (input_bytes, context_tokens):
        require(value is None or type(value) is int and value >= 0, "Expected a nonnegative size")
    require(type(critical) is bool, "Expected boolean critical")
    require(
        work_s is None or type(work_s) in (int, float) and 0 < work_s <= 1e12,
        "Expected a positive whole-task estimate",
    )
    family = scope_family(kind, language)
    if mode is None:
        mode = "worker" if family in ("code", "context", "search") else "child"
    require(mode in ("worker", "child"), "Expected a visible Orca execution mode")
    study = settings.field_study()
    short = mode == "child" and short_work(family, complexity, work_s, conf["short_work_s"])
    whole = (
        mode == "child"
        and work_s is not None
        and complexity == "bounded"
        and family in SHORT_FAMILIES
    )
    reference = reference_size(study["profiles"], family, input_bytes)
    cards = settings.profiles(private=True)
    load = snap.get("workload", {})
    reserved = load.get("reserved", [])
    active = Counter(j["agent"] for j in reserved)
    local = snap["local"]
    local_busy = experience.local_active(reserved, local)
    candidates, excluded = [], []
    for key, profile in study["profiles"].items():
        agent, model = key.split("/", 1)
        policy = conf["routes"].get(agent, {})
        effort = profile["effort"]
        explicit = agent not in ("opencode2", "kimi")
        choice = discovery.route(
            conf, snap, agent, model if explicit else None, effort if effort != "default" else None
        )
        blocked = choice["blockers"]
        is_local = choice["billing"] == "local"
        if local_only and not is_local and "local_only" not in blocked:
            blocked.append("local_only")
        if choice["model"] != model or (not explicit and policy.get("configured") != model):
            blocked.append("different_configured_model")
        busy = active[agent]
        if is_local:
            busy = local_busy
            if busy >= aim.capacity(conf, local):
                blocked.append("local_capacity")
        card = cards[key]
        limit = card.get("context_tokens")
        if context_tokens and (type(limit) is not int or context_tokens > limit):
            blocked.append("context_budget")
        windows = budget(conf, snap, choice)
        if agent == "kimi" and not {"session", "monthly"} <= windows.keys():
            blocked.append("both_kimi_windows_required")
        if blocked:
            item = dict(agent=agent, model=model, blockers=blocked)
            if (
                agent == "kimi"
                and snap["limits"].get("kimi", {}).get("issue") == "kimi_session_expired"
            ):
                item["issue"] = "kimi_session_expired"
                if not local_only and not conf["local_only"]:
                    item["recheck"] = ["inspect", "--agent", "kimi", "--refresh"]
            excluded.append(item)
            continue
        evidence = signal(profile, family, reference)
        warnings = choice["warnings"]
        if profile["proof"] != "verified":
            warnings.append("launch_only")
        if not evidence:
            warnings.append("no_matching_field_task")
        if (
            family in ("context", "code")
            and reference
            and evidence
            and abs(evidence["bytes"] - reference) > 0.01 * reference
        ):
            warnings.append("different_measured_size")
        if is_local and local.get("queue") is None:
            warnings.append("local_load_unknown")
        if is_local and mode == "child":
            warnings.append("save_small_increments")
            if family in ("tests", "cli"):
                warnings.append("variable_time_to_report")
        if family in ("context", "code") and not context_tokens:
            warnings.append("estimate_context_with_overhead")
        args = ["--agent", agent]
        if explicit:
            args.extend(["--model", model])
        if effort != "default":
            args.extend(["--effort", effort])
        candidates.append(
            dict(
                agent=agent,
                model=model,
                effort=effort,
                billing=choice["billing"],
                dispatch_args=args,
                proof=profile["proof"],
                warnings=warnings,
                windows=windows,
                context_tokens=limit,
                context_basis=card.get("context_basis"),
                active=busy,
                workspace_live=load.get("workspace_live", {}).get(agent, 0),
                queued=bool(is_local and local.get("queue")),
                evidence=evidence,
                history=project_history(history, choice, effort, kind, language, complexity, mode),
            )
        )
    for row in candidates:
        tradeoffs(row, family, independent, external_check)
    use_project_times = comparable_times(candidates, family)
    candidates.sort(
        key=lambda row: rank(
            row, family, urgent, independent, external_check, use_project_times, priority, whole
        )
    )
    winner = candidates[0] if candidates else None
    whole_owner = whole and priority != "quota" and winner and winner["agent"] == "codex"
    strategy = (
        "parallel_if_shorter" if independent and not (urgent or whole_owner) else "single_owner"
    )
    if complexity == "trivial" or family in ("architecture", "integration"):
        strategy = "coordinator"
        winner = None
    elif not winner:
        strategy = "no_eligible_route"
    elif "needs_independent_block_and_check" in winner["warnings"] or (
        winner["needs_review"] and not external_check
    ):
        strategy = "review_before_delegation"
        winner = None
    checks = acceptance_checks(family, winner)
    reasons = []
    if critical:
        reasons.append("independent_guard_required")
        if "independent_regression" not in checks:
            checks.append("independent_regression")
    if short:
        reasons.append("short_whole_task" if whole_owner else "compare_whole_author")
    if priority == "quota":
        reasons.append("conserve_codex")
    if priority != "balanced":
        reasons.append("priority_" + priority)
    if family == "cli" and "compare_whole_author" not in reasons:
        reasons.append("compare_whole_author")
    if family == "tests":
        reasons.append("protect_critical_path")
    if family == "context" and not input_bytes:
        reasons.append("largest_common_reference")
    if winner:
        if winner["pressure"] == "reserve":
            reasons.append("using_advisory_reserve")
        if use_project_times:
            reasons.append("project_medians")
        elif winner["evidence"]:
            reasons.append("task_observation")
        if winner["billing"] == "local":
            reasons.append("local_capacity")
        if winner["proof"] == "launch":
            reasons.append("independent_acceptance_required")
        if urgent:
            reasons.append("critical_path")
        elif independent and not whole:
            reasons.append("off_critical_path")
        if any(c["pressure"] != "normal" for c in candidates):
            reasons.append("quota_pressure")
    return dict(
        kind=kind,
        work_s=work_s,
        short_work_s=conf["short_work_s"],
        short=short,
        critical=critical,
        guard_count=int(critical),
        paired_evidence=paired_evidence(family, language),
        priority=priority,
        family=family,
        mode=mode,
        strategy=strategy,
        recommended=winner and winner["agent"],
        strategy_evidence=strategy_evidence(study, family),
        test_evidence=settings.parallelism()["qwen_tests"] if family == "tests" else None,
        reasons=reasons,
        reference_bytes=reference,
        context_tokens=context_tokens,
        at=snap.get("at"),
        slots_left=None,  # No shared worker ceiling. Keep the JSON key for existing clients.
        local_slots_left=max(0, aim.capacity(conf, local) - local_busy),
        checks=checks,
        date=study["meta"]["date"],
        candidates=candidates,
        excluded=excluded,
        incomplete=bool(load.get("partial") or snap.get("missing")),
    )


def brief(advice):
    """Keep the decision and cautions, not the catalogue or personal account windows."""
    keys = (
        "kind",
        "priority",
        "mode",
        "strategy",
        "recommended",
        "checks",
        "reasons",
        "local_slots_left",
        "incomplete",
        "guard_count",
        "excluded",
    )
    result = {key: advice[key] for key in keys}
    result["candidates"] = []
    for row in advice["candidates"]:
        item = {
            key: row[key]
            for key in (
                "agent",
                "proof",
                "pressure",
                "queued",
                "warnings",
                "needs_review",
                "history",
            )
        }
        if row["agent"] == advice["recommended"]:
            item["dispatch_args"] = row["dispatch_args"]
        result["candidates"].append(item)
    return result
