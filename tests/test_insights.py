"""Read the same filtered project facts and check history before and after restart."""

import json
import re
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from dispatch_core.connections import Connections
from dispatch_core.insights import inspect_project, labels
from dispatch_core.previews import Previews
from dispatch_core.source import add_worktree, git


class ProjectFactsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "site"
        self.root.mkdir()
        self.file = self.root / "page with spaces.txt"
        self.file.write_text("original\n")
        git(self.root, "init", "-qb", "main")
        self.commit()
        pool = Previews()
        self.addCleanup(pool.close)
        self.service = Connections(self.base / "state", None, pool)
        self.addCleanup(self.service.close)
        run = ("print('unpublished-output'); "
               "bad = open('page with spaces.txt').read().startswith('bad'); "
               "print('1 failed, 8 passed in 0.1s' if bad else 'Tests 9 passed (9)'); "
               "raise SystemExit(int(bad))")
        self.commands = dict(check=[sys.executable, "-IBS", "-c", run],
                             preview=["serve", "unpublished-argument", "{port}"], route="/")
        self.p = self.service.registry.connect(self.root, self.commands, "Custom")
        self.owner = str(uuid.uuid4())
        self.result = self.service.results.directory / (self.p["id"] + ".json")

    def commit(self):
        git(self.root, "add", ".")
        git(self.root, "-c", "user.name=Test", "-c", "user.email=t@example.invalid",
            "commit", "-qm", "unpublished-message")

    def facts(self):
        data = inspect_project(self.service, self.p)
        for marker in (str(self.base), "unpublished", "t@example.invalid", "stamp"):
            self.assertNotIn(marker, json.dumps(data))
        return data

    def test_only_known_command_labels(self):
        def show(check, preview, *, stack="Custom", smoke=False):
            return labels(dict(stack=stack, smoke=smoke, commands=dict(check=check, preview=preview)))

        self.assertEqual(self.facts()["commands"], {"check": "Custom check", "preview": "serve"})
        self.assertEqual(show(["/opt/demo/bin/pnpm", "run", "test", "--", "private-argument"],
                              ["./node_modules/.bin/next", "dev", "--port", "{port}"]),
                         {"check": "pnpm test", "preview": "next dev"})
        self.assertEqual(show(["pnpm", "run", "private-task"], ["npm", "run", "dev"]),
                         {"check": "Custom check", "preview": "npm run dev"})
        self.assertEqual(show(["python3", "-m", "pytest"], ["python3", "-m", "http.server", "{port}"]),
                         {"check": "pytest", "preview": "Python HTTP server"})
        self.assertEqual(show(["python3", "-m", "unittest"], ["vite"]),
                         {"check": "Python unittest", "preview": "Vite"})
        self.assertEqual(show(["python3", "-B", "check.py"], ["python3"], stack="Static HTML"),
                         {"check": "Python project check", "preview": "Static HTML server"})
        self.assertEqual(show(["python3"], ["python3"], stack="Static HTML", smoke=True)["check"],
                         "Static HTML smoke check")

    def test_status_counts_staging_and_excludes_sensitive_names(self):
        self.assertFalse(self.facts()["git"]["dirty"])
        self.file.write_text("changed\n")
        git(self.root, "add", ".")
        self.file.write_text("changed\nanother line\n")
        (self.root / ".env").write_text("unpublished")
        (self.root / "secret-data.txt").write_text("unpublished")
        (self.root / "notes.md").write_text("unpublished")
        before = (self.root / ".git/index").read_bytes()
        info = self.facts()["git"]
        self.assertEqual((self.root / ".git/index").read_bytes(), before)
        self.assertEqual((info["changed"], info["staged"], info["unstaged"], info["untracked"]),
                         (4, 1, 1, 3))
        self.assertEqual(info["hiddenFiles"], 2)
        self.assertFalse(info["lineCountsComplete"])
        self.assertEqual((info["added"], info["removed"]), (2, 1))
        files = {f["path"]: f for f in info["files"]}
        self.assertEqual(set(files), {"page with spaces.txt", "notes.md"})
        self.assertEqual(files["notes.md"]["status"], "untracked")
        self.assertIsNone(files["notes.md"]["added"])
        self.assertEqual(files[self.file.name], dict(path=self.file.name, status="modified", staged=True,
                                                    unstaged=True, added=2, removed=1))

    def test_file_cap_and_binary(self):
        (self.root / "binary.dat").write_bytes(b"hello\0")
        git(self.root, "add", ".")
        for i in range(80):
            (self.root / f"note-{i}.txt").touch()
        info = self.facts()["git"]
        self.assertEqual(info["changed"], 81)
        self.assertTrue(info["truncated"])
        self.assertEqual(len(info["files"]), 60)
        binary = next(f for f in info["files"] if f["path"] == "binary.dat")
        self.assertIsNone(binary["added"])
        self.assertEqual(binary["status"], "added")

    def test_revision_and_other_worktrees_exclude_paths_lock_reasons_and_commit_text(self):
        git(self.root, "branch", "tracking")
        git(self.root, "branch", "--set-upstream-to=tracking", "main")
        peer = self.base / "unpublished-checkout"
        add_worktree(self.root, peer, "feature/second")
        git(self.root, "worktree", "lock", "--reason", "unpublished-reason", str(peer))
        self.file.write_text("next\n")
        self.commit()
        data = self.facts()["git"]
        self.assertEqual(data["branch"], "main")
        self.assertEqual(data["rev"], git(self.root, "rev-parse", "HEAD"))
        self.assertEqual(data["rev"], data["commits"][0]["rev"])
        self.assertEqual(len(data["commits"]), 2)
        self.assertEqual(data["upstream"], dict(branch="tracking", ahead=1, behind=0))
        version = re.search(r"(\d+)\.(\d+)", git(self.root, "--version"))
        if tuple(map(int, version.groups())) >= (2, 35):
            current, linked = data["worktrees"]
            self.assertTrue(current["current"])
            self.assertEqual(linked["rev"], data["commits"][1]["rev"])
            self.assertEqual(linked["branch"], "feature/second")
            self.assertFalse(linked["current"])
            self.assertTrue(linked["locked"])

    def test_conflicts_and_detached_head(self):
        git(self.root, "checkout", "-qb", "trial")
        self.file.write_text("different\n")
        self.commit()
        git(self.root, "checkout", "-q", "main")
        self.file.write_text("next\n")
        self.commit()
        with self.assertRaises(ValueError):
            git(self.root, "-c", "user.name=Test", "-c", "user.email=t@example.invalid",
                "merge", "--no-edit", "trial")
        data = self.facts()["git"]
        self.assertEqual(data["conflicts"], 1)
        self.assertEqual(data["files"][0]["status"], "conflict")
        git(self.root, "merge", "--abort")
        git(self.root, "checkout", "--detach", "-q", "HEAD")
        self.assertEqual(self.facts()["git"]["branch"], "HEAD")

    def test_history_across_owners_keeps_each_session_separate(self):
        self.assertEqual(self.facts()["history"], [])
        self.service.check(self.p)
        self.file.write_text("bad\n")
        self.service.check(self.p, self.owner)
        self.file.write_text("fixed\n")
        self.commit()
        other = str(uuid.uuid4())
        self.service.check(self.p, other, "second", time.time())
        latest, failure, initial = self.facts()["history"]
        self.assertEqual((latest["state"], latest["passed"], latest["failed"]), ("pass", 9, 0))
        self.assertEqual(latest["sessionId"], other)
        self.assertTrue(latest["automatic"])
        self.assertEqual((failure["state"], failure["passed"], failure["failed"]), ("fail", 8, 1))
        self.assertTrue(failure["dirty"])
        self.assertNotEqual(failure["rev"], latest["rev"])
        self.assertEqual(failure["sessionId"], self.owner)
        self.assertIsNone(initial["sessionId"])
        self.assertFalse(initial["dirty"])
        self.assertEqual(self.service.result(self.p, owner=other)["check"]["passed"], 9)
        self.assertEqual(self.service.history(self.p, self.owner, include_last=True), [])
        self.assertEqual(len(self.service.history(self.p, other, include_last=True)), 1)
        restored = Connections(self.service.registry.directory, None, None)
        self.assertEqual(inspect_project(restored, self.p)["history"], [latest, failure, initial])
        self.assertNotIn("unpublished-output", self.result.read_text())
        self.p = self.service.registry.connect(self.root, self.commands, "Custom")
        self.assertEqual(self.facts()["history"], [])
        self.service.check(self.p)
        self.assertEqual(len(self.facts()["history"]), 1)

    def test_legacy_history_is_read_without_inventing_old_shas(self):
        self.service.check(self.p, self.owner)
        self.service.check(self.p, self.owner)
        raw = json.loads(self.result.read_text())
        raw.pop("projectHistory")
        raw.pop("passed")
        self.result.write_text(json.dumps(raw))
        latest, old = self.facts()["history"]
        self.assertEqual(latest["rev"], git(self.root, "rev-parse", "HEAD"))
        self.assertNotIn("passed", latest)
        self.assertIsNone(old["rev"])
        self.assertEqual(old["sessionId"], self.owner)
        self.assertIsNone(old["automatic"])

    def test_history_survives_interruptions_and_untrusted_fields_are_stripped(self):
        self.service.check(self.p)
        raw = json.loads(self.result.read_text())
        extra = dict(state="fail", at=raw["at"], ms=4, rev="unpublished", automatic="unpublished",
                     sessionId="unpublished", problem=dict(category="tests", title="unpublished",
                                                         passed=True, failed=2, code=1))
        raw["projectHistory"] = [extra] * 38 + [dict(extra, at="unpublished"), {"state": "running"}, None]
        self.result.write_text(json.dumps(raw))
        old = self.facts()["history"]
        self.assertLessEqual(len(old), 30)
        self.assertEqual(old[1]["failed"], 2)
        self.assertNotIn("passed", old[1])
        self.assertIsNone(old[1]["sessionId"])
        with patch("dispatch_core.connections.run_check", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.service.check(self.p)
        self.assertEqual(self.facts()["history"], old)
        self.p = self.service.registry.connect(self.root, self.commands, "Custom")
        self.assertEqual(self.facts()["history"], [])

    def test_replaced_checkout_cannot_inherit_project_facts(self):
        self.root.rename(self.base / "old")
        self.root.mkdir()
        with self.assertRaises(ValueError):
            self.facts()
