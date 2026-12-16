"""Use the public CLI and loopback HTTP API against a non-demo repository."""

import http.client
import json
import os
import selectors
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import urlsplit

from dispatch_core.server import Handler

CLI = Path(__file__).resolve().parents[1] / "dispatch.py"
PYTHON = [sys.executable, "-B", "-S"]


class PollCancellationTest(unittest.TestCase):
    def test_tab_closed_while_sending_headers_or_body(self):
        for error in (BrokenPipeError, ConnectionResetError):
            for destination in ("end_headers", "wfile.write"):
                with self.subTest(error=error, destination=destination):
                    handler = Mock(close_connection=False)
                    handler.configure_mock(**{destination + ".side_effect": error()})
                    Handler.send(handler, 200, {"sessions": []})
                    self.assertTrue(handler.close_connection)
                    handler.send_response.assert_called_once_with(200)
        handler = Mock()
        handler.wfile.write.side_effect = OSError("Unrelated failure")
        with self.assertRaises(OSError):
            Handler.send(handler, 200, {})


class ServerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.options = dict(cwd=base, env={"HOME": str(base), "PATH": os.environ["PATH"],
                                          "GIT_CONFIG_NOSYSTEM": "1"}, text=True)
        self.cli = [*PYTHON, str(CLI), "--state", "state"]

        def run(*args):
            return subprocess.check_output(args, timeout=15, **self.options).strip()

        run("git", "init", "-qb", "main", "project")
        (base / "project/index.html").write_text("original")
        run("git", "-C", "project", "add", "index.html")
        run("git", "-C", "project", "-c", "user.name=Test", "-c", "user.email=t@example.invalid",
            "commit", "-qm", "Initial")
        preview = shlex.join([*PYTHON, "-m", "http.server", "{port}", "--bind", "127.0.0.1"])
        run(*self.cli, "init", "project", "--preview", preview, "--check", "git diff --check")
        self.tree = Path(run(*self.cli, "task", "table", "--title", "Sort columns"))
        run(*self.cli, "report", "table", "--agent", "Test agent", "--status", "waiting",
            "--note", "Review the table")
        run(*self.cli, "check", "table")
        server = subprocess.Popen([*self.cli, "serve", "--port", "0"], stdout=subprocess.PIPE,
                                  **self.options)
        self.addCleanup(self.stop, server)
        with selectors.DefaultSelector() as selector:
            selector.register(server.stdout, selectors.EVENT_READ)
            self.assertTrue(selector.select(10), "Dashboard did not start")
            self.origin = server.stdout.readline().strip()
        self.assertRegex(self.origin, r"^http://127\.0\.0\.1:[0-9]+$")

    @staticmethod
    def stop(process):
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
            raise
        finally:
            if process.stdout:
                process.stdout.close()

    def request(self, action, expected=200, payload=None, headers=None):
        client = http.client.HTTPConnection("127.0.0.1", urlsplit(self.origin).port, timeout=5)
        try:
            path = "/api/" + action
            if action == "board":
                client.request("GET", path, headers=headers or {})
            else:
                fields = {"Origin": self.origin, "X-Dispatch": "1", "Content-Type": "application/json"}
                fields.update(headers or {})
                body = payload if isinstance(payload, bytes) else json.dumps(payload or {"id": "table"})
                client.request("POST", path, body, {k: v for k, v in fields.items() if v is not None})
            with client.getresponse() as response:
                result = json.load(response)
                self.assertEqual(response.status, expected, result)
                return result
        finally:
            client.close()

    def test_only_local_actions_by_task_id(self):
        before = self.request("board")
        for headers in ({"Host": "other.invalid"}, {"Origin": "http://other.invalid"}):
            self.request("board", 403, headers=headers)
            self.request("start", 403, headers=headers)
        for headers in ({"Origin": None}, {"X-Dispatch": None}, {"X-Dispatch": "0"}):
            self.request("start", 403, headers=headers)
        self.request("start", 400, headers={"Content-Type": "text/plain"})
        for field in ("command", "argv", "path", "route", "worktree", "session", "check"):
            with self.subTest(field=field):
                self.request("start", 400, {"id": "table", field: "false"})
        self.request("start", 400, b'{"id":"unknown","id":"table"}')
        self.request("start", 409, {"id": "../project"})
        self.request("check", 404)
        self.request("report", 404)
        other = subprocess.Popen([*PYTHON, "-c", "import time; time.sleep(20)"],
                                 start_new_session=True, **self.options)
        self.addCleanup(self.stop, other)
        self.request("stop", 400, {"id": "table", "pid": other.pid})
        self.request("stop", 409, {"id": str(other.pid)})
        self.assertEqual(self.request("board"), before)
        self.assertIsNone(other.poll())

    def test_open_revalidates_the_running_version(self):
        board = self.request("board")
        self.assertFalse(board["demo"])
        task, = board["tasks"]
        self.assertEqual((task["source"], task["agent"], task["status"]), ("cli", "Test agent", "waiting"))
        self.assertEqual(task["check"]["state"], "pass")
        self.assertNotIn(str(self.tree), json.dumps(board))
        self.assertNotIn("http.server", json.dumps(board))
        row = self.request("start")
        deadline = time.monotonic() + 8
        while row["preview"]["state"] == "starting":
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
            row = self.request("board")["tasks"][0]
        self.assertEqual(row["preview"]["state"], "ready")
        self.assertEqual(self.request("open")["preview"]["url"], row["preview"]["url"])
        (self.tree / "index.html").write_text("changed")
        self.request("open", 409)  # No intervening board refresh.
        changed = self.request("board")["tasks"][0]
        self.assertIsNone(changed["preview"]["url"])
        self.assertEqual(changed["check"]["state"], "stale")
        subprocess.check_call([*self.cli, "check", "table"], stdout=subprocess.DEVNULL,
                              timeout=15, **self.options)
        self.assertEqual(self.request("board")["tasks"][0]["check"]["state"], "pass")
        self.request("open", 409)  # A fresh check cannot upgrade an old process.
        self.request("stop")
