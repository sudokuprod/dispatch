"""Use disposable checkouts and invented output, including intentionally noisy checks."""

import json
import os
import sys
import tempfile
import threading
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from dispatch_core.connections import Connections, run_check
from dispatch_core.diagnostics import describe, diagnose
from dispatch_core.handoffs import Handoffs, _run
from dispatch_core.previews import Previews
from dispatch_core.source import git, snapshot

PYTHON = [sys.executable, "-IBS"]
PRIVATE = "private-test-message"


class OutputTest(unittest.TestCase):
    def test_only_fixed_categories_or_the_exit_code_survive(self):
        for command, category, code in (
            (["/nonexistent/dispatch-missing-test-command"], "command", None),
            ([*PYTHON, "-c", "import nonexistent_dispatch_test_module"], "dependency", 1),
            ([*PYTHON, "-c", "if True"], "syntax", 1),
            ([*PYTHON, "-c", "assert False"], "assertion", 1),
            ([*PYTHON, "-c", "raise SystemExit(4)"], "exit", 4),
        ):
            with self.subTest(category=category):
                result = diagnose(command, Path.cwd(), {}, _run)
                self.assertEqual(result, dict(category=category, code=code))
                self.assertTrue(describe(result)["action"])

    def test_large_binary_streams_are_drained_and_only_the_tail_is_classified(self):
        noise = """
import os
os.write(1, b'AssertionError\\n')
for _ in range(128):
    for fd in (1, 2):
        os.write(fd, b'\\xff' * 32768)
"""
        script = noise + """
os.write(2, b'\\n\\x1b[31m2 failed, 17 passed in 0.41s\\x1b[0m\\n')
raise SystemExit(3)
"""
        problem = diagnose([*PYTHON, "-c", script], Path.cwd(), {}, _run)
        self.assertEqual(problem, dict(category="tests", code=3, failed=2, passed=17))
        problem = diagnose([*PYTHON, "-c", noise + "raise SystemExit(3)"], Path.cwd(), {}, _run)
        self.assertEqual(problem, dict(category="exit", code=3))

    def test_inherited_pipe_without_eof_never_holds_up_publication(self):
        copies = []

        def finish(argv, root, env, sink):
            copies.append(os.dup(sink.fileno()))
            os.write(copies[0], b"Tests:   1 failed, 4 passed, 5 total\n")
            return 1

        def release():
            if copies:
                os.close(copies.pop())

        # A regression waiting for EOF will fail this test instead of hanging the suite.
        timer = threading.Timer(3, release)
        timer.start()
        try:
            result = diagnose(["test"], Path.cwd(), {}, finish)
            self.assertTrue(copies)
            self.assertEqual(result, dict(category="tests", code=1, failed=1, passed=4))
        finally:
            timer.cancel()
            timer.join()
            release()

    def test_timeout_stops_a_noisy_process(self):
        def run(argv, root, env, sink):
            return run_check(argv, root, env, threading.Event(), sink, timeout=0.1)

        command = [*PYTHON, "-c", "import os\nwhile True: os.write(2, b'x' * 32768)"]
        problem = diagnose(command, Path.cwd(), {}, run)
        self.assertEqual(problem, dict(category="timeout", code=None))

    def test_cancellation_reaches_children_after_the_leader_exits(self):
        cancelled = threading.Event()

        def run(argv, root, env, sink):
            return run_check(argv, root, env, cancelled, sink, timeout=6)

        child = """
from pathlib import Path
import signal, time
def ignore(*args):
    Path('signalled').touch()
    time.sleep(0.5)
    Path('survived').touch()
signal.signal(signal.SIGTERM, ignore)
Path('ready').touch()
time.sleep(5)
"""
        command = [*PYTHON, "-c", "import subprocess, sys; subprocess.run(sys.argv[1:])", *PYTHON, "-c", child]
        with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(1) as pool:
            root = Path(folder)
            job = pool.submit(diagnose, command, root, {}, run)
            deadline = time.monotonic() + 4
            while not (root / "ready").exists():
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.01)
            cancelled.set()
            self.assertEqual(job.result(timeout=3), dict(category="cancelled", code=None))
            self.assertTrue((root / "signalled").exists())
            time.sleep(0.55)
            self.assertFalse((root / "survived").exists())


class ProblemTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="dispatch-problem-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "checkout"
        self.root.mkdir()
        self.page = self.root / "index.html"
        self.page.write_text("original\n")
        git(self.root, "init", "-qb", "main")
        git(self.root, "add", ".")
        git(self.root, "-c", "user.name=Test", "-c", "user.email=t@example.invalid",
            "commit", "-qm", "Initial")
        self.key = str(uuid.uuid4())
        self.pool = Previews()
        self.addCleanup(self.pool.close)
        self.handoffs = Handoffs(self.base / "state", self.pool)
        self.record = self.handoffs.directory / (self.key + ".json")
        self.commands = dict(preview=["test", "{port}"], route="/",
                             check=[*PYTHON, "-c", f"assert False, '{PRIVATE}'"])

    def publish(self, steps=None):
        return self.handoffs.publish(self.key, self.root, self.commands, "Review", steps=steps)

    def test_failed_step_summary_and_code_are_bound_to_the_checked_version(self):
        script = (f"print('/private/{PRIVATE} test@example.invalid')\n"
                  "print('1 failed, 8 passed in 0.40s')\nraise SystemExit(3)")
        steps = [("Build", [*PYTHON, "-c", "pass"]), ("Test", [*PYTHON, "-c", script])]
        self.assertEqual(self.publish(steps), "fail")
        row = self.handoffs.detail(self.key)
        problem = row["check"]["problem"]
        self.assertEqual((problem["failed"], problem["passed"], problem["code"]), (1, 8, 3))
        self.assertEqual(row["check"]["steps"][-1]["name"], "Test")
        self.assertEqual(problem, self.handoffs.problem(self.key, row["token"]))
        self.assertIsNone(self.handoffs.problem(self.key, "wrong-version"))
        for output in (json.dumps(row), self.record.read_text()):
            for value in (PRIVATE, "test@example.invalid", "0.40s", "raise SystemExit"):
                self.assertNotIn(value, output)
        self.page.write_text("updated\n")
        self.assertIsNone(self.handoffs.problem(self.key))
        self.assertNotIn("problem", self.handoffs.detail(self.key)["check"])
        self.assertEqual(self.publish(), "fail")
        self.assertIsNone(self.handoffs.problem(self.key, row["token"]))
        self.commands["check"] = [*PYTHON, "-c", "print('AssertionError')"]
        self.assertEqual(self.publish(), "pass")
        self.assertNotIn("problem", self.handoffs.detail(self.key)["check"])
        self.assertNotIn("problem", json.loads(self.record.read_text()))

    def test_old_or_edited_record_cannot_inject_diagnostic_text(self):
        self.assertEqual(self.publish(), "fail")
        data = json.loads(self.record.read_text())
        self.assertNotIn(PRIVATE, json.dumps(data))
        data.pop("problem")
        for fields in ({}, {"category": [PRIVATE], "code": PRIVATE},
                       {"category": "tests", "failed": 9999999999, "passed": True, "code": 300,
                        "title": PRIVATE, "action": PRIVATE}):
            if fields:
                data["problem"] = fields
            self.record.write_text(json.dumps(data))
            problem = self.handoffs.detail(self.key)["check"]["problem"]
            self.assertEqual(set(problem), {"code", "title", "action", "category"})
            self.assertIsNone(problem["code"])
            self.assertNotIn(PRIVATE, json.dumps(problem))

    def test_only_the_direct_checkout_script_can_contribute_a_line_number(self):
        script = self.root / "check.py"
        script.write_text(f"expected = 2\nassert expected == 3, '{PRIVATE}'\n")
        self.commands["check"] = [sys.executable, "-B", "check.py"]
        self.assertEqual(self.publish(), "fail")
        problem = self.handoffs.detail(self.key)["check"]["problem"]
        self.assertEqual(problem["line"], 2)
        self.assertIn("Inspect line 2 in check.py.", problem["action"])
        self.assertNotIn(str(self.root), json.dumps(problem))
        record = json.loads(self.record.read_text())
        self.assertEqual(record["problem"], dict(category="assertion", code=1, line=2))
        self.assertNotIn(PRIVATE, json.dumps(record))

        script.write_text("if True\n")
        error = diagnose(self.commands["check"], self.root, {}, _run)
        self.assertEqual(error, dict(category="syntax", code=1, line=1))
        for line in (True, 0, 1000001, PRIVATE):
            self.assertNotIn("line", describe(dict(error, line=line)))

        script.write_text("import other\n")
        (self.root / "other.py").write_text("assert False\n")
        self.assertNotIn("line", diagnose(self.commands["check"], self.root, {}, _run))
        fabricated = [*PYTHON, "-c", f"exec(compile('assert False', {str(script)!r}, 'exec'))"]
        self.assertNotIn("line", diagnose(fabricated, self.root, {}, _run))
        foreign = self.base / "check.py"
        foreign.write_text("assert False\n")
        self.assertNotIn("line", diagnose([*PYTHON, str(foreign)], self.root, {}, _run))
        script.rename(self.root / "previous.py")
        script.symlink_to(foreign)
        self.assertNotIn("line", diagnose(self.commands["check"], self.root, {}, _run))

    def test_writer_finishes_between_reading_running_record_and_testing_its_lock(self):
        started, release = threading.Event(), threading.Event()
        reader = threading.current_thread()

        def paused(argv, root, env, sink):
            started.set()
            release.wait(5)
            return _run(argv, root, env, sink)

        def finish_during_snapshot(root):
            if threading.current_thread() is reader:
                release.set()
                self.assertEqual(publisher.result(timeout=5), "fail")
            return snapshot(root)

        self.assertEqual(self.publish(), "fail")
        with patch("dispatch_core.handoffs._run", side_effect=paused), ThreadPoolExecutor(1) as pool:
            publisher = pool.submit(self.publish)
            try:
                self.assertTrue(started.wait(5))
                running = self.handoffs.detail(self.key)["check"]
                self.assertEqual(running["state"], "running")
                self.assertNotIn("problem", running)
                with patch("dispatch_core.handoffs._current", side_effect=finish_during_snapshot):
                    finished = self.handoffs.detail(self.key)["check"]
            finally:
                release.set()
        self.assertEqual(finished["state"], "fail")
        self.assertEqual(finished["problem"]["category"], "assertion")

    def test_git_diff_and_changes_during_the_failed_run(self):
        self.page.write_text("trailing spaces  \n")
        self.commands["check"] = ["git", "diff", "--check"]
        self.assertEqual(self.publish(), "fail")
        self.assertEqual(self.handoffs.problem(self.key)["category"], "whitespace")
        self.commands["check"] = ["git", "diff", "--quiet"]
        self.assertEqual(self.publish(), "fail")
        self.assertEqual(self.handoffs.problem(self.key)["category"], "diff")
        self.commands["check"] = [*PYTHON, "-c", "open('new-file', 'w').close(); assert False"]
        self.assertEqual(self.publish(), "stale")
        self.assertNotIn("problem", self.handoffs.detail(self.key)["check"])
        self.assertNotIn("problem", json.loads(self.record.read_text()))

    def test_connected_initial_retry_and_linked_completion_share_one_current_hint(self):
        service = Connections(self.base / "projects", None, self.pool)
        self.addCleanup(service.close)
        project = service.registry.connect(self.root, self.commands, "Static HTML")
        key = project["id"]
        with self.assertRaises(ValueError):
            service.begin(dict(project, commands=dict(self.commands, check=["true"])))
        with self.assertRaises(ValueError):
            service.detail(key)
        with self.assertRaises(ValueError):
            service.result(project, "check", owner=self.key)

        def wait():
            deadline = time.monotonic() + 8
            while service.list()[0]["queued"]:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.01)

        release = threading.Event()
        check = service.check

        def paused(*args, **kwargs):
            release.wait(5)
            return check(*args, **kwargs)

        with patch.object(service, "check", side_effect=paused):
            try:
                service.begin(project)
                self.assertTrue(service.list()[0]["queued"])
                self.assertIsNone(service.detail(key))
            finally:
                release.set()
            wait()
        first = service.detail(key)["check"]["problem"]
        self.assertEqual(first["category"], "assertion")
        self.assertNotIn(PRIVATE, json.dumps(service.detail(key)))
        self.assertNotIn(PRIVATE, (service.results.directory / (key + ".json")).read_text())

        self.assertEqual(check(project, self.key, "turn", time.time()), "fail")
        self.assertEqual(service.result(project, owner=self.key)["check"]["problem"], first)
        with patch.object(service, "check", side_effect=paused):
            release.clear()
            try:
                retry = service.detail(key, "check")
                self.assertTrue(retry["queued"])
                self.assertNotIn("problem", retry["check"])
            finally:
                release.set()
            wait()
        self.assertEqual(service.result(project, owner=self.key)["check"]["problem"], first)

        service.registry.connect(self.root, dict(self.commands, check=["true"]), "Static HTML")
        self.assertIsNone(service.detail(key, "check"))
        wait()
        self.assertEqual(service.detail(key)["check"]["state"], "pass")
        self.assertNotIn("problem", service.detail(key)["check"])
