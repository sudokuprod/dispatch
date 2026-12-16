"""Use the public CLI and HTTP API to review two synthetic Codex sessions."""

import http.client
import json
import shlex
import socket
import sqlite3
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from urllib.parse import urlsplit

from tests.test_live import CLI, PRIVATE, LiveCase


PREVIEW = shlex.join([sys.executable, "-BS", "-m", "http.server", "{port}",
                      "--bind", "127.0.0.1", "--directory", "public"])


class ReviewTest(LiveCase):
    def setUp(self):
        super().setUp()
        self.initialize()
        self.env["DISPATCH_RESULTS_DIR"] = str(self.root / "agent results")
        self.repo = self.root / "sample-app"
        self.repo.mkdir()
        self.git("init", "-qb", "main")
        (self.repo / "public").mkdir()
        (self.repo / "public/index.html").write_text("Original")
        self.git("add", "public")
        self.git("-c", "user.name=Test", "-c", "user.email=t@example.invalid", "commit", "-qm", "Initial")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, env=self.env,
                                       text=True, timeout=15).strip()

    def agent(self, key, cwd, *args):
        subprocess.run([*CLI, *args], cwd=cwd, env={**self.env, "CODEX_THREAD_ID": key},
                       check=True, stdout=subprocess.DEVNULL, timeout=20)

    def publish(self, key, cwd, summary):
        self.agent(key, cwd, "result", "--preview", PREVIEW, "--check", "git diff --check",
                   "--summary", summary, "--verify", "Check text")

    def detail(self, key):
        body = self.get("/api/sessions/" + key)
        self.assertNotIn("http.server", body)
        self.assertNotIn("git diff", body)
        data = json.loads(body)
        self.assertEqual(data["id"], key)
        return data

    def action(self, key, action, expected=200, body=b"{}", **headers):
        fields = {"Origin": self.origin, "X-Dispatch": "1", "Content-Type": "application/json", **headers}
        with closing(http.client.HTTPConnection("127.0.0.1", urlsplit(self.origin).port, timeout=10)) as client:
            client.request("POST", f"/api/sessions/{key}/{action}", body,
                           {k: v for k, v in fields.items() if v is not None})
            with client.getresponse() as response:
                self.assertEqual(response.status, expected)
                raw = response.read().decode()
        for value in (PRIVATE, str(self.root), "http.server", "git diff"):
            self.assertNotIn(value, raw)
        data = json.loads(raw)
        if expected == 200:
            self.assertEqual(data["id"], key)
            return data["result"]["preview"]

    def open_preview(self, key, content):
        deadline = time.monotonic() + 10
        while self.detail(key)["result"]["preview"]["state"] == "starting":
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
        preview = self.action(key, "open")
        self.assertEqual(preview["state"], "ready")
        url = urlsplit(preview["url"])
        self.assertEqual((url.hostname, url.port), ("127.0.0.1", preview["port"]))
        with closing(http.client.HTTPConnection(url.hostname, url.port, timeout=5)) as client:
            client.request("GET", url.path or "/")
            with client.getresponse() as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.read(), content)
        return url.port

    def test_live_handoffs_belong_to_sessions_even_with_shared_cwd_title_and_commit(self):
        first, _ = self.thread()
        second, _ = self.thread()
        other = self.root / "other checkout"
        self.git("worktree", "add", "-qb", "other", str(other), "HEAD")
        page = self.repo / "public/index.html"
        page.write_bytes(b"Search")
        (other / "public/index.html").write_bytes(b"Sorting")
        with self.dashboard("--no-open"):
            self.agent(first, self.repo, "stage", "Building search")
            self.assertFalse(self.sessions()[first]["hasResult"])
            self.assertEqual(self.detail(first)["stages"][-1]["text"], "Building search")
            self.publish(first, self.repo, "Review search")
            rows = self.sessions()
            self.assertTrue(rows[first]["hasResult"])
            self.assertFalse(rows[second]["hasResult"])
            self.agent(second, other, "stage", "Building sorting")
            self.publish(second, other, "Review sorting")
            self.agent(first, self.repo, "stage", "Reviewing search")
            data = self.detail(first)
            self.assertEqual([s["text"] for s in data["stages"]], ["Building search", "Reviewing search"])
            result = data["result"]
            self.assertEqual((result["kind"], result["summary"], result["verify"]),
                             ("result", "Review search", "Check text"))
            self.assertEqual(result["check"]["state"], "pass")
            self.assertFalse(result["stale"])
            self.assertEqual(result["preview"]["state"], "off")
            other_result = self.detail(second)["result"]
            self.assertEqual(other_result["summary"], "Review sorting")
            self.assertEqual((result["branch"], other_result["branch"]), ("main", "other"))
            self.assertEqual(result["rev"], other_result["rev"])
            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(lambda key: self.action(key, "start"), [first, second]))
            port = self.open_preview(first, b"Search")
            peer = self.open_preview(second, b"Sorting")
            self.assertNotEqual(port, peer)
            self.assertEqual(self.action(first, "start")["port"], port)
            page.write_bytes(b"Changed")
            self.action(first, "open", 409)  # No intervening refresh.
            self.action(first, "start", 409)
            stale = self.detail(first)["result"]
            self.assertTrue(stale["stale"])
            self.assertEqual(stale["check"]["state"], "stale")
            self.assertIsNone(stale["preview"]["url"])
            self.assertEqual(self.action(first, "stop")["state"], "off")
            self.assertEqual(self.detail(second)["result"]["check"]["state"], "pass")
            self.assertEqual(self.open_preview(second, b"Sorting"), peer)

    def test_codex_report_links_one_session_to_its_checked_workspace_preview(self):
        key, _ = self.thread()
        peer, _ = self.thread()
        self.agent(key, self.root, "init", "sample-app", "--preview", PREVIEW, "--check", "git diff --check")
        self.agent(key, self.root, "task", "search", "--title", "Review search")
        tree = self.root / ".dispatch-state/trees/search"
        (tree / "public/index.html").write_bytes(b"Workspace change")
        self.agent(key, self.root, "check", "search")
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE threads SET cwd=? WHERE id=?", (str(tree), key))
        with self.dashboard("serve", "--port", "0"):
            self.assertTrue(self.sessions()[key]["hasResult"])  # Unique checkout auto-match.
            with closing(sqlite3.connect(self.database)) as db, db:
                db.execute("UPDATE threads SET cwd=? WHERE id=?", (str(tree), peer))
            self.assertFalse(any(row["hasResult"] for row in self.sessions().values()))
            self.agent(key, self.root, "report", "search", "--agent", "Codex", "--status", "ready",
                       "--note", "Check text")
            self.assertFalse(self.sessions()[peer]["hasResult"])
            self.action(peer, "start", 409)
            result = self.detail(key)["result"]
            self.assertEqual((result["kind"], result["branch"]), ("workspace", "dispatch/search"))
            self.assertEqual((result["check"]["state"], result["preview"]["state"]), ("pass", "off"))
            self.action(key, "start")
            port = self.open_preview(key, b"Workspace change")
            board = json.loads(self.get("/api/board"))
            self.assertEqual(board["tasks"][0]["preview"]["port"], port)
            self.assertEqual(self.action(key, "stop")["state"], "off")

    def test_only_visible_threads_accept_local_actions_and_demo_has_no_session_api(self):
        key, _ = self.thread()
        hidden, _ = self.thread(source="subagent")
        self.publish(key, self.repo, "Review search")
        with self.dashboard("--no-open"):
            path = "/api/sessions/" + key
            self.get(path, 403, **{"X-Dispatch": None})
            self.get(path, 403, **{"Sec-Fetch-Site": "same-site"})
            self.action(key, "start", 403, Origin="http://other.invalid")
            self.action(key, "start", 403, **{"X-Dispatch": None})
            self.action(key, "start", 400, **{"Content-Type": "text/plain"})
            for body in (b'{"id":"other"}', b'{"command":"false"}', b'{"pid":1}', b'[]', b'null'):
                with self.subTest(body=body):
                    self.action(key, "start", 400, body)
            self.action(key, "check", 404)
            self.action(key, "start", 409, **{"X-Dispatch-Version": "older"})
            self.assertEqual(self.detail(key)["result"]["preview"]["state"], "off")
            self.action(key, "start")
            port = self.open_preview(key, b"Original")
            with closing(sqlite3.connect(self.database)) as db, db:
                db.execute("UPDATE threads SET archived=1 WHERE id=?", (key,))
            for blocked in (str(uuid.uuid4()), hidden, key):
                self.get("/api/sessions/" + blocked, 404)
                self.action(blocked, "start", 404)
            with socket.socket() as sock:
                self.assertNotEqual(sock.connect_ex(("127.0.0.1", port)), 0)
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE threads SET archived=0 WHERE id=?", (key,))
        with self.dashboard("demo", "--port", "0"):
            self.get(path, 404)
            self.action(key, "start", 404)
