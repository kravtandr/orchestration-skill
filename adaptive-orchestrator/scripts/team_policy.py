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
    return mature(item) and item["history"]["first_pass_pct"] < 80


def score(doc, item, order):
    cost = (len(item["pressured"]), item["host_work_s"]) if priority(doc) == "quota" else ()
    return (unreliable(item), *cost, item["expected_s"], len(item["delegated"]), order)


def checks_for(doc, assignments):
    """Rebuild the checklist from the full scope even when replanning pending blocks."""
    checks = recommendation.acceptance_checks(recommendation.family_of(doc["kind"]))
    for key, block in doc["blocks"].items():
        checks.extend(recommendation.acceptance_checks(recommendation.family_of(block["kind"])))
        checks.extend(assignments[key].get("checks", ()))
    if any(b["targets"] for b in doc["blocks"].values()):
        checks.append("integrated_run")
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
    item["test_buffer_s"] = test_buffers(doc, item)
    item["local_tests_on_path"] = [
        k
        for k in item["critical_path"]
        if k in choices
        and choices[k]["agent"] == "opencode2"
        and doc["blocks"][k]["role"] == "tests"
    ]
    item["checks"] = checks_for(doc, choices)


def choose(doc, plans, order, baseline="solo", *, single_file=False):
    """A speed forecast and a choice under uncertainty are deliberately separate."""
    available = [k for k, p in plans.items() if p["eligible"]]
    goal = priority(doc)
    link, basis = coupling(doc)
    one = plans[baseline]
    fastest = min(available, key=lambda k: plans[k]["expected_s"], default=None)
    selected = min(available, key=lambda k: score(doc, plans[k], order[k]), default=None)
    reason = "no_eligible_plan"
    margin = 0
    if selected:
        reason = "quota_headroom" if goal == "quota" else "shortest_estimate"
        if unreliable(plans[fastest]) and not unreliable(plans[selected]):
            reason = "first_pass_history"
        if not one["eligible"]:
            reason = "single_unavailable"
        elif selected != baseline and goal != "quota" and not unreliable(one):
            candidate = plans[selected]
            # An extra handoff is a tie-break, not an invented time penalty in the forecast.
            if link == "shared" and len(doc["blocks"]) > 1:
                margin = doc["startup_s"] + doc["integration_s"]
                comparable = mature(one) and mature(candidate)
                # A standalone manifest is also an estimate. A guessed split is a weak
                # reason to divide a shared contract until the project has its own data.
                if not comparable and (single_file or ("solo_s" not in doc and goal == "balanced")):
                    selected = baseline
                    reason = (
                        "shared_unconfirmed_estimates" if single_file else "shared_without_baseline"
                    )
                elif candidate["expected_s"] + margin >= one["expected_s"]:
                    selected, reason = baseline, "within_one_handoff"
    return dict(
        recommended=selected,
        fastest=fastest,
        reason=reason,
        priority=goal,
        coupling=link,
        coupling_source=basis,
        margin_s=margin,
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


def compare_single(doc, plans, isolated, order):
    """Compare the best actual split to the isolated author, never to a host-only plan."""
    split = min(
        (k for k, p in plans.items() if p["eligible"] and p["delegated"]),
        key=lambda k: score(doc, plans[k], order[k]),
        default=None,
    )
    author = isolated["plans"]["parallel"]
    choices = {"single": author}
    if split:
        choices["file"] = plans[split]
    decision = choose(doc, choices, {"single": 0, "file": 1}, baseline="single", single_file=True)
    return dict(
        decision=decision,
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
