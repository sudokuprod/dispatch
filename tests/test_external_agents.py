"""Black-box CLI adapters and checkout-bound verification."""

import json
import os
import shlex
import subprocess
import sys
from argparse import Namespace
from unittest.mock import patch

from dispatch_core.agents import Agents
from dispatch_core import agent_cli
from dispatch_core.connections import Connections
from dispatch_core.codex import CodexSessions
from dispatch_core.previews import Previews
from tests.test_live import CLI, LiveCase, PRIVATE
from tools import accept


class AgentTest(LiveCase):
    def setUp(self):
        super().setUp()
        self.repo = self.root / "Journal"
        self.repo.mkdir()
        (self.repo / "index.html").write_text("<h1>Original</h1>")
        (self.repo / "check.py").write_text(
            "from pathlib import Path\n"
            "with (Path.home() / 'checks').open('a') as f: print('checked', file=f)\n")
        self.git("init", "-qb", "main")
        self.git("add", ".")
        self.git("commit", "-qm", "Initial")
        self.state = self.home / "state"
        self.env.update(DISPATCH_RESULTS_DIR=str(self.state), PYTHONUTF8="1")
        self.cli("connect", self.repo, "--yes")
        self.agents = Agents(self.state)
        self.project = self.agents.projects.match(str(self.repo))

    def git(self, *args):
        return accept.output(self.env, "git", "-C", self.repo, "-c", "user.name=Test",
                             "-c", "user.email=t@example.invalid", *args)

    def cli(self, *args, data="", expected=0, env=None):
        p = subprocess.run([*CLI, *args], env=env or self.env, cwd=self.root, timeout=30,
                           capture_output=True, input=data, text=True)
        self.assertEqual(p.returncode, expected, p.stderr)
        self.assertNotIn(PRIVATE, p.stdout + p.stderr)
        return p.stdout

    def stream(self, *events, expected=0):
        payload = "".join(json.dumps(dict(session=PRIVATE, **e)) + "\n" for e in events)
        self.cli("agent", "stream", self.repo, data=payload, expected=expected)

    def scan(self):
        pool = Previews()
        with patch.dict(os.environ, self.env, clear=True):
            service = Connections(self.state, CodexSessions(), pool)
            try:
                service.scan()
                accept.wait_for(lambda: not service.jobs, "Check did not finish")
                return service.results.metadata(self.project["id"])
            finally:
                service.close()
                pool.close()

    def test_foreground_command_keeps_arguments_and_checkout_separate(self):
        data = "import sys, pathlib, os; assert 'GIT_DIR' not in os.environ; pathlib.Path('index.html').write_text(sys.argv[1])"
        self.cli("agent", "run", "--name", "Reviewer", self.repo, "--", sys.executable, "-BS", "-c",
                 data, "<h1>Two words</h1>", env=dict(self.env, GIT_DIR=str(self.home)))
        self.assertEqual((self.repo / "index.html").read_text(), "<h1>Two words</h1>")
        with self.dashboard():
            def ready():
                row, = json.loads(self.get())["sessions"]
                self.assertEqual((row["provider"], row["agent"], row["status"]), ("local", "Reviewer", "done"))
                detail = json.loads(self.get("/api/sessions/" + row["id"]))
                files = [f["path"] for e in detail["feed"]["entries"] for f in e.get("files", [])]
                self.assertEqual(files, ["index.html"])
                return detail["result"] and detail["result"]["preview"]["state"] == "ready"
            accept.wait_for(ready, "CLI preview missing")
        self.cli("agent", "run", self.repo, "--", sys.executable, "-c", "raise SystemExit(4)", expected=4)
        self.assertEqual(len((self.home / "checks").read_text().splitlines()), 2)
        self.assertIn("stopped", [s["status"] for s in self.agents.get()["sessions"].values()])

    def test_generated_command_is_executable_from_subdirectory_and_rooted_in_checkout(self):
        project_hook = self.cli("agent", "config", "deepseek", "--project")
        self.assertTrue(project_hook.startswith("[[hooks]]"))
        settings = json.loads(self.cli("agent", "add", "claude", self.repo))
        hook = settings["hooks"]["Stop"][0]["hooks"][0]["command"]
        folder = self.repo / "src"
        folder.mkdir()
        for event in ("UserPromptSubmit", "Stop"):
            if event == "Stop":
                (folder / "main.py").write_text("print(1)")
                (folder / ".env").write_text(PRIVATE)
            data = dict(hook_event_name=event, cwd=str(folder), session_id=PRIVATE, prompt=PRIVATE)
            p = subprocess.run(shlex.split(hook), cwd=folder, env=self.env, input=json.dumps(data),
                               text=True, capture_output=True, timeout=15)
            self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))
        key, = self.agents.get()["sessions"]
        feed = self.agents.feed(key, [], False)
        self.assertEqual([f["path"] for e in feed["entries"] for f in e.get("files", [])], ["src/main.py"])
        self.assertNotIn(".env", str(feed))

    def test_stream_cannot_supply_a_command_or_grant_a_green_check(self):
        self.stream({"type": "start"}, expected=2)
        self.cli("agent", "add", "custom", self.repo, "--name", "Worker")
        self.stream({"type": "start"}, {"type": "verification", "state": "pass"}, expected=2)
        command = dict(type="command", command="pytest", output="3 passed in 1.0s\n" + PRIVATE,
                       code=0, id="stable-id")
        self.stream(command, command, {"type": "edit", "path": "../" + PRIVATE},
                    {"type": "command", "command": "touch injected", "code": 0},
                    {"type": "finish"}, {"type": "finish"})
        key, = self.agents.get()["sessions"]
        rows = self.agents.feed(key, [], False)["entries"]
        self.assertEqual([e["kind"] for e in rows].count("check"), 1)
        self.assertNotIn("verification", [e["kind"] for e in rows])
        self.assertNotIn(PRIVATE, str(rows))
        self.assertEqual(self.scan()["owner"], key)
        self.scan()
        self.assertEqual(len((self.home / "checks").read_text().splitlines()), 2)
        self.assertFalse((self.repo / "injected").exists())
        for record in (self.state / "agents").glob("*.json"):
            for value in (PRIVATE, "touch injected", "passed in 1.0s"):
                self.assertNotIn(value, record.read_text())
        agent_id = self.cli("agent", "list").split()[0]
        self.cli("agent", "remove", agent_id)
        self.assertFalse(self.agents.get()["sessions"])
        self.stream({"type": "start"}, expected=2)

    def test_branch_switch_to_identical_commit_does_not_inherit_pending_check(self):
        self.cli("agent", "add", "custom", self.repo)
        self.stream({"type": "start"}, {"type": "finish"})
        self.git("checkout", "-qb", "other")
        self.scan()
        self.assertEqual((self.home / "checks").read_text().splitlines(), ["checked"])

    def test_project_reference_and_temporary_settings_do_not_edit_the_checkout(self):
        ref = "@" + self.project["id"]
        # An empty PATH exercises the missing-client path without starting a client.
        self.cli("agent", "launch", "claude", ref, expected=2, env=dict(self.env, PATH=""))
        self.assertFalse(self.agents.get()["sources"])
        settings = self.cli("agent", "add", "claude", ref)
        self.assertIn("Stop", json.loads(settings)["hooks"])
        with patch.dict(os.environ, self.env, clear=True), patch.object(agent_cli.shutil, "which", return_value="/mock/client"), \
                patch.object(agent_cli.os, "chdir") as cd, patch.object(agent_cli.os, "execve", side_effect=SystemExit) as run:
            with self.assertRaises(SystemExit):
                agent_cli.run(Namespace(operation="launch", state=None, folder=ref))
            cd.assert_called_once_with(str(self.repo))
            binary, argv, env = run.call_args.args
            self.assertEqual((binary, argv[:2]), ("/mock/client", ["/mock/client", "--settings"]))
            self.assertEqual(json.loads(argv[2]), json.loads(settings))
            self.assertEqual(env["PWD"], str(self.repo))
        self.assertFalse((self.repo / ".claude").exists())
        self.cli("disconnect", self.repo)
        self.cli("agent", "add", "custom", ref, expected=2)

    def test_removing_a_source_while_checking_disallows_preview(self):
        self.cli("agent", "add", "custom", self.repo)
        self.stream({"type": "start"}, {"type": "finish"})
        key, = self.agents.get()["sources"]

        def runner(*_):
            self.agents.remove(key)
            return 0

        with patch("dispatch_core.connections.run_check", side_effect=runner), \
                patch.object(Previews, "start", autospec=True, wraps=Previews.start) as start:
            self.scan()
            if start.called:
                self.assertFalse(start.call_args.kwargs["allowed"]())
        self.assertFalse(self.agents.get()["sources"])

    def test_manual_project_and_reconnect_need_a_new_approval(self):
        self.cli("connect", self.repo, "--yes", "--no-auto")
        self.cli("agent", "add", "custom", self.repo)
        self.stream({"type": "start"}, {"type": "finish"})
        self.scan()
        self.assertEqual(len((self.home / "checks").read_text().splitlines()), 2)
        self.cli("connect", self.repo, "--yes")
        self.stream({"type": "start"}, expected=2)
        self.cli("agent", "add", "custom", self.repo, expected=2)
        self.cli("agent", "add", "local", self.repo, "--name", "Dispatch", expected=2)
