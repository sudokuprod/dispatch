"""A local edit and a Git-delivered change, using only the public Dispatch CLI."""

import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


CLI = Path(__file__).resolve().parents[1] / "dispatch.py"
CHECK = """
import subprocess
from pathlib import Path

page = Path('public/index.html').read_text()
print(subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(), page)
raise SystemExit(0 if page.endswith('</h1>') else 1)
"""


class AgentInteropTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="dispatch-interop-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.state = self.root / "private state"
        self.env = {"HOME": str(self.root), "PATH": os.environ["PATH"], "TMPDIR": str(self.root),
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_ALLOW_PROTOCOL": "file", "PYTHONUTF8": "1"}

    def cli(self, *args, expected=0):
        result = subprocess.run([sys.executable, "-BS", CLI, "--state", self.state, *args],
                                cwd=self.root, env=self.env, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, expected, result.stderr)
        return result.stdout

    def git(self, path, *args):
        return subprocess.check_output(
            ["git", "-C", path, "-c", "user.name=Test", "-c", "user.email=t@example.invalid", *args],
            env=self.env, stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=20,
        ).strip()

    def tasks(self):
        return {row["id"]: row for row in json.loads(self.cli("status"))["tasks"]}

    def test_local_edit_and_delivered_commits_have_independent_checks(self):
        repo, producer = self.root / "app", self.root / "external clone"
        page = Path("public/index.html")
        (repo / page).parent.mkdir(parents=True)
        (repo / page).write_text("<h1>Original</h1>")
        self.git(repo, "init", "-qb", "main")
        self.git(repo, "add", page)
        self.git(repo, "commit", "-qm", "Initial")
        base = self.git(repo, "rev-parse", "HEAD")
        self.git(self.root, "clone", "--local", "--no-hardlinks", repo, producer)

        # The approved check lives outside both repositories.
        check = self.root / "check.py"
        check.write_text(CHECK)
        self.cli("init", repo, "--check", shlex.join([sys.executable, "-IBS", str(check)]),
                 "--preview", "python3 -m http.server {port} --bind 127.0.0.1 --directory public")
        local = Path(self.cli("task", "local", "--title", "Local edit").strip())
        delivered = Path(self.cli("task", "delivered", "--title", "Git delivery").strip())
        (local / page).write_text("<h1>Local</h1>")

        def deliver(html):
            (producer / page).write_text(html)
            self.git(producer, "commit", "-qam", "Update heading")
            rev = self.git(producer, "rev-parse", "HEAD")
            self.git(delivered, "fetch", "--no-tags", producer, rev)
            self.git(delivered, "merge", "--ff-only", rev)
            return rev

        # Transfer only the committed change, without a remote or a provider API.
        (producer / "scratch.txt").write_text("Uncommitted")
        self.git(producer, "tag", "producer-only")
        broken = deliver("<h1>Remote")
        self.assertFalse((delivered / "scratch.txt").exists())
        self.assertEqual(self.git(delivered, "remote"), "")
        self.assertEqual(self.git(delivered, "tag"), "")

        agents = {"local": "Editor A", "delivered": "Worker B"}
        for key, label in agents.items():
            self.cli("report", key, "--agent", label, "--status", "ready", "--note", "Review heading")
        rows = self.tasks()
        for key, label in agents.items():
            row = rows[key]
            self.assertEqual((row["agent"], row["status"], row["check"]["state"]), (label, "ready", "missing"))

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.cli, "check", "local")
            second = pool.submit(self.cli, "check", "delivered", expected=1)
            self.assertIn(base + " <h1>Local</h1>", first.result())
            self.assertIn(broken + " <h1>Remote", second.result())
        rows = self.tasks()
        self.assertTrue(rows["local"]["dirty"])
        self.assertEqual(rows["local"]["check"]["state"], "pass")
        failed = rows["delivered"]["check"]
        self.assertEqual((failed["state"], failed["rev"]), ("fail", broken))

        fixed = deliver("<h1>Remote</h1>")
        self.assertEqual(self.tasks()["delivered"]["check"]["state"], "stale")
        self.assertIn(fixed + " <h1>Remote</h1>", self.cli("check", "delivered"))
        current = self.tasks()
        self.assertEqual(current["local"], rows["local"])
        peer = current["delivered"]
        self.assertEqual((peer["rev"], peer["dirty"]), (fixed, False))
        self.assertEqual((peer["check"]["state"], peer["check"]["rev"]), ("pass", fixed))

        (local / page).write_text("<h1>New edit</h1>")
        changed = self.tasks()
        self.assertEqual(changed["local"]["check"]["state"], "stale")
        self.assertEqual(changed["delivered"], peer)
        self.assertEqual(self.git(repo, "rev-parse", "HEAD"), base)
