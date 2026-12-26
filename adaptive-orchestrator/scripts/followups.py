"""Prove that a correction reused the original Orca session. Never send, release or remove."""

import hashlib
import json
import re

from runtime import require

# Only the current owner has a usable liveness verdict. The identity below must
# nevertheless agree for every dispatch, including previously transferred ones.
IDENTITY = (
    "id",
    "originDispatchId",
    "worktreeId",
    "endpointId",
    "endpointIncarnation",
    "terminalHandle",
)


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def session_key(resource):
    return fingerprint([resource[k] for k in IDENTITY])


def verify(record, initial, owner, show):
    """Follow the host's bounded list in both directions. No guessed terminal or inferred path."""
    root = record["dispatch"]
    resource = initial["terminalResource"]
    previous = resource["priorOwnerDispatchIds"]
    require(
        isinstance(previous, list)
        and previous
        and previous[0] == root
        and resource["originDispatchId"] == root
        and resource["ownerDispatchId"] == owner
        and resource["worktreeId"] == record["workspace"]
        and all(isinstance(resource[k], str) and resource[k] for k in IDENTITY)
        and resource["endpointIncarnation"].startswith("structured:"),
        "No verified transfer of the original child",
    )
    chain = previous + [owner]
    require(
        all(isinstance(s, str) and re.fullmatch(r"ctx_[a-zA-Z0-9_-]+", s) for s in chain)
        and len(set(chain)) == len(chain),
        "Invalid or cyclic continuation",
    )
    identity = session_key(resource)
    tasks, stamps = set(), []
    for i, ref in enumerate(chain):
        status = show(ref) if i else initial
        d, w, res = status["dispatch"], status["worker"], status["terminalResource"]
        opts = w["startOptions"]
        require(
            session_key(res) == identity
            and res["ownerDispatchId"] == owner
            and res["priorOwnerDispatchIds"] == previous
            and res["releaseState"] == resource["releaseState"]
            and res["ownershipState"] == resource["ownershipState"]
            and res["releaseError"] is None
            and w["worktreeId"] == record["workspace"]
            and d["assigneeHandle"] == w["agentTerminalHandle"] == res["terminalHandle"]
            and d["processIncarnation"] == res["endpointIncarnation"]
            and d["hostScope"] == {"kind": "local", "hostId": "local"}
            and d["id"] == w["dispatchId"] == ref
            and d["runId"] == record["run"]
            and d["taskId"]
            and d["taskId"] not in tasks
            and (i or d["taskId"] == record["task"])
            and d["creatorDispatchId"] is None
            and d["retryOfDispatchId"] is None
            and d["followUpOf"] == (chain[i - 1] if i else None)
            and status["handedOnTo"] == (chain[i + 1] if ref != owner else None)
            and d["status"] == "completed"
            and d["completedAt"]
            and w["state"] == "succeeded"
            and w["stage"] == "settled"
            and all(
                not i
                and (r["kind"], r["action"], r["id"])
                in (
                    ("worktree", "created_child", record["workspace"]),
                    ("terminal", "created", res["terminalHandle"]),
                )
                for r in w["residualResources"]
            ),
            "Unsettled, foreign or changed follow-up dispatch",
        )
        if i:
            launch = opts["launch"]
            require(
                opts["agent"] is None
                and opts["terminal"] == res["terminalHandle"]
                and opts["mode"]["reason"] == "reused_terminal"
                and opts["worktree"] == "id:" + record["workspace"]
                and opts["resolvedWorktreeId"] == record["workspace"]
                and opts["setup"] == w["setupState"] == "not_applicable"
                and opts["baseBranch"] is None
                and launch["effective"]["agent"] == record["agent"]
                and not any(
                    launch[side].get(k) is not None
                    for side in ("effective", "requested")
                    for k in ("model", "effort")
                )
                and all(
                    e.get("action") == "reused"
                    for e in w["effects"]
                    if e["kind"] in ("worktree", "terminal")
                )
                and {
                    (e["kind"], e.get("id"))
                    for e in w["effects"]
                    if e["kind"] in ("worktree", "terminal")
                }
                == {("worktree", record["workspace"]), ("terminal", res["terminalHandle"])},
                "Correction did not reuse the original terminal and tree",
            )
        else:
            require(
                opts["mode"]["mode"] == "structured"
                and opts["agent"] == record["agent"]
                and opts["worktree"] == "new-child"
                and opts["baseBranch"] == record["base"],
                "Wrong original worker",
            )
        tasks.add(d["taskId"])
        stamps.append([ref, d["taskId"], d["dispatchedAt"], d["completedAt"]])
    require(
        status["projection"]["liveness"]["verdict"] in ("live", "exited"),
        "Current owner liveness unconfirmed",
    )
    return dict(
        owner=owner, corrections=len(previous), session=identity, lineage=fingerprint(stamps)
    ), status
