"""Cleanup safety checks use temporary repositories and a fake Orca transport."""

from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest import skipUnless
from unittest.mock import patch

from tests.test_analytics import State
import acceptance
import dispatch
import experience
import orchestrator
from runtime import git


class GitCases(State):
    def setUp(self):
        super().setUp()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(
            os.environ,
            {
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
                "GIT_AUTHOR_NAME": "Fixture",
                "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
                "GIT_COMMITTER_NAME": "Fixture",
            },
        )
        env.start()
        self.addCleanup(env.stop)
        parent = Path(temp.name).resolve() / "parent"
        self.child = parent.with_name("child")
        parent.mkdir()
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(parent)
        git("init", "-b", "main")
        Path("edit").write_text("base")
        Path("gone").write_text("remove me")
        Path("input").write_text("ref")
        Path(".gitignore").write_text("*.tmp\n")
        git("add", ".")
        git("commit", "-m", "base fixture")
        git("clone", "--no-local", parent, self.child)
        self.child_git("switch", "-c", "child")
        self.record = dict(
            parent="P",
            identity="C",
            owner=acceptance.digest("test-session"),
            dispatch="ctx_fixture",
            task="t",
            run="r",
            agent="codex",
            parent_branch="refs/heads/main",
            branch="refs/heads/child",
            base=git("rev-parse", "HEAD"),
            inputs=["input"],
            targets=["edit", "gone", "new"],
            workspace="repo::" + str(self.child),
        )
        for base in (parent, self.child):
            (base / "edit").write_text("update")
            (base / "gone").unlink()
            (base / "new").write_text("additional")
            (base / "new").chmod(0o751)

    def child_git(self, *args):
        return git("-C", self.child, *args)

    def integrated(self):
        return acceptance.integrated(self.child, self.record)

    def commit_child(self):
        self.child_git("add", "-A")
        self.child_git("commit", "-m", "worker fixture")
        git("fetch", self.child, "refs/heads/child:refs/heads/child")

    def test_exact_copy_including_delete_and_staging(self):
        self.assertEqual(self.integrated().tracked, {"edit", "gone"})
        git("add", "-A")
        self.assertEqual(set(self.integrated().files), {"edit", "new", "gone"})
        Path("new").write_text("concurrent")
        (self.child / "new").write_text("concurrent")
        with self.assertRaisesRegex(ValueError, "Индекс"):
            self.integrated()

    def test_unrelated_parent_commit_preserves_eligibility(self):
        Path("unrelated").write_text("parent")
        git("add", "unrelated")
        git("commit", "-m", "other fixture")
        self.assertNotEqual(*self.integrated().tips)
        del self.record["parent_branch"]
        with self.assertRaisesRegex(ValueError, "Legacy"):
            self.integrated()

    def test_unmerged_identical_commits_refused(self):
        self.commit_child()
        with self.assertRaisesRegex(ValueError, "коммиты"):
            self.integrated()

    def test_real_merge_requires_ancestry_scope_and_equal_contents(self):
        self.commit_child()
        # Drop only these temporary fixture copies before a non-fast-forward test merge.
        git("restore", "--worktree", "--", "edit", "gone")
        Path("new").unlink()
        git("merge", "--no-ff", "--no-edit", "child")
        # Git stores the executable bit only. The coordinator must also preserve other mode bits.
        Path("new").chmod(0o751)
        self.assertEqual(self.integrated().merged, set(self.record["targets"]))
        self.record["targets"].remove("gone")
        with self.assertRaisesRegex(ValueError, "пределами"):
            self.integrated()
        self.record["targets"].append("gone")
        Path("edit").write_text("different")
        with self.assertRaisesRegex(ValueError, "не полностью"):
            self.integrated()

    def test_hidden_index_and_ignored_files_block(self):
        (self.child / "log.tmp").write_text("private")
        with self.assertRaisesRegex(ValueError, "посторонние"):
            self.integrated()
        (self.child / "log.tmp").unlink()
        self.child_git("update-index", "--skip-worktree", "input")
        with self.assertRaisesRegex(ValueError, "скрытые"):
            self.integrated()

    def test_permissions_input_and_branch_change_block(self):
        Path("new").chmod(0o644)
        with self.assertRaisesRegex(ValueError, "не полностью"):
            self.integrated()
        Path("new").chmod(0o751)
        Path("input").write_text("changed")
        with self.assertRaisesRegex(ValueError, "исходные"):
            self.integrated()
        Path("input").write_text("ref")
        git("switch", "-c", "other")
        with self.assertRaisesRegex(ValueError, "branch"):
            self.integrated()

    def test_locks_and_staged_child_block(self):
        lock = self.child / ".git/index.lock"
        lock.touch()
        with self.assertRaisesRegex(ValueError, "заблокировано"):
            self.integrated()
        lock.unlink()
        self.child_git("add", "new")
        with self.assertRaisesRegex(ValueError, "индексе"):
            self.integrated()

    def test_busy_process_blocks_removal(self):
        with (
            patch("acceptance.sys.platform", "darwin"),
            patch("acceptance.shutil.which", return_value="/tool"),
            patch(
                "acceptance.subprocess.run",
                return_value=subprocess.CompletedProcess([], 1, b"p321", b""),
            ),
        ):
            with self.assertRaisesRegex(ValueError, "остался процесс"):
                acceptance.check_processes(self.child)

    @skipUnless(sys.platform.startswith("linux") or shutil.which("lsof"), "needs /proc or lsof")
    def test_nested_process_exit_allows_cleanup_after_reopening_database(self):
        ref = self.record["dispatch"]
        job = experience.reserve(
            self.db, self.conf, "codex", "m", "medium", "tests", "python", "bounded", "child"
        )
        experience.update(self.db, job, "active", dispatch=ref)
        receipt = acceptance.record_path(ref)
        receipt.parent.mkdir(mode=0o700)
        receipt.write_text(json.dumps(self.record))
        git("branch", "child")
        nested = self.child / "busy"
        nested.mkdir()
        verified = self.integrated()
        calls = []

        def inspect_worker(record, released=False):
            self.assertEqual(record, self.record)
            if released:
                self.assertEqual(calls, ["release"])
                acceptance.check_processes(self.child)
            return self.child, "released" if calls else "retained"

        def transport(*cmd, **kwargs):
            if cmd == ("orchestration", "worker-release", "--dispatch", ref):
                calls.append("release")
                return {}
            if cmd == ("worktree", "rm", "--worktree", "identity:C"):
                self.assertFalse(any(acceptance.changes(self.child)))
                self.child.rename(self.child.with_name("retired"))
                calls.append("rm")
                return {}
            if cmd == ("worktree", "current"):
                return {"worktree": {"childWorktreeIds": []}}
            self.fail(cmd)

        proof = dict(settled=True, state="succeeded", proof="verified", observed=["m"], metrics={})
        once = "from pathlib import Path; Path('tested').touch(exist_ok=False)"
        wait = "import sys; print('ready', flush=True); sys.stdin.readline()"
        with (
            patch("acceptance.inspect_worker", side_effect=inspect_worker),
            patch("acceptance.orca", side_effect=transport),
            patch("dispatch.evidence", return_value=proof),
        ):
            with subprocess.Popen(
                [sys.executable, "-B", "-c", wait],
                cwd=nested,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            ) as process:
                try:
                    self.assertEqual(process.stdout.readline().strip(), "ready")
                    result = dispatch.assess(
                        self.db, ref, "accepted", check=[sys.executable, "-B", "-c", once]
                    )
                    self.assertTrue(result["acceptance"]["pending"])
                    self.assertIn("остался процесс", result["acceptance"]["reason"])
                    self.assertEqual(result["record"]["status"], "accepted")
                    self.assertEqual(self.integrated(), verified)
                    self.assertEqual(calls, ["release"])
                    self.db.close()
                finally:
                    process.communicate("\n", timeout=5)
            with closing(experience.connect()) as db:
                row = acceptance.cleanup(db, ref, apply=True)["results"][0]
                self.assertTrue(row["removed"], row)
                self.assertFalse(row["branch_deleted"])
                self.assertFalse(experience.pending_cleanup(db))
            self.assertEqual(calls, ["release", "rm"])
            self.assertFalse(self.child.exists())
            self.assertFalse(receipt.exists())
            self.assertTrue(Path("tested").is_file())
            for name, item in verified.files.items():
                self.assertEqual(acceptance.snapshot(Path.cwd() / name), item)

    def test_orca_refusal_restores_exact_files(self):
        verified = self.integrated()
        # Linked worktrees have a .git file, whereas the fixture clone has a directory.
        with (
            patch("acceptance.inspect", return_value=(self.child, verified)),
            patch("acceptance.inspect_worker", return_value=(self.child, "released")),
            patch("acceptance.orca", side_effect=ValueError("busy")) as transport,
            patch.object(Path, "is_file", return_value=True),
        ):
            with self.assertRaisesRegex(ValueError, "busy"):
                acceptance.remove(self.child, self.record, verified)
            transport.assert_called_once_with(
                "worktree", "rm", "--worktree", "identity:C", timeout=None
            )
        self.assertEqual(self.integrated(), verified)


class Pending(State):
    def setUp(self):
        super().setUp()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "test"
        self.root.mkdir()
        self.id = "ctx_proof"
        self.job = experience.reserve(
            self.db, self.conf, "codex", "m", "medium", "tests", "python", "bounded", "child"
        )
        experience.update(self.db, self.job, "active", dispatch=self.id)
        self.path = self.root.parent / "owned.json"
        self.record = dict(
            dispatch=self.id,
            owner=acceptance.digest("test-session"),
            parent="parent",
            workspace="r::" + str(self.root),
            branch="refs/heads/worker",
            agent="codex",
        )
        self.path.write_text(json.dumps(self.record))
        self.v = acceptance.Integration(set(), {"file": (b"content", 0o644)}, set(), ("a", "a"))

        def stub(name, **opts):
            p = patch(name, **opts)
            self.addCleanup(p.stop)
            return p.start()

        stub("acceptance.record_path", return_value=self.path)
        self.worker = stub("acceptance.inspect_worker", return_value=(self.root, "retained"))
        self.integrated = stub("acceptance.integrated", return_value=self.v)
        self.remove = stub("acceptance.remove")
        self.orca = stub("acceptance.orca")
        stub(
            "dispatch.evidence",
            return_value=dict(
                settled=True, state="succeeded", proof="verified", observed=["m"], metrics={}
            ),
        )
        self.check = [sys.executable, "-B", "-c", "pass"]

    def approve(self, **opts):
        return dispatch.assess(self.db, self.id, "accepted", check=self.check, **opts)

    def defer(self):
        self.remove.side_effect = ValueError("still active")
        row = self.approve()
        self.assertTrue(row["acceptance"]["pending"])
        self.assertFalse(row["acceptance"]["removed"])
        self.assertEqual(row["record"]["status"], "accepted")
        self.assertFalse(experience.running(self.db))
        self.assertIn(self.id, experience.pending_cleanup(self.db))
        self.worker.return_value = (self.root, "released")
        self.remove.reset_mock(side_effect=True)
        self.orca.reset_mock()

    def test_success_releases_once_then_removes(self):
        self.assertTrue(self.approve()["acceptance"]["removed"])
        self.orca.assert_called_once_with(
            "orchestration", "worker-release", "--dispatch", self.id, timeout=None
        )
        self.remove.assert_called_once_with(self.root, self.record, self.v)
        self.assertFalse(self.path.exists())
        self.assertEqual(acceptance.cleanup(self.db, apply=True)["results"], [])

    def test_pending_preview_retry_no_double_release_or_test(self):
        self.defer()

        def cli(*args):
            opt = orchestrator.parser().parse_args(["cleanup", self.id, *args])
            return orchestrator.run(opt, self.db, self.conf, [])["results"][0]

        with patch("acceptance.subprocess.run", wraps=subprocess.run) as run:
            self.assertTrue(cli()["eligible"])
            self.remove.assert_not_called()
            self.assertTrue(cli("--apply")["removed"])
            self.assertNotIn(self.check, [c.args[0] for c in run.call_args_list])
        self.orca.assert_not_called()
        self.assertFalse(experience.pending_cleanup(self.db))

    def test_keep_does_not_register(self):
        self.assertFalse(self.approve(keep=True)["acceptance"]["pending"])
        self.assertTrue(self.path.exists())
        self.assertFalse(experience.pending_cleanup(self.db))
        self.orca.assert_not_called()
        self.remove.assert_not_called()

    def test_failed_parent_check_preserves_all(self):
        self.check[-1] = "raise SystemExit(1)"
        with self.assertRaisesRegex(ValueError, "Parent check"):
            self.approve()
        self.assertTrue(self.path.exists())
        self.orca.assert_not_called()
        self.assertFalse(experience.pending_cleanup(self.db))
        self.assertEqual(experience.lookup(self.db, self.id)["status"], "active")

    def test_rejected_and_unintegrated_are_out_of_scope(self):
        with self.assertRaisesRegex(ValueError, "отложенной"):
            acceptance.cleanup(self.db, self.id, apply=True)
        dispatch.assess(self.db, self.id, "rejected")
        self.assertEqual(acceptance.cleanup(self.db, apply=True)["results"], [])
        self.remove.assert_not_called()

    def test_review_change_during_test(self):
        self.integrated.side_effect = [self.v, self.v._replace(tips=("b", "a"))]
        with self.assertRaisesRegex(ValueError, "Changed during check"):
            self.approve()
        self.orca.assert_not_called()
        self.assertFalse(experience.pending_cleanup(self.db))

    def test_after_acceptance_changed_contents_modes_refs_and_receipts_block(self):
        self.defer()
        for value in (
            self.v._replace(tips=("b", "a")),
            self.v._replace(files={"file": (b"new", 0o644)}),
            self.v._replace(files={"file": (b"content", 0o755)}),
        ):
            self.integrated.return_value = value
            self.assertTrue(acceptance.cleanup(self.db, apply=True)["results"][0]["pending"])
        self.integrated.return_value = self.v
        self.path.write_text(json.dumps(dict(self.record, branch="other")))
        self.assertTrue(acceptance.cleanup(self.db, apply=True)["results"][0]["pending"])
        self.orca.assert_not_called()
        self.remove.assert_not_called()

    def test_wrong_owner_and_defects_cancel_eligibility(self):
        self.defer()
        with patch.dict(os.environ, {"ORCA_AGENT_SESSION_ID": "other"}):
            self.assertEqual(acceptance.cleanup(self.db, apply=True)["results"], [])
        experience.update(self.db, self.id, "defect")
        self.assertEqual(acceptance.cleanup(self.db, apply=True)["results"], [])
        self.remove.assert_not_called()

    def test_keep_cancels_only_a_specific_pending_removal(self):
        self.defer()
        with self.assertRaises(ValueError):
            acceptance.cleanup(self.db, keep=True)
        with self.assertRaises(ValueError):
            acceptance.cleanup(self.db, self.id, apply=True, keep=True)
        result = acceptance.cleanup(self.db, self.id, keep=True)
        self.assertFalse(result["results"][0]["pending"])
        self.assertEqual(acceptance.cleanup(self.db, apply=True)["results"], [])
        self.assertTrue(self.path.exists())
        self.assertEqual(experience.lookup(self.db, self.id)["status"], "accepted")
        self.orca.assert_not_called()
        self.remove.assert_not_called()

    def test_lost_removal_reply_reconciles_without_replay(self):
        self.defer()
        self.root.rmdir()
        self.orca.return_value = {"worktree": {"identity": {"key": "parent"}, "childWorktreeIds": []}}
        with patch("acceptance.git", side_effect=["", "a", "", "a"]):
            preview = acceptance.cleanup(self.db)["results"][0]
            self.assertTrue(preview["reconciled"] and preview["pending"])
            result = acceptance.cleanup(self.db, self.id, apply=True)["results"][0]
        self.assertTrue(result["removed"])
        self.assertFalse(result["pending"])
        self.assertFalse(self.path.exists())
        self.assertFalse(experience.pending_cleanup(self.db))
        self.assertTrue(all(c.args == ("worktree", "current") for c in self.orca.call_args_list))
        self.remove.assert_not_called()
