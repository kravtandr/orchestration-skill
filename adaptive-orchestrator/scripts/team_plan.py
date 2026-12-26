"""Compare the same workload under five strategies. Planning never launches a model."""

import json
import re
from collections import Counter, defaultdict
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

import dispatch
import aim
import experience
import recommendation
import settings
import team_policy as policy
import verification
from runtime import git, require
from settings import digest, label
from team_timeline import schedule

# Keep stable keys for history and the offline handbook. Each set lists delegable roles.
PLANS = {
    "solo": (),
    "tests": ("tests",),
    "parallel": ("work", "tests", "research", "review"),
    "research": ("research",),
    "review": ("review",),
}
MODES = ("coordinator", "worker", "child", "native", "ask")
OPTIONS = {"kind", "language", "complexity", "local_only", "urgent", "external_check"}
FIELDS = {
    "blocks",
    "startup_s",
    "integration_s",
    "verify_s",
    "require_review",
    "coupling",
    "solo_s",
    "priority",
    "guard_count",
    "critical",
} | OPTIONS
BLOCK_FIELDS = {
    "qwen",
    "id",
    "role",
    "brief",
    "seconds",
    "after",
    "targets",
    "inputs",
    "agent",
    "via",
    "input_bytes",
    "context_tokens",
    "estimates_s",
} | OPTIONS


def fingerprint(obj):
    return digest(json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False))


def route_key(route):
    """Compare billing identity without copying account metadata into a team plan."""
    return fingerprint([route.get(k) for k in ("provider", "account", "pool", "billing")])


def account_route(conf, snap, agent):
    policy = conf["routes"][agent]
    account = snap["limits"].get(policy["provider"], {}).get("account")
    return dict(policy, account=account)


def seconds(value):
    require(type(value) in (float, int) and 0 <= value <= 1e12, "Expected a duration in seconds")
    return value


def names(value):
    require(
        isinstance(value, list) and all(isinstance(x, str) for x in value),
        "Expected a list of names",
    )
    require(len(set(value)) == len(value), "Duplicate name")
    return value


def normalize(raw):
    """Keep the private prompts and original paths out of history, including after replans."""
    require(isinstance(raw, dict) and set(raw) <= FIELDS, "Invalid team fields")
    rows = raw.get("blocks")
    require(isinstance(rows, list) and rows, "Supply at least one block")
    doc = {k: seconds(raw.get(k)) for k in ("startup_s", "integration_s", "verify_s")}
    # Omitted options leave previously stored manifests byte-for-byte compatible.
    for k, allowed in (("coupling", policy.COUPLING), ("priority", recommendation.PRIORITIES)):
        if k in raw:
            require(raw[k] in allowed, "Unknown " + k)
            doc[k] = raw[k]
    if "solo_s" in raw:
        doc["solo_s"] = seconds(raw["solo_s"])
        require(doc["solo_s"] > 0, "Provide a positive whole-task estimate")
    if "guard_count" in raw:
        require(type(raw["guard_count"]) is int and raw["guard_count"] >= 0, "Invalid guard count")
        doc["guard_count"] = raw["guard_count"]
    require(type(raw.get("critical", False)) is bool, "Expected a boolean critical flag")
    if raw.get("critical"):
        # Urgency is a scheduling preference. Criticality is an acceptance contract.
        doc["critical"] = True
        doc["guard_count"] = max(1, doc.get("guard_count", 0))
    for k in ("urgent", "external_check", "local_only", "require_review"):
        require(type(raw.get(k, False)) is bool, "Expected a boolean flag")
        doc[k] = raw.get(k, False)
    for k, default in (
        ("kind", "implementation"),
        ("language", "mixed"),
        ("complexity", "bounded"),
    ):
        doc[k] = label(raw.get(k, default))
    blocks = {}
    private = {}
    require(doc["kind"] != "calibration", "Use benchmark for calibration")
    for row in rows:
        require(isinstance(row, dict) and set(row) <= BLOCK_FIELDS, "Unknown block field")
        key = row.get("id")
        require(
            isinstance(key, str)
            and re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", key)
            and key not in blocks,
            "Use unique neutral block IDs",
        )
        role = row.get("role", "work")
        require(role in PLANS["parallel"], "Unknown role")
        after = names(row.get("after", []))
        brief = row.get("brief")
        require(
            isinstance(brief, str) and brief.strip() and len(brief.encode()) <= 96000,
            "Provide a bounded brief per block",
        )
        files = {k: dispatch.paths(names(row.get(k, []))) for k in ("targets", "inputs")}
        via = row.get("via", "auto")
        require(via in ("auto",) + MODES, "Unknown execution mode")
        targets = files["targets"]
        require(
            not (targets and (via in ("native", "worker", "ask") or role in ("research", "review")))
            and not (via == "child" and not targets),
            "Writes need a child or the coordinator",
        )
        require(
            via not in ("native", "ask") or role in ("research", "review"),
            "Native and isolated roles are read-only research or review",
        )
        agent = row.get("agent")
        if agent is not None:
            require(
                agent in ("opencode2", "codex", "kimi", "cursor") and via != "coordinator",
                "Expected a measured route",
            )
            require(
                via not in ("native", "ask") or agent == ("opencode2" if via == "ask" else "codex"),
                "Incompatible agent",
            )
        estimates = row.get("estimates_s", {})
        require(
            isinstance(estimates, dict)
            and set(estimates) <= {"opencode2", "codex", "cursor", "kimi", "ask", "native"},
            "Invalid route estimates",
        )
        kind = label(
            row.get(
                "kind",
                {"tests": "tests", "review": "review", "research": "search"}.get(role, doc["kind"]),
            )
        )
        require(kind != "calibration", "Use benchmark for calibration")
        b = dict(
            id=key,
            role=role,
            seconds=seconds(row.get("seconds")),
            after=after,
            via=via,
            agent=agent,
            kind=kind,
            brief_hash=digest(brief),
            estimates_s={k: seconds(v) for k, v in estimates.items()},
        )
        if "qwen" in row:
            require(
                via == "ask" and row["qwen"] in ("think", "no-think", "auto"),
                "Only isolated ask supports qwen",
            )
            b["qwen"] = row["qwen"]
        require(b["seconds"] > 0 and all(b["estimates_s"].values()), "Work needs positive seconds")
        for k in ("language", "complexity"):
            b[k] = label(row.get(k, doc[k]))
        for k in ("local_only", "urgent", "external_check"):
            require(type(row.get(k, False)) is bool, "Expected a boolean flag")
            b[k] = row.get(k, doc[k]) or (k == "local_only" and doc[k])
        for k in ("input_bytes", "context_tokens"):
            if k in row:
                require(type(row[k]) is int and row[k] >= 0, "Invalid size")
                b[k] = row[k]
        for k in files:
            b[k] = sorted(digest(str(Path(f).resolve()).casefold()) for f in files[k])
        require(not set(b["inputs"]) & set(b["targets"]), "Block reads its own target")
        private[key] = dict(files, brief=brief)
        blocks[key] = b

    graph = {k: r["after"] for k, r in blocks.items()}
    require(all(p in blocks for deps in graph.values() for p in deps), "Unknown predecessor")
    try:
        ordered = list(TopologicalSorter(graph).static_order())
    except CycleError:
        raise ValueError("Dependency cycle") from None
    # Index by path so unrelated blocks and concurrent readers do not need pairwise checks.
    readers, writers = defaultdict(set), defaultdict(set)
    parents = {}
    for k in ordered:
        ps = set(graph[k])
        parents[k] = ps.union(*(parents[p] for p in ps))
        b = blocks[k]
        conflicts = set()
        for path in b["inputs"]:
            conflicts.update(writers[path])
            readers[path].add(k)
        for path in b["targets"]:
            conflicts.update(writers[path], readers[path])
            writers[path].add(k)
        conflicts.difference_update(parents[k])
        if conflicts:
            raise ValueError(
                f"Overlapping file access between {min(conflicts)} and {k}. Add after or combine."
            )
    if doc["require_review"]:
        writes = {k for k, b in blocks.items() if b["targets"]}
        require(
            any(b["role"] == "review" and writes <= parents[k] for k, b in blocks.items()),
            "Independent review must follow all edits",
        )
    doc["blocks"] = blocks
    return doc, private


def clashes(a, b):
    return bool(
        set(a["targets"]) & set(b["targets"] + b["inputs"]) or set(a["inputs"]) & set(b["targets"])
    )


def child_available(files):
    """Only a preview. dispatch.build repeats the authoritative checks at launch."""
    try:
        git("rev-parse", "--verify", "HEAD^{commit}")
        return not git(
            "status",
            "--porcelain",
            "-z",
            "--ignored",
            "--untracked-files=all",
            "--",
            *files["targets"],
            *files["inputs"],
        )
    except (ValueError, OSError):
        return False


def capacity(conf, snap, native_slots):
    reserved = snap.get("workload", {}).get("reserved", [])
    local = experience.local_active(reserved, snap["local"])
    require(type(native_slots) is int and native_slots >= 0, "Invalid native slots")
    native = snap.get("workload", {}).get("native_in_session", 0)
    return dict(
        workers=None,
        local=max(0, aim.capacity(conf, snap["local"]) - local),
        native=max(0, native_slots - native),
    )


def candidates(b, conf, snap, slots, history, files=None, *, priority="balanced", whole=False):
    """Only routes the coordinator could actually start, plus their review requirements."""
    via = b["via"]
    if (
        via == "coordinator"
        or b["complexity"] == "trivial"
        or b["kind"] in ("architecture", "integration")
    ):
        return [], ["coordinator_only"]
    if via == "ask":
        if not slots["local"]:
            return [], ["local_capacity"]
        if not snap["local"].get("cli") or not snap["local"].get("adapter"):
            return [], ["isolated_unavailable"]
        if conf["routes"].get("opencode2", {}).get("billing") != "local":
            return [], ["unexpected_local_route"]
        try:
            model = verification.select_qwen(conf, b.get("qwen", "think"), b["kind"])
            info = verification.inspect_local(conf, model)
        except (ValueError, OSError, ImportError, KeyError, RuntimeError):
            return [], ["isolated_unavailable"]
        limit = (
            snap["local"].get("context")
            if info["model"] == aim.QUICK
            else settings.card("opencode2", info["model"]).get("context_tokens")
        )
        if b.get("context_tokens") and (type(limit) is not int or b["context_tokens"] > limit):
            return [], ["context_budget"]
        return [
            dict(
                via=via,
                agent="opencode2",
                model=info["model"],
                billing="local",
                route_key=route_key(conf["routes"]["opencode2"]),
                warnings=["isolated_text_only"],
                checks=["verify_answer"],
            )
        ], []
    if via == "native" and (not slots["native"] or b["local_only"]):
        return [], ["native_unavailable"]
    mode = "child" if b["targets"] else "worker"
    if mode == "child" and files and not child_available(files):
        return [], ["dirty_child_or_no_head"]
    args = {k: b[k] for k in OPTIONS | {"input_bytes", "context_tokens"} if k in b}
    advice = recommendation.recommend(
        conf,
        snap,
        **args,
        mode=mode,
        independent=True,
        history=history,
        priority=priority,
        # Only a whole Codex job gets the short-task routing preference.
        work_s=b["estimates_s"].get("codex", b["seconds"]) if whole else None,
    )
    items, blocked = [], []
    pinned = "codex" if via == "native" else b["agent"]
    for row in advice["candidates"]:
        if pinned and row["agent"] != pinned:
            continue
        if (
            row["needs_review"]
            and not b["external_check"]
            or "needs_independent_block_and_check" in row["warnings"]
        ):
            blocked.append("external_check_required")
            continue
        if row["billing"] == "local" and not slots["local"]:
            blocked.append("local_capacity")
            continue
        if via == "native":
            # Check Codex subscription eligibility. The host supplies identity, not Orca.
            if row["billing"] == "subscription":
                items.append(
                    dict(
                        via="native",
                        agent="codex",
                        model="host",
                        billing=row["billing"],
                        route_key=route_key(account_route(conf, snap, "codex")),
                        pressure=row["pressure"],
                        warnings=["host_tool_required", "identity_reported"],
                        checks=recommendation.acceptance_checks(advice["family"], row),
                    )
                )
            continue
        keys = (
            "agent",
            "model",
            "billing",
            "effort",
            "dispatch_args",
            "pressure",
            "queued",
            "warnings",
            "history",
            "needs_review",
        )
        items.append(
            dict(
                {k: row[k] for k in keys},
                via=mode,
                short=whole
                and mode == "child"
                and recommendation.short_work(
                    advice["family"],
                    b["complexity"],
                    b["estimates_s"].get(row["agent"], b["seconds"]),
                    conf["short_work_s"],
                ),
                checks=recommendation.acceptance_checks(advice["family"], row),
                route_key=route_key(account_route(conf, snap, row["agent"])),
            )
        )
    if not items:
        for item in advice["excluded"]:
            if not pinned or item["agent"] == pinned:
                blocked.extend(item["blockers"])
    return items, sorted(set(blocked)) or ([] if items else ["no_eligible_route"])


def coordinator_choice():
    return dict(via="coordinator", agent="coordinator", model="host", billing="current")


def block_seconds(b, choice):
    via = choice["via"]
    route = via if via in ("native", "ask") else choice["agent"]
    return b["estimates_s"].get(route, b["seconds"])


def whole_estimate(doc, assignments):
    return "solo_s" in doc and all(c["via"] == "coordinator" for c in assignments.values())


def estimate(doc, assignments, slots, *, delays=None):
    """Integration occupies the coordinator and gates dependent blocks. Final verification is serial."""
    tasks, outputs = [], {}
    native = 0
    whole = whole_estimate(doc, assignments)
    if whole:
        total = sum(b["seconds"] for b in doc["blocks"].values())
    for key, choice in assignments.items():
        outputs[key] = "merge:" + key if choice["via"] == "child" else key
    for key, b in doc["blocks"].items():
        choice = assignments[key]
        via = choice["via"]
        local = choice["billing"] == "local"
        owner = "coordinator" if via == "coordinator" else "agent:" + key
        seconds_est = block_seconds(b, choice) + (delays or {}).get(key, 0)
        if whole:
            seconds_est = doc["solo_s"] * (b["seconds"] / total)
        if via != "coordinator":
            seconds_est += doc["startup_s"]
        if via == "native":
            owner = "native:" + str(native % slots["native"])
            native += 1
        tasks.append(
            dict(
                id=key,
                seconds=seconds_est,
                owner=owner,
                local=local,
                after=[outputs[p] for p in b["after"]],
            )
        )
        if via == "child":
            tasks.append(
                dict(
                    id=outputs[key], seconds=doc["integration_s"], owner="coordinator", after=[key]
                )
            )
    tasks.append(
        dict(
            id="verify:all",
            seconds=doc["verify_s"],
            owner="coordinator",
            after=list(outputs.values()),
        )
    )
    return schedule(tasks, slots["workers"], slots["local"])


def comparable(doc, assignments):
    """Stable workload + team signature. Never train on task names, prompts or path values."""
    positions = {key: i for i, key in enumerate(doc["blocks"])}
    signature = []
    for key, b in doc["blocks"].items():
        choice = assignments[key]
        signature.append(
            [
                b.get(k)
                for k in ("kind", "role", "language", "complexity", "input_bytes", "context_tokens")
            ]
            + [len(b["targets"]), len(b["inputs"]), sorted(positions[p] for p in b["after"])]
            + [choice.get(k) for k in ("via", "agent", "model", "effort", "route_key")]
        )
    group = [doc["kind"], doc["language"], doc["complexity"], signature]
    if whole_estimate(doc, assignments):
        group.append("whole_estimate")
    coupling, _ = policy.coupling(doc)
    if coupling != "unknown":
        group.append(coupling)
    if doc.get("guard_count"):
        group.append(["guard_count", doc["guard_count"]])
    if doc.get("critical"):
        group.append("critical")
    return fingerprint(group)


def select_route(
    b, options, counts, local_wait=0, *, priority="balanced", critical=False, author_plans=None
):
    """Routing rank remains advisory. Account for pressure, simultaneous work and explicit estimates."""
    measured = recommendation.comparable_times(options, recommendation.family_of(b["kind"]))
    authors = author_plans or {}

    def cost(index):
        c = options[index]
        agent = c["agent"]
        extra = counts[agent]
        pressure = c.get("pressure", "normal")
        local = c["billing"] == "local"
        save = priority == "quota" and not b["urgent"]
        speed = priority == "speed" or b["urgent"]
        # Off-path Qwen can be valuable. On a tie, avoid waiting for a long local
        # test generation if a suitable subscription can complete the same work.
        variable = critical and local and not measured
        duration = block_seconds(b, c) + (local_wait if local else 0)
        author = authors.get(agent, {})
        prefer_whole = (
            bool(author)
            and agent == "codex"
            and not save
            and b["complexity"] == "bounded"
            and recommendation.scope_family(b["kind"], b["language"])
            in recommendation.SHORT_FAMILIES
        )
        if author:
            # Compare full schedules, each including the common handoff and check once.
            duration = max(author["expected_s"], author["p80_s"] or 0)
        # Use project acceptance medians only to break equally timed alternatives.
        # Adding them to the timeline would charge transfer and checks twice.
        observed = c["history"]["median_s"] if measured else 0
        return (
            c.get("needs_review", False),
            policy.unreliable(c) or policy.unreliable(author),
            c.get("queued", False) or "local_load_unknown" in c.get("warnings", []),
            duration,
            observed,
            variable,
            pressure == "reserve" and not speed and not prefer_whole,
            pressure == "fast" and not speed and not prefer_whole,
            save and agent == "codex",
            save and not local,
            extra if not speed else 0,
            index,
        )

    return options[min(range(len(options)), key=cost)]


def schedule_choices(doc, assignment, options, slots, strategy, authors):
    """Compare the local queue with eligible subscription alternatives before freezing routes."""
    path = estimate(doc, assignment, slots)
    priority = policy.priority(doc)
    spread = assignment.copy()
    counts = Counter(c["agent"] for c in assignment.values())
    for row in path["timeline"]:
        key = row["id"]
        if not row["wait_s"] or key not in assignment or assignment[key]["billing"] != "local":
            continue
        # wait_s starts after all predecessors finish. Never charge a dependency to Qwen.
        if len(options[key]) < 2:
            continue
        counts[assignment[key]["agent"]] -= 1
        choice = select_route(
            doc["blocks"][key], options[key], counts, row["wait_s"], priority=priority
        )
        counts[choice["agent"]] += 1
        spread[key] = choice
    if spread != assignment:
        alternative = estimate(doc, spread, slots)
        if alternative["duration_s"] < path["duration_s"]:
            path, assignment = alternative, spread

    # Substitute only eligible, unpinned routes. Recompute the complete schedule
    # so a different local queue or transfer order cannot erase the benefit.
    def protect(timing, proposed):
        rerouted = proposed.copy()
        buffers = policy.test_buffers(doc, timing)
        for k, route in proposed.items():
            if route["billing"] != "local" or not doc["blocks"][k]["targets"]:
                continue
            if k not in timing["critical_path"] and not policy.tight_test(doc, buffers, k):
                continue
            b = doc["blocks"][k]
            if len(options[k]) > 1:
                other = Counter(c["agent"] for j, c in rerouted.items() if j != k)
                rerouted[k] = select_route(
                    b, options[k], other, priority=priority, critical=True, author_plans=authors
                )
        if rerouted != proposed:
            alternate = estimate(doc, rerouted, slots)
            if alternate["duration_s"] <= timing["duration_s"]:
                return alternate, rerouted
        return timing, proposed

    def variants(timing, proposed):
        timing, proposed = protect(timing, proposed)
        yield timing, proposed
        # Try idle local capacity for background work even if its individual
        # estimate is slower. A stressed schedule must fit the same deadline.
        if priority == "speed" or not slots["local"]:
            return
        opportunities = {}
        for key, current in proposed.items():
            b = doc["blocks"][key]
            if (
                current["billing"] != "subscription"
                or b["urgent"]
                or (b["role"] == "work" and not b["external_check"])
            ):
                continue
            local = next((r for r in options[key] if r["billing"] == "local"), None)
            if (
                not local
                or local.get("queued")
                or "local_load_unknown" in local["warnings"]
                or local.get("needs_review")
                or policy.unreliable(local)
            ):
                continue
            if policy.mature(current) and (
                not policy.mature(local)
                or local["history"]["first_pass_pct"] < current["history"]["first_pass_pct"]
            ):
                continue
            opportunities[key] = local

        # A long job must not disqualify a short independent one. Try shortest
        # prefixes, halving on failure to bound the number of DAG simulations.
        keys = sorted(
            opportunities, key=lambda k: block_seconds(doc["blocks"][k], opportunities[k])
        )
        while keys:
            spare = {**proposed, **{k: opportunities[k] for k in keys}}
            delays = dict.fromkeys(keys, doc["startup_s"] + doc["integration_s"])
            stressed = estimate(doc, spare, slots, delays=delays)
            if stressed["duration_s"] <= timing["duration_s"] and not set(keys).intersection(
                stressed["critical_path"]
            ):
                actual = estimate(doc, spare, slots)
                if actual["duration_s"] <= timing["duration_s"]:
                    yield actual, spare
                    return
            keys = keys[: len(keys) // 2]

    yield from variants(path, assignment)

    # Evaluate one coordinator variant at a time even for a very wide plan.
    if strategy == "parallel" and not any(c["via"] == "coordinator" for c in assignment.values()):
        for k, b in doc["blocks"].items():
            if b["via"] == "auto" and not b["agent"] and b["role"] == "work":
                variant = {**assignment, k: coordinator_choice()}
                yield from variants(estimate(doc, variant, slots), variant)


def reviewers(blocks):
    return {
        k
        for k, b in blocks.items()
        if b["role"] == "review"
        and all(not w["targets"] or is_ancestor(blocks, j, k) for j, w in blocks.items())
    }


def evaluate(doc, strategy, path, selected, full_reviews, prior):
    """Score each schedule with its own project evidence, including coordinator variants."""
    delegated = [k for k, c in selected.items() if c["via"] != "coordinator"]
    reasons = []
    if strategy != "solo" and not delegated:
        reasons.append("no_delegable_blocks")
    for k, b in doc["blocks"].items():
        if selected[k]["via"] == "coordinator" and (
            b["via"] not in ("auto", "coordinator") or b["agent"]
        ):
            reasons.append("requested_route:" + k)
    if doc["require_review"] and not full_reviews.intersection(delegated):
        reasons.append("independent_review_required")
    signature = comparable(doc, selected)
    evidence = (prior or {}).get(signature)
    estimated = path["duration_s"]
    source = "estimates"
    p80 = None
    if evidence and evidence["n"] >= recommendation.MIN_HISTORY:
        # Ratio, not absolute seconds: tasks with the same topology may differ in size.
        estimated *= evidence["median_ratio"]
        if "p80_ratio" in evidence:
            p80 = round(path["duration_s"] * evidence["p80_ratio"], 3)
        source = "project_ratio"
    result = dict(
        **path,
        eligible=not reasons,
        blocked=reasons,
        delegated=delegated,
        assignment=selected,
        signature=signature,
        history=evidence,
        expected_s=round(estimated, 3),
        p80_s=p80,
        source=source,
        basis="whole" if whole_estimate(doc, selected) else "blocks",
    )
    policy.describe(doc, result)
    return result


def whole_authors(doc, routes, slots, prior):
    """Score each eligible whole author with its own history before picking a route."""
    if len(doc["blocks"]) != 1:
        return {}
    key = next(iter(doc["blocks"]))
    authors = {}
    for route in routes:
        if route["via"] != "child":
            continue
        selected = {key: route}
        item = evaluate(doc, "parallel", estimate(doc, selected, slots), selected, set(), prior)
        if item["eligible"]:
            authors[route["agent"]] = dict(
                expected_s=item["expected_s"],
                source=item["source"],
                p80_s=item["p80_s"],
                pressure=route["pressure"],
                checks=item["checks"],
                history=item["history"],
            )
    return authors


def compare(
    doc,
    private,
    conf,
    snap,
    *,
    history=(),
    prior=None,
    native_slots=0,
    full_reviews=None,
    partial=False,
):
    slots = capacity(conf, snap, native_slots)
    blocks = doc["blocks"]
    if full_reviews is None:
        full_reviews = reviewers(blocks)
    options, exclusions = {}, {}
    for key, b in blocks.items():
        choices, reasons = candidates(
            b,
            conf,
            snap,
            slots,
            history,
            private.get(key),
            priority=policy.priority(doc),
            whole=not partial and len(blocks) == 1,
        )
        options[key] = choices
        if not choices:
            exclusions[key] = reasons
    authors = {} if partial else whole_authors(doc, next(iter(options.values())), slots, prior)
    results = {}
    for strategy, roles in PLANS.items():
        assignment, counts = {}, Counter()
        for k, b in blocks.items():
            if b["role"] in roles and options[k]:
                choice = select_route(
                    b, options[k], counts, priority=policy.priority(doc), author_plans=authors
                )
                counts[choice["agent"]] += 1
            else:
                choice = coordinator_choice()
            assignment[k] = choice

        variants = schedule_choices(doc, assignment, options, slots, strategy, authors)
        candidates_by_id = {
            i: evaluate(doc, strategy, path, selected, full_reviews, prior)
            for i, (path, selected) in enumerate(variants)
        }
        winner = policy.best(doc, candidates_by_id, {i: 0 for i in candidates_by_id})
        results[strategy] = candidates_by_id[winner]

    decision = policy.choose(
        doc, results, {k: len(v) for k, v in PLANS.items()}, short_work_s=conf["short_work_s"]
    )
    baseline = results["solo"]["expected_s"]
    for item in results.values():
        item["delta_vs_solo_s"] = round(baseline - item["expected_s"], 3)
    return dict(
        recommended=decision["recommended"],
        critical=doc.get("critical", False),
        guard_count=doc.get("guard_count", 0),
        authors=authors,
        decision=decision,
        plans=results,
        capacity=slots,
        exclusions=exclusions,
        incomplete=bool(snap.get("missing") or snap.get("workload", {}).get("partial")),
        field=recommendation.strategy_evidence(
            settings.field_study(), recommendation.family_of(doc["kind"])
        ),
        paired_evidence=recommendation.paired_evidence(
            recommendation.scope_family(doc["kind"], doc["language"]), doc["language"]
        ),
        estimates_only=True,
    )


def is_ancestor(blocks, src, key):
    pending, seen = [key], set()
    while pending:
        current = pending.pop()
        if current == src:
            return True
        if current not in seen:
            seen.add(current)
            pending.extend(blocks[current]["after"])
    return False
