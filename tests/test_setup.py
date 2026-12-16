"""Local selection and one-time trust through the dashboard on an empty HOME."""

import http.client
import json
import subprocess
import sys
import threading
import time
from contextlib import closing
from unittest.mock import patch
from urllib.parse import urlsplit

from dispatch_core.connections import Connections
from dispatch_core.previews import Previews
from dispatch_core.setup import ProjectSetup
from tests.test_live import CLI, PRIVATE, LiveCase
from tests.test_standalone import CHECK


# The HTTP server and Git are real. Replace only the OS window in the child.
PICKER = """
import runpy, sys
from pathlib import Path

sys.argv = sys.argv[1:]
sys.path.insert(0, str(Path(sys.argv[0]).parent))
from dispatch_core import picker
picker.availability = lambda: True
picker.choose = iter([None, Path("sample app")]).__next__
runpy.run_path(sys.argv[0], run_name="__main__")
"""


class SetupTest(LiveCase):
    def setUp(self):
        super().setUp()
        self.repo = self.root / "sample app"
        self.repo.mkdir()
        (self.repo / "index.html").write_text("Original")
        (self.repo / "check.py").write_text(CHECK)
        self.git("init", "-qb", "main")
        self.git("add", ".")
        self.git("commit", "-qm", "Initial")
        self.revision = self.git("rev-parse", "HEAD")

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Test", "-c", "user.email=t@example.invalid", *args],
            cwd=self.repo, env=self.env, stdin=subprocess.DEVNULL, text=True, timeout=15,
        ).strip()

    def public(self, raw):
        for value in (PRIVATE, str(self.root), sys.executable, "static_site.py", '"commands"', '"argv"'):
            self.assertNotIn(value, raw)
        return json.loads(raw)

    def post(self, path, expected=200, payload=None, **headers):
        fields = {"Origin": self.origin, "X-Dispatch": "1", "Content-Type": "application/json", **headers}
        body = json.dumps({} if payload is None else payload)
        with closing(http.client.HTTPConnection("127.0.0.1", urlsplit(self.origin).port, timeout=10)) as client:
            client.request("POST", path, body, fields)
            with client.getresponse() as response:
                data = self.public(response.read().decode())
                self.assertEqual(response.status, expected, data)
                return data

    def view(self):
        return self.public(self.get())

    def proposal(self):
        deadline = time.monotonic() + 8
        while True:
            setup = self.view()["setup"]
            if not setup["choosing"]:
                return setup["proposal"]
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)

    def checked(self, path):
        deadline = time.monotonic() + 12
        while True:
            raw = self.get(path)
            self.assertNotIn("check.py", raw)
            result = self.public(raw)["result"]
            if result and not result["queued"] and result["check"]["state"] == "pass":
                return result
            self.assertLess(time.monotonic(), deadline, result)
            time.sleep(0.08)

    def assert_unconnected(self):
        self.assertEqual(self.view()["projects"], [])
        self.assertFalse((self.home / "runs").exists())

    def test_native_choice_and_both_forms_of_cancel(self):
        with self.dashboard("--no-open", cli=[*CLI[:-1], "-c", PICKER, CLI[-1]]):
            self.assertTrue(self.view()["setup"]["picker"])
            self.post("/api/setup/choose", 400, {"path": str(self.repo)})
            self.post("/api/setup/choose")
            self.assertIsNone(self.proposal())
            self.post("/api/setup/choose")
            proposal = self.proposal()
            self.assertEqual(proposal["name"], self.repo.name)
            self.post("/api/setup/choose", 409)
            path = "/api/setup/" + proposal["ticket"]
            self.post(path + "/cancel")
            self.assertIsNone(self.proposal())
            self.post(path + "/auto", 409)
            self.assert_unconnected()

    def test_only_one_local_confirmation_can_start_the_check(self):
        with self.dashboard("--project", self.repo, "--no-open"):
            proposal = self.proposal()
            self.assertEqual((proposal["name"], proposal["branch"], proposal["rev"], proposal["stack"]),
                             (self.repo.name, "main", self.revision, "Static HTML"))
            self.assertFalse(proposal["smoke"])
            self.assertRegex(proposal["ticket"], r"^[0-9a-f]{32}$")
            path = "/api/setup/" + proposal["ticket"]
            self.post(path + "/auto", 403, Origin="http://other.invalid")
            self.post(path + "/auto", 403, **{"X-Dispatch": "0"})
            for key in ("path", "check", "preview", "commands"):
                self.post(path + "/auto", 400, {key: PRIVATE})
            self.post("/api/setup/" + "0" * 32 + "/auto", 409)
            self.assertEqual(self.proposal(), proposal)
            self.assert_unconnected()
            key = self.post(path + "/auto")["id"]
            self.post(path + "/auto", 409)
            self.post(path + "/manual", 409)
            self.assertIsNone(self.proposal())
            result = self.checked("/api/projects/" + key)
            self.assertTrue(result["auto"])
            self.assertEqual(result["rev"], self.revision)
            self.assertEqual((self.home / "runs").read_text().splitlines(), ["Original"])
            self.assertNotIn("check.py", self.get())

    def test_confirmation_rechecks_script_checkout_identity_and_head(self):
        for change in ("script", "folder", "head"):
            with self.subTest(change=change), self.dashboard("--project", self.repo, "--no-open"):
                path = "/api/setup/" + self.proposal()["ticket"]
                if change == "script":
                    (self.repo / "check.py").write_text(CHECK + "\n# changed\n")
                elif change == "folder":
                    # Preserve the Git directory, commit and scripts but replace the root.
                    old = self.repo.rename(self.root / "previous")
                    self.repo.mkdir()
                    for child in old.iterdir():
                        child.rename(self.repo / child.name)
                else:
                    self.git("commit", "--allow-empty", "-qm", "Moved HEAD")
                self.post(path + "/manual", 409)
                self.assertIsNone(self.proposal())
                self.assert_unconnected()

    def test_node_proposal_never_shows_the_script_body_or_runs_it(self):
        scripts = {"dev": "vite", "check": "echo " + PRIVATE}
        (self.repo / "package.json").write_text(json.dumps({"scripts": scripts}))
        with self.dashboard("--project", self.repo, "--no-open"):
            proposal = self.proposal()
            self.assertEqual(proposal["stack"], "Vite")
            scripts["check"] = "echo changed"
            (self.repo / "package.json").write_text(json.dumps({"scripts": scripts}))
            self.post("/api/setup/" + proposal["ticket"] + "/auto", 409)
            self.assert_unconnected()

    def test_registration_matches_the_inspected_folder_git_directory_and_head(self):
        service = Connections(self.root / "state", None, None)
        self.addCleanup(service.close)
        connect = service.registry.connect

        def replace_then_connect(*args, **kwargs):
            # Move only after the proposal was rechecked, immediately before saving it.
            if change == "head":
                self.git("commit", "--allow-empty", "-qm", "Moved HEAD")
            else:
                target = self.repo if change == "folder" else self.repo / ".git"
                old = target.rename(self.root / change)
                target.mkdir()
                for child in old.iterdir():
                    child.rename(target / child.name)
            return connect(*args, **kwargs)

        for change in ("folder", "git", "head"):
            with self.subTest(change=change), patch.object(service, "begin") as begin:
                setup = ProjectSetup(service, self.repo)
                ticket = setup.view()["proposal"]["ticket"]
                with patch.object(service.registry, "connect", side_effect=replace_then_connect):
                    with self.assertRaisesRegex(ValueError, "checkout changed"):
                        setup.decide(ticket, "manual")
                self.assertEqual(service.registry.list(), [])
                begin.assert_not_called()

    def test_reconnecting_during_a_check_runs_the_newest_registration_once(self):
        pool = Previews()
        self.addCleanup(pool.close)
        service = Connections(self.root / "state", None, pool)
        self.addCleanup(service.close)
        started, release = threading.Event(), threading.Event()

        def pause(*args):
            started.set()
            return 0 if release.wait(8) else 1

        def connect(mode):
            setup = ProjectSetup(service, self.repo)
            return setup.decide(setup.view()["proposal"]["ticket"], mode)["id"]

        with patch("dispatch_core.connections.run_check", side_effect=pause) as run, \
                patch("dispatch_core.projects.time") as clock:
            # Registration order must survive a wall-clock correction.
            clock.time.side_effect = [300.0, 200.0, 100.0]
            try:
                key = connect("auto")
                self.assertTrue(started.wait(5))
                self.assertEqual(connect("auto"), key)
                self.assertEqual(connect("manual"), key)
                self.assertIsNone(service.detail(key))
                self.assertEqual(run.call_count, 1)
            finally:
                release.set()
            deadline = time.monotonic() + 8
            while service.list()[0]["queued"]:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.01)
            self.assertEqual(run.call_count, 2)
            result = service.detail(key)
            self.assertFalse(result["auto"])
            self.assertEqual(result["check"]["state"], "pass")
            self.assertEqual(service.results.metadata(key)["connected"], service.registry.list()[0]["connected"])

    def test_manual_project_can_fork_only_a_named_sibling_at_the_reviewed_version(self):
        peer = self.root / "sample app-review"
        with self.dashboard("--project", self.repo, "--no-open"):
            key = self.post("/api/setup/" + self.proposal()["ticket"] + "/manual")["id"]
            first = "/api/projects/" + key
            original = self.checked(first)
            self.assertFalse(original["auto"])
            version = {"X-Dispatch-Version": original["token"]}
            fork = first + "/fork"
            payload = {"name": "review"}
            self.post(fork, 409, payload)
            self.post(fork, 409, payload, **{"X-Dispatch-Version": "wrong"})
            self.post(fork, 409, {"name": "../review"}, **version)
            self.post(fork, 400, dict(payload, path=str(peer)), **version)
            self.post(fork, 400, dict(payload, check=PRIVATE), **version)
            self.assertFalse(peer.exists())
            self.assertEqual(self.git("branch", "--list", "dispatch/review"), "")
            second = "/api/projects/" + self.post(fork, payload=payload, **version)["id"]
            self.assertNotEqual(first, second)
            sibling = self.checked(second)
            self.assertFalse(sibling["auto"])
            self.assertEqual((sibling["rev"], sibling["branch"]), (self.revision, "dispatch/review"))
            self.assertTrue((peer / ".git").is_file())
            self.assertEqual((self.home / "runs").read_text().splitlines(), ["Original", "Original"])
            self.post(second + "/disconnect", 400, {"path": str(self.repo)})
            self.post(second + "/disconnect")
            self.get(second, 404)
            self.assertEqual([p["id"] for p in self.view()["projects"]], [key])
            self.assertEqual(self.checked(first)["token"], original["token"])
            self.assertTrue((peer / ".git").is_file())
            self.git("commit", "--allow-empty", "-qm", "Moved HEAD")
            self.post(fork, 409, {"name": "another"}, **version)
            self.assertFalse((self.root / "sample app-another").exists())
