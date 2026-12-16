"""Explicit trust for disposable Git checkouts, independent of dashboard state."""

import json
import os
import stat
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from dispatch_core.projects import Projects, _same_checkout
from dispatch_core.source import add_worktree, git, snapshot
from dispatch_core.workspace import recipe


class ProjectsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="dispatch-projects-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.store = self.base / "state"
        self.projects = Projects(self.store)
        self.commands = recipe("serve {port}", "touch never-run", "/index.html")

    def checkout(self, name="sample app"):
        repo = self.base / name
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        (repo / "index.html").write_text("private page")
        git(repo, "add", "index.html")
        git(repo, "-c", "user.name=Test", "-c", "user.email=t@example.invalid",
            "commit", "-qm", "Initial")
        return repo

    def connect(self, root):
        return self.projects.connect(root, self.commands, "Static")

    def test_reading_does_not_create_state_and_reconnect_preserves_id(self):
        root = self.checkout()
        self.assertEqual(self.projects.list(), [])
        self.assertIsNone(self.projects.match(str(root)))
        with self.assertRaises(ValueError):
            self.projects.remove(str(uuid.uuid4()))
        self.assertFalse(self.store.exists())
        first = self.connect(root)
        self.assertEqual(str(uuid.UUID(first["id"])), first["id"])
        self.assertIsInstance(first["connected"], float)
        self.assertEqual(first, dict(id=first["id"], root=str(root), identity=snapshot(root)["identity"],
                                     commands=self.commands, stack="Static", smoke=False, auto=True,
                                     connected=first["connected"]))
        commands = recipe("dev --port {port}", "test -e index.html", "/")
        updated = self.projects.connect(root, commands, "Custom", smoke=True, auto=False)
        self.assertEqual(updated["id"], first["id"])
        self.assertEqual(updated["commands"], commands)
        self.assertTrue(updated["smoke"])
        self.assertFalse(updated["auto"])
        self.assertEqual(Projects(self.store).list(), [updated])
        self.assertEqual(self.projects.match(str(root)), updated)
        self.assertFalse((root / "never-run").exists())
        self.assertEqual(stat.S_IMODE(self.store.stat().st_mode), 0o700)
        registry = self.store / "projects.json"
        self.assertEqual(stat.S_IMODE(registry.stat().st_mode), 0o600)
        self.assertNotIn("private page", registry.read_text())

    def test_batch_never_runs_git_or_crosses_unapproved_git_and_symlink_boundaries(self):
        root = self.checkout()
        folder = root / "frontend"
        folder.mkdir()
        nested = self.checkout(folder / "nested")
        (root / "alias").symlink_to(self.base)
        project = self.connect(root)
        with patch("dispatch_core.projects.git", side_effect=AssertionError), \
                patch("dispatch_core.projects._same_checkout", wraps=_same_checkout) as verify:
            self.assertEqual(self.projects.list(), [project])
            cwds = [root, folder, folder, nested, root / "alias", root / "missing", root / ".git",
                    folder / "..", root / "index.html", self.base, ".", ""]
            locations = {str(uuid.uuid4()): str(p) for p in cwds}
            matches = self.projects.matches(locations)
            self.assertEqual(matches, {key: project for key in list(locations)[:3]})
            verify.assert_called_once()
        inner = self.connect(nested)
        self.assertEqual(self.projects.match(str(nested)), inner)
        self.projects.remove(inner["id"])
        self.assertIsNone(self.projects.match(str(nested)))

    def test_linked_trees_require_individual_consent_even_at_the_same_commit(self):
        repo = self.checkout()
        parent = self.connect(repo)
        linked = self.base / "linked"
        add_worktree(repo, linked, "task/test")
        self.assertIsNone(self.projects.match(str(linked)))
        project = self.connect(linked)
        self.assertNotEqual(project["id"], parent["id"])
        self.assertEqual(project["identity"], snapshot(linked)["identity"])
        self.assertEqual(self.projects.match(str(linked)), project)
        git(repo, "worktree", "remove", str(linked))
        self.assertIsNone(self.projects.match(str(linked)))
        git(repo, "worktree", "add", "-q", str(linked), "task/test")
        self.assertIsNone(self.projects.match(str(linked)))
        self.assertNotEqual(self.connect(linked)["id"], project["id"])

    def test_replacing_the_folder_does_not_transfer_consent_even_with_original_git_dir(self):
        root = self.checkout()
        project = self.connect(root)
        old = root.rename(self.base / "original")
        root.mkdir()
        (old / ".git").rename(root / ".git")
        self.assertEqual(snapshot(root)["identity"], project["identity"])
        self.assertIsNone(self.projects.match(str(root)))
        new = self.connect(root)
        self.assertNotEqual(new["id"], project["id"])
        self.assertEqual(self.projects.list(), [new])

    def test_normal_edits_keep_consent_but_symlink_to_the_same_tree_does_not(self):
        root = self.checkout()
        project = self.connect(root)
        (root / "index.html").write_text("new content")
        (root / "new.html").write_text("more")
        self.assertEqual(self.projects.match(str(root)), project)
        moved = root.rename(self.base / "moved")
        root.symlink_to(moved)
        self.assertIsNone(self.projects.match(str(root)))
        self.assertIsNone(self.projects.match(str(moved)))

    def test_concurrent_writers_preserve_other_projects_files_and_unavailable_entries(self):
        roots = [self.checkout(str(i)) for i in range(4)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = list(pool.map(self.connect, roots))
        self.assertCountEqual(self.projects.list(), rows)
        roots[0].rename(self.base / "moved")
        self.assertIsNone(self.projects.match(str(roots[0])))
        self.assertCountEqual(self.projects.list(), rows)
        other = self.store / "unrelated"
        other.write_text("unchanged")
        for row in rows[:2]:
            self.assertEqual(self.projects.remove(row["id"]), row)
        self.assertCountEqual(self.projects.list(), rows[2:])
        self.assertEqual(other.read_text(), "unchanged")
        self.assertTrue((roots[1] / "index.html").is_file())
        with self.assertRaises(ValueError):
            self.projects.remove(rows[0]["id"])

    def test_requires_an_owned_root_with_commit_and_state_outside_checkout(self):
        root = self.checkout()
        child = root / "src"
        child.mkdir()
        bare = self.base / "empty"
        bare.mkdir()
        git(bare, "init", "-q", "-b", "main")
        with self.assertRaises(ValueError):
            Projects(root / "state").connect(root, self.commands, "Static")
        self.assertFalse((root / "state").exists())
        for path in (child, self.base, bare):
            with self.assertRaises(ValueError):
                self.connect(path)
        with patch("dispatch_core.projects.os.getuid", return_value=os.getuid() + 1):
            with self.assertRaises(ValueError):
                self.connect(root)
        (child / ".git").symlink_to(root / ".git")
        with self.assertRaises(ValueError):
            self.connect(child)

    def test_rejects_malformed_and_credential_bearing_commands_before_saving(self):
        root = self.checkout()
        for change in ({"check": []}, {"preview": ["start"]}, {"route": "//outside"},
                       {"check": ["test", "--password", "example"]},
                       {"preview": ["serve", "{port}", "--token=example"]}):
            with self.assertRaises(ValueError):
                self.projects.connect(root, dict(self.commands, **change), "Static")
        self.assertFalse(self.store.exists())
        self.connect(root)
        registry = self.store / "projects.json"
        data = json.loads(registry.read_text())
        data["projects"][0]["auto"] = "false"
        for contents in (json.dumps(data), "null", "{"):
            registry.write_text(contents)
            with self.assertRaises(ValueError):
                self.projects.match(str(root))
            with self.assertRaises(ValueError):
                self.connect(root)
            self.assertEqual(registry.read_text(), contents)

    def test_no_linked_or_public_provider_can_grant_or_replace_permissions(self):
        root = self.checkout()
        self.connect(root)
        registry = self.store / "projects.json"
        alias = self.base / "alias"
        alias.symlink_to(self.store)
        with self.assertRaises(ValueError):
            Projects(alias).list()
        self.store.chmod(0o755)
        with self.assertRaises(ValueError):
            self.projects.list()
        self.store.chmod(0o700)
        registry.chmod(0o644)
        with self.assertRaises(ValueError):
            self.projects.list()
        registry.chmod(0o600)
        os.link(registry, self.store / "linked")
        with self.assertRaises(ValueError):
            self.projects.list()
        original = registry.rename(self.base / "original")
        registry.symlink_to(original)
        with self.assertRaises(ValueError):
            self.connect(root)
        self.assertTrue(registry.is_symlink())
