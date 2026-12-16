"""Black-box checks for live discovery. All Codex data is synthetic."""

import http.client
import json
import os
import re
import selectors
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.parse import urlsplit


CLI = [sys.executable, "-BS", str(Path(__file__).resolve().parents[1] / "dispatch.py")]
PRIVATE = "private-test-payload"
SCHEMA = """
CREATE TABLE threads (
    id TEXT PRIMARY KEY, cwd TEXT, name TEXT, title TEXT, updated_at INTEGER,
    source TEXT, git_branch TEXT, archived INTEGER, thread_source TEXT,
    rollout_path TEXT, first_user_message TEXT
)
"""


class LiveCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="dispatch-live-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "home"
        self.home.mkdir()
        self.codex = self.root / "custom codex"
        self.env = {"HOME": str(self.home), "CODEX_HOME": str(self.codex),
                    "PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1"}

    @property
    def database(self):
        return self.codex / "state_5.sqlite"

    def initialize(self):
        (self.codex / "sessions").mkdir(parents=True)
        with closing(sqlite3.connect(self.database)) as db:
            db.execute(SCHEMA)

    def thread(self, name="Review search", source="user", archived=0, title=None):
        key = str(uuid.uuid4())
        path = self.codex / "sessions" / ("rollout-" + key + ".jsonl")
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("INSERT INTO threads VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
                key, str(self.root / "sample-app"), name, title or name, int(time.time()),
                "cli", "task/search", archived, source, str(path), PRIVATE,
            ))
        self.append(path, "task_started")
        return key, path

    @staticmethod
    def append(path, kind):
        event = {"type": "event_msg", "payload": {
            "type": kind, "last_agent_message": PRIVATE, "details": {"text": PRIVATE},
        }}
        with path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(event) + "\n")

    @contextmanager
    def dashboard(self, *args, cli=CLI, stub_browser=False):
        # Temporary dashboards disappear at test exit. Never send a user's
        # browser to one, even if a new test forgets to pass --no-open.
        if stub_browser:
            self.assertIsNot(cli, CLI)
        elif "--no-open" not in args:
            args = ("--no-open", *args)
        process = subprocess.Popen([*cli, *args], env=self.env, cwd=self.root, text=True,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                self.assertTrue(selector.select(15), "Dashboard did not start")
                self.origin = process.stdout.readline().strip()
            self.assertRegex(self.origin, r"^http://127\.0\.0\.1:[0-9]+$")
            yield
        finally:
            process.terminate()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
                raise
            finally:
                process.stdout.close()

    def get(self, path="/api/sessions", expected=200, **headers):
        request = {"X-Dispatch": "1", **headers}
        with closing(http.client.HTTPConnection("127.0.0.1", urlsplit(self.origin).port, timeout=5)) as client:
            client.request("GET", path, headers={k: v for k, v in request.items() if v is not None})
            with client.getresponse() as response:
                self.assertEqual(response.status, expected)
                body = response.read().decode()
                self.assertNotIn(PRIVATE, body)
                self.assertNotIn(str(self.root), body)
                if path == "/api/sessions" and expected == 200:
                    self.assertIn("no-store", response.getheader("Cache-Control", ""))
                return body

    def sessions(self, state="connected"):
        data = json.loads(self.get())
        self.assertEqual((data["source"], data["state"]), ("codex", state))
        for row in data["sessions"]:
            self.assertFalse(any(isinstance(value, (dict, list)) for value in row.values()))
        return {row["id"]: row for row in data["sessions"]}


class LiveTest(LiveCase):
    def test_auto_discovery_and_updates_without_git_or_workspace(self):
        self.initialize()
        first, log = self.thread()
        self.thread(PRIVATE, archived=1)
        self.thread(PRIVATE, source="guardian_review")
        self.thread(PRIVATE, source="subagent")
        self.env["PATH"] = str(self.root / "no-executables")
        with self.dashboard("--no-open"):
            self.assertIn("Codex", self.get("/"))
            self.get("/api/board", expected=404)
            rows = self.sessions()
            self.assertEqual(set(rows), {first})
            row = rows[first]
            self.assertEqual((row["title"], row["project"], row["branch"], row["status"]),
                             ("Review search", "sample-app", "task/search", "working"))
            self.assertIn("action", row)
            self.assertIn("updated", row)

            self.append(log, "task_complete")
            second, _ = self.thread("Check sorting")
            original = self.database.read_bytes()
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline:
                rows = self.sessions()
                if second in rows and rows.get(first, {}).get("status") == "done":
                    break
                time.sleep(0.1)
            self.assertEqual(set(rows), {first, second})
            self.assertEqual(rows[first]["status"], "done")
            self.assertEqual(rows[second]["status"], "working")
        self.assertEqual(self.database.read_bytes(), original)
        self.assertFalse((self.root / ".dispatch-state").exists())

    def test_default_launch_opens_browser_without_trusting_working_directory(self):
        self.initialize()
        key, _ = self.thread()
        (self.root / ".dispatch-state").mkdir()
        # Replace the OS browser entry point in the child process, never open a real tab.
        bootstrap = """
import runpy, sys, webbrowser
from pathlib import Path
webbrowser.open = lambda url: Path('opened').write_text(url)
sys.argv = sys.argv[1:]
sys.path.insert(0, str(Path(sys.argv[0]).parent))
runpy.run_path(sys.argv[0], run_name='__main__')
"""
        with self.dashboard(cli=[*CLI[:-1], "-c", bootstrap, CLI[-1]], stub_browser=True):
            self.assertIn(key, self.sessions())
            self.get("/api/board", expected=404)
            opened = self.root / "opened"
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not (opened.exists() and opened.stat().st_size):
                time.sleep(0.02)
            self.assertEqual(opened.read_text(), self.origin)

    def test_temporary_dashboard_suppresses_browser_and_serves_startup_assets(self):
        # Capture launch attempts inside the child, including during shutdown.
        bootstrap = """
import runpy, sys, webbrowser
from pathlib import Path
webbrowser.open = lambda url: Path("attempted").touch()
sys.argv = sys.argv[1:]
sys.path.insert(0, str(Path(sys.argv[0]).parent))
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        with self.dashboard(cli=[*CLI[:-1], "-c", bootstrap, CLI[-1]]):
            html = self.get("/")
            self.assertIn("latest address", html)
            assets = re.findall(r'(?:href|src)="(/[^"]+\.(?:js|css))"', html)
            expected = {"/style.css", "/sessions.js", "/review.js", "/setup.css", "/setup.js", "/center.css"}
            self.assertTrue(expected.issubset(assets))
            # Both entry points must control the same agent setup panel in an offline ZIP.
            for trigger in ("agents-toggle", "setup-agents"):
                self.assertRegex(html, rf'<button id="{trigger}"[^>]*aria-controls="agents"')
            self.assertEqual(html.count('id="agents"'), 1)
            self.assertIn('id="choose"', html)
            self.assertIn('id="try-demo"', html)
            for path in assets:
                with closing(http.client.HTTPConnection("127.0.0.1", urlsplit(self.origin).port, timeout=5)) as client:
                    client.request("GET", path)
                    with client.getresponse() as res:
                        self.assertEqual(res.status, 200, path)
                        mime = "text/css" if path.endswith(".css") else "text/javascript"
                        self.assertEqual(res.headers.get_content_type(), mime)
                        self.assertTrue(res.read(), path)
        self.assertFalse((self.root / "attempted").exists())

    def test_latest_numeric_index_legacy_schema_and_missing_events(self):
        self.initialize()
        self.thread(PRIVATE)
        key = str(uuid.uuid4())
        with closing(sqlite3.connect(self.codex / "state_10.sqlite")) as db, db:
            db.execute("CREATE TABLE threads(id TEXT, archived INTEGER, updated_at_ms INTEGER)")
            db.execute("INSERT INTO threads VALUES(?,0,1700000000000)", (key,))
            db.execute("INSERT INTO threads VALUES('invalid',0,1)")
        with self.dashboard("--no-open"):
            rows = self.sessions()
            self.assertEqual(set(rows), {key})
            self.assertEqual((rows[key]["status"], rows[key]["updated"]), ("unknown", 1700000000))

    def test_does_not_follow_index_links_or_show_path_like_names(self):
        self.initialize()
        key, _ = self.thread("path=/" + PRIVATE)
        link = self.codex / "state_6.sqlite"
        link.symlink_to(self.database)
        with self.dashboard("--no-open"):
            self.assertEqual(self.sessions("unavailable"), {})
            link.rename(self.codex / "ignored")
            self.assertEqual(self.sessions()[key]["title"], "Session " + key[-6:])

    def test_default_home_and_local_only_session_metadata(self):
        del self.env["CODEX_HOME"]
        self.codex = self.home / ".codex"
        self.initialize()
        key, _ = self.thread(title=PRIVATE)
        unnamed, _ = self.thread(name="", title=PRIVATE)
        repeated, _ = self.thread(name=f"  {PRIVATE}  ")
        with self.dashboard("serve", "--port", "0"):
            rows = self.sessions()
            self.assertEqual(rows[key]["title"], "Review search")
            self.assertTrue(rows[unnamed]["title"])
            self.assertTrue(rows[repeated]["title"])
            self.get(Origin=self.origin, **{"Sec-Fetch-Site": "same-origin"})
            for headers in ({"Host": "other.invalid"}, {"Origin": "http://other.invalid"},
                            {"X-Dispatch": None}, {"X-Dispatch": "0"},
                            {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}):
                with self.subTest(headers=headers):
                    self.get(expected=403, **headers)

    def test_running_codex_wal_and_active_helpers(self):
        self.initialize()
        parent, _ = self.thread()
        child, log = self.thread(PRIVATE)
        with closing(sqlite3.connect(self.database)) as writer:
            self.assertEqual(writer.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
            writer.execute("PRAGMA wal_autocheckpoint=0")
            writer.execute("CREATE TABLE thread_spawn_edges (parent_thread_id TEXT, "
                           "child_thread_id TEXT, updated_at INTEGER)")
            writer.execute("INSERT INTO thread_spawn_edges VALUES (?,?,?)", (parent, child, int(time.time())))
            writer.commit()
            original = self.database.read_bytes()
            with self.dashboard("serve", "--port", "0"):
                rows = self.sessions()
                self.assertEqual(set(rows), {parent})
                self.assertEqual(rows[parent]["helpers"], 1)
                writer.execute("UPDATE threads SET name='Review results' WHERE id=?", (parent,))
                self.assertEqual(self.sessions()[parent]["title"], "Review search")
                writer.commit()
                self.append(log, "task_complete")
                row = self.sessions()[parent]
                self.assertEqual((row["title"], row["helpers"]), ("Review results", 0))
                # The new name is visible despite not being checkpointed to the main database.
                self.assertEqual(self.database.read_bytes(), original)

    def test_missing_and_unreadable_sources_never_fabricate_sessions(self):
        with self.dashboard("serve", "--port", "0"):
            self.assertEqual(self.sessions("missing"), {})
        self.assertFalse(self.codex.exists())
        self.codex.mkdir()
        self.database.write_bytes(b"not a database")
        with self.dashboard("serve", "--port", "0"):
            self.assertEqual(self.sessions("unavailable"), {})

    def test_demo_and_opt_out_never_publish_codex_data(self):
        self.initialize()
        self.thread(PRIVATE)
        with self.dashboard("demo", "--port", "0"):
            self.get(expected=404)
            self.assertTrue(json.loads(self.get("/api/board"))["demo"])
        # Reopening an existing demo via serve must preserve the same isolation.
        with self.dashboard("--state", ".dispatch-demo", "serve", "--port", "0"):
            self.get(expected=404)
            self.assertTrue(json.loads(self.get("/api/board"))["demo"])

        def run(*args):
            subprocess.run(args, cwd=self.root, env=self.env, check=True, timeout=15,
                           stdout=subprocess.DEVNULL)

        run("git", "init", "-qb", "main", "project")
        run("git", "-C", "project", "-c", "user.name=Test", "-c", "user.email=t@example.invalid",
            "commit", "--allow-empty", "-qm", "Initial")
        run(*CLI, "init", "project", "--preview", "serve {port}", "--check", "git diff --check")
        with self.dashboard("serve", "--port", "0"):
            self.assertIn("Codex", self.get("/sessions"))
            self.assertIn("Dispatch", self.get("/worktrees"))
        with self.dashboard("serve", "--no-codex", "--port", "0"):
            self.get(expected=404)
            self.assertFalse(json.loads(self.get("/api/board"))["demo"])
