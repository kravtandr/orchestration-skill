"""Accept an integrated Orca child from its parent. Never infer ownership from a pathname."""

from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys

import experience
import followups
from runtime import orca, git, require, coordinator
from settings import digest


def record_path(dispatch):
    require(re.fullmatch(r"ctx_[a-zA-Z0-9_-]+", dispatch), "Нужен dispatchId из квитанции Orca")
    folder = Path(git("rev-parse", "--absolute-git-dir")) / "adaptive-children"
    require(not folder.is_symlink(), "Unexpected receipt directory")
    return folder / (dispatch + ".json")


def register(parent, receipt, base, targets, inputs, agent):
    require(receipt["state"] == "ready" and receipt["agent"] == agent, "Старт не подтверждён")
    path = record_path(receipt["dispatchId"])
    child = orca("worktree", "show", "--worktree", "id:" + receipt["workspace"])["worktree"]
    record = dict(
        agent=agent,
        owner=digest(coordinator()),
        inputs=inputs,
        dispatch=receipt["dispatchId"],
        task=receipt["taskId"],
        run=receipt["runId"],
        parent=parent["identity"]["key"],
        parent_branch=parent["branch"],
        workspace=receipt["workspace"],
        identity=child["identity"]["key"],
        branch=child["branch"],
        base=base,
        targets=[str(Path(t)) for t in targets],
    )
    # The pre-start parent snapshot cannot include the new child yet.
    validate_tree(record, orca("worktree", "current")["worktree"], child)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        json.dump(record, f)


def validate_tree(record, parent, child):
    line = child["lineage"]
    root = Path(child["path"])
    require(
        parent["identity"]["key"] == record["parent"]
        and parent["identity"]["executionHostId"] == child["identity"]["executionHostId"] == "local"
        and parent["identity"]["instanceId"] == parent["instanceId"]
        and child["identity"]["instanceId"] == child["instanceId"]
        and child["repoId"] == parent["repoId"]
        and parent["branch"] == record.get("parent_branch", parent["branch"])
        and Path(parent["path"]).resolve() == Path.cwd()
        and child["identity"]["key"] == record["identity"]
        and child["id"] == record["workspace"]
        and child["id"] in parent["childWorktreeIds"]
        and child["isMainWorktree"] is False
        and line["origin"] == "orchestration"
        and line["worktreeId"] == child["id"]
        and line["parentWorktreeId"] == parent["id"]
        and line["parentWorktreeInstanceId"] == parent["instanceId"]
        and line["worktreeInstanceId"] == child["instanceId"]
        and line["taskId"] == record["task"]
        and line["orchestrationRunId"] == record["run"]
        and child["childWorktreeIds"] == []
        and child.get("isPinned") is False
        and child.get("isArchived") is False
        and root.is_absolute()
        and root.resolve() == root
        and root != Path.cwd()
        and root not in Path.cwd().parents
        and Path.cwd() not in root.parents,
        "Нет подтверждения отдельного прямого дочернего дерева этого задания",
    )
    require(
        child["branch"] == record["branch"]
        and child["branch"].startswith("refs/heads/")
        and child["branch"] != parent["branch"]
        and git("-C", root, "symbolic-ref", "HEAD") == record["branch"]
        and Path(git("-C", root, "rev-parse", "--show-toplevel")).resolve() == root
        and os.path.samefile(
            git("rev-parse", "--git-common-dir"),
            git("-C", root, "rev-parse", "--path-format=absolute", "--git-common-dir"),
        ),
        "Не совпадает репозиторий, ветка или базовый коммит",
    )
    heads(root, record)
    return root


def check_git_operation(repo):
    meta = Path(git("-C", repo, "rev-parse", "--absolute-git-dir"))
    require(
        not any(
            (meta / name).exists()
            for name in (
                "locked",
                "index.lock",
                "MERGE_HEAD",
                "CHERRY_PICK_HEAD",
                "REVERT_HEAD",
                "rebase-merge",
                "rebase-apply",
                "sequencer",
                "BISECT_START",
            )
        ),
        "Дерево заблокировано или есть незавершённая операция Git",
    )


def heads(root, record):
    """Both tips must stay on the registered lineage, with no private child commits."""
    check_git_operation(Path.cwd())
    check_git_operation(root)
    parent, child = git("rev-parse", "HEAD"), git("-C", root, "rev-parse", "HEAD")
    if record.get("parent_branch"):
        require(git("symbolic-ref", "HEAD") == record["parent_branch"], "Parent branch changed")
    else:
        require(parent == record["base"], "Legacy receipt with changed parent HEAD")
    require(git("-C", root, "symbolic-ref", "HEAD") == record["branch"], "Child branch changed")
    require(re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", record["base"]), "Invalid Git base")
    try:
        if child != record["base"]:
            git("--no-replace-objects", "merge-base", "--is-ancestor", record["base"], child)
        if parent != child:
            git("--no-replace-objects", "merge-base", "--is-ancestor", child, parent)
    except ValueError as e:
        raise ValueError("Есть неперенесённые коммиты или изменилась история Git") from e
    return parent, child


def snapshot(path):
    require(path.resolve() == path and not path.is_symlink(), f"Небезопасный путь {path}")
    if not path.exists():
        return None
    info = path.stat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, f"Нужен обычный файл {path}")
    return path.read_bytes(), stat.S_IMODE(info.st_mode)


def changes(root):
    def run(*args):
        return git("-C", root, *args)

    require(
        not run("diff", "--cached", "--name-only", "-z", "HEAD"), "Есть изменения в индексе воркера"
    )
    require(
        not any(row and not row.startswith("H ") for row in run("ls-files", "-v", "-z").split("\0")),
        "Есть скрытые или конфликтующие записи в индексе",
    )
    tracked = set(
        filter(
            None,
            run(
                "diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", "--ignore-submodules=none"
            ).split("\0"),
        )
    )
    # No --exclude-standard here. Even ignored outputs such as dist/ can contain the only copy.
    other = set(filter(None, run("ls-files", "--others", "-z").split("\0")))
    return tracked, other


Integration = namedtuple("Integration", "tracked files merged tips")


def integrated(root, record):
    tracked, other = changes(root)
    targets = set(record["targets"])
    extra = (tracked | other) - targets
    require(not extra, f"Есть посторонние файлы ({len(extra)}), например {sorted(extra)[:3]}")
    files = {}

    def compare(name):
        item = snapshot(root / name)
        require(item == snapshot(Path.cwd() / name), f"Изменения перенесены не полностью: {name}")
        files[name] = item

    for name in tracked | other:
        compare(name)
    tips = heads(root, record)
    merged = set()
    if tips[1] != record["base"]:
        require(not files, "После коммита появились новые изменения")
        merged = set(
            filter(
                None,
                git(
                    "diff",
                    "--no-ext-diff",
                    "--no-renames",
                    "--name-only",
                    "-z",
                    record["base"],
                    tips[1],
                ).split("\0"),
            )
        )
        require(merged <= targets, "Есть коммиты за пределами задания")
        for name in merged:
            compare(name)
    require(files, "Нет изменений для приёмки")
    require(not git("ls-files", "--unmerged", "-z"), "Parent has conflicts")
    staged = set(
        filter(
            None,
            git("diff", "--cached", "--no-renames", "--name-only", "-z", "HEAD", "--", *targets).split(
                "\0"
            ),
        )
    )
    if staged:
        require(
            staged <= files.keys()
            and not merged
            and not git("diff", "--no-ext-diff", "--name-only", "-z", "--", *staged)
            and not git("ls-files", "--others", "-z", "--", *staged),
            "Индекс родителя отличается от проверенных файлов",
        )
    unchanged = targets.union(record["inputs"]) - files.keys()
    if unchanged:
        require(
            not git("status", "--porcelain", "--ignored", "--", *unchanged)
            and not git(
                "diff", "--no-ext-diff", "--name-only", "-z", record["base"], tips[0], "--", *unchanged
            ),
            "Изменились исходные файлы задания",
        )
    return Integration(tracked, files, merged, tips)


def worker_status(ref):
    return orca("orchestration", "worker-show", "--dispatch", ref, "--full")


def confirm_owner(dispatch, owner, proof):
    """Bind the user's explicit choice to the receipt and the session used for model evidence."""
    _, record = receipt(dispatch)
    stamp, _ = followups.verify(record, worker_status(dispatch), owner, worker_status)
    require(
        proof.get("session_key") == stamp["session"]
        and all(proof.get(k) == record[k] for k in ("workspace", "task", "run")),
        "Correction and original evidence differ",
    )
    return stamp


def inspect_worker(record, released=False):
    selector = "identity:" + record["identity"]
    # Only parallelize reads within one inspection. Keep the test, release, final
    # inspection and rm sequential so the next step always observes the last one.
    queries = {
        "parent": ("worktree", "current"),
        "child": ("worktree", "show", "--worktree", selector),
        "status": ("orchestration", "worker-show", "--dispatch", record["dispatch"], "--full"),
        "agents": ("agent", "list", "--worktree", selector),
        "terminals": ("terminal", "list", "--worktree", selector),
    }
    if released:
        queries["ports"] = ("ports", "--worktree", selector)
    with ThreadPoolExecutor(max_workers=len(queries)) as pool:
        pending = {key: pool.submit(orca, *query) for key, query in queries.items()}
        result = {key: q.result() for key, q in pending.items()}
    parent, child = result["parent"]["worktree"], result["child"]["worktree"]
    root = validate_tree(record, parent, child)
    status = result["status"]
    worker, resource = status["worker"], status["terminalResource"]
    owner = record["dispatch"]
    current = status
    if "_follow_up" in record:
        owner = record["_follow_up"]["owner"]
        stamp, current = followups.verify(record, status, owner, worker_status)
        require(stamp == record["_follow_up"], "Continuation changed since review")
    live = current["projection"]["liveness"]["verdict"]
    start = worker["startOptions"]
    require(
        worker["dispatchId"] == record["dispatch"]
        and worker["state"] == "succeeded"
        and worker["stage"] == "settled"
        and worker["worktreeId"] == child["id"]
        and status["dispatch"]["id"] == record["dispatch"]
        and status["dispatch"]["runId"] == record["run"]
        and status["dispatch"]["status"] == "completed"
        and status["dispatch"]["taskId"] == record["task"]
        and not current["handedOnTo"]
        and (
            worker["setupState"] in ("succeeded", "skipped")
            or (worker["setupState"] == "not_configured" and start.get("setup") == "skip")
        )
        and start["agent"] == record["agent"]
        and start["worktree"] == "new-child"
        and start["baseBranch"] == record["base"]
        and any(
            x.get("kind") == "worktree"
            and x.get("action") == "created_child"
            and x.get("id") == child["id"]
            for x in worker["effects"]
        )
        and live in ("live", "exited")
        and resource["worktreeId"] == child["id"]
        and resource["originDispatchId"] == record["dispatch"]
        and resource["ownerDispatchId"] == owner
        and (resource["releaseState"], resource["ownershipState"])
        in (("retained", "owned"), ("released", "released")),
        "Завершение воркера или принадлежность дерева не подтверждены",
    )
    agents, terminals = result["agents"], result["terminals"]
    setup = {
        x["id"] for x in worker["effects"] if x.get("role") == "setup" and x.get("action") == "created"
    }
    require(
        not agents.get("truncated")
        and not terminals.get("truncated")
        and all(
            a["state"] == "done"
            and "structured:" + a["orcaSessionId"] == resource["endpointIncarnation"]
            for a in agents["agents"]
        )
        and all(t["handle"] in setup for t in terminals["terminals"])
        and (
            live == "exited"
            or len(agents["agents"]) == 1
            and resource["releaseState"] == "retained"
        ),
        "В дереве остались другие сессии или активная работа",
    )
    if released:
        ports = result["ports"]
        require(
            resource["releaseState"] == "released"
            and not ports["ports"]
            and ports["executionHostId"] == "local"
            and not terminals["terminals"]
            and not agents["agents"]
            and live == "exited",
            "Orca ещё не освободила сессии воркера, дерево сохранено",
        )
        check_processes(root)
    return root, resource["releaseState"]


def inspect(record, released=False):
    root, _ = inspect_worker(record, released)
    return root, integrated(root, record)


def check_processes(root):
    """Orca owns its terminals. Also protect an independent shell still inside the checkout."""
    if sys.platform.startswith("linux") and Path("/proc/self/cwd").exists():
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            try:
                if entry.stat().st_uid == os.getuid():
                    cwd = Path(os.readlink(entry / "cwd"))
                    require(cwd != root and root not in cwd.parents, "В дереве остался процесс")
            except (FileNotFoundError, ProcessLookupError):
                continue
        return
    tool = shutil.which("lsof")
    require(tool, "Не удалось проверить рабочие каталоги процессов")
    result = subprocess.run(
        [tool, "-nP", "-a", "-d", "cwd", "-F", "p", "+D", root], capture_output=True, timeout=30
    )
    require(result.returncode in (0, 1) and not result.stderr, "Не удалось проверить процессы")
    require(not result.stdout.strip(), "В дереве остался процесс")


def verify_removed(root, record, tip):
    require(
        not os.path.lexists(root)
        and "worktree " + str(root) not in git("worktree", "list", "--porcelain", "-z").split("\0")
        and record["workspace"] not in orca("worktree", "current")["worktree"]["childWorktreeIds"],
        "Удаление дерева не подтверждено",
    )
    require(git("rev-parse", "--verify", record["branch"]) == tip, "Не подтверждено сохранение ветки")


def remove(root, record, verified):
    """Retire only exact copies. Never write to files included via a Git merge."""
    tracked, files, merged, tips = verified
    require(inspect(record, released=True) == (root, verified), "После проверки файлы изменились")
    copies = files.keys() - merged
    try:
        if tracked:
            require(all(snapshot(root / n) == files[n] for n in tracked), "Child changed")
            git("-C", root, "restore", "--worktree", "--", *sorted(tracked))
        for name in copies - tracked:
            require(snapshot(root / name) == files[name], f"Файл изменился: {name}")
            (root / name).unlink()
        require(
            inspect_worker(record, released=True)[0] == root and heads(root, record) == tips,
            "Изменилась ветка или рабочее дерево",
        )
        require(not any(changes(root)), "В дереве появились новые изменения")
        require(
            all(snapshot(Path.cwd() / name) == item for name, item in files.items()),
            "После проверки изменились файлы родителя",
        )
        try:
            orca("worktree", "rm", "--worktree", "identity:" + record["identity"], timeout=None)
        except (OSError, ValueError, subprocess.SubprocessError):
            # The host may have completed rm before losing the reply. Never replay it.
            if os.path.lexists(root):
                raise
        verify_removed(root, record, tips[1])
    finally:
        # Restore only verified copies on refusal. Do not overwrite a concurrent edit.
        if (
            copies
            and root.resolve() == root
            and (root / ".git").is_file()
            and git("-C", root, "rev-parse", "HEAD") == tips[1]
            and git("-C", root, "symbolic-ref", "HEAD") == record["branch"]
        ):
            dirty, _ = changes(root)
            for name in copies:
                item = files[name]
                path = root / name
                if name in dirty or (snapshot(path) is not None and name not in tracked):
                    continue
                if item is None:
                    path.unlink(missing_ok=True)
                else:
                    with path.open("wb" if name in tracked else "xb") as f:
                        f.write(item[0])
                        os.fchmod(f.fileno(), item[1])


def receipt(dispatch):
    require(coordinator(), "Run inside Orca")
    path = record_path(dispatch)
    require(
        path.is_file() and not path.is_symlink(), "No owned child receipt. Use --keep for --keep-open."
    )
    record = json.loads(path.read_text())
    require(
        record["dispatch"] == dispatch and record["owner"] == digest(coordinator())
        and "_follow_up" not in record, "Foreign receipt"
    )
    return path, record


def target_progress(job, proof):
    """Read-only snapshot for an open Qwen dispatch. A diff never proves completion."""
    try:
        _, record = receipt(job["dispatch"])
        require(
            record["agent"] == job["agent"]
            and record["workspace"] == proof["workspace"]
            and record["task"] == proof["task"]
            and record["run"] == proof["run"],
            "Mismatched dispatch",
        )
        targets = record["targets"]
        require(
            targets
            and sorted(digest(str((Path.cwd() / p).resolve()).casefold()) for p in targets)
            == json.loads(job["targets"])["write"],
            "Target mismatch",
        )
        parent = orca("worktree", "current")["worktree"]
        child = orca("worktree", "show", "--worktree", "identity:" + record["identity"])["worktree"]
        root = validate_tree(record, parent, child)
        changed = git(
            "-C",
            root,
            "diff",
            "--no-ext-diff",
            "--no-renames",
            "--name-only",
            "-z",
            record["base"],
            "--",
            *targets,
        )
        added = git("-C", root, "ls-files", "--others", "-z", "--", *targets)
        seen = set(targets).intersection(changed.split("\0") + added.split("\0"))
        return dict(
            changed_targets=len(seen),
            target_count=len(targets),
            state="changes_visible" if seen else "no_changes_visible",
            next_action="inspect_existing_dispatch",
            retry=False,
        )
    except (KeyError, TypeError, ValueError, AttributeError, OSError, subprocess.SubprocessError):
        return dict(state="unknown", next_action="inspect_existing_dispatch", retry=False)


def seal(record, verified):
    """Bind a successful parent check to the precise files, modes, branch tips and receipt."""
    files = {
        name: None if item is None else [hashlib.sha256(item[0]).hexdigest(), item[1]]
        for name, item in verified.files.items()
    }
    data = [record, verified.tips, sorted(verified.tracked), sorted(verified.merged), files]
    original = {k: v for k, v in record.items() if k != "_follow_up"}
    approval = dict(
        tip=verified.tips[1],
        receipt=digest(json.dumps(original, sort_keys=True)),
        check=hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest(),
    )
    if "_follow_up" in record:
        approval["follow_up"] = record["_follow_up"]
    return json.dumps(approval, sort_keys=True)


def accept(dispatch, check, dry=False, *, continuation=None):
    """Prepare an approval. Its seal is saved atomically with the accepted job."""
    _, original = receipt(dispatch)
    record = dict(original, _follow_up=continuation) if continuation else original
    root, verified = inspect(record)
    if dry:
        return dict(
            eligible=True,
            path=str(root),
            targets=sorted(verified.files),
            integration="merge" if verified.merged else "copy",
        )
    require(
        check and subprocess.run(check, stdout=sys.stderr).returncode == 0,
        "Parent check failed, child retained",
    )
    require(inspect(record) == (root, verified), "Changed during check")
    require(receipt(dispatch)[1] == original, "Receipt changed during check")
    return seal(record, verified)


def finish(db, dispatch, expected, apply, keep=False):
    """No shell commands from storage. An approval never licenses changed work."""
    import fcntl

    path, record = receipt(dispatch)
    with path.open() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(
            receipt(dispatch)[1] == record and experience.pending_cleanup(db).get(dispatch) == expected,
            "Приёмка больше не действительна",
        )
        if keep:
            forget(db, dispatch, expected)
            return dict(dispatch=dispatch, removed=False, pending=False, reason="keep")
        # A previous process can stop after the host has completed rm. Confirm
        # the original receipt, Git ref and both registries without reissuing rm.
        saved = json.loads(expected)
        root = Path(record["workspace"].partition("::")[2])
        if root.is_absolute() and not os.path.lexists(root):
            require(digest(json.dumps(record, sort_keys=True)) == saved["receipt"], "Receipt changed")
            require(
                orca("worktree", "current")["worktree"]["identity"]["key"] == record["parent"],
                "Unexpected parent",
            )
            verify_removed(root, record, saved["tip"])
            if apply:
                forget(db, dispatch, expected)
                path.unlink()
            return dict(
                dispatch=dispatch,
                path=str(root),
                branch=record["branch"],
                removed=True,
                pending=not apply,
                branch_deleted=False,
                reconciled=True,
            )
        original = record
        owner = dispatch
        if "follow_up" in saved:
            record = dict(original, _follow_up=saved["follow_up"])
            owner = saved["follow_up"]["owner"]
        root, state = inspect_worker(record)
        verified = integrated(root, record)
        require(
            seal(record, verified) == expected, "После приёмки изменились файлы, история или квитанция"
        )
        result = dict(
            dispatch=dispatch,
            path=str(root),
            branch=record["branch"],
            integration="merge" if verified.merged else "copy",
        )
        if owner != dispatch:
            result["follow_up"] = owner
        if not apply:
            return dict(result, eligible=True, pending=True, removed=False)
        if state == "retained":
            require(receipt(dispatch)[1] == original, "Receipt changed")
            require(experience.pending_cleanup(db).get(dispatch) == expected, "Approval cancelled")
            orca("orchestration", "worker-release", "--dispatch", owner, timeout=None)
        # The host call can outlive the receipt. Never use a replaced one to retire a child.
        require(receipt(dispatch)[1] == original, "Receipt changed")
        require(experience.pending_cleanup(db).get(dispatch) == expected, "Approval cancelled")
        remove(root, record, verified)
        forget(db, dispatch, expected)
        try:
            if receipt(dispatch)[1] == original:
                path.unlink()
        except (OSError, ValueError):
            result["warning"] = "receipt_retained"
        return dict(result, removed=True, pending=False, branch_deleted=False)


def forget(db, dispatch, expected):
    with db:
        db.execute(
            "DELETE FROM child_cleanup WHERE job=(SELECT id FROM jobs WHERE dispatch=?) AND seal=?",
            (dispatch, expected),
        )


def cleanup(db, ref=None, apply=False, keep=False):
    """Inspect only this coordinator's approved, unretired children in this project."""
    require(coordinator() and not os.getenv("ORCA_DISPATCH_ID"), "Need Orca coordinator")
    pending = experience.pending_cleanup(db)
    require(not keep or ref and not apply, "Use cleanup DISPATCH --keep")
    if ref:
        require(ref in pending, "Нет отложенной очистки для этого Dispatch")
        pending = {ref: pending[ref]}
    results = []
    for dispatch, expected in pending.items():
        try:
            row = finish(db, dispatch, expected, apply, keep)
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            subprocess.SubprocessError,
        ) as e:
            row = dict(
                dispatch=dispatch,
                removed=False,
                pending=True,
                reason=str(e) if isinstance(e, ValueError) else type(e).__name__,
            )
            try:
                record = receipt(dispatch)[1]
                row["path"] = record["workspace"].split("::", 1)[1]
                row["branch"] = record["branch"]
            except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
                pass
        results.append(row)
    return dict(apply=apply, results=results)
