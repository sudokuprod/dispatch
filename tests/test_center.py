"""The development center joins only connected local checkouts."""

import json
import os
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

from dispatch_core.center import Center
from dispatch_core.diagnostics import diagnose
from tests.test_live import CLI, LiveCase


class CenterTest(LiveCase):
    def checkout(self):
        repo = self.root / "sample-app"
        repo.mkdir()
        (repo / "index.html").write_text("First")
        (repo / "check.py").write_text("print('  Tests  13 passed (13)')\n")
        for args in (["init", "-qb", "main"], ["add", "."],
                     ["-c", "user.name=Test", "-c", "user.email=t@example.invalid",
                      "commit", "-qm", "Initial"]):
            subprocess.run(["git", *args], cwd=repo, env=self.env, check=True, timeout=15)
        subprocess.run([*CLI, "connect", repo, "--yes"], cwd=self.root, env=self.env, check=True,
                       capture_output=True, timeout=20)
        return repo

    def test_scoped_reports_and_aggregate_counts(self):
        repo = self.checkout()
        self.initialize()
        key, _ = self.thread()
        with self.dashboard():
            index = json.loads(self.get())
            project, = index["projects"]
            row = next(s for s in index["sessions"] if s["id"] == key)
            self.assertEqual(row["projectId"], project["id"])
            path = "/api/projects/" + project["id"]
            detail = json.loads(self.get(path))["result"]
            self.assertEqual(detail["check"]["passed"], 13)
            self.assertEqual(detail["check"]["failed"], 0)
            for report in (path + "/insights", path + "/radar", "/api/resources"):
                self.get(report, 403, **{"X-Dispatch": None})
                self.get(report, 403, Origin="http://example.invalid")
                self.get(report, 403, **{"Sec-Fetch-Site":"cross-site"})
            facts = json.loads(self.get(path + "/insights"))
            self.assertEqual(facts["git"]["branch"], "main")
            self.assertFalse(facts["git"]["dirty"])
            self.assertEqual(facts["history"][0]["passed"], 13)
            self.assertEqual(facts["commands"]["check"], detail["checkLabel"])
            self.assertEqual(json.loads(self.get(path + "/radar"))["total"], 0)
            self.assertIn("python", json.loads(self.get("/api/resources")))
            self.get("/api/projects/" + key + "/insights", 404)
            repo.rename(self.root / "moved")
            for suffix in ("/insights", "/radar"):
                self.get(path + suffix, 404)

    def test_equal_folder_names_do_not_share_checkout_activity(self):
        repo = self.checkout()
        other = self.root / "archive" / repo.name
        other.mkdir(parents=True)
        self.initialize()
        here, _ = self.thread()
        elsewhere, _ = self.thread()
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE threads SET cwd=? WHERE id=?", (str(other), elsewhere))
        with self.dashboard():
            index = json.loads(self.get())
            project, = index["projects"]
            sessions = {s["id"]: s for s in index["sessions"]}
            self.assertEqual(sessions[here]["project"], sessions[elsewhere]["project"])
            self.assertEqual(sessions[here]["projectId"], project["id"])
            self.assertIsNone(sessions[elsewhere].get("projectId"))
            self.assertEqual(project["sessionId"], here)

    def test_completed_check_invalidates_cached_git_snapshot(self):
        service = Mock()
        project = dict(id="test", root="/sample", connected=42)
        service.registry.list.return_value = [project]
        service.registry.match.return_value = project
        center = Center(service)
        first = {"history": []}
        new = {"history": [{"state": "pass"}]}
        with patch("dispatch_core.insights.inspect_project", side_effect=[first, new]) as inspect, \
                patch("dispatch_core.center.time.monotonic", return_value=123.0):
            service.results.project_history.return_value = first["history"]
            self.assertEqual(center.read("test", "insights"), first)
            self.assertEqual(center.read("test", "insights"), first)
            service.results.project_history.return_value = new["history"]
            self.assertEqual(center.read("test", "insights"), new)
            self.assertEqual(inspect.call_count, 2)

    def test_success_reports_only_bounded_test_counts(self):
        for line, expected in ((b"Tests  7 passed (7)", 7), (b"Tests: 2 passed, 2 total", 2),
                               (b"Ran 11 tests in 0.162s\n\nOK", 11), (b"5 passed in 1.1s", 5),
                               (b"Tests  1 passed (3)", None), (b" \x1b[32mTests  9 passed\x1b[0m (9)", 9),
                               (b"Tests 9999999 passed (9999999)", None), (b"x" * 32769, None),
                               (b"Tests 3 passed (3)\nTests  1 failed (1)", None)):
            def finish(argv, root, env, sink):
                os.write(sink.fileno(), line)
                return 0
            counts = {}
            self.assertIsNone(diagnose(["test"], Path.cwd(), {}, finish, counts=counts))
            self.assertEqual(counts, {} if expected is None else {"passed": expected, "failed": 0})
