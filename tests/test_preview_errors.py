"""Disposable local previews with synthetic errors and changing iframe policies."""
import json
import socket
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path

from dispatch_core.board import Board
from dispatch_core.handoffs import Handoffs
from dispatch_core.previews import Previews, _diagnostic
from dispatch_core.source import git
from dispatch_core.workspace import Workspace

PYTHON = [sys.executable, "-IS", "-c"]
SERVER = [*PYTHON, """
import http.server, json, os, pathlib, sys

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        status, headers = json.loads(pathlib.Path("reply.json").read_text())
        if isinstance(status, list):
            status = status[1] if getattr(self.server, "retried", False) else status[0]
            self.server.retried = True
        self.send_response(status, "synthetic-private")
        for key, value in headers:
            self.send_header(key, value)
        self.send_header("X-Example", "synthetic-private")
        self.end_headers()
        if status != 204:
            self.wfile.write(b"synthetic-private")

http.server.HTTPServer((os.environ["HOST"], int(sys.argv[1])), Handler).serve_forever()
""", "{port}"]
HTML = ("Content-Type", "Text/HTML; charset=utf-8")
CSP = "Content-Security-Policy"


class PreviewErrors(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="dispatch-synthetic-private-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.pool = Previews()
        self.addCleanup(self.pool.close)

    def reply(self, status, *headers):
        (self.root / "reply.json").write_text(json.dumps([status, headers]))

    def start(self, command, expected, *, pool=None):
        pool = pool or self.pool
        result = pool.start("sample", self.root, command, "/", "version")
        deadline = time.monotonic() + 6
        while result["state"] == "starting" and time.monotonic() < deadline:
            time.sleep(0.02)
            result = pool.status("sample")
        self.assertEqual(result["state"], expected, result)
        self.assertNotIn("synthetic-private", json.dumps(result))
        if expected == "error":
            self.assertIsNone(result["url"])
            self.assertIsNone(result["port"])
            self.assertIsNone(result["stamp"])
        return result

    def test_confirm_rechecks_headers_without_disabling_direct_access(self):
        self.reply(200, HTML, ("x-frame-options", "DENY"))
        first = self.start(SERVER, "ready")
        self.assertIs(first["embed"], False)
        self.assertTrue(first["url"].startswith("http://127.0.0.1:"))
        for status, headers, embed in [
            (200, [HTML], True),
            (200, [HTML, ("X-Frame-Options", "SameOrigin")], False),
            (200, [HTML, (CSP, "frame-ancestors 'none'")], False),
            (200, [HTML, (CSP, "default-src 'self'; FRAME-ANCESTORS 'self'")], False),
            (200, [HTML, (CSP, "frame-ancestors https://example.invalid")], False),
            (200, [HTML, (CSP, "frame-ancestors *"), (CSP, "frame-ancestors 'self'")], False),
            (200, [HTML, (CSP, "frame-ancestors 'self' http://127.0.0.1:*")], True),
            (200, [HTML, (CSP, "default-src 'none'")], True),
            (200, [HTML, (CSP + "-Report-Only", "frame-ancestors 'none'")], True),
            (200, [HTML, ("Content-Disposition", "attachment; filename=x")], False),
            (200, [("Content-Type", "application/json")], False),
            (200, [("Content-Type", "application/xhtml+xml")], True),
            (204, [HTML], False),
        ]:
            with self.subTest(headers=headers, status=status):
                self.reply(status, *headers)
                self.pool.confirm("sample", "version")
                ready = self.pool.status("sample")
                self.assertEqual(ready["url"], first["url"])
                self.assertIs(ready.get("embed", True), embed)
        self.reply(404, HTML)
        with self.assertRaisesRegex(ValueError, "404.*preview path"):
            self.pool.confirm("sample", "version")
        failed = self.pool.status("sample")
        self.assertEqual(failed["state"], "error")
        self.assertNotIn("synthetic-private", json.dumps(failed))
        self.assertNotIn("embed", failed)
        self.assertEqual(self.pool.status("sample", expected="version"), failed)
        self.assertEqual(self.pool.status("sample", expected="next")["state"], "off")
        self.assertEqual(self.pool.status("sample", expected="version")["state"], "off")

    def test_launch_error_belongs_to_one_version(self):
        self.reply(404, HTML)
        failed = self.start(SERVER, "error")
        self.assertEqual(self.pool.status("sample", expected="version"), failed)
        self.assertEqual(self.pool.status("sample", expected="next")["state"], "off")
        self.assertNotIn("404", self.pool.status("sample")["message"])
        self.reply(200, HTML)
        ready = self.start(SERVER, "ready")
        # A live process stays visible to the caller, which marks it outdated.
        self.assertEqual(self.pool.status("sample", expected="next"), ready)
        self.pool.confirm("sample", "version")

    def test_changed_files_and_routes_clear_session_and_board_errors(self):
        pool = Previews(ports=[])  # A deterministic launch error without binding any socket.
        self.addCleanup(pool.close)
        repo = self.root / "app"
        repo.mkdir()
        git(repo, "init", "-qb", "main")
        page = repo / "index.html"
        page.write_text("original")
        git(repo, "add", ".")
        git(repo, "-c", "user.name=Test", "-c", "user.email=t@example.invalid",
            "commit", "-qm", "Initial")
        commands = dict(check=["true"], preview=["test", "{port}"], route="/")
        handoffs = Handoffs(self.root / "results", pool)
        key = str(uuid.uuid4())
        self.assertEqual(handoffs.publish(key, repo, commands, "Review"), "pass")
        self.assertEqual(handoffs.action(key, "start")["preview"]["state"], "error")
        page.write_text("edit")
        self.assertEqual(handoffs.detail(key)["preview"]["state"], "off")
        page.write_text("original")
        self.assertEqual(handoffs.detail(key)["preview"]["state"], "off")
        self.assertEqual(handoffs.action(key, "start")["preview"]["state"], "error")
        commands["route"] = "/new"
        self.assertEqual(handoffs.publish(key, repo, commands, "Review"), "pass")
        self.assertEqual(handoffs.detail(key)["preview"]["state"], "off")

        workspace = Workspace(self.root / "board")
        workspace.create(repo, commands)
        tree = workspace.add("sample", "Sample")
        board = Board(workspace, pool)
        self.assertEqual(board.action("start", "sample")["preview"]["state"], "error")
        (tree / "index.html").write_text("new version")
        self.assertEqual(workspace.check("sample"), "pass")
        self.assertEqual(board.task("sample")["preview"]["state"], "off")

    def test_http_errors_never_expose_response_or_location(self):
        for status, hint in [(404, "preview path"), (403, "Access denied"), (302, "final page")]:
            with self.subTest(status=status):
                self.reply(status, HTML, ("Location", "/synthetic-private"))
                error = self.start(SERVER, "error")
                self.assertIn(str(status), error["message"])
                self.assertIn(hint, error["message"])

    def test_persistent_server_error_survives_timeout(self):
        self.reply(503, HTML)
        pool = Previews(timeout=2)
        self.addCleanup(pool.close)
        self.assertIn("503", self.start(SERVER, "error", pool=pool)["message"])

    def test_temporary_server_error_can_recover_during_startup(self):
        self.reply([503, 200], HTML)
        self.assertNotIn("embed", self.start(SERVER, "ready"))

    def test_unknown_supervisor_messages_never_reach_the_dashboard(self):
        for event in ("synthetic-private", "http 404 synthetic-private", "exit 1 synthetic-private"):
            self.assertNotIn("synthetic-private", _diagnostic(event))

    def test_launch_failures_do_not_echo_executable_arguments_or_output(self):
        (self.root / "synthetic-private").write_text("not executable")
        noisy = "import sys; print('synthetic-private'); sys.exit('synthetic-private')"
        for command, hint in [
            (["./missing-synthetic-private", "{port}"], "executable not found"),
            (["./synthetic-private", "{port}"], "permissions"),
            (["./node_modules/.bin/synthetic-private", "{port}"], "dependencies"),
            ([*PYTHON, noisy, "{port}"], "start command"),
            ([*PYTHON, "raise SystemExit(127)", "{port}"], "dependencies"),
            ([*PYTHON, "pass", "{port}"], "foreground"),
        ]:
            with self.subTest(hint=hint):
                self.assertIn(hint, self.start(command, "error")["message"])

    def test_busy_port_recommends_a_retry(self):
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen(1)
            pool = Previews(ports=[other.getsockname()[1]])
            self.addCleanup(pool.close)
            self.assertRegex(self.start(SERVER, "error", pool=pool)["message"], "port.*retry")
