"""Only synthetic local handoffs and a disposable Git checkout."""

import fcntl
import hashlib
import json
import os
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from dispatch_core.companion import Companion

SESSION = "1bf63588-2b64-4a05-87b4-6724878ea50f"
KEY = hashlib.sha256(SESSION.encode()).hexdigest()
AT = "2026-03-20T08:30:00+00:00"


class CompanionTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(os.umask, os.umask(0o077))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name).resolve()
        self.results = self.directory / "results"
        self.results.mkdir()
        self.record = self.results / (KEY + ".json")
        self.run_file = self.results / (KEY + ".run.json")
        self.events = self.directory / "events.jsonl"
        self.checks = self.directory / "checks.jsonl"
        self.app = self.directory / "app"
        self.project = str(self.app)
        self.companion = Companion(self.directory)

    def git(self, *args):
        env = dict(PATH=os.environ["PATH"], HOME=str(self.directory), GIT_CONFIG_NOSYSTEM="1")
        return subprocess.check_output(["git", "-c", "user.name=Test", "-c",
                                        "user.email=t@example.invalid", *args],
                                       cwd=self.app, env=env, text=True).strip()

    def register(self):
        self.app.mkdir()
        self.git("init", "-qb", "main")
        (self.app / "index.html").write_text("Welcome")
        self.git("add", "index.html")
        self.git("commit", "-qm", "Start")
        self.rev = self.git("rev-parse", "HEAD")
        tree = self.git("rev-parse", "HEAD^{tree}")
        self.stamp = hashlib.sha256(tree.encode()).hexdigest()
        self.handoff = dict(session=SESSION, folder=self.project, command="must-not-appear",
                            summary="Preview search", verify="Try a query", path="/search",
                            source=dict(root=self.project, rev=self.rev, tree=tree,
                                        dirty=False, stamp=self.stamp), recipe="e" * 64)
        self.record.write_text(json.dumps(self.handoff))
        self.check = dict(rev=self.rev, tree=tree, branch="main", at=AT, worktree=self.project,
                          ok=True, partial=False, ms=50, steps=[dict(name="Lint", ok=True, ms=50)])
        self.checks.write_text(json.dumps(self.check) + "\n")

    def running(self, port=45300):
        owner = self.results / (KEY + ".process.lock")
        handle = owner.open("wb")
        self.addCleanup(handle.close)
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.run_data = dict(lock=str(owner), stamp=self.stamp, recipe=self.handoff["recipe"],
                             pid=os.getpid(), port=port, url=f"http://127.0.0.1:{port}/search")
        self.run_file.write_text(json.dumps(self.run_data))
        return handle

    def append(self, path, **row):
        with path.open("a") as out:
            out.write(json.dumps(row) + "\n")

    def detail(self):
        result = self.companion.detail(SESSION, self.project)
        raw = json.dumps(result)
        self.assertNotIn(str(self.directory), raw)
        self.assertNotIn("must-not-appear", raw)
        return result

    def test_exact_session_bounded_stage_history(self):
        self.events.write_bytes(b"x" * (2 << 20) + b"\ninvalid\n")
        for i in range(15):
            self.append(self.events, session=SESSION, event="stage", detail=f"{i}/15 Review", at=AT)
        self.append(self.events, session="other", event="stage", detail="another project")
        self.append(self.events, session=SESSION, event="agent", detail="not a stage")
        for label in (self.project, "token=ignored", "AUTH_TOKEN=ignored", "https://example.invalid", "Two\nlines", []):
            self.append(self.events, session=SESSION, event="stage", detail=label)
        result = self.companion.stages(SESSION)
        self.assertEqual(result, [dict(text=f"{i}/15 Review", at=AT) for i in range(3, 15)])

    def test_missing_corrupt_or_linked_state_never_opens_git(self):
        with patch("dispatch_core.companion.git") as git:
            self.assertFalse(self.companion.registered(SESSION))
            self.assertIsNone(self.detail())
            self.record.write_bytes(b"\xff")
            self.assertIsNone(self.detail())
            self.record.write_text(json.dumps(dict(session="other", source=dict(root=self.project))))
            self.assertIsNone(self.detail())
            self.results.rename(self.directory / "elsewhere")
            self.results.symlink_to(self.directory / "elsewhere")
            self.events.symlink_to(self.record)
            os.mkfifo(self.checks)
            self.assertFalse(self.companion.registered(SESSION))
            self.assertIsNone(self.detail())
            self.assertEqual(self.companion.stages(SESSION), [])
            git.assert_not_called()

    def test_session_binding_and_latest_full_check_are_independent(self):
        self.register()
        self.assertTrue(self.companion.registered(SESSION))
        self.append(self.checks, **dict(self.check, ok=False, partial=True))
        self.append(self.checks, **dict(self.check, ok=False, worktree=str(self.directory)))
        row = self.companion.detail(SESSION, str(self.directory))
        self.assertEqual((row["kind"], row["rev"], row["branch"]), ("companion", self.rev, "main"))
        self.assertEqual((row["check"]["state"], row["preview"]["state"]), ("pass", "off"))
        self.assertEqual(row["check"]["steps"], self.check["steps"])
        self.append(self.checks, **dict(self.check, ok=False, steps=[]))
        self.assertEqual(self.detail()["check"]["state"], "fail")
        steps = self.check["steps"] * 40 + [dict(name="Integration", ok=False)]
        self.append(self.checks, **dict(self.check, steps=steps))
        self.assertEqual(self.detail()["check"]["state"], "fail")
        for mismatch in ({"tree": "a" * 40}, {"rev": "b" * 40}, {"dirty": 1},
                         {"branch": "other"}, {"sourceChanged": True}):
            self.append(self.checks, **dict(self.check, **mismatch))
            self.assertEqual(self.detail()["check"]["state"], "stale")
        row = self.companion.detail("unrelated", self.project)
        self.assertEqual((row["kind"], row["preview"]["state"]), ("checks", "unavailable"))
        self.assertEqual(row["summary"], "")
        self.assertIsNone(self.companion.detail("unrelated", str(self.directory / "another")))

    def test_large_or_unreadable_latest_check_never_restores_a_pass(self):
        self.register()
        original = self.checks.read_bytes()
        steps = self.check["steps"] * 500 + [dict(name="Integration", ok=False)]
        failed = dict(self.check, ok=False, steps=steps)
        self.assertGreater(len(json.dumps(failed)), 16384)
        self.append(self.checks, **failed)
        self.assertEqual(self.detail()["check"]["state"], "fail")
        for damaged in (b'{"ok":false,', b'\xff\n', b'{}\n', b"x" * (1 << 20)):
            self.checks.write_bytes(original + damaged)
            self.assertEqual(self.detail()["check"]["state"], "missing")
        self.append(self.checks, **failed)
        self.assertEqual(self.detail()["check"]["state"], "missing")
        self.checks.write_bytes(b"x" * (1 << 20) + b"\n" + original)
        self.assertEqual(self.detail()["check"]["state"], "pass")

    def test_token_binds_source_commit_and_launch_recipe(self):
        self.register()
        self.running()
        token = self.detail()["token"]
        self.assertRegex(token, "^[a-f0-9]{64}$")
        with patch("dispatch_core.companion.previews._response", return_value=200):
            self.assertEqual(self.companion.confirm(SESSION, self.project)["token"], token)
        for name in ("stamp", "rev", "recipe"):
            record = json.loads(self.record.read_text())
            target = record if name == "recipe" else record["source"]
            target[name] = "1" * len(target[name])
            self.record.write_text(json.dumps(record))
            self.assertNotEqual(self.detail()["token"], token)
            self.record.write_text(json.dumps(self.handoff))
        self.assertIsNone(self.companion.detail("unrelated", self.project)["token"])

    def test_filter_private_metadata(self):
        self.register()
        self.handoff.update(summary="See " + self.project, verify="https://example.invalid")
        self.record.write_text(json.dumps(self.handoff))
        self.append(self.checks, **dict(self.check, steps=[dict(name=self.project, ok=True, ms=8)]))
        result = self.detail()
        self.assertEqual(result["summary"], "")
        self.assertEqual(result["verify"], "")
        self.assertEqual(result["check"]["steps"][0]["name"], "Step 1")

    def test_running_check_supersedes_a_pass_and_losing_its_lock_interrupts_it(self):
        self.register()
        directory = self.directory / "project-checks"
        directory.mkdir()
        key = hashlib.sha256(self.project.encode()).hexdigest()
        task = dict(state="running", started=1800000000.0, source=self.handoff["source"])
        (directory / (key + ".json")).write_text(json.dumps(task))
        with (directory / (key + ".lock")).open("wb") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.detail()["check"]["state"], "running")
        self.assertEqual(self.detail()["check"]["state"], "interrupted")
        self.append(self.checks, **dict(self.check, at="2028-01-01T10:00:00Z"))
        self.assertEqual(self.detail()["check"]["state"], "pass")

    def test_old_source_cannot_confirm_or_retain_a_pass(self):
        self.register()
        self.running()
        self.assertEqual(self.detail()["preview"]["state"], "ready")
        (self.app / "index.html").write_text("Changed")
        with patch("dispatch_core.companion.previews._response") as probe:
            row = self.companion.confirm(SESSION, self.project)
            self.assertTrue(row["stale"])
            self.assertEqual(row["check"]["state"], "stale")
            self.assertIsNone(row["preview"]["url"])
            probe.assert_not_called()
        self.git("commit", "-qam", "Update")
        self.assertTrue(self.detail()["stale"])
        self.app.rename(self.directory / "moved")
        self.assertTrue(self.detail()["gone"])

    def test_require_the_original_run_and_owner_lock(self):
        self.register()
        handle = self.running()
        with patch("dispatch_core.companion.previews._response") as probe:
            for field, value in [("stamp", "a" * 64), ("recipe", "b" * 64), ("pid", -1),
                                 ("url", "http://localhost:45300/search"), ("port", True),
                                 ("url", "http://127.0.0.1:45300/other"), ("lock", self.project)]:
                self.run_file.write_text(json.dumps(dict(self.run_data, **{field: value})))
                self.assertIsNone(self.companion.confirm(SESSION, self.project)["preview"]["url"])
            self.run_file.write_text(json.dumps(self.run_data))
            handle.close()
            self.assertEqual(self.detail()["preview"]["state"], "off")
            probe.assert_not_called()

    def test_external_filters_and_submodules_do_not_get_a_clean_verdict(self):
        self.register()
        (self.app / ".gitmodules").write_text("")
        self.assertTrue(self.detail()["stale"])
        (self.app / ".gitmodules").rename(self.directory / "ignored")
        self.git("config", "filter.test.required", "true")
        self.assertEqual(self.detail()["check"]["state"], "stale")

    def test_confirm_rechecks_after_http_and_rejects_redirects(self):
        self.register()
        page = self.app / "index.html"

        class Preview(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.server.change:
                    page.write_text("changed during probe")
                self.send_response(self.server.code if self.path == "/search" else 404)
                self.send_header("Location", "/search")
                self.end_headers()

        with HTTPServer(("127.0.0.1", 0), Preview) as web:
            web.change = False
            web.code = 302
            thread = threading.Thread(target=web.serve_forever, args=(0.05,), daemon=True)
            thread.start()
            try:
                self.running(web.server_port)
                self.assertIsNone(self.companion.confirm(SESSION, self.project)["preview"]["url"])
                web.code = 200
                self.assertEqual(self.companion.confirm(SESSION, self.project)["preview"]["url"],
                                 self.run_data["url"])
                web.change = True
                self.assertIsNone(self.companion.confirm(SESSION, self.project)["preview"]["url"])
            finally:
                web.shutdown()
                thread.join(2)
