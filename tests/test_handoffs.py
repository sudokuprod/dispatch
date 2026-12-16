"""Explicit session results, using disposable Git worktrees and loopback servers."""

import json
import os
import shlex
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from dispatch_core.handoffs import Handoffs
from dispatch_core.previews import Previews
from dispatch_core.source import add_worktree, git
from dispatch_core.workspace import recipe

PYTHON = [sys.executable, "-I", "-S"]
SERVE = [*PYTHON, "-m", "http.server", "{port}", "--bind", "127.0.0.1"]
CHECK = """
import os, sys, time
from pathlib import Path
assert Path("index.html").is_file()
assert "GIT_DIR" not in os.environ
home = Path(sys.argv[1])
print("private-output")
if (home / "pause").exists():
    (home / "checking").touch()
    deadline = time.monotonic() + 10
    while not (home / "resume").exists():
        assert time.monotonic() < deadline
        time.sleep(0.01)
if (home / "fail").exists():
    raise SystemExit(4)
"""


class HandoffsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="dispatch-results-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.session = str(uuid.uuid4())
        self.store = self.base / "state"
        self.pool = Previews()
        self.addCleanup(self.pool.close)
        self.reader = Handoffs(self.store, self.pool)
        self.cli = Handoffs(self.store, None)

    def checkout(self):
        self.repo = self.base / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        (self.repo / "index.html").write_text("first")
        git(self.repo, "add", "index.html")
        git(self.repo, "-c", "user.name=Test", "-c", "user.email=t@example.invalid",
            "commit", "-qm", "Initial")
        self.root = self.base / "test checkout"
        add_worktree(self.repo, self.root, "task/results")
        self.page = self.root / "index.html"
        self.commands = recipe(shlex.join(SERVE), shlex.join([*PYTHON, "-c", CHECK, str(self.base)]),
                               "/index.html")

    def publish(self):
        return self.cli.publish(self.session, self.root, self.commands, "Station history", "Check the labels")

    def detail(self):
        return self.reader.detail(self.session)

    def test_read_retries_an_inode_retired_by_atomic_publication(self):
        self.checkout()
        self.publish()
        path = self.store / (self.session + ".json")
        replacement = self.store / "new.json"
        data = json.loads(path.read_bytes())
        data["summary"] = "Updated check"
        replacement.write_text(json.dumps(data))
        replacement.chmod(0o600)
        inode = path.stat().st_ino
        original = os.fstat

        def swap(fd):
            if original(fd).st_ino == inode and replacement.exists():
                replacement.replace(path)
            return original(fd)

        with patch("os.fstat", swap):
            self.assertEqual(self.detail()["summary"], "Updated check")

    def action(self, action):
        return self.reader.action(self.session, action)

    def ready(self):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            view = self.detail()["preview"]
            if view["state"] == "ready":
                return view
            self.assertEqual(view["state"], "starting")
            time.sleep(0.025)
        self.fail("Preview did not become ready")

    def test_reads_create_no_state_and_only_the_cli_can_record_stages(self):
        self.assertFalse(self.reader.registered(self.session))
        self.assertIsNone(self.detail())
        self.assertEqual(self.reader.stages(self.session), [])
        with self.assertRaises(ValueError):
            self.action("start")
        self.assertFalse(self.store.exists())
        for step in range(14):
            self.cli.stage(self.session, f"Step {step}/14")
        stages = self.reader.stages(self.session)
        self.assertEqual([s["text"] for s in stages], [f"Step {n}/14" for n in range(2, 14)])
        self.assertTrue(all(set(s) == {"text", "at"} and s["at"].endswith("+00:00") for s in stages))
        self.assertEqual(self.reader.stages(str(uuid.uuid4())), [])
        self.assertFalse(self.reader.registered(self.session))
        self.assertEqual(stat.S_IMODE(self.store.stat().st_mode), 0o700)
        self.assertTrue(all(p.stat().st_mode & 0o077 == 0 for p in self.store.iterdir()))

    def test_invalid_ids_nonpublic_metadata_and_links_are_rejected(self):
        for session in ("../path", "", self.session.replace("-", "")):
            with self.assertRaises(ValueError):
                self.cli.stage(session, "Running")
        for text in ("", "x" * 241, "first\nsecond", "at /private/test", "path=~/work",
                     "url=https://example.invalid", "token=example", "a\u202eb"):
            with self.assertRaises(ValueError):
                self.cli.stage(self.session, text)
        self.assertFalse(self.store.exists())
        self.store.mkdir(mode=0o700)
        self.store.chmod(0o755)
        with self.assertRaises(ValueError):
            self.cli.stage(self.session, "Test")
        self.store.chmod(0o700)
        linked = self.base / "linked"
        linked.symlink_to(self.store, target_is_directory=True)
        with self.assertRaises(ValueError):
            Handoffs(linked, None).stage(self.session, "Test")
        with self.assertRaises(ValueError):
            Handoffs(linked / "child", None).stage(self.session, "Test")
        self.assertFalse((self.store / "child").exists())
        original = self.base / "other"
        original.write_text("unchanged")
        for suffix in (".json", ".stages.json"):
            (self.store / (self.session + suffix)).symlink_to(original)
        with self.assertRaises(ValueError):
            self.detail()
        with self.assertRaises(ValueError):
            self.cli.stage(self.session, "Test")
        self.assertEqual(original.read_text(), "unchanged")

    def test_result_binding_and_private_commands(self):
        self.checkout()
        with self.assertRaises(ValueError):
            Handoffs(self.root / ".state", None).publish(self.session, self.root, self.commands, "Result")
        self.assertFalse((self.root / ".state").exists())
        with patch.dict(os.environ, GIT_DIR=str(self.base / "other")):
            self.assertEqual(self.publish(), "pass")
        self.assertTrue(self.reader.registered(self.session))
        view = self.detail()
        self.assertEqual(view["branch"], "task/results")
        self.assertEqual(view["rev"], git(self.root, "rev-parse", "HEAD"))
        self.assertEqual(view["check"]["state"], "pass")
        self.assertIsInstance(view["check"]["ms"], int)
        self.assertEqual(view["preview"]["state"], "off")
        self.assertNotIn(str(self.base), json.dumps(view))
        self.assertNotIn("http.server", json.dumps(view))
        self.assertNotIn("private-output", (self.store / (self.session + ".json")).read_text())
        other = str(uuid.uuid4())
        (self.store / (other + ".json")).write_bytes((self.store / (self.session + ".json")).read_bytes())
        (self.store / (other + ".json")).chmod(0o600)
        with self.assertRaises(ValueError):
            self.reader.action(other, "start")
        (self.base / "fail").touch()
        self.assertEqual(self.publish(), "fail")
        self.assertEqual(self.detail()["check"]["state"], "fail")
        git(self.repo, "worktree", "move", str(self.root), str(self.base / "away"))
        self.assertTrue(self.detail()["gone"])
        self.assertEqual(self.detail()["check"]["state"], "stale")
        git(self.base / "away", "branch", "-m", "task/renamed")
        add_worktree(self.repo, self.root, "task/results")
        self.assertTrue(self.detail()["stale"])
        with self.assertRaises(ValueError):
            self.action("start")

    def test_concurrent_publication_and_source_change_during_check(self):
        self.checkout()
        (self.base / "pause").touch()
        steps = [("Preview lifecycle", [*PYTHON, "-c", "pass"]),
                 ("Integration tests", self.commands["check"])]
        with ThreadPoolExecutor(1) as pool:
            result = pool.submit(self.cli.publish, self.session, self.root,
                                 self.commands, "Station history", steps=steps)
            try:
                deadline = time.monotonic() + 8
                while not (self.base / "checking").exists():
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.01)
                check = self.detail()["check"]
                self.assertEqual(check["state"], "running")
                self.assertEqual([s["name"] for s in check["steps"]], ["Preview lifecycle"])
                with self.assertRaises(ValueError):
                    self.publish()
                with self.assertRaises(ValueError):
                    self.action("start")
                self.assertEqual(self.action("stop")["check"]["state"], "running")
                self.cli.stage(self.session, "Reviewing results")
                self.page.write_text("changed")
            finally:
                (self.base / "resume").touch()
            self.assertEqual(result.result(timeout=10), "stale")
        self.page.write_text("first")
        self.assertEqual(self.detail()["check"]["state"], "stale")
        self.assertEqual(self.detail()["check"]["steps"], [])
        self.assertEqual(self.reader.stages(self.session)[0]["text"], "Reviewing results")

    def test_named_checks_run_in_order_stop_on_failure_and_hide_stale_evidence(self):
        self.checkout()
        marker = self.base / "skipped"
        checks = [("Preview lifecycle", [*PYTHON, "-c", "print('private-output')"]),
                  ("Integration tests", [*PYTHON, "-c", "raise SystemExit(2)"]),
                  ("Skipped", [*PYTHON, "-c", "import pathlib,sys; pathlib.Path(sys.argv[1]).touch()", str(marker)])]

        def publish(steps):
            return self.cli.publish(self.session, self.root, self.commands, "Results", steps=steps)

        for invalid in ([], checks * 5, [checks[-1], ("", ["true"])], [("Build", [])],
                        [("Test /private/app", ["true"])], [("Build", ["bad\x00command"])]):
            with self.assertRaises(ValueError):
                publish(invalid)
        self.assertFalse(self.reader.registered(self.session))
        self.assertFalse(marker.exists())
        self.assertEqual(publish(checks), "fail")
        self.assertFalse(marker.exists())
        result = self.detail()["check"]
        self.assertEqual(result["state"], "fail")
        self.assertEqual([(s["name"], s["ok"]) for s in result["steps"]],
                         [("Preview lifecycle", True), ("Integration tests", False)])
        self.assertTrue(all(type(s["ms"]) is int and s["ms"] >= 0 for s in result["steps"]))
        saved = (self.store / (self.session + ".json")).read_text()
        self.assertNotIn("private-output", saved)
        self.assertNotIn("raise SystemExit", saved)
        self.commands["check"] = ["no-such-executable"]
        self.assertEqual(publish(checks[:1]), "pass")
        self.assertEqual(len(self.detail()["check"]["steps"]), 1)
        self.page.write_text("edit")
        self.assertEqual(self.detail()["check"]["steps"], [])

    def test_lost_check_lock_means_interrupted(self):
        self.checkout()
        run = subprocess.run

        def interrupt(argv, *args, **kwargs):
            if argv == self.commands["check"]:
                raise KeyboardInterrupt
            return run(argv, *args, **kwargs)

        with patch("dispatch_core.handoffs.subprocess.run", side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.publish()
        self.assertEqual(self.detail()["check"]["state"], "interrupted")
        with self.assertRaises(ValueError):
            self.action("start")
        self.assertEqual(self.publish(), "pass")

    def test_preview_ownership_repeated_start_stale_source_and_changed_recipe(self):
        self.checkout()
        self.assertEqual(self.publish(), "pass")
        # A board can legitimately use the same UUID as its own task ID.
        other = self.pool.start(self.session, self.repo, SERVE, "/", "board")
        token = self.detail()["token"]
        self.assertRegex(token, r"^[0-9a-f]{64}$")
        a = self.reader.action(self.session, "start", expected=token)["preview"]
        b = self.action("start")["preview"]
        ready = self.ready()
        self.assertEqual(a["port"], b["port"])
        self.assertEqual(a["port"], ready["port"])
        self.assertNotEqual(a["port"], other["port"])
        self.assertEqual(self.action("open")["preview"]["url"],
                         f"http://127.0.0.1:{a['port']}/index.html")
        self.commands["route"] = "/"
        self.assertEqual(self.publish(), "pass")
        latest = self.detail()["token"]
        self.assertNotEqual(token, latest)
        with self.assertRaises(ValueError):
            self.reader.action(self.session, "start", token)
        self.assertEqual(self.detail()["preview"]["port"], a["port"])
        self.assertEqual(self.detail()["preview"]["state"], "outdated")
        self.assertIsNone(self.detail()["preview"]["url"])
        with self.assertRaises(ValueError):
            self.action("open")
        self.reader.action(self.session, "start", latest)
        self.ready()
        with self.assertRaises(ValueError):
            self.reader.action(self.session, "open", token)
        self.assertEqual(self.reader.action(self.session, "open", latest)["token"], latest)
        confirm = self.pool.confirm

        def edit(*args):
            confirm(*args)
            self.page.write_text("changed during open")

        with patch.object(self.pool, "confirm", side_effect=edit):
            with self.assertRaises(ValueError):
                self.action("open")
        self.assertEqual(self.detail()["check"]["state"], "stale")
        self.assertIsNone(self.detail()["preview"]["url"])
        with self.assertRaises(ValueError):
            self.action("start")
        self.assertEqual(self.action("stop")["preview"]["state"], "off")
        self.pool.confirm(self.session, "board")
