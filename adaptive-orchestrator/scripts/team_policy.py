"""Explainable decisions on complete plans. Never patch manifests, relax pins or start jobs."""

from collections import Counter

import recommendation
from runtime import require

COUPLING = ("auto", "shared", "independent")


def priority(doc):
    return "speed" if doc["urgent"] else doc.get("priority", "balanced")


def coupling(doc):
    """Disjoint output paths establish safety, not independence of a contract."""
    if doc.get("coupling", "auto") != "auto":
        return doc["coupling"], "declared"
    writes = [b for b in doc["blocks"].values() if b["targets"]]
    if (
        len(writes) >= 2
        and doc["complexity"] == "bounded"
        and all(b["complexity"] == "bounded" for b in writes)
    ):
        if recommendation.family_of(doc["kind"]) == "cli":
            return "shared", "bounded_cli"
        reads = Counter(path for b in writes for path in b["inputs"])
        if any(count > 1 for count in reads.values()):
            return "shared", "shared_inputs"
        if {b["role"] for b in writes} == {"work", "tests"}:
            return "shared", "code_and_tests"
    return "unknown", "no_shared_signal"


def mature(item):
    return bool(item.get("history") and item["history"]["n"] >= recommendation.MIN_HISTORY)


def unreliable(item):
    history = item.get("history") or {}
    samples = history.get("quality_n", history.get("n", 0))
    return samples >= recommendation.MIN_HISTORY and history["first_pass_pct"] < 80


def quota_cost(item):
    """Separate proxies, not a sum of different providers' percentage points."""
    return (
        len(item["pressured"]),
        len(item["codex_blocks"]),
        item["host_work_s"],
        len(item["subscription_blocks"]),
    )


def score(doc, item, order):
    # A cheaper route must not buy headroom by extending the forecast. A known
    # long tail is part of that forecast even when the coordinator is ineligible.
    goal = priority(doc)
    cost = quota_cost(item) if goal == "quota" else ()
    if goal == "balanced":
        cost = (len(item["pressured"]), len(item["subscription_blocks"]))
    return (
        unreliable(item),
        max(item["expected_s"], item["p80_s"] or 0),
        item["expected_s"],
        *cost,
        len(item["delegated"]),
        order,
    )


def best(doc, plans, order):
    """Prefer measured usage only when every tied option has enough samples."""
    if not plans:
        return None
    ranks = {k: (not item["eligible"], *score(doc, item, order[k])) for k, item in plans.items()}
    selected = min(ranks, key=ranks.get)
    if priority(doc) != "quota":
        return selected
    # Eligibility, reliability, P80-adjusted time, expected time and pressure come first.
    tied = [k for k in ranks if ranks[k][:5] == ranks[selected][:5]]
    if len(tied) > 1 and all(
        (plans[k].get("history") or {}).get("token_n", 0) >= recommendation.MIN_HISTORY
        for k in tied
    ):
        return min(tied, key=lambda k: (plans[k]["history"]["median_tokens"], ranks[k]))
    return selected


def checks_for(doc, assignments):
    """Rebuild the checklist from the full scope even when replanning pending blocks."""

    def for_scope(scope):
        return recommendation.acceptance_checks(
            recommendation.scope_family(scope["kind"], scope["language"])
        )

    checks = for_scope(doc)
    for key, block in doc["blocks"].items():
        checks.extend(for_scope(block))
        checks.extend(assignments[key].get("checks", ()))
    if any(b["targets"] for b in doc["blocks"].values()):
        checks.append("integrated_run")
    if doc.get("critical"):
        checks.append("independent_regression")
    return list(dict.fromkeys(checks))


def test_buffers(doc, path):
    """Delay before a critical test handoff, at the current transfer order."""
    critical = set(path["critical_path"])
    # A merge has exactly one predecessor. Its resource wait is the gap
    # between that worker finishing and the coordinator starting the transfer.
    waits = {row["id"]: row["wait_s"] for row in path["timeline"]}
    result = {}
    for k, block in doc["blocks"].items():
        if block["role"] != "tests":
            continue
        if k in critical:
            result[k] = 0
        elif "merge:" + k in critical:
            result[k] = round(waits["merge:" + k], 3)
    return result


def tight_test(doc, buffers, key):
    return key in buffers and buffers[key] <= round(doc["startup_s"] + doc["integration_s"], 3)


def describe(doc, item):
    """No billing totals. Counts indicate where pressure may influence a decision."""
    choices = item["assignment"]
    owners = [k for k, c in choices.items() if c["via"] == "coordinator"]
    item["host_work_s"] = (
        doc["solo_s"]
        if "solo_s" in doc and len(owners) == len(choices)
        else sum(doc["blocks"][k]["seconds"] for k in owners)
    )
    item["pressured"] = [k for k, c in choices.items() if c.get("pressure") in ("reserve", "fast")]
    item["codex_blocks"] = [k for k, c in choices.items() if c["agent"] == "codex"]
    item["subscription_blocks"] = [k for k, c in choices.items() if c["billing"] == "subscription"]
    item["local_blocks"] = [k for k, c in choices.items() if c["billing"] == "local"]
    item["handoffs"] = sum(c["via"] == "child" for c in choices.values())
    item["test_buffer_s"] = test_buffers(doc, item)
    item["local_tests_on_path"] = [
        k
        for k in item["critical_path"]
        if k in choices
        and choices[k]["agent"] == "opencode2"
        and doc["blocks"][k]["role"] == "tests"
    ]
    item["checks"] = checks_for(doc, choices)


def choose(doc, plans, order, baseline="solo", *, short_work_s, author_s=None):
    """A speed forecast and a choice under uncertainty are deliberately separate."""
    available = [k for k, p in plans.items() if p["eligible"]]
    goal = priority(doc)
    link, basis = coupling(doc)
    one = plans[baseline]
    single_file = baseline == "single"
    work_s = author_s if single_file else doc.get("solo_s")
    blocks = list(doc["blocks"].values())
    # A test author can supply an independent check even on a short patch. Do not apply a
    # study of whole implementations to research, review or a coordinator plus tester.
    bounded = (
        len(blocks) > 1
        and all(b["targets"] and b["complexity"] == "bounded" for b in blocks)
        and (single_file or len({b["role"] for b in blocks}) == 1)
        and doc["complexity"] == "bounded"
        and recommendation.scope_family(doc["kind"], doc["language"])
        in recommendation.SHORT_FAMILIES
    )
    # Keep the old descriptive flag for clients. It is not a decision switch.
    short = bool(bounded and work_s and work_s <= short_work_s)
    scale = work_s or sum(b["seconds"] for b in blocks)
    cold_margin = 0
    fastest = min(available, key=lambda k: plans[k]["expected_s"], default=None)
    selected = best(doc, {k: plans[k] for k in available}, order)
    reason = "no_eligible_plan"
    margin = 0
    uncertainty = 0
    if selected:
        reason = "quota_headroom" if goal == "quota" else "shortest_estimate"
        if selected != fastest and plans[fastest]["p80_s"]:
            reason = "slow_tail_risk"
            uncertainty = max(0, round(plans[fastest]["p80_s"] - plans[fastest]["expected_s"], 3))
        if unreliable(plans[fastest]) and not unreliable(plans[selected]):
            reason = "first_pass_history"
        if not one["eligible"]:
            reason = "single_unavailable"
        elif selected != baseline and not unreliable(one):
            candidate = plans[selected]
            # Even quota optimization must survive a handoff. Cold estimates of
            # a whole author are noisy: taper the prior instead of a step at T.
            margin = doc["startup_s"] + (doc["integration_s"] if candidate["handoffs"] else 0)
            uncertainty = max(0, round((candidate["p80_s"] or 0) - candidate["expected_s"], 3))
            comparable = mature(one) and mature(candidate)
            if bounded and not comparable and (not single_file or one["codex_blocks"]):
                cold_margin = round(short_work_s**2 / max(scale, short_work_s), 3)
                # Discount only the cold prior, not a measured tail, handoff
                # or any acceptance condition. Never infer independence from paths.
                if (
                    goal == "speed"
                    and work_s
                    and link == "independent"
                    and doc["external_check"]
                    and not doc.get("critical")
                    and all(not b["after"] for b in blocks)
                ):
                    cold_margin = round(cold_margin * 0.75, 3)
            gain = round(one["expected_s"] - candidate["expected_s"], 3)
            if link == "shared" and not comparable and (single_file or "solo_s" not in doc):
                selected = baseline
                reason = (
                    "shared_unconfirmed_estimates" if single_file else "shared_without_baseline"
                )
            elif gain <= margin:
                selected, reason = baseline, "within_one_handoff"
            elif gain <= uncertainty:
                selected, reason = baseline, "slow_tail_risk"
            elif gain <= cold_margin:
                selected, reason = baseline, "cold_start_margin"
    return dict(
        recommended=selected,
        fastest=fastest,
        reason=reason,
        priority=goal,
        coupling=link,
        coupling_source=basis,
        margin_s=margin,
        cold_margin_s=cold_margin,
        required_gain_s=max(margin, cold_margin, uncertainty),
        uncertainty_s=uncertainty,
        short=short,
        short_work_s=short_work_s,
        whole_work_s=work_s,
        baseline="single_child" if single_file else "coordinator",
        baseline_s=one["expected_s"],
        baseline_eligible=one["eligible"],
        gain_s=round(one["expected_s"] - plans[selected]["expected_s"], 3)
        if selected and one["eligible"]
        else None,
    )


def match_single(doc, single):
    """Two private manifests stay separate. Only compare equivalent declared scopes."""
    require(
        len(doc["blocks"]) > 1 and len(single["blocks"]) == 1, "Compare a split plan with one child"
    )
    blocks = list(doc["blocks"].values())
    author = next(iter(single["blocks"].values()))
    require(
        author["via"] == "child"
        and author["role"] == "work"
        and all(
            b["targets"]
            and b["role"] in ("work", "tests")
            and b["kind"] not in ("architecture", "integration")
            and b["complexity"] != "trivial"
            and not b["after"]
            and b["via"] in ("auto", "child")
            and b["agent"] in (None, author["agent"])
            for b in blocks
        )
        and not doc["require_review"]
        and not single["require_review"],
        "Compare implementation and tests with one child, preserving review requirements",
    )
    require(
        all(
            doc[k] == single[k]
            for k in ("kind", "language", "complexity", "verify_s", "urgent", "external_check")
        )
        and priority(doc) == priority(single)
        and doc.get("critical", False) == single.get("critical", False)
        and doc.get("guard_count", 0) == single.get("guard_count", 0)
        and all(not b["urgent"] or author["urgent"] for b in blocks)
        and all(not b["external_check"] or author["external_check"] for b in blocks)
        and all(
            author.get(k, 0) >= b.get(k, 0)
            for b in blocks
            for k in ("input_bytes", "context_tokens")
        ),
        "Use matching scope, priority and final verification",
    )
    require(
        not any(b["local_only"] for b in blocks) or author["local_only"],
        "Cannot relax local-only for one author",
    )
    targets = {p for b in blocks for p in b["targets"]}
    inputs = {p for b in blocks for p in b["inputs"]} - targets
    require(
        set(author["targets"]) == targets and set(author["inputs"]) == inputs,
        "Single author needs the same outputs and external inputs",
    )


def compare_single(doc, plans, isolated, order, author_s):
    """Compare the best actual split to the isolated author, never to a host-only plan."""
    split = best(doc, {k: p for k, p in plans.items() if p["eligible"] and p["delegated"]}, order)
    author = isolated["plans"]["parallel"]
    choices = {"single": author}
    if split:
        choices["file"] = plans[split]
    decision = choose(
        doc,
        choices,
        {"single": 0, "file": 1},
        baseline="single",
        short_work_s=isolated["decision"]["short_work_s"],
        author_s=author_s,
    )
    return dict(
        decision=decision,
        authors=isolated["authors"],
        single=author,
        exclusions=isolated["exclusions"],
        file_strategy=split,
        single_strategy="parallel",
        scope="matching_paths_only",
        launched=False,
        delta_vs_single_s=round(author["expected_s"] - plans[split]["expected_s"], 3)
        if split and author["eligible"]
        else None,
    )
