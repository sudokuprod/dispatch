"""Local selection and one-time trust through the dashboard on an empty HOME."""

import http.client
import json
import os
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

    def checked(self, path, state="pass", *, ready=False):
        deadline = time.monotonic() + 12
        while True:
            raw = self.get(path)
            self.assertNotIn("check.py", raw)
            result = self.public(raw)["result"]
            if (result and not result["queued"] and result["check"]["state"] == state
                    and (not ready or result["preview"]["state"] == "ready")):
                return result
            self.assertLess(time.monotonic(), deadline, result)
            time.sleep(0.08)

    def assert_unconnected(self):
        self.assertEqual(self.view()["projects"], [])
        self.assertFalse((self.home / "runs").exists())

    def test_custom_checkout_waits_for_terminal_and_clears_notice_after_connection(self):
        # A nonstandard site needs both commands. The browser cannot supply either.
        (self.repo / "index.html").rename(self.repo / "home.html")
        (self.repo / "check.py").write_text("from pathlib import Path\nPath.home().joinpath('ran').touch()")
        with self.dashboard("--project", self.repo, "--no-open"):
            setup = self.view()["setup"]
            self.assertTrue(setup["needsCommands"])
            self.assertIsNone(setup["proposal"])
            self.assertIn("terminal", setup["notice"])
            for field in ("preview", "check", "commands", "path"):
                self.post("/api/setup/choose", 400, {field: PRIVATE})
            self.assertFalse(self.view()["projects"])
            self.assertFalse((self.home / "ran").exists())
            subprocess.run([*CLI, "connect", self.repo, "--check", "python3 -B check.py",
                            "--preview", "python3 serve.py --bind 127.0.0.1 --port {port}", "--yes"],
                           cwd=self.root, env=self.env, check=True, capture_output=True, timeout=15)
            self.assertTrue((self.home / "ran").exists())
            after = self.view()
            self.assertEqual(len(after["projects"]), 1)
            self.assertFalse(after["setup"]["notice"])
            self.assertFalse(after["setup"]["needsCommands"])

    def test_picker_reports_incomplete_setup_without_an_approval_ticket(self):
        (self.repo / "package.json").write_text('{"scripts":{"test":"vitest run"}}')
        with self.dashboard("--no-open", cli=[*CLI[:-1], "-c", PICKER, CLI[-1]]):
            for _ in range(2):
                self.post("/api/setup/choose")
                self.assertIsNone(self.proposal())
            state = self.view()
            self.assertTrue(state["setup"]["needsCommands"])
            self.assertIn("terminal", state["setup"]["notice"])
            self.assertEqual(state["projects"], [])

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
                self.post(path + "/auto", 400, {"startPreview": True, key: PRIVATE})
            for invalid in (None, 0, 1, "true", [], {}):
                self.post(path + "/manual", 400, {"startPreview": invalid})
            self.post("/api/setup/" + "0" * 32 + "/auto", 409)
            self.assertEqual(self.proposal(), proposal)
            self.assert_unconnected()
            key = self.post(path + "/auto")["id"]
            self.post(path + "/auto", 409)
            self.post(path + "/manual", 409)
            self.assertIsNone(self.proposal())
            result = self.checked("/api/projects/" + key)
            self.assertTrue(result["auto"])
            self.assertEqual(result["preview"]["state"], "off")
            self.assertEqual(result["rev"], self.revision)
            self.assertEqual((self.home / "runs").read_text().splitlines(), ["Original"])
            self.assertNotIn("check.py", self.get())

    def test_folder_approval_starts_a_working_preview_without_a_browser_start_request(self):
        with self.dashboard("--no-open", cli=[*CLI[:-1], "-c", PICKER, CLI[-1]]):
            self.post("/api/setup/choose")
            self.assertIsNone(self.proposal())
            self.post("/api/setup/choose")
            path = "/api/setup/" + self.proposal()["ticket"] + "/auto"
            self.assert_unconnected()
            key = self.post(path, payload={"startPreview": True})["id"]
            result = self.checked("/api/projects/" + key, ready=True)
            self.assertTrue(result["auto"])
            url = urlsplit(result["preview"]["url"])
            self.assertEqual((url.hostname, url.port), ("127.0.0.1", result["preview"]["port"]))
            with closing(http.client.HTTPConnection(url.hostname, url.port, timeout=5)) as client:
                client.request("GET", url.path)
                with client.getresponse() as response:
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.read(), b"Original")
            self.assertEqual((self.home / "runs").read_text().splitlines(), ["Original"])

    def test_failed_or_unrequested_first_preview_stays_off(self):
        for page, requested, state in (("Broken", True, "fail"), ("Original", False, "pass")):
            (self.repo / "index.html").write_text(page)
            with self.subTest(page=page), self.dashboard("--project", self.repo, "--no-open"):
                path = "/api/setup/" + self.proposal()["ticket"] + "/auto"
                key = self.post(path, payload={"startPreview": requested})["id"]
                result = self.checked("/api/projects/" + key, state)
                self.assertEqual(result["preview"]["state"], "off")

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

    def node_fixture(self):
        manifest = {"scripts": {"dev": "next dev -p 3000", "test": "vitest run"}}
        (self.repo / "package.json").write_text(json.dumps(manifest))
        (self.repo / ".gitignore").write_text("node_modules/\n")
        self.git("add", ".")
        self.git("commit", "-qm", "Node app")
        manager = self.home / "npm"
        manager.write_text("""#!/bin/sh
set -eu
[ "$*" = "run test" ]
exec python3 -BS check.py
""")
        manager.chmod(0o755)
        self.env["PATH"] = str(self.home) + os.pathsep + self.env["PATH"]

    def prepare_node(self, repo):
        folder = repo / "node_modules" / ".bin"
        folder.mkdir(parents=True)
        executable = folder / "next"
        executable.write_text("""#!/bin/sh
set -eu
[ "$*" = "dev --hostname 127.0.0.1 --port $PORT" ]
exec python3 -BS -m http.server "$PORT" --bind 127.0.0.1
""")
        executable.chmod(0o755)

    def test_unprepared_node_fork_does_not_run_or_fail_until_ready(self):
        self.node_fixture()
        self.prepare_node(self.repo)
        peer = self.root / "sample app-new"
        with self.dashboard("--project", self.repo, "--no-open"):
            ticket = self.proposal()["ticket"]
            key = self.post("/api/setup/" + ticket + "/auto")["id"]
            original = "/api/projects/" + key
            version = self.checked(original)["token"]
            added = self.post(original + "/fork", payload={"name": "new", "startPreview": True},
                              **{"X-Dispatch-Version": version})
            path = "/api/projects/" + added["id"]
            pending = self.public(self.get(path))["result"]
            self.assertEqual(pending["check"], {"state": "setup"})
            self.assertIn("npm", pending["setup"])
            self.assertTrue(pending["startPreview"])
            self.assertEqual(pending["branch"], "dispatch/new")
            self.post(path + "/start", 409)
            self.assertEqual(self.post(path + "/check")["result"]["kind"], "preparation")
            self.assertFalse((peer / "node_modules").exists())
            self.assertEqual((self.home / "runs").read_text().splitlines(), ["Original"])
            self.prepare_node(peer)
            self.assertEqual(self.public(self.get(path))["result"]["setup"], "")
            self.post(path + "/check")
            self.checked(path, ready=True)
            self.post(path + "/stop")
            self.post(path + "/check")
            self.assertEqual(self.checked(path)["preview"]["state"], "off")
            self.assertEqual((self.home / "runs").read_text().splitlines(), ["Original"] * 3)
            self.assertEqual(self.checked(original)["token"], version)

    def test_missing_node_dependencies_survive_restart_without_implicit_preview(self):
        self.node_fixture()
        with self.dashboard("--project", self.repo, "--no-open"):
            ticket = self.proposal()["ticket"]
            key = self.post("/api/setup/" + ticket + "/manual", payload={"startPreview": True})["id"]
            path = "/api/projects/" + key
            self.assertEqual(self.public(self.get(path))["result"]["kind"], "preparation")
            self.assertFalse((self.home / "runs").exists())
        with self.dashboard("--no-open"):
            self.assertFalse(self.public(self.get(path))["result"]["startPreview"])
            self.prepare_node(self.repo)
            self.post(path + "/check")
            self.assertEqual(self.checked(path)["preview"]["state"], "off")

    def test_node_cli_distinguishes_preparation_from_a_failed_check(self):
        self.node_fixture()
        run = subprocess.run([*CLI, "connect", self.repo, "--yes"], cwd=self.root, env=self.env,
                             capture_output=True, text=True, timeout=10)
        self.assertEqual(run.returncode, 2)
        self.assertIn("No check has run", run.stdout)
        self.assertIn("recheck", run.stdout)
        self.assertFalse((self.home / "runs").exists())
        self.prepare_node(self.repo)
        subprocess.run([*CLI, "recheck", self.repo], cwd=self.root, env=self.env,
                       check=True, capture_output=True, timeout=10)
        self.assertEqual((self.home / "runs").read_text().splitlines(), ["Original"])

    def test_fixed_port_folder_uses_checkout_cli_and_reviewed_package_check(self):
        package = self.repo / "package.json"
        package.write_text(json.dumps({"scripts": {"dev": "next dev --port 3300", "test": "vitest run"}}))
        (self.repo / "pnpm-lock.yaml").touch()
        # Stand-ins keep the test independent of Node and any package registry.
        local = self.repo / "node_modules" / ".bin"
        local.mkdir(parents=True)
        preview = local / "next"
        preview.write_text("""#!/bin/sh
set -eu
[ "$*" = "dev --hostname 127.0.0.1 --port $PORT" ]
[ -s "$HOME/runs" ]
exec python3 -BS -m http.server "$PORT" --bind 127.0.0.1
""")
        preview.chmod(0o755)
        manager = self.home / "pnpm"
        manager.write_text("""#!/bin/sh
set -eu
[ "$*" = "run test" ]
[ "$CI" = 1 ]
[ "$npm_config_offline" = true ]
exec python3 -BS check.py
""")
        manager.chmod(0o755)
        self.env["PATH"] = str(self.home) + os.pathsep + self.env["PATH"]
        with self.dashboard("--no-open", cli=[*CLI[:-1], "-c", PICKER, CLI[-1]]):
            self.post("/api/setup/choose")
            self.assertIsNone(self.proposal())
            self.post("/api/setup/choose")
            proposal = self.proposal()
            self.assertEqual((proposal["stack"], proposal["check"]), ("Next.js", "pnpm run test"))
            self.assertEqual(proposal["preview"], "./node_modules/.bin/next dev --hostname 127.0.0.1 --port {port}")
            self.assert_unconnected()
            path = "/api/setup/" + proposal["ticket"] + "/auto"
            key = self.post(path, payload={"startPreview": True})["id"]
            result = self.checked("/api/projects/" + key, ready=True)
            self.assertTrue(result["auto"])
            self.assertEqual((self.home / "runs").read_text().splitlines(), ["Original"])
            self.assertIn("--port 3300", package.read_text())

    def test_matching_recipe_still_requires_new_approval_if_manifest_changes(self):
        package = self.repo / "package.json"
        package.write_text(json.dumps({"scripts": {"dev": "next dev -p 3200", "test": "vitest run"}}))
        with self.dashboard("--project", self.repo, "--no-open"):
            path = "/api/setup/" + self.proposal()["ticket"] + "/auto"
            package.write_text(package.read_text().replace("3200", "3000"))
            self.post(path, 409, {"startPreview": True})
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

    def test_disconnect_before_launch_revokes_the_one_time_preview(self):
        pool = Previews()
        self.addCleanup(pool.close)
        service = Connections(self.root / "state", None, pool)
        self.addCleanup(service.close)
        setup = ProjectSetup(service, self.repo)
        with patch.object(service, "begin"):
            key = setup.decide(setup.view()["proposal"]["ticket"], "auto")["id"]
        project, = service.registry.list()
        start = pool.start

        def disconnect_then_start(*args, **kwargs):
            setup.disconnect(key)
            return start(*args, **kwargs)

        with patch.object(pool, "start", side_effect=disconnect_then_start), \
                patch("dispatch_core.previews._pick_port") as allocate, \
                patch("dispatch_core.connections.run_check", return_value=0):
            self.assertEqual(service.check(project, start_preview=True), "pass")
            self.assertEqual(service.registry.list(), [])
            allocate.assert_not_called()

    def test_reconnecting_during_a_check_runs_the_newest_registration_once(self):
        pool = Previews()
        self.addCleanup(pool.close)
        service = Connections(self.root / "state", None, pool)
        self.addCleanup(service.close)
        started, release = threading.Event(), threading.Event()

        def pause(*args):
            started.set()
            return 0 if release.wait(8) else 1

        def connect(mode, start_preview):
            setup = ProjectSetup(service, self.repo)
            ticket = setup.view()["proposal"]["ticket"]
            return setup.decide(ticket, mode, start_preview=start_preview)["id"]

        with patch("dispatch_core.connections.run_check", side_effect=pause) as run, \
                patch("dispatch_core.previews._pick_port") as launch, patch("dispatch_core.projects.time") as clock:
            # Registration order must survive a wall-clock correction.
            clock.time.side_effect = [300.0, 200.0, 100.0]
            try:
                key = connect("auto", True)
                self.assertTrue(started.wait(5))
                self.assertEqual(connect("auto", True), key)
                self.assertEqual(connect("manual", False), key)
                self.assertIsNone(service.detail(key))
                self.assertEqual(run.call_count, 1)
            finally:
                release.set()
            deadline = time.monotonic() + 8
            while service.list()[0]["queued"]:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.01)
            self.assertEqual(run.call_count, 2)
            launch.assert_not_called()
            result = service.detail(key)
            self.assertFalse(result["auto"])
            self.assertEqual(result["check"]["state"], "pass")
            self.assertEqual(service.results.metadata(key)["connected"], service.registry.list()[0]["connected"])

    def test_only_first_connection_retires_the_demo_prompt_across_restarts(self):
        with self.dashboard("--project", self.repo, "--no-open"):
            ticket = self.proposal()["ticket"]
            self.assertTrue(self.view()["firstRun"])
            key = self.post("/api/setup/" + ticket + "/manual")["id"]
            self.assertFalse(self.view()["firstRun"])
            self.checked("/api/projects/" + key)
            self.post("/api/projects/" + key + "/disconnect")
            empty = self.view()
            self.assertEqual(empty["projects"], [])
            self.assertFalse(empty["firstRun"])
        with self.dashboard("--no-open"):
            self.assertFalse(self.view()["firstRun"])

    def test_manual_project_can_fork_only_a_named_sibling_at_the_reviewed_version(self):
        peer = self.root / "sample app-review"
        with self.dashboard("--project", self.repo, "--no-open"):
            path = "/api/setup/" + self.proposal()["ticket"] + "/manual"
            key = self.post(path, payload={"startPreview": True})["id"]
            first = "/api/projects/" + key
            original = self.checked(first, ready=True)
            self.assertFalse(original["auto"])
            version = {"X-Dispatch-Version": original["token"]}
            fork = first + "/fork"
            payload = {"name": "review", "startPreview": True}
            self.post(fork, 409, payload)
            self.post(fork, 409, payload, **{"X-Dispatch-Version": "wrong"})
            self.post(fork, 409, {"name": "../review"}, **version)
            self.post(fork, 400, dict(payload, path=str(peer)), **version)
            self.post(fork, 400, dict(payload, check=PRIVATE), **version)
            self.post(fork, 400, dict(payload, startPreview=1), **version)
            self.assertFalse(peer.exists())
            self.assertEqual(self.git("branch", "--list", "dispatch/review"), "")
            second = "/api/projects/" + self.post(fork, payload=payload, **version)["id"]
            self.assertNotEqual(first, second)
            sibling = self.checked(second, ready=True)
            self.assertNotEqual(sibling["preview"]["port"], original["preview"]["port"])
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
