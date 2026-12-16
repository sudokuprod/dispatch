"""A producer repository stands in for a trusted cloud agent. No network."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dispatch_core import branch_agent


class BranchAgentTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="dispatch-branch-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / "agent repo"
        self.copy = self.root / "review"
        self.env = dict(HOME=str(self.root), PATH=os.environ["PATH"], GIT_ALLOW_PROTOCOL="file",
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.source.mkdir()
        self.git(self.source, "init", "-qb", "agent/feature")
        (self.source / ".gitignore").write_text("ignored.txt\n")
        self.base = self.commit("First")
        self.git(self.root, "clone", "-q", "--local", "--no-hardlinks", self.source, self.copy)
        self.git(self.copy, "checkout", "-qb", "review/cloud")
        self.binding = branch_agent.pin(self.copy, "origin", "agent/feature")

    def git(self, root, *args):
        return subprocess.check_output(
            ["git", "-C", root, "-c", "user.name=Review", "-c", "user.email=t@example.invalid", *args],
            env=self.env, stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=12,
        ).strip()

    def commit(self, title):
        (self.source / "index.html").write_text(title)
        self.git(self.source, "add", ".")
        self.git(self.source, "commit", "-qm", "Synthetic")
        return self.git(self.source, "rev-parse", "HEAD")

    def poll(self):
        return branch_agent.poll(self.copy, self.binding)

    def test_delivery_is_exact_idempotent_and_does_not_change_other_refs(self):
        self.assertNotIn(str(self.root), json.dumps(self.binding))
        self.assertIsNone(self.poll())
        (self.source / ".env").write_text("Synthetic example")
        head = self.commit("Second")
        self.git(self.source, "tag", "sender-only")
        (self.source / "index.html").write_text("Uncommitted")
        fetch = self.copy / ".git" / "FETCH_HEAD"
        fetch.write_text("Preserve")
        receipt = self.poll()
        self.assertEqual(receipt, dict(rev=head, files=["index.html"]))
        self.assertEqual((self.copy / "index.html").read_text(), "Second")
        self.assertEqual(fetch.read_text(), "Preserve")
        self.assertEqual(self.git(self.copy, "tag"), "")
        for ref in ("agent/feature", "origin/agent/feature"):
            self.assertEqual(self.git(self.copy, "rev-parse", ref), self.base)
        self.binding["rev"] = head
        self.assertIsNone(self.poll())
        third = self.commit("Third")
        self.assertEqual(self.poll()["rev"], third)
        self.assertEqual(self.poll_head(), third)

    def poll_head(self):
        return self.git(self.copy, "rev-parse", "HEAD")

    def test_dirty_and_untracked_files_are_preserved(self):
        self.commit("Remote")
        original = self.copy / "index.html"
        original.write_text("Local")
        with self.assertRaises(ValueError):
            self.poll()
        self.assertEqual(original.read_text(), "Local")
        original.write_text("First")
        (self.copy / "scratch").write_text("Local")
        with self.assertRaises(ValueError):
            self.poll()
        self.assertEqual(self.poll_head(), self.base)

    def test_ignored_collision_cannot_overwrite_local_file(self):
        (self.copy / "ignored.txt").write_text("Local")
        (self.source / "ignored.txt").write_text("Remote")
        self.git(self.source, "add", "-f", "ignored.txt")
        self.commit("Remote")
        with self.assertRaises(ValueError):
            self.poll()
        self.assertEqual((self.copy / "ignored.txt").read_text(), "Local")
        self.assertEqual(self.poll_head(), self.base)

    def test_changed_remote_rejected_before_fetch_and_diagnostics_are_private(self):
        self.git(self.copy, "remote", "set-url", "origin", self.root)
        with self.assertRaisesRegex(ValueError, "remote changed") as failure:
            self.poll()
        self.assertNotIn(str(self.root), str(failure.exception))

    def test_rewind_and_divergence_do_not_move_head(self):
        second = self.commit("Second")
        self.binding["rev"] = self.poll()["rev"]
        self.git(self.source, "checkout", "-qb", "sibling", self.base)
        self.git(self.source, "branch", "-f", "agent/feature", self.base)
        with self.assertRaisesRegex(ValueError, "rewound"):
            self.poll()
        self.git(self.source, "checkout", "-q", "agent/feature")
        self.commit("Diverged")
        with self.assertRaisesRegex(ValueError, "diverged"):
            self.poll()
        self.assertEqual(self.poll_head(), second)
        self.assertEqual((self.copy / "index.html").read_text(), "Second")

    def test_changed_branch_or_independent_local_commit_blocks_poll(self):
        self.commit("Updated")
        self.git(self.copy, "checkout", "-qb", "another")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.poll()
        self.git(self.copy, "checkout", "-q", self.binding["local"])
        self.git(self.copy, "commit", "-qm", "Local", "--allow-empty")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.poll()

    def test_rejects_protected_or_detached_branch_and_invalid_source(self):
        for remote, branch in (("--help", "agent/feature"), ("origin", "agent/*"),
                               ("origin", "a:b"), ("origin", "a..b"), ("unknown", "main")):
            with self.assertRaises(ValueError):
                branch_agent.pin(self.copy, remote, branch)
        self.git(self.copy, "checkout", "-qb", "main")
        with self.assertRaises(ValueError):
            branch_agent.pin(self.copy, "origin", "main")
        self.git(self.copy, "checkout", "-q", "--detach")
        with self.assertRaises(ValueError):
            branch_agent.pin(self.copy, "origin", "main")

    def test_local_edit_during_fetch_preserves_work(self):
        self.commit("New")
        git = branch_agent._git

        def run(root, *args, **kwargs):
            result = git(root, *args, **kwargs)
            if args[0] == "fetch":
                (root / "scratch").write_text("Private")
            return result

        with patch.object(branch_agent, "_git", run), self.assertRaises(ValueError):
            self.poll()
        self.assertEqual(self.poll_head(), self.base)

    def test_disconnect_before_fast_forward_does_not_change_checkout(self):
        self.commit("Cloud")
        active = iter([True, True, False])
        with self.assertRaises(ValueError):
            branch_agent.poll(self.copy, self.binding, allowed=lambda: next(active))
        self.assertEqual(self.poll_head(), self.base)
        self.assertEqual((self.copy / "index.html").read_text(), "First")

    def test_hidden_local_edit_cannot_be_replaced(self):
        self.git(self.copy, "update-index", "--assume-unchanged", "index.html")
        (self.copy / "index.html").write_text("Local")
        self.commit("Remote")
        with self.assertRaises(ValueError):
            self.poll()
        self.assertEqual((self.copy / "index.html").read_text(), "Local")

    def test_pinning_does_not_contact_remote_or_save_its_url(self):
        for url in ("git@host.invalid:owner/project.git", "https://host.invalid/owner/project.git"):
            self.git(self.copy, "remote", "set-url", "origin", url)
            pinned = branch_agent.pin(self.copy, "origin", "agent/feature")
            self.assertNotIn("host.invalid", json.dumps(pinned))
        for url in ("https://user@host.invalid/project", "http://host.invalid/project"):
            self.git(self.copy, "remote", "set-url", "origin", url)
            with self.assertRaises(ValueError):
                branch_agent.pin(self.copy, "origin", "agent/feature")

    def test_protected_branch_stays_protected_if_a_tag_shares_its_name(self):
        self.git(self.copy, "checkout", "-qb", "main")
        self.git(self.copy, "tag", "main")
        with self.assertRaises(ValueError):
            branch_agent.pin(self.copy, "origin", "agent/feature")
