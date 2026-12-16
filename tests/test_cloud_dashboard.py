"""Exercise cloud delivery over a real local Git remote and the public CLI."""

import json
import subprocess
import time
from urllib.parse import urlsplit

from tests.test_live import CLI, PRIVATE, LiveCase
from tools import accept


CHECK = """
from pathlib import Path
html = Path("public/index.html").read_bytes()
with (Path.home() / "ran").open("ab") as trace:
    trace.write(html + b"\\n")
raise SystemExit(0 if html.endswith(b"</h1>") else 1)
"""


class CloudDashboardTest(LiveCase):
    def git(self, root, *args):
        return accept.output(self.env, "git", "-C", root, "-c", "user.name=Review",
                             "-c", "user.email=t@example.invalid", *args)

    def commit(self, html):
        (self.upstream / "public/index.html").write_bytes(html)
        self.git(self.upstream, "add", ".")
        self.git(self.upstream, "commit", "-qm", PRIVATE)
        return self.git(self.upstream, "rev-parse", "HEAD")

    def delivery(self, revision, state):
        deadline = time.monotonic() + accept.TIMEOUT
        while time.monotonic() < deadline:
            view = json.loads(self.get())
            for row in view["sessions"]:
                if row.get("provider") != "cloud" or not row["hasResult"]:
                    continue
                path = "/api/sessions/" + row["id"]
                detail = json.loads(self.get(path))
                result = detail["result"]
                if not result or result["queued"] or result["rev"] != revision:
                    continue
                if result["check"]["state"] != state:
                    continue
                if state == "pass" and result["preview"]["state"] != "ready":
                    continue
                self.assertEqual(self.git(self.repo, "rev-parse", "HEAD"), revision)
                self.assertFalse(result["stale"])
                entries = detail["feed"]["entries"]
                self.assertTrue(any(f["path"] == "public/index.html"
                                    for item in entries for f in item.get("files", [])))
                self.assertTrue(any(item["kind"] == "verification" and item["state"] == state
                                    for item in entries))
                return path, result
            time.sleep(0.1)
        self.fail(f"Timed out waiting for the cloud checkout to report {state}")

    def test_delivery_runs_approved_check_then_retries_on_a_new_commit_after_restart(self):
        self.env.update(PATH=accept.PATH, GIT_ALLOW_PROTOCOL="file")
        self.upstream = self.root / "agent repo"
        self.repo = self.root / "review checkout"
        (self.upstream / "public").mkdir(parents=True)
        (self.upstream / "check.py").write_text(CHECK)
        self.git(self.upstream, "init", "-qb", "feature")
        original, broken, repaired = b"<h1>Initial</h1>", b"<h1>Broken", b"<h1>Delivered</h1>"
        base = self.commit(original)
        self.git(self.root, "clone", "-q", "--local", "--no-hardlinks", self.upstream, self.repo)
        self.git(self.repo, "checkout", "-qb", "review/cloud")
        accept.output(self.env, *CLI, "connect", self.repo, "--yes")
        add = (*CLI, "agent", "add", "cloud", self.repo, "--remote", "origin", "--branch", "feature")
        denied = subprocess.run(add, env=self.env, cwd=self.root, stdin=subprocess.DEVNULL,
                                timeout=accept.TIMEOUT, capture_output=True)
        self.assertNotEqual(denied.returncode, 0)
        self.assertIn(b"--trust-branch", denied.stderr + denied.stdout)
        accept.output(self.env, *add, "--trust-branch")

        telemetry = [{"type": "start"}, {"type": "command", "command": "pytest", "code": 1},
                     {"type": "finish", "rev": base}]
        subprocess.run([*CLI, "agent", "stream", self.repo, "--cloud"], env=self.env, cwd=self.root,
                       input="".join(json.dumps(e) + "\n" for e in telemetry), check=True, text=True, timeout=15)
        with self.dashboard():
            row, = json.loads(self.get())["sessions"]
            self.assertEqual(row["status"], "waiting")
            self.assertFalse(row["hasResult"])
            self.assertEqual((self.home / "ran").read_bytes().splitlines(), [original])
        failed_rev = self.commit(broken)
        with self.dashboard():
            _, failed = self.delivery(failed_rev, "fail")
            self.assertIsNone(failed["preview"]["url"])

        repaired_rev = self.commit(repaired)
        with self.dashboard():
            path, result = self.delivery(repaired_rev, "pass")
            status, body = accept.request(self.origin + path + "/open", {}, origin=self.origin)
            self.assertEqual(status, 200)
            preview = json.loads(body)["result"]["preview"]
            self.assertEqual(preview["port"], result["preview"]["port"])
            self.assertEqual(urlsplit(preview["url"]).hostname, accept.HOST)
            self.assertEqual(accept.get(preview["url"]), repaired)
        accept.wait_for(lambda: accept.closed(preview["port"]), "Cloud preview was not stopped")
        self.assertEqual((self.home / "ran").read_bytes().splitlines(), [original, broken, repaired])
        self.assertEqual(self.git(self.repo, "rev-parse", "origin/feature"), base)
        self.assertFalse(self.codex.exists())
