"""First run from an empty HOME. Use only CLI, HTTP and synthetic Codex events."""

import http.client
import json
import shlex
import shutil
import sqlite3
import subprocess
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from tests.test_live import CLI, PRIVATE, LiveCase


CHECK = """
import os
from pathlib import Path
assert 'DISPATCH_TEST_PRIVATE' not in os.environ
page = Path('index.html').read_text()
with (Path.home() / 'runs').open('a') as stream:
    print(page, file=stream)
print('private-test-payload')
raise SystemExit(1 if page == 'Broken' else 0)
"""


class StandaloneTest(LiveCase):
    def setUp(self):
        super().setUp()
        self.env["DISPATCH_TEST_PRIVATE"] = PRIVATE
        self.repo = self.root / "sample-app"
        self.repo.mkdir()
        (self.repo / "index.html").write_text("Original")
        (self.repo / "check.py").write_text(CHECK)
        for args in (["init", "-qb", "main"], ["add", "."],
                     ["-c", "user.name=Test", "-c", "user.email=t@example.invalid",
                      "commit", "-qm", "Initial"]):
            subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True, timeout=15)

    def runs(self):
        trace = self.home / "runs"
        return trace.read_text().splitlines() if trace.exists() else []

    def peer_thread(self, peer):
        key, log = self.thread()  # Same display name, different checkout.
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE threads SET cwd=? WHERE id=?", (str(peer), key))
        return key, log

    @staticmethod
    def complete(log, turn):
        event = {"timestamp": datetime.now(timezone.utc).isoformat(), "type": "event_msg",
                 "payload": {"type": "task_complete", "turn_id": turn, "last_agent_message": PRIVATE}}
        with log.open("a") as out:
            print(json.dumps(event), file=out)

    def cli(self, *args, success=True):
        process = subprocess.run([*CLI, *args], cwd=self.root, env=self.env, timeout=20,
                                 stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(process.returncode == 0, success, process.stdout + process.stderr)
        return process.stdout

    def projects(self):
        return {p["name"]: p for p in json.loads(self.get())["projects"]}

    def result(self, path):
        raw = self.get(path)
        self.assertNotIn("check.py", raw)
        self.assertNotIn("static_site.py", raw)
        data = json.loads(raw)
        self.assertEqual(data["id"], path.rsplit("/", 1)[-1])
        return data["result"]

    def post(self, path, action, expected=200, body=b"{}", **headers):
        fields = {"Origin": self.origin, "X-Dispatch": "1", "Content-Type": "application/json", **headers}
        with closing(http.client.HTTPConnection("127.0.0.1", urlsplit(self.origin).port, timeout=10)) as client:
            client.request("POST", path + "/" + action, body, fields)
            with client.getresponse() as response:
                self.assertEqual(response.status, expected)
                raw = response.read().decode()
        for value in (PRIVATE, str(self.root), "check.py", "static_site.py"):
            self.assertNotIn(value, raw)
        if expected == 200:
            return json.loads(raw)["result"]

    def wait_for(self, read, condition):
        deadline = time.monotonic() + 12
        while True:
            value = read()
            if condition(value):
                return value
            self.assertLess(time.monotonic(), deadline, value)
            time.sleep(0.08)

    def checked(self, path, state="pass"):
        return self.wait_for(lambda: self.result(path),
                             lambda r: r and not r["queued"] and r["check"]["state"] == state)

    def read_preview(self, path, expected):
        ready = self.wait_for(lambda: self.result(path), lambda r: r["preview"]["state"] == "ready")
        preview = self.post(path, "open", **{"X-Dispatch-Version": ready["token"]})["preview"]
        url = urlsplit(preview["url"])
        self.assertEqual((url.hostname, url.port), ("127.0.0.1", preview["port"]))
        with closing(http.client.HTTPConnection(url.hostname, url.port, timeout=5)) as client:
            client.request("GET", url.path or "/")
            with client.getresponse() as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.read(), expected)
        return url.port

    def test_from_empty_home_to_two_independent_previews_without_codex(self):
        del self.env["CODEX_HOME"]
        peer = self.root / "review tree"
        with self.dashboard("--no-open"):
            self.assertEqual(self.sessions("missing"), {})
            self.assertIn("Static HTML", self.cli("inspect", self.repo))
            self.cli("connect", self.repo, success=False)  # No tty, no confirmation.
            self.assertEqual(self.projects(), {})
            self.assertEqual(self.runs(), [])

            self.cli("connect", self.repo, "--yes")
            self.cli("fork", self.repo, "review", "--path", peer)
            self.assertIn(peer.name, self.cli("projects"))
            projects = self.projects()
            self.assertEqual(set(projects), {self.repo.name, peer.name})
            first, second = ["/api/projects/" + projects[p.name]["id"] for p in (self.repo, peer)]
            self.assertNotEqual(first, second)
            self.assertEqual(self.runs(), ["Original", "Original"])
            self.assertEqual(self.checked(first)["branch"], "main")
            before = self.checked(second)
            self.assertFalse(before["smoke"])
            self.assertNotEqual(before["branch"], "main")

            self.get(second, 403, **{"X-Dispatch": None})
            self.post(second, "check", 403, Origin="http://other.invalid")
            self.post(second, "check", 403, **{"Sec-Fetch-Site": "same-site"})
            self.post(second, "check", 400, b'{"check":"false"}')
            self.post(second, "start", 400, b'{"root":"."}')
            (peer / "index.html").write_text("Search")
            self.assertEqual(self.result(second)["check"]["state"], "stale")
            self.post(second, "start", 409)
            self.post(second, "check")
            self.checked(second)
            self.assertEqual(self.runs(), ["Original", "Original", "Search"])
            self.post(second, "start", 409, **{"X-Dispatch-Version": before["token"]})

            self.post(first, "start")
            self.post(second, "start")
            port = self.read_preview(first, b"Original")
            other = self.read_preview(second, b"Search")
            self.assertNotEqual(port, other)
            self.assertEqual(self.post(second, "stop")["preview"]["state"], "off")
            self.cli("disconnect", peer)
            self.get(second, 404)
            self.assertEqual(self.read_preview(first, b"Original"), port)
        self.assertEqual((peer / "index.html").read_bytes(), b"Search")
        self.assertFalse((self.home / ".codex").exists())
        with self.dashboard("--no-open"):
            self.assertEqual(set(self.projects()), {self.repo.name})
            self.assertEqual(self.checked(first)["preview"]["state"], "off")

    def test_static_check_and_cached_preview_survive_a_moved_distribution(self):
        old = self.root / "previous zip"
        source = Path(CLI[-1]).parent
        shutil.copytree(source / "dispatch_core", old / "dispatch_core", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copyfile(source / "dispatch.py", old / "dispatch.py")
        previous = [*CLI[:-1], str(old / "dispatch.py")]
        (self.repo / "check.py").rename(self.root / "unused.py")
        public = self.repo / "public"
        public.mkdir()
        (public / "index.html").write_text("Approved site")
        subprocess.run([*previous, "connect", self.repo, "--yes"], cwd=self.root, env=self.env,
                       check=True, timeout=15, stdout=subprocess.DEVNULL)
        with self.dashboard("--no-open", cli=previous):
            path = "/api/projects/" + self.projects()[self.repo.name]["id"]
            original = self.checked(path)
            self.assertTrue(original["smoke"])

        old.rename(self.root / "moved")
        # A file replacing the previous helper must never be read or run.
        (old / "dispatch_core").mkdir(parents=True)
        (old / "dispatch_core/static_site.py").write_text("open('previous-helper-ran', 'w').close()")
        with self.dashboard("--no-open"):
            current = self.checked(path)
            self.assertNotEqual(current["token"], original["token"])
            self.post(path, "start", 409, **{"X-Dispatch-Version": original["token"]})
            self.post(path, "start", **{"X-Dispatch-Version": current["token"]})
            self.read_preview(path, b"Approved site")
            self.post(path, "stop")
            self.assertIn("Smoke check: pass", self.cli("recheck", self.repo))
            self.post(path, "start")
            self.read_preview(path, b"Approved site")
        self.assertFalse((self.repo / "previous-helper-ran").exists())

    def test_explicit_preview_and_check_are_preserved_even_if_they_resemble_built_ins(self):
        helper = self.root / "custom/dispatch_core/static_site.py"
        helper.parent.mkdir(parents=True)
        helper.write_text("""import sys
from http.server import HTTPServer, SimpleHTTPRequestHandler
if sys.argv[-1] == '--check':
    open('custom-check-ran', 'w').close()
else:
    HTTPServer(('127.0.0.1', int(sys.argv[-1])), SimpleHTTPRequestHandler).serve_forever()
""")
        (self.repo / ".gitignore").write_text("custom-check-ran\n")
        (self.repo / "public").mkdir()
        (self.repo / "public/index.html").write_text("Built-in preview")
        base = shlex.join([CLI[0], "-IBS", str(helper), "--site", "public"])
        self.cli("connect", self.repo, "--yes", "--preview", base + " --port {port}", "--check", base + " --check")
        self.assertTrue((self.repo / "custom-check-ran").exists())
        with self.dashboard("--no-open"):
            path = "/api/projects/" + self.projects()[self.repo.name]["id"]
            self.assertFalse(self.checked(path)["smoke"])
            self.post(path, "start")
            self.read_preview(path, b"Original")

    def test_modified_cached_preview_cannot_replace_the_approved_command(self):
        store = self.root / "private"
        self.env["DISPATCH_RESULTS_DIR"] = str(store)
        self.cli("connect", self.repo, "--yes")
        with self.dashboard("--no-open"):
            key = self.projects()[self.repo.name]["id"]
            path = "/api/projects/" + key
            record = store / "checks" / (key + ".json")
            data = json.loads(record.read_text())
            data["preview"][4] = "public"
            record.write_text(json.dumps(data))
            self.post(path, "start", 409)
            self.get(path, 409)
            self.cli("recheck", self.repo)
            self.assertEqual(self.checked(path)["preview"]["state"], "off")

    def test_agent_created_top_level_chat_owns_its_recheck_and_preview(self):
        self.initialize()
        peer, _ = self.thread()
        key, _ = self.thread("Review local site", source="agent_created_thread")
        child, _ = self.thread(PRIVATE, source="agent_created_thread")
        guard, _ = self.thread(PRIVATE, source="agent_created_thread")
        self.thread(PRIVATE, source="agent_created_thread", archived=1)
        self.thread(PRIVATE, source="unknown_background_task")
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE threads SET source='vscode' WHERE id=?", (key,))
            db.execute("UPDATE threads SET source='guardian_review' WHERE id=?", (guard,))
            db.execute("CREATE TABLE thread_spawn_edges (parent_thread_id TEXT, child_thread_id TEXT)")
            db.execute("INSERT INTO thread_spawn_edges VALUES (?,?)", (key, child))
        self.cli("connect", self.repo, "--yes", "--no-auto")
        session = "/api/sessions/" + key
        self.env["CODEX_THREAD_ID"] = key
        with self.dashboard("--no-open"):
            self.assertEqual(set(self.sessions()), {key, peer})
            self.cli("stage", "Checking the home page")
            self.cli("recheck", self.repo)
            rows = self.sessions()
            self.assertTrue(rows[key]["hasResult"])
            self.assertFalse(rows[peer]["hasResult"])
            self.assertEqual(self.projects()[self.repo.name]["sessionId"], key)
            self.assertEqual(json.loads(self.get(session))["stages"][-1]["text"], "Checking the home page")
            self.assertEqual(self.checked(session)["kind"], "connected")
            self.post(session, "start")
            self.read_preview(session, b"Original")
            self.get("/api/sessions/" + child, expected=404)
            self.get("/api/sessions/" + guard, expected=404)

    def test_terminal_requests_only_missing_commands_and_confirms_before_execution(self):
        (self.repo / "package.json").write_text("{}")
        preview = "python3 serve.py --host 127.0.0.1 --port {port}"
        check = "python3 -B check.py"
        # Only emulate the TTY bit. The CLI, stdin, subprocess and Git are real.
        tty = ("import runpy,sys; from pathlib import Path; sys.argv=sys.argv[1:]; "
               "sys.path.insert(0,str(Path(sys.argv[0]).parent)); sys.stdin.isatty=lambda: True; "
               "runpy.run_path(sys.argv[0],run_name='__main__')")

        def connect(reply, *args, status=2):
            proc = subprocess.run([*CLI[:-1], "-c", tty, CLI[-1], "connect", self.repo, *args],
                                  cwd=self.root, env=self.env, input=reply, capture_output=True,
                                  text=True, timeout=20)
            self.assertEqual(proc.returncode, status, proc.stdout + proc.stderr)
            return proc.stdout + proc.stderr

        self.assertIn("--preview and --check", connect("", "--yes"))
        self.assertIn("Cancelled", connect("\n"))
        self.assertIn("{port}", connect("python3 serve.py\n"))
        self.assertIn("credentials", connect(preview + "\ncheck --password=sample\n"))
        self.assertNotIn("Check command >", connect(preview + "\nn\n", "--check", check))
        self.assertNotIn("Preview command >", connect(check + "\nn\n", "--preview", preview))
        review = connect(preview + "\n" + check + "\nn\n")
        self.assertLess(review.index(preview), review.index("Trust this project?"))
        self.assertIn(check, review)
        self.assertFalse(self.cli("projects").strip())
        self.assertFalse(self.runs())
        output = connect(preview + "\n" + check + "\ny\n", "--no-auto", status=0)
        self.assertIn("first check on connection", output)
        self.assertIn("Then check only on request", output)
        self.assertIn("manual", self.cli("projects"))
        self.assertEqual(len(self.runs()), 1)

    def test_completion_runs_trusted_check_without_a_browser_or_manual_report(self):
        self.env["DISPATCH_RESULTS_DIR"] = str(self.root / "private results")
        self.initialize()
        key, log = self.thread()
        peer = self.root / "peer"
        subprocess.run(["git", "worktree", "add", "-qb", "peer", str(peer), "HEAD"],
                       cwd=self.repo, env=self.env, check=True, timeout=15)
        other, other_log = self.peer_thread(peer)
        self.cli("connect", self.repo, "--yes")
        self.cli("connect", peer, "--yes", "--no-auto")
        (peer / "index.html").write_text("Manual")
        self.complete(other_log, "manual")
        session = "/api/sessions/" + key
        page = self.repo / "index.html"
        with self.dashboard("--no-open"):
            page.write_text("Search")
            self.append(log, "patch_apply_end")
            self.complete(log, "first")
            # No HTTP call until the registered check itself leaves a trace.
            self.wait_for(self.runs, lambda runs: "Search" in runs)
            result = self.checked(session)
            self.assertEqual(result["kind"], "connected")
            project = "/api/projects/" + self.projects()[self.repo.name]["id"]
            self.assertEqual(self.result(project)["token"], result["token"])
            self.assertTrue(result["check"]["steps"][0]["ok"])
            self.assertFalse(self.sessions()[other]["hasResult"])
            self.assertIsNone(self.result("/api/sessions/" + other))
            stages = json.loads(self.get(session))["stages"]
            self.assertEqual(stages[-1]["text"], "Turn completed")
            self.post(session, "start")
            port = self.read_preview(session, b"Search")
            self.assertEqual(self.read_preview(project, b"Search"), port)

            self.append(log, "task_started")
            page.write_text("Broken")
            self.post(session, "open", 409)
            self.complete(log, "broken")
            failed = self.checked(session, "fail")
            self.assertFalse(failed["check"]["steps"][0]["ok"])
            self.assertIsNone(failed["preview"]["url"])
            self.assertEqual(self.runs(), ["Original", "Original", "Search", "Broken"])

    def test_two_auto_results_on_the_same_commit_survive_restart_independently(self):
        peer = self.root / "peer"
        self.cli("connect", self.repo, "--yes")
        self.cli("fork", self.repo, "peer", "--path", peer)
        self.initialize()
        key, log = self.thread()
        other, other_log = self.peer_thread(peer)
        first, second = ["/api/sessions/" + k for k in (key, other)]
        (self.repo / "index.html").write_text("Search")
        (peer / "index.html").write_text("Broken")
        self.complete(log, "search")
        self.complete(other_log, "sort")
        with self.dashboard("--no-open"):
            good = self.checked(first)
            bad = self.checked(second, "fail")
            self.assertEqual(good["rev"], bad["rev"])
            self.assertNotEqual(good["branch"], bad["branch"])
            self.assertNotEqual(good["projectId"], bad["projectId"])

        # A late usage update in the first log must not replay its completed turn.
        self.append(log, "token_count")
        self.append(other_log, "task_started")
        (peer / "index.html").write_text("Sorting")
        self.complete(other_log, "repair")
        with self.dashboard("--no-open"):
            self.checked(second)
            self.assertEqual(self.checked(first)["token"], good["token"])
            self.assertCountEqual(self.runs(), ["Original", "Original", "Search", "Broken", "Sorting"])

    def test_archiving_newer_thread_cannot_replay_an_older_completion(self):
        self.cli("connect", self.repo, "--yes")
        self.initialize()
        older, first = self.thread()
        latest, second = self.thread()
        self.complete(first, "old")
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE threads SET updated_at=0 WHERE id=?", (older,))
        time.sleep(1.05)  # Deliberately separate completion seconds in the activity index.
        self.complete(second, "current")
        with self.dashboard("--no-open"):
            self.checked("/api/sessions/" + latest)
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE threads SET archived=1 WHERE id=?", (latest,))
        self.cli("recheck", self.repo)
        with self.dashboard("--no-open"):
            time.sleep(2.4)
            self.assertFalse(self.sessions()[older]["hasResult"])
            self.assertEqual(self.runs(), ["Original"] * 3)

    def test_untimed_completion_and_later_usage_event_cannot_trigger_a_check(self):
        self.initialize()
        key, path = self.thread()
        self.append(path, "task_complete")
        self.cli("connect", self.repo, "--yes")
        self.append(path, "token_count")
        with self.dashboard("--no-open"):
            time.sleep(2.4)
            self.assertFalse(self.sessions()[key]["hasResult"])
            self.assertEqual(self.runs(), ["Original"])

    def test_replaced_checkout_cannot_inherit_a_preview_or_a_check(self):
        self.cli("connect", self.repo, "--yes")
        with self.dashboard("--no-open"):
            path = "/api/projects/" + self.projects()[self.repo.name]["id"]
            self.post(path, "start")
            self.read_preview(path, b"Original")
            old = self.repo.rename(self.root / "previous")
            self.repo.mkdir()
            for item in old.iterdir():
                item.rename(self.repo / item.name)
            self.assertFalse(self.projects()[self.repo.name]["available"])
            self.get(path, 409)
            self.post(path, "open", 409)
            self.post(path, "check", 409)
            self.assertEqual(self.runs(), ["Original"])

    def test_interactive_demo_is_isolated_and_disposable(self):
        self.initialize()
        self.thread()
        with self.dashboard("--no-open"):
            def sample(action, body=b"{}", status=200):
                client = http.client.HTTPConnection("127.0.0.1", urlsplit(self.origin).port, timeout=15)
                headers = {"Origin": self.origin, "X-Dispatch": "1", "Content-Type": "application/json"}
                with closing(client):
                    client.request("POST", "/api/demo/" + action, body, headers)
                    with client.getresponse() as response:
                        self.assertEqual(response.status, status)
                        return json.loads(response.read()).get("url")

            sample("start", b'{"path":"."}', 400)
            self.assertIsNone(json.loads(self.get())["demoUrl"])
            url = sample("start")
            self.assertEqual(url, sample("start"))
            self.assertNotEqual(url, self.origin)
            self.assertEqual(url, json.loads(self.get())["demoUrl"])
            original = self.origin
            self.origin = url
            try:
                self.get("/api/sessions", 404)
                self.assertEqual(len(json.loads(self.get("/api/board"))["tasks"]), 2)
            finally:
                self.origin = original
            self.assertIsNone(sample("stop"))
            self.assertIsNone(json.loads(self.get())["demoUrl"])
            self.assertEqual(len(self.sessions()), 1)
