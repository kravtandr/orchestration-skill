"""Fake Orca with a reused structured session. No live worker or worktree is changed."""

import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

from tests.test_analytics import State
import acceptance
import experience
import followups
import orchestrator
from runtime import git

ROOT, MID, LAST = "ctx_root", "ctx_revision", "ctx_last"
CHAIN = [ROOT, MID, LAST]
CHECK = [sys.executable, "-B", "-c", "pass"]


def report(child, i):
    ref = CHAIN[i]
    terminal = "worker"
    endpoint = "structured:session"
    resource = dict(
        id="resource",
        terminalHandle=terminal,
        worktreeId=child,
        endpointId="endpoint",
        endpointIncarnation=endpoint,
        originDispatchId=ROOT,
        ownerDispatchId=LAST,
        priorOwnerDispatchIds=[ROOT, MID],
        releaseState="retained",
        ownershipState="owned",
        releaseError=None,
    )
    dispatch = dict(
        id=ref,
        taskId=f"task{i}",
        runId="run",
        hostScope=dict(kind="local", hostId="local"),
        assigneeHandle=terminal,
        processIncarnation=endpoint,
        creatorDispatchId=None,
        retryOfDispatchId=None,
        followUpOf=CHAIN[i - 1] if i else None,
        status="completed",
        dispatchedAt=f"2026-12-21 10:0{i}:00",
        completedAt=f"2026-12-21T10:0{i}:01Z",
    )
    opts = dict(
        worktree="id:" + child if i else "new-child",
        resolvedWorktreeId=child if i else None,
        agent=None if i else "cursor",
        terminal=terminal if i else None,
        mode=dict(mode="terminal", reason="reused_terminal") if i else dict(mode="structured"),
        baseBranch=None if i else "base",
        setup="not_applicable" if i else "skip",
        launch=dict(
            requested={}, effective=dict(agent="cursor", model=None if i else "composer-2.5")
        ),
    )
    effects = [
        dict(kind="worktree", action="reused" if i else "created_child", id=child),
        dict(kind="terminal", action="reused" if i else "created", id=terminal),
    ]
    worker = dict(
        state="succeeded",
        stage="settled",
        worktreeId=child,
        dispatchId=ref,
        effects=effects,
        setupState="not_applicable" if i else "not_configured",
        startOptions=opts,
        agentTerminalHandle=terminal,
        residualResources=[] if i else effects,
    )
    return dict(
        dispatch=dispatch,
        worker=worker,
        terminalResource=resource,
        handedOnTo=CHAIN[i + 1] if ref != LAST else None,
        projection=dict(liveness=dict(verdict="live" if ref == LAST else "unverifiable")),
    )


class Session(State):
    def setUp(self):
        super().setUp()
        self.folder = Path(os.environ["ADAPTIVE_HOME"]).resolve()
        self.child = self.folder / "child"
        self.workspace = "repo::" + str(self.child)
        self.reports = {ref: report(self.workspace, i) for i, ref in enumerate(CHAIN)}
        self.events = []
        self.busy = False
        self.cli = orchestrator.parser()
        for stub in (
            patch("acceptance.orca", side_effect=self.transport),
            patch("verification.orca", side_effect=self.transport),
            patch("verification.response_latency", return_value={}),
            patch("acceptance.check_processes"),
        ):
            stub.start()
            self.addCleanup(stub.stop)

    def activate(self):
        job = experience.reserve(
            self.db,
            self.conf,
            "cursor",
            "composer-2.5",
            "default",
            "tests",
            "python",
            "bounded",
            "child",
        )
        experience.update(self.db, job, "active", dispatch=ROOT)

    def transport(self, *args, **kwargs):
        group = args[:2]
        if group == ("worktree", "current"):
            return {"worktree": {"id": "parent"}}
        if group == ("worktree", "show"):
            return {"worktree": {"id": self.workspace}}
        if group == ("orchestration", "worker-show"):
            return self.reports[args[3]]
        if group == ("orchestration", "worker-release"):
            self.assertEqual(args[3], LAST)
            self.events.append("release")
            for status in self.reports.values():
                status["terminalResource"].update(
                    releaseState="released", ownershipState="released"
                )
            self.reports[LAST]["projection"]["liveness"]["verdict"] = "exited"
            return {}
        if group == ("agent", "list"):
            return dict(agents=[] if self.events else [dict(state="done", orcaSessionId="session")])
        if group == ("terminal", "list"):
            return dict(terminals=[])
        if args[0] == "ports":
            return dict(ports=[{"port": 80}] if self.busy else [], executionHostId="local")
        self.fail(args)

    def call(self, args, check=()):
        return orchestrator.run(self.cli.parse_args(args), self.db, self.conf, check)

    def accept(self, *flags, dry=False):
        args = ["accept", ROOT, "--outcome", "reworked", "--follow-up", LAST, *flags]
        return self.call(args + ["--dry-run"] if dry else args, [] if dry else CHECK)


class Ownership(Session):
    def setUp(self):
        super().setUp()
        self.child.mkdir()
        self.record = dict(
            owner=acceptance.digest("test-session"),
            identity="child",
            dispatch=ROOT,
            workspace=self.workspace,
            task="task0",
            run="run",
            agent="cursor",
            base="base",
            targets=["answer.py"],
            branch="refs/heads/child",
            inputs=[],
        )
        self.path = self.folder / "receipt"
        self.path.write_text(json.dumps(self.record))
        self.approved = acceptance.Integration(
            set(), {"answer.py": (b"ok", 420)}, set(), ("a", "b")
        )
        self.activate()
        for stub in (
            patch("acceptance.record_path", return_value=self.path),
            patch("acceptance.validate_tree", return_value=self.child),
            patch("acceptance.integrated", side_effect=lambda *_: self.approved),
            patch("acceptance.remove", side_effect=self.retire),
        ):
            stub.start()
            self.addCleanup(stub.stop)

    def retire(self, root, record, verified):
        self.assertEqual(acceptance.inspect(record, released=True), (root, verified))
        self.events.append("remove")

    def test_original_proof_and_dry_run_are_not_automatic_permission(self):
        proof = self.call(["verify", ROOT])
        self.assertEqual(proof["handed_on_to"], MID)
        self.assertEqual(proof["resource_owner"], LAST)
        self.assertEqual(proof["proof"], "launch")
        for flags in (
            [],
            ["--follow-up", LAST],
            ["--outcome", "reworked"],
            ["--outcome", "reworked", "--follow-up", MID],
            ["--keep"],
        ):
            with self.subTest(flags=flags), self.assertRaises(ValueError):
                self.call(["accept", ROOT, *flags], CHECK)
        with self.assertRaises(ValueError):
            self.accept("--corrections", "1")
        preview = self.accept(dry=True)
        self.assertTrue(preview["acceptance"]["eligible"])
        self.assertEqual(preview["follow_up"], dict(owner=LAST, corrections=2))
        self.assertEqual(experience.lookup(self.db, ROOT)["status"], "active")
        self.assertFalse(experience.pending_cleanup(self.db))
        self.assertFalse(self.events)

    def test_rework_releases_only_tip_and_keeps_root_history(self):
        result = self.accept()
        self.assertEqual(self.events, ["release", "remove"])
        self.assertTrue(result["acceptance"]["removed"])
        self.assertFalse(result["acceptance"]["branch_deleted"])
        self.assertEqual(result["acceptance"]["follow_up"], LAST)
        self.assertEqual(result["record"]["status"], "reworked")
        self.assertEqual(json.loads(experience.lookup(self.db, ROOT)["metrics"])["corrections"], 2)
        self.assertFalse(self.path.exists())
        self.assertFalse(experience.pending_cleanup(self.db))

    def test_after_release_resume_by_original_receipt_only(self):
        self.busy = True
        self.assertTrue(self.accept()["acceptance"]["pending"])
        self.assertEqual(self.events, ["release"])
        self.busy = False
        self.assertTrue(acceptance.cleanup(self.db, ROOT)["results"][0]["eligible"])
        self.assertTrue(acceptance.cleanup(self.db, ROOT, apply=True)["results"][0]["removed"])
        self.assertEqual(self.events, ["release", "remove"])

    def test_receipt_changed_during_release_stops_removal(self):
        def swap(*args, **kwargs):
            result = self.transport(*args, **kwargs)
            if args[:2] == ("orchestration", "worker-release"):
                self.path.write_text(json.dumps(dict(self.record, branch="refs/heads/other")))
            return result

        with patch("acceptance.orca", side_effect=swap):
            decision = self.accept()["acceptance"]
        self.assertTrue(decision["pending"])
        self.assertFalse(decision["removed"])
        self.assertEqual(self.events, ["release"])
        self.assertTrue(self.path.exists())

    def test_changed_owner_or_file_cannot_use_a_pending_approval(self):
        self.busy = True
        self.assertTrue(self.accept()["acceptance"]["pending"])
        self.busy = False
        for stamp in self.reports.values():
            stamp["terminalResource"]["id"] = "new_resource"
        self.assertTrue(acceptance.cleanup(self.db, ROOT, apply=True)["results"][0]["pending"])
        for stamp in self.reports.values():
            stamp["terminalResource"]["id"] = "resource"
        self.approved.files["answer.py"] = (b"changed", 420)
        self.assertTrue(acceptance.cleanup(self.db, ROOT, apply=True)["results"][0]["pending"])
        self.assertEqual(self.events, ["release"])
        self.assertTrue(self.path.exists())

    def test_keep_never_seals_or_releases(self):
        result = self.call(["accept", ROOT, "--outcome", "reworked", "--keep"], CHECK)
        self.assertEqual(result["acceptance"]["reason"], "keep")
        self.assertFalse(experience.pending_cleanup(self.db))
        self.assertTrue(self.path.exists())
        self.assertFalse(self.events)

    def test_failure_or_handoff_during_parent_command_invalidates_approval(self):
        import subprocess

        def changed(*args, **kw):
            self.reports[LAST]["handedOnTo"] = "ctx_more"
            return subprocess.CompletedProcess([], 0)

        with self.assertRaisesRegex(ValueError, "Parent check failed"):
            self.call(
                ["accept", ROOT, "--outcome", "reworked", "--follow-up", LAST],
                [sys.executable, "-c", "raise SystemExit(1)"],
            )
        with patch("acceptance.subprocess.run", side_effect=changed), self.assertRaises(ValueError):
            acceptance.accept(ROOT, CHECK, continuation=self.stamp())
        self.assertFalse(experience.pending_cleanup(self.db))
        self.assertFalse(self.events)

    def stamp(self):
        return followups.verify(self.record, self.reports[ROOT], LAST, self.reports.__getitem__)[0]

    def test_each_link_and_dispatch_must_match(self):
        for ref in CHAIN:
            status = self.reports[ref]
            for area, updates in [
                ("worker", dict(worktreeId="other")),
                ("worker", dict(stage="working")),
                ("worker", dict(state="failed")),
                ("dispatch", dict(runId="other")),
                ("dispatch", dict(taskId="task1" if ref != MID else "task0")),
                ("dispatch", dict(hostScope=dict(kind="ssh", hostId="remote"))),
                ("dispatch", dict(retryOfDispatchId=ROOT)),
                ("dispatch", dict(status="running")),
                ("dispatch", dict(creatorDispatchId=ROOT)),
                ("dispatch", dict(followUpOf=LAST)),
                ("dispatch", dict(processIncarnation="structured:B")),
                ("terminalResource", dict(worktreeId="other")),
                ("terminalResource", dict(ownerDispatchId=MID)),
                ("terminalResource", dict(endpointId="different")),
                ("terminalResource", dict(priorOwnerDispatchIds=[ROOT, ROOT])),
                ("terminalResource", dict(terminalHandle="foreign")),
            ]:
                with (
                    self.subTest(ref=ref, updates=updates),
                    patch.dict(status[area], updates),
                    self.assertRaises(ValueError),
                ):
                    self.stamp()
            with patch.dict(status, handedOnTo="ctx_other"), self.assertRaises(ValueError):
                self.stamp()
        with (
            patch.dict(self.reports[LAST]["projection"]["liveness"], verdict="unverifiable"),
            self.assertRaises(ValueError),
        ):
            self.stamp()

    def test_no_relaunch_or_changed_model_or_undeclared_resource(self):
        opts = self.reports[MID]["worker"]["startOptions"]
        for updates in [
            dict(agent="cursor"),
            dict(worktree="new-child"),
            dict(terminal="elsewhere"),
            dict(resolvedWorktreeId="other"),
            dict(setup="running"),
        ]:
            with patch.dict(opts, updates), self.assertRaises(ValueError):
                self.stamp()
        with (
            patch.dict(opts["launch"]["effective"], model="alternate"),
            self.assertRaises(ValueError),
        ):
            self.stamp()
        with (
            patch.dict(self.reports[MID]["worker"], residualResources=[{}]),
            self.assertRaises(ValueError),
        ):
            self.stamp()
        with patch.dict(self.reports[MID]["worker"], effects=[]), self.assertRaises(ValueError):
            self.stamp()


class GitChild(Session):
    """A real linked checkout. Only the Orca host and process list are simulated."""

    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        env.start()
        self.addCleanup(env.stop)
        parent = self.folder / "parent"
        parent.mkdir()
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(parent)
        git("init", "-b", "main")
        git("config", "user.name", "Fixture")
        git("config", "user.email", "fixture@example.invalid")
        Path("original").write_text("before")
        git("add", "original")
        git("commit", "-m", "base")
        self.base = git("rev-parse", "HEAD")
        git("worktree", "add", "-b", "child", self.child, self.base)

        def tree(key, path, branch):
            return dict(
                repoId="repo",
                id="repo::" + str(path),
                path=str(path),
                identity=dict(key=key, executionHostId="local", instanceId=key),
                instanceId=key,
                branch="refs/heads/" + branch,
                childWorktreeIds=[],
                isPinned=False,
                isArchived=False,
                isMainWorktree=branch == "main",
            )

        self.parent_info = tree("P", parent, "main")
        self.parent_info["childWorktreeIds"] = [self.workspace]
        self.child_info = tree("C", self.child, "child")
        self.child_info["lineage"] = dict(
            origin="orchestration",
            worktreeId=self.workspace,
            parentWorktreeId=self.parent_info["id"],
            parentWorktreeInstanceId="P",
            worktreeInstanceId="C",
            taskId="task0",
            orchestrationRunId="run",
        )
        self.reports[ROOT]["worker"]["startOptions"]["baseBranch"] = self.base
        receipt = dict(
            state="ready",
            agent="cursor",
            workspace=self.workspace,
            dispatchId=ROOT,
            taskId="task0",
            runId="run",
        )
        self.activate()
        acceptance.register(
            self.parent_info, receipt, self.base, ["original", "added"], [], "cursor"
        )
        for base in (parent, self.child):
            (base / "original").write_text("corrected")
            (base / "added").write_text("new")

    def transport(self, *args, **kwargs):
        if args[:2] == ("worktree", "current"):
            return {"worktree": self.parent_info}
        if args[:2] == ("worktree", "show"):
            return {"worktree": self.child_info}
        if args[:2] == ("worktree", "rm"):
            self.assertEqual(args[2:], ("--worktree", "identity:C"))
            self.assertEqual(self.events, ["release"])
            git("worktree", "remove", self.child)
            self.parent_info["childWorktreeIds"] = []
            self.events.append("remove")
            return {}
        return super().transport(*args, **kwargs)

    def test_deferred_cleanup_checks_real_git_and_preserves_parent_and_branch(self):
        self.busy = True
        result = self.accept()
        self.assertTrue(result["acceptance"]["pending"])
        self.assertTrue(self.child.is_dir())
        self.assertEqual(self.events, ["release"])
        self.busy = False
        Path("original").write_text("subsequent parent edit")
        self.assertFalse(acceptance.cleanup(self.db, ROOT, apply=True)["results"][0]["removed"])
        self.assertEqual((self.child / "original").read_text(), "corrected")
        Path("original").write_text("corrected")
        self.assertTrue(acceptance.cleanup(self.db, ROOT, apply=True)["results"][0]["removed"])
        self.assertFalse(self.child.exists())
        self.assertEqual(self.events, ["release", "remove"])
        self.assertEqual(git("rev-parse", "refs/heads/child"), self.base)
        self.assertEqual(Path("original").read_text(), "corrected")
        self.assertEqual(Path("added").read_text(), "new")
        self.assertFalse(acceptance.record_path(ROOT).exists())
        self.assertFalse(experience.pending_cleanup(self.db))

    def test_release_only_after_real_merge_and_clean_lineage(self):
        git("-C", self.child, "add", "original", "added")
        git("-C", self.child, "commit", "-m", "correction")
        tip = git("-C", self.child, "rev-parse", "HEAD")
        with self.assertRaisesRegex(ValueError, "коммиты"):
            self.accept(dry=True)
        self.assertFalse(self.events)
        # Only fixture files, now committed on the temporary child branch.
        git("restore", "--", "original")
        Path("added").unlink()
        git("merge", "--ff-only", "child")
        result = self.accept()["acceptance"]
        self.assertTrue(result["removed"])
        self.assertEqual(result["integration"], "merge")
        self.assertEqual(git("rev-parse", "refs/heads/child"), tip)
        self.assertEqual(git("rev-parse", "HEAD"), tip)
        self.assertEqual(self.events, ["release", "remove"])
