"""Independent check receipts must remain local to one registration and session."""

import json
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from dispatch_core.connections import Connections
from dispatch_core.previews import Previews
from dispatch_core.source import git


class CheckHistoryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root = base / "site"
        self.root.mkdir()
        self.file = self.root / "page.txt"
        self.file.write_text("broken")
        git(self.root, "init", "-qb", "main")
        git(self.root, "add", ".")
        git(self.root, "-c", "user.name=Test", "-c", "user.email=t@example.invalid",
            "commit", "-qm", "Initial")
        pool = Previews()
        self.addCleanup(pool.close)
        self.service = Connections(base / "state", None, pool)
        self.addCleanup(self.service.close)
        self.owner = str(uuid.uuid4())
        command = ("print('private-test-message'); print('1 failed, 8 passed in 0.40s'); "
                   "raise SystemExit(int(open('page.txt').read() == 'broken'))")
        self.commands = dict(check=[sys.executable, "-IBS", "-c", command],
                             preview=["serve", "{port}"], route="/")
        self.project = self.service.registry.connect(self.root, self.commands, "Custom")
        self.record = self.service.results.directory / (self.project["id"] + ".json")

    def history(self, include_last=False):
        return self.service.history(self.project, self.owner, include_last=include_last)

    def test_failure_edit_and_retry_survive_restart_without_authorizing_the_old_snapshot(self):
        p = self.project
        self.assertEqual(self.service.check(p, self.owner, "first", time.time()), "fail")
        failed = self.service.result(p, owner=self.owner)
        self.assertEqual(self.history(), [])
        self.file.write_text("repaired")
        self.assertEqual(self.service.result(p, owner=self.owner)["check"]["state"], "stale")
        self.assertEqual(self.history(True)[0]["state"], "fail")
        self.assertEqual(self.service.check(p, self.owner, "second", time.time()), "pass")
        current = self.service.result(p, owner=self.owner)
        self.assertNotEqual(current["token"], failed["token"])
        self.assertNotIn("history", current)
        self.assertNotIn("problem", current["check"])
        with self.assertRaises(ValueError):
            self.service.result(p, "start", failed["token"], owner=self.owner)
        prior, = self.history()
        self.assertEqual(prior["state"], "fail")
        self.assertEqual(prior["problem"]["failed"], 1)
        self.assertEqual(prior["problem"]["passed"], 8)
        self.assertTrue(prior["changedBeforeNext"])
        self.assertEqual(prior["nextAt"], current["check"]["at"])
        self.assertNotIn("private-test-message", self.record.read_text())
        for field in ("stamp", "argv", "private-test-message", "preview", str(self.root), self.owner):
            self.assertNotIn(field, json.dumps(prior))
        restored = Connections(self.service.registry.directory, None, None)
        self.assertEqual(restored.history(p, self.owner), [prior])
        self.assertEqual(self.service.check(p, self.owner), "pass")
        self.assertFalse(self.history()[-1]["changedBeforeNext"])
        self.assertEqual(current["token"], self.service.result(p, owner=self.owner)["token"])

    def test_setup_switch_of_owner_and_reapproval_do_not_inherit_results(self):
        p = self.project
        self.service.check(p)
        self.assertEqual(self.service.history(p, None, include_last=True), [])
        self.service.check(p, self.owner)
        self.assertEqual(self.history(), [])
        other = str(uuid.uuid4())
        self.assertEqual(self.service.history(p, other, include_last=True), [])
        self.service.check(p, other)
        self.assertEqual(self.history(True), [])
        self.assertEqual(self.service.history(p, other), [])
        self.service.check(p, self.owner)
        self.assertEqual(len(self.history(True)), 1)
        updated = self.service.registry.connect(self.root, self.commands, "Custom")
        self.assertEqual(self.history(True), [])
        self.assertEqual(self.service.history(updated, self.owner, include_last=True), [])
        self.service.check(updated, self.owner)
        self.assertEqual(self.service.history(updated, self.owner), [])

    def test_only_bounded_numeric_and_fixed_diagnostic_fields_are_kept(self):
        self.service.check(self.project, self.owner)
        original = json.loads(self.record.read_text())
        old = dict(state="fail", ms=3, at=original["at"], stamp=original["version"]["stamp"],
                   extra="untrusted", problem=dict(category="tests", title="untrusted",
                                                    code=4, failed=True, passed=3))
        original["history"] = [old] * 19
        self.record.write_text(json.dumps(original))
        self.assertEqual(len(self.history()), 8)
        self.assertEqual(len(self.history(True)), 8)
        original["history"] = [None, dict(old, ms=True), dict(old, at="untrusted"),
                               dict(old, state="running"), dict(old, stamp="untrusted"), old]
        self.record.write_text(json.dumps(original))
        item, = self.history()
        self.assertEqual(item["problem"]["title"], "Tests failed")
        self.assertNotIn("failed", item["problem"])
        self.assertNotIn("untrusted", json.dumps(item))
        self.service.check(self.project, self.owner)
        self.assertNotIn("untrusted", self.record.read_text())

    def test_running_and_stale_runs_are_never_counted_as_completed(self):
        self.service.check(self.project, self.owner)

        def edit(*args):
            self.assertEqual([x["state"] for x in self.history(True)], ["fail"])
            self.file.write_text("modified")
            return 0

        with patch("dispatch_core.connections.run_check", side_effect=edit):
            self.assertEqual(self.service.check(self.project, self.owner), "stale")
        self.assertEqual([x["state"] for x in self.history()], ["fail"])
        self.assertEqual(self.history(True), self.history())
