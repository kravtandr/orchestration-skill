"""Orca lifecycle boundaries, without launching or terminating any agent."""

from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
from tests.test_analytics import State
import acceptance


class OrcaLifecycle(State):
    def setUp(self):
        super().setUp()
        self.root = Path(self.id().split(".")[-1])
        self.record = dict(
            dispatch="ctx_d", task="T", run="R", identity="wt", base="base", agent="kimi"
        )
        self.status = dict(
            worker=dict(
                dispatchId="ctx_d",
                state="succeeded",
                stage="settled",
                worktreeId="C",
                setupState="not_configured",
                startOptions=dict(setup="skip", agent="kimi", worktree="new-child", baseBranch="base"),
                effects=[dict(kind="worktree", action="created_child", id="C")],
            ),
            terminalResource=dict(
                worktreeId="C",
                originDispatchId="ctx_d",
                ownerDispatchId="ctx_d",
                releaseState="retained",
                ownershipState="owned",
                endpointIncarnation="structured:A",
            ),
            dispatch=dict(id="ctx_d", runId="R", status="completed", taskId="T"),
            projection=dict(liveness=dict(verdict="live")),
            handedOnTo=None,
        )
        self.replies = {
            ("worktree", "current"): {"worktree": {"id": "P"}},
            ("worktree", "show", "--worktree", "identity:wt"): {"worktree": {"id": "C"}},
            ("orchestration", "worker-show", "--dispatch", "ctx_d", "--full"): self.status,
            ("agent", "list", "--worktree", "identity:wt"): dict(
                agents=[dict(state="done", orcaSessionId="A")]
            ),
            ("terminal", "list", "--worktree", "identity:wt"): dict(terminals=[]),
            ("ports", "--worktree", "identity:wt"): dict(ports=[], executionHostId="local"),
        }
        for p in (
            patch("acceptance.orca", side_effect=lambda *args: self.replies[args]),
            patch("acceptance.validate_tree", return_value=self.root),
            patch("acceptance.check_processes"),
        ):
            p.start()
            self.addCleanup(p.stop)

    def test_live_succeeded_can_release_but_cannot_delete(self):
        self.assertEqual(acceptance.inspect_worker(self.record), (self.root, "retained"))
        with self.assertRaises(ValueError):
            acceptance.inspect_worker(self.record, released=True)

    def test_failed_busy_handoff_and_wrong_resource_all_refuse(self):
        for section, changes in [
            ("worker", dict(stage="process_stopped")),
            ("worker", dict(state="failed")),
            ("worker", dict(setupState="running")),
            ("worker", dict(effects=[])),
            ("dispatch", dict(status="running")),
            ("dispatch", dict(runId="someone_else")),
            ("terminalResource", dict(originDispatchId="other")),
            ("terminalResource", dict(ownershipState="transferred")),
            ("terminalResource", dict(worktreeId="P")),
            ("terminalResource", dict(endpointIncarnation="structured:B")),
            ("projection", dict(liveness=dict(verdict="unknown"))),
        ]:
            with (
                self.subTest(changes=changes),
                patch.dict(self.status[section], changes),
                self.assertRaises(ValueError),
            ):
                acceptance.inspect_worker(self.record)
        with patch.dict(self.status, handedOnTo={"id": "other"}), self.assertRaises(ValueError):
            acceptance.inspect_worker(self.record)

    def test_block_foreign_terminal_agent_truncated_or_active(self):
        for kind, fields in [
            ("agent", dict(agents=[dict(state="working", orcaSessionId="A")])),
            ("agent", dict(agents=[])),
            ("agent", dict(truncated=True)),
            ("terminal", dict(terminals=[dict(handle="other")])),
            ("terminal", dict(truncated=True)),
        ]:
            with (
                patch.dict(self.replies[kind, "list", "--worktree", "identity:wt"], fields),
                self.assertRaises(ValueError),
            ):
                acceptance.inspect_worker(self.record)

    def test_after_release_require_exited_no_ports_and_no_sessions(self):
        self.status["terminalResource"].update(releaseState="released", ownershipState="released")
        self.status["projection"]["liveness"]["verdict"] = "exited"
        with self.assertRaises(ValueError):
            acceptance.inspect_worker(self.record, released=True)
        self.replies["agent", "list", "--worktree", "identity:wt"]["agents"] = []
        ports = self.replies["ports", "--worktree", "identity:wt"]
        for change in (dict(ports=[{"port": 3000}]), dict(executionHostId="other")):
            with patch.dict(ports, change), self.assertRaises(ValueError):
                acceptance.inspect_worker(self.record, released=True)
        self.assertEqual(acceptance.inspect_worker(self.record, released=True), (self.root, "released"))

    def test_pinned_nested_archived_and_reused_instances(self):
        # Run real tree validation ahead of any filesystem calls.
        actual = type(self).validate
        parent = dict(
            id="P",
            identity=dict(key="p", executionHostId="local", instanceId="p1"),
            instanceId="p1",
            childWorktreeIds=["C"],
            path=str(Path.cwd()),
            repoId="repo",
            branch="refs/heads/main",
        )
        child = dict(
            id="C",
            instanceId="c1",
            identity=dict(key="wt", executionHostId="local", instanceId="c1"),
            repoId="repo",
            childWorktreeIds=[],
            isMainWorktree=False,
            isPinned=False,
            isArchived=False,
            branch="refs/heads/child",
            path=str(Path.cwd().with_name("fake-sibling")),
            lineage=dict(
                origin="orchestration",
                worktreeId="C",
                parentWorktreeId="P",
                parentWorktreeInstanceId="p1",
                worktreeInstanceId="c1",
                taskId="T",
                orchestrationRunId="R",
            ),
        )
        record = dict(
            self.record,
            parent="p",
            workspace="C",
            branch=child["branch"],
            parent_branch=parent["branch"],
        )
        with (
            patch("acceptance.git", side_effect=[child["branch"], child["path"], ".", "."]),
            patch("acceptance.heads"),
        ):
            self.assertEqual(actual(record, parent, child), Path(child["path"]))
        for field, value in (
            ("isPinned", True),
            ("childWorktreeIds", ["D"]),
            ("isMainWorktree", True),
            ("isArchived", True),
            ("instanceId", "c2"),
            ("repoId", "other"),
        ):
            changed = deepcopy(child)
            changed[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                actual(record, parent, changed)

    validate = staticmethod(acceptance.validate_tree)
