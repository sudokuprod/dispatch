"""Integration tests for check evidence and independent CLI writers."""

import json
import os
from unittest.mock import patch
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dispatch_core.source import git
from dispatch_core.workspace import Workspace, recipe


CLI = Path(__file__).resolve().parents[1] / "dispatch.py"
PREVIEW = "serve --port {port}"
# Coordination files live outside the repository so the test can change the
# outcome of a full check without changing the source being checked.
CHECK = """
import time
from pathlib import Path

base = Path(__file__).parent
if not Path('app.txt').is_file():
    raise SystemExit(3)
if (base / 'pause').exists():
    (base / 'started').touch()
    deadline = time.monotonic() + 10
    while not (base / 'resume').exists():
        if time.monotonic() > deadline:
            raise SystemExit(4)
        time.sleep(0.01)
if (base / 'fail').exists():
    raise SystemExit(1)
"""


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="dispatch-workspace-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.repo = self.base / "original project"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        (self.repo / "app.txt").write_text("initial")
        git(self.repo, "add", "app.txt")
        git(self.repo, "-c", "user.name=Test", "-c", "user.email=t@example.invalid",
            "commit", "-qm", "Initial")
        script = self.base / "full check.py"
        script.write_text(CHECK)
        self.check = shlex.join([sys.executable, "-I", "-S", str(script)])
        self.ws = Workspace(self.base / "private state")

    def initialize(self):
        self.ws.create(self.repo, recipe(PREVIEW, self.check, "/"))
        return self.ws.add("one", "First change")

    def row(self, key="one"):
        return self.ws.describe(self.ws.read(), key)

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(CLI), "--state", str(self.ws.path), *args],
            cwd=self.base, capture_output=True, text=True, timeout=15,
        )

    def test_init_rejects_non_root_unborn_repo_and_nested_state(self):
        subdir = self.repo / "subdir"
        subdir.mkdir()
        unborn = self.base / "unborn"
        unborn.mkdir()
        git(unborn, "init", "-q", "-b", "main")
        for path in (self.base, subdir, unborn):
            with self.subTest(path=path):
                result = self.cli("init", str(path), "--check", self.check, "--preview", PREVIEW)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.ws.path.exists())
        nested = Workspace(self.repo / "state")
        with self.assertRaises(ValueError):
            nested.create(self.repo, recipe(PREVIEW, self.check, "/"))
        self.assertFalse(nested.path.exists())

    def test_check_ignores_callers_repository_override(self):
        full = shlex.join([sys.executable, "-c",
                           "import subprocess; from pathlib import Path; "
                           "root = subprocess.check_output(['git', 'rev-parse', '--show-toplevel']); "
                           "raise SystemExit(Path(root.decode().strip()) != Path.cwd())"])
        self.ws.create(self.repo, recipe(PREVIEW, full, "/"))
        self.ws.add("one", "First change")
        with patch.dict(os.environ, GIT_DIR=str(self.repo / ".git"), GIT_WORK_TREE=str(self.repo)):
            self.assertEqual(self.ws.check("one"), "pass")

    def test_interrupted_or_modified_demo_never_trusted_on_restart(self):
        from dispatch_core.demo import prepare
        prepare(self.ws)
        with self.ws.update() as data:
            data.pop("complete")
        with self.assertRaises(ValueError):
            prepare(self.ws)
        with self.ws.update() as data:
            data["complete"] = True
            data["commands"]["check"] = ["false"]
        with self.assertRaises(ValueError):
            prepare(self.ws)

    def test_setup_validates_recipe_and_task_ids_before_mutation(self):
        for route in ("https://example.invalid", "//example.invalid", "/\\host", "/a\nb", "/#x"):
            with self.subTest(route=route), self.assertRaises(ValueError):
                recipe(PREVIEW, self.check, route)
        for command, check in (("serve", self.check), (PREVIEW, "")):
            with self.assertRaises(ValueError):
                recipe(command, check, "/")
        self.initialize()
        before = self.ws.read()
        for key in ("../escape", "-invalid", "one", "", "a" * 49):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.ws.add(key, "Duplicate or invalid task")
        self.assertEqual(self.ws.read(), before)

    def test_foreign_pass_on_identical_commit_and_files_is_stale(self):
        self.initialize()
        self.ws.add("two", "Second change")
        self.assertEqual(self.ws.check("one"), "pass")
        with self.ws.update() as data:
            first, second = data["tasks"]["one"], data["tasks"]["two"]
            for field in ("rev", "tree", "stamp"):
                self.assertEqual(first["version"][field], second["version"][field])
            second["check"] = first["check"]
        self.assertEqual(self.row("two")["check"]["state"], "stale")
        self.assertEqual(self.row("one")["check"]["state"], "pass")

    def test_latest_full_run_wins_and_reports_never_certify_code(self):
        self.initialize()
        self.ws.report("one", "ready", "Checks passed", "Test agent")
        self.assertEqual(self.row()["check"]["state"], "missing")
        self.assertEqual(self.ws.check("one"), "pass")
        passed = self.row()["check"]
        (self.base / "fail").touch()
        self.assertEqual(self.ws.check("one"), "fail")
        self.ws.report("one", "ready", "Checks passed", "Other agent")
        row = self.row()
        self.assertEqual(row["status"], "ready")
        self.assertEqual(row["source"], "cli")
        self.assertEqual(row["check"]["state"], "fail")
        self.assertEqual(row["check"]["stamp"], passed["stamp"])

    def test_edit_during_check_cannot_pass_and_handoff_survives(self):
        root = self.initialize()
        (root / "app.txt").write_text("edited before check")
        (self.base / "pause").touch()
        with ThreadPoolExecutor(max_workers=1) as pool:
            run = pool.submit(self.ws.check, "one")
            try:
                deadline = time.monotonic() + 8
                while not (self.base / "started").exists():
                    self.assertLess(time.monotonic(), deadline, "Check never started")
                    time.sleep(0.01)
                self.assertEqual(self.row()["check"]["state"], "running")
                with self.assertRaises(ValueError):
                    self.ws.check("one")
                (root / "app.txt").write_text("updated")
                self.ws.report("one", "waiting", "Please review", "Test agent")
            finally:
                (self.base / "resume").touch()
            self.assertEqual(run.result(timeout=10), "stale")
        row = self.row()
        self.assertEqual(row["check"]["state"], "stale")
        self.assertTrue(row["stale"])
        self.assertEqual(row["status"], "waiting")

    def test_dirty_check_is_bound_to_exact_uncommitted_bytes(self):
        root = self.initialize()
        (root / "app.txt").write_text("updated")
        self.assertEqual(self.ws.check("one"), "pass")
        checked = self.row()
        self.assertTrue(checked["dirty"])
        self.assertEqual(checked["check"]["state"], "pass")
        (root / "app.txt").write_text("changed")
        row = self.row()
        self.assertEqual(row["rev"], checked["rev"])
        self.assertEqual(row["check"]["state"], "stale")
        self.assertTrue(row["stale"])

    def test_deleted_and_recreated_tree_do_not_reuse_a_pass(self):
        root = self.initialize()
        self.assertEqual(self.ws.check("one"), "pass")
        git(self.repo, "worktree", "remove", str(root))
        missing = self.row()
        self.assertTrue(missing["gone"])
        self.assertEqual(missing["check"]["state"], "stale")
        git(self.repo, "worktree", "add", "-q", str(root), "dispatch/one")
        self.assertEqual(self.row()["check"]["state"], "stale")
        with self.assertRaises(ValueError):
            self.ws.check("one")

    def test_orphaned_running_record_is_interrupted(self):
        self.initialize()
        self.assertEqual(self.ws.check("one"), "pass")
        with self.ws.update() as data:
            data["tasks"]["one"]["check"]["state"] = "running"
        self.assertEqual(self.row()["check"]["state"], "interrupted")

    def test_parallel_cli_reports_do_not_lose_each_others_updates(self):
        init = self.cli("init", str(self.repo), "--check", self.check, "--preview", PREVIEW)
        self.assertEqual(init.returncode, 0, init.stderr)
        keys = ["first", "second", "third", "fourth"]
        for key in keys:
            self.ws.add(key, key.title())

        def report(key):
            return self.cli("report", key, "--agent", "agent-" + key, "--status", "waiting",
                            "--note", "Review " + key)

        with ThreadPoolExecutor(max_workers=len(keys)) as pool:
            for result in pool.map(report, keys):
                self.assertEqual(result.returncode, 0, result.stderr)
        status = self.cli("status")
        self.assertEqual(status.returncode, 0, status.stderr)
        rows = json.loads(status.stdout)["tasks"]
        self.assertCountEqual([row["id"] for row in rows], keys)
        for row in rows:
            self.assertEqual(row["agent"], "agent-" + row["id"])
            self.assertEqual(row["note"], "Review " + row["id"])
            self.assertEqual(row["status"], "waiting")
            self.assertEqual(row["check"]["state"], "missing")
