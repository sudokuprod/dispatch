"""Git integration tests using disposable repositories only."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dispatch_core.source import add_worktree, git, snapshot


class SourceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="dispatch-source-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.repo = self.base / "parent repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "user.email", "test@example.invalid")
        (self.repo / ".gitignore").write_text("output/\n")
        (self.repo / "app").write_bytes(b"one")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "Initial")
        self.work = self.base / "linked copy"
        add_worktree(self.repo, self.work, "task/one")

    def test_same_commit_is_not_the_same_worktree(self):
        original, linked = snapshot(self.repo), snapshot(self.work)
        self.assertEqual(original["rev"], linked["rev"])
        self.assertEqual(original["tree"], linked["tree"])
        self.assertEqual(original["stamp"], linked["stamp"])
        self.assertNotEqual(original["identity"], linked["identity"])
        self.assertFalse(linked["dirty"])
        self.assertEqual(linked["branch"], "task/one")
        self.assertEqual(linked["root"], str(self.work))

    def test_recreated_worktree_cannot_inherit_a_check(self):
        first = snapshot(self.work)
        git(self.repo, "worktree", "remove", str(self.work))
        with self.assertRaises(ValueError):
            snapshot(self.work)
        git(self.repo, "worktree", "add", "-q", str(self.work), "task/one")
        second = snapshot(self.work)
        self.assertEqual(first["rev"], second["rev"])
        self.assertEqual(first["branch"], second["branch"])
        self.assertNotEqual(first["identity"], second["identity"])

    def test_scan_detects_staged_unstaged_and_deleted_files_without_writing_index(self):
        path = self.work / "app"
        index = Path(git(self.work, "rev-parse", "--absolute-git-dir")) / "index"
        before = index.read_bytes(), index.stat().st_mtime_ns
        clean = snapshot(self.work)
        path.write_bytes(b"two")
        unstaged = snapshot(self.work)
        self.assertTrue(unstaged["dirty"])
        self.assertEqual(before, (index.read_bytes(), index.stat().st_mtime_ns))
        git(self.work, "add", "app")
        staged = snapshot(self.work)
        path.write_bytes(b"one")
        mixed = snapshot(self.work)
        path.rename(self.base / "removed")
        deleted = snapshot(self.work)
        stamps = {s["stamp"] for s in (clean, unstaged, staged, mixed, deleted)}
        self.assertEqual(len(stamps), 5)

    def test_index_hints_and_preserved_mtime_do_not_hide_content_changes(self):
        path = self.work / "app"
        git(self.work, "update-index", "--assume-unchanged", "app")
        info = path.stat()
        before = snapshot(self.work)
        path.write_bytes(b"two")
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
        self.assertNotEqual(before["stamp"], snapshot(self.work)["stamp"])
        path.write_bytes(b"one")
        self.assertEqual(before, snapshot(self.work))

    def test_untracked_bytes_mode_and_link_target_are_part_of_the_stamp(self):
        clean = snapshot(self.work)
        ignored = self.work / "output"
        ignored.mkdir()
        (ignored / "log").write_text("ignored")
        self.assertEqual(clean, snapshot(self.work))
        extra = self.work / "a\tb\nc"
        extra.write_bytes(b"\x00")
        a = snapshot(self.work)
        extra.write_bytes(b"\xff")
        b = snapshot(self.work)
        extra.chmod(0o755)
        c = snapshot(self.work)
        extra.rename(self.base / "outside")
        extra.symlink_to("../outside")
        d = snapshot(self.work)
        (self.base / "outside").write_bytes(b"changed")
        self.assertEqual(d, snapshot(self.work))
        extra.rename(self.base / "link")
        extra.symlink_to("missing")
        e = snapshot(self.work)
        self.assertTrue(a["dirty"])
        self.assertEqual(len({s["stamp"] for s in (clean, a, b, c, d, e)}), 6)

    def test_only_new_safe_branches_and_paths(self):
        for name in ("main", "-f", "HEAD", "a..b", "x/y.lock", "x\ny"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                add_worktree(self.repo, self.base / "new", name)
        preexisting = self.base / "empty"
        preexisting.mkdir()
        with self.assertRaises(ValueError):
            add_worktree(self.repo, preexisting, "task/two")
        self.assertEqual(git(self.repo, "branch", "--show-current"), "main")
        self.assertFalse((self.base / "new").exists())

    def test_ambient_git_settings_cannot_redirect_snapshot(self):
        expected = snapshot(self.work)
        with patch.dict(os.environ, GIT_DIR=str(self.repo / ".git"),
                        GIT_WORK_TREE=str(self.repo), GIT_INDEX_FILE=str(self.base / "index"),
                        GIT_CONFIG_GLOBAL=str(self.repo / "app"), GIT_CONFIG_COUNT="42"):
            self.assertEqual(expected, snapshot(self.work))

    def test_personal_ignore_file_cannot_hide_worktree_changes(self):
        config = self.base / "xdg"
        (config / "git").mkdir(parents=True)
        (config / "git" / "ignore").write_text("extra.txt\n")
        with patch.dict(os.environ, XDG_CONFIG_HOME=str(config)):
            before = snapshot(self.work)
            (self.work / "extra.txt").write_text("local code")
            self.assertNotEqual(before["stamp"], snapshot(self.work)["stamp"])

    def test_gitlink_rejected_before_creating_a_worktree(self):
        rev = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "update-index", "--add", "--cacheinfo", f"160000,{rev},nested")
        git(self.repo, "commit", "-qm", "Include a gitlink")
        with self.assertRaisesRegex(ValueError, "Submodules"):
            add_worktree(self.repo, self.base / "new", "task/two")
        self.assertFalse((self.base / "new").exists())
        self.assertFalse(git(self.repo, "branch", "--list", "task/two"))
        with self.assertRaisesRegex(ValueError, "Submodules"):
            snapshot(self.repo)

    def test_subdirectory_and_embedded_repository_fail_closed(self):
        nested = self.work / "nested"
        nested.mkdir()
        with self.assertRaises(ValueError):
            snapshot(nested)
        git(nested, "init", "-q", "-b", "main")
        with self.assertRaises(ValueError):
            snapshot(self.work)
