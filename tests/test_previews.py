"""Real, disposable loopback HTTP services. No user ports or stored PIDs."""
import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from dispatch_core.previews import Previews
from dispatch_core.source import add_worktree, git

HOST = "127.0.0.1"
PYTHON = [sys.executable, "-I", "-S"]
SERVE = [*PYTHON, "-m", "http.server", "{port}", "--bind", HOST]
SLEEP = [*PYTHON, "-c", "import time; time.sleep(60)", "{port}"]


def get(port):
    client = http.client.HTTPConnection(HOST, port, timeout=2)
    try:
        client.request("GET", "/")
        with client.getresponse() as response:
            return response.read().decode()
    finally:
        client.close()


class PreviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="dispatch-previews-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / "index.html").write_text("one")
        self.pool = self.new_pool()

    def new_pool(self, **kwargs):
        pool = Previews(**kwargs)
        self.addCleanup(pool.close)
        return pool

    def wait(self, task="a", state="ready", *, pool=None):
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            value = (pool or self.pool).status(task)
            if value["state"] == state:
                return value
            time.sleep(0.02)
        self.fail(f"Expected {task} to be {state}, got {value}")

    def assert_released(self, port):
        with socket.socket() as test:
            test.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            test.bind((HOST, port))
            test.listen(1)

    def test_concurrent_clicks_and_worktrees_are_independent(self):
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "add", "index.html")
        git(self.root, "-c", "user.name=Test", "-c", "user.email=t@example.invalid",
            "commit", "-qm", "Initial")
        for task in ("a", "b"):
            add_worktree(self.root, self.root / task, "task/" + task)
            (self.root / task / "index.html").write_text(task)

        def start(task):
            return self.pool.start(task, self.root / task, SERVE, "/", "v1")

        with ThreadPoolExecutor(4) as threads:
            results = list(threads.map(start, ["a", "a", "b", "a"]))
        self.assertEqual(len({results[i]["port"] for i in [0, 1, 3]}), 1)
        a, b = self.wait("a"), self.wait("b")
        self.assertNotEqual(a["port"], b["port"])
        self.assertEqual(start("a"), a)
        self.assertEqual(get(a["port"]), "a")
        self.assertEqual(get(b["port"]), "b")
        self.assertEqual(self.pool.stop("a")["state"], "off")
        self.assert_released(a["port"])
        self.assertEqual(get(b["port"]), "b")
        self.pool.close()
        self.assert_released(b["port"])

    def test_open_checks_the_route_again_even_if_the_process_is_alive(self):
        self.pool.start("a", self.root, SERVE, "/index.html", "page")
        ready = self.wait()
        self.pool.confirm("a", "page")
        (self.root / "index.html").rename(self.root / "moved.html")
        with self.assertRaises(ValueError):
            self.pool.confirm("a", "page")
        self.assertEqual(self.pool.status("a")["state"], "error")
        self.assert_released(ready["port"])

    def test_busy_port_and_foreign_process(self):
        # This other server belongs to a different owner. Its PID and port
        # must never be treated as this pool's handles.
        other = self.new_pool()
        other.start("a", self.root, SERVE, "/", "foreign")
        busy = self.wait(pool=other)["port"]
        limited = self.new_pool(ports=[busy])
        failed = limited.start("a", self.root, SERVE, "/", "local")
        self.assertEqual(failed["state"], "error")
        self.assertIsNone(failed["url"])
        limited.stop("a")
        limited.close()
        self.assertEqual(get(busy), "one")
        other.stop("a")
        self.pool = self.new_pool(ports=[busy])
        self.pool.start("a", self.root, SERVE, "/", "retry")
        self.assertEqual(self.wait()["port"], busy)

    def test_stop_during_start_then_restart_and_replace(self):
        started = self.pool.start("a", self.root, SLEEP, "/", "slow")
        self.assertEqual(started["state"], "starting")
        self.assertIsNone(started["url"])
        self.pool.stop("a")
        self.assert_released(started["port"])
        self.pool.start("a", self.root, SERVE, "/", "v1")
        self.wait()
        self.pool.start("a", self.root, SERVE, "/index.html", "v2")
        ready = self.wait()
        self.assertEqual(ready["stamp"], "v2")
        self.assertTrue(ready["url"].endswith("/index.html"))

    def test_timeout_and_failed_starts_release_ports(self):
        for command, route, reason in [
            (SLEEP, "/", "timed out"),
            ([*PYTHON, "-c", "raise SystemExit(7)", "{port}"], "/", "code 7"),
            (["./missing", "{port}"], "/", "executable"),
            (SERVE, "/missing", "404"),
        ]:
            with self.subTest(reason=reason):
                if command == SLEEP:
                    self.pool = self.new_pool(timeout=0.25)
                else:
                    self.pool = self.new_pool()
                started = self.pool.start("a", self.root, command, route, "v1")
                error = self.wait(state="error")
                self.assertIn(reason, error["message"])
                self.assertIsNone(error["url"])
                self.assertIsNone(error["port"])
                self.assert_released(started["port"])

    def test_redirect_is_never_followed(self):
        (self.root / "nested").mkdir()
        self.pool.start("a", self.root, SERVE, "/nested", "v1")
        self.assertIn("301", self.wait(state="error")["message"])

    def test_command_receives_literal_argv_and_minimal_environment(self):
        program = """
import os, pathlib, sys
assert 'DISPATCH_TEST_PRIVATE' not in os.environ
assert os.environ['HOST'] == '127.0.0.1'
assert os.environ['PORT'] == sys.argv[1]
pathlib.Path('index.html').write_text(sys.argv[2])
os.execv(sys.executable, [sys.executable, '-I', '-m', 'http.server', sys.argv[1], '--bind', os.environ['HOST']])
"""
        literal = "$HOME two words ; *"
        with patch.dict(os.environ, DISPATCH_TEST_PRIVATE="synthetic"):
            self.pool.start("a", self.root, [*PYTHON, "-c", program, "{port}", literal], "/", "v1")
        self.assertEqual(get(self.wait()["port"]), literal)
        for route in ["//elsewhere", "/\\bad", "/bad\n", "https://example.invalid", "/r#"]:
            with self.subTest(route=route), self.assertRaises(ValueError):
                self.pool.start("a", self.root, SERVE, route, "v2")
        self.assertEqual(self.pool.status("a")["state"], "ready")

    def test_wrapper_exit_terminates_its_child(self):
        wrapper = """
import pathlib, subprocess, sys, time
server = subprocess.Popen(sys.argv[1:])
while not pathlib.Path('end').exists() and server.poll() is None:
    time.sleep(0.02)
"""
        self.pool.start("a", self.root, [*PYTHON, "-c", wrapper, *SERVE], "/", "v1")
        port = self.wait()["port"]
        (self.root / "end").touch()
        self.wait(state="error")
        self.assert_released(port)

    def test_dashboard_crash_closes_the_control_pipe(self):
        self.check_dashboard_exit("crash")

    def test_group_sigterm_closes_the_control_pipe(self):
        self.check_dashboard_exit("terminate")

    def check_dashboard_exit(self, mode):
        dashboard = """
import json, os, signal, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from dispatch_core.previews import Previews
pool = Previews()
pool.start("a", Path(sys.argv[2]), sys.argv[4:], "/", "v1")
while pool.status("a")["state"] == "starting":
    time.sleep(0.02)
print(json.dumps(pool.status("a")), flush=True)
if sys.argv[3] == "terminate":
    assert os.getpgrp() == os.getpid()
    os.killpg(os.getpgrp(), signal.SIGTERM)
os._exit(42)
"""
        result = subprocess.run([*PYTHON, "-c", dashboard, str(Path(__file__).resolve().parents[1]),
                                 str(self.root), mode, *SERVE], capture_output=True,
                                timeout=8, start_new_session=True)
        self.assertEqual(result.returncode, 42 if mode == "crash" else -signal.SIGTERM, result.stderr)
        state = json.loads(result.stdout)
        self.assertEqual(state["state"], "ready")
        deadline = time.monotonic() + 4
        while True:
            try:
                self.assert_released(state["port"])
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.05)
