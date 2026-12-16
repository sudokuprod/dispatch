"""Two synthetic hook streams, two actual Git checkouts and real HTTP previews."""

import json
import subprocess
import time
from urllib.parse import urlsplit

from tests.test_live import CLI, PRIVATE, LiveCase
from tools import accept


# Both client processes deliberately use the same upstream identity.
UPSTREAM = "7e23f833-c60a-4922-90da-f26bdb91fd51"
CHECK = """
from pathlib import Path
page = Path('index.html').read_text()
with (Path.home() / Path.cwd().name).open('a') as trace:
    print(page, file=trace)
raise SystemExit(0 if page.endswith('</h1>') else 1)
"""


class MixedDashboardTest(LiveCase):
    def setUp(self):
        super().setUp()
        self.env.update(PATH=accept.PATH, TMPDIR=str(self.root), PYTHONUTF8="1", PYTHONNOUSERSITE="1")

    def project(self, name, client):
        folder = self.root / name
        folder.mkdir()
        (folder / "index.html").write_text("<h1>Initial</h1>")
        (folder / "check.py").write_text(CHECK)
        git = ("git", "-C", folder, "-c", "user.name=Test", "-c", "user.email=t@example.invalid")
        for args in (("init", "-qb", "main"), ("add", "."), ("commit", "-qm", "Initial")):
            accept.output(self.env, *git, *args)
        accept.output(self.env, *CLI, "connect", folder, "--yes")
        accept.output(self.env, *CLI, "agent", "add", client, folder)
        return folder

    def hook(self, provider, folder, event, **fields):
        env = self.env.copy()
        data = dict(fields, session_id=UPSTREAM)
        if provider == "claude":
            data.update(hook_event_name=event, cwd=str(folder), prompt=PRIVATE, last_assistant_message=PRIVATE)
        else:
            data.update(event=event, workspace=str(folder))
            env.update(DISPATCH_CODEWHALE_HOOK=event, DEEPSEEK_SESSION_ID=UPSTREAM, DEEPSEEK_WORKSPACE=str(folder))
        proc = subprocess.run([*CLI, "agent", "hook", provider], cwd=folder, env=env, input=json.dumps(data),
                              capture_output=True, text=True, timeout=accept.TIMEOUT)
        self.assertNotIn(PRIVATE, proc.stdout + proc.stderr)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def checked(self, path, state="pass"):
        deadline = time.monotonic() + accept.TIMEOUT
        while time.monotonic() < deadline:
            detail = json.loads(self.get(path))
            result = detail["result"]
            if result and not result["queued"] and result["check"]["state"] == state:
                self.assertFalse(result["stale"] or result["smoke"])
                if state != "pass" or result["preview"]["state"] == "ready":
                    return detail
            time.sleep(.1)
        self.fail(f"No automatic {state} result for {path}")

    def post(self, path, action):
        code, raw = accept.request(self.origin + path + "/" + action, {}, origin=self.origin)
        self.assertEqual(code, 200)
        for marker in (PRIVATE, UPSTREAM, str(self.root)):
            self.assertNotIn(marker.encode(), raw)
        return json.loads(raw)["result"]["preview"]

    def preview(self, path, expected):
        item = self.post(path, "open")
        url = urlsplit(item["url"])
        self.assertEqual((url.hostname, url.port), (accept.HOST, item["port"]))
        self.assertEqual(accept.get(item["url"]), expected.encode())
        return url.port

    def test_external_turns_trigger_independent_checks_and_previews_without_codex(self):
        left = self.project("West coast", "claude")
        right = self.project("East coast", "deepseek")
        with self.dashboard():
            self.hook("claude", left, "UserPromptSubmit")
            self.hook("deepseek", right, "session_busy", to="in_progress")
            view = json.loads(self.get())
            self.assertEqual((view["source"], view["state"], view["agents"]["codex"]),
                             ("agents", "connected", "missing"))
            self.assertEqual({row["status"] for row in view["sessions"]}, {"working"})
            keys = {row["provider"]: row["id"] for row in view["sessions"]}
            self.assertEqual(set(keys), {"claude", "deepseek"})
            self.assertEqual(len(set(keys.values())), 2)
            self.assertNotIn(UPSTREAM, json.dumps(view))
            a, b = ["/api/sessions/" + keys[name] for name in ("claude", "deepseek")]

            broken, fixed, other = "<h1>West", "<h1>West</h1>", "<h1>East</h1>"
            (left / "index.html").write_text(broken)
            (right / "index.html").write_text(other)
            self.hook("claude", left, "PostToolUseFailure", tool_name="Bash", tool_use_id="c1",
                      tool_input={"command": "pytest"}, error="Exit code 1\n1 failed, 3 passed in 1.2s\n" + PRIVATE)
            self.hook("deepseek", right, "tool_call_after", tool_name="bash", tool_call_id="c1", schema_version=1,
                      execution_receipt=dict(schema_version=1, execution="started", completion="completed",
                                             command="pytest", cwd=str(right), exit_code=0,
                                             stdout="2 passed in 0.4s", stderr=PRIVATE))
            self.hook("claude", left, "Stop")
            self.hook("deepseek", right, "turn_end", model_backed=True, turn_id="d1", status="completed")
            failed = self.checked(a, "fail")
            self.assertIsNone(failed["result"]["preview"]["url"])
            passed = self.checked(b)
            self.assertIn("pass", [e["state"] for e in passed["feed"]["entries"] if e["kind"] == "check"])
            east = self.preview(b, other)

            self.hook("claude", left, "UserPromptSubmit")
            (left / "index.html").write_text(fixed)
            self.hook("claude", left, "PostToolUse", tool_name="Edit", tool_use_id="c2",
                      tool_input={"file_path": str(left / "index.html"), "new_string": PRIVATE}, tool_response={})
            self.hook("claude", left, "PostToolUse", tool_name="Bash", tool_use_id="c3",
                      tool_input={"command": "pytest"}, tool_response={"exitCode": 0, "stdout": "4 passed in 1s"})
            self.hook("claude", left, "Stop")
            entries = self.checked(a)["feed"]["entries"]
            self.assertTrue(any(f["path"] == "index.html" for e in entries for f in e.get("files", [])))
            checks = [e for e in entries if e["kind"] == "check"]
            self.assertEqual([e["state"] for e in checks], ["fail", "pass"])
            self.assertTrue(checks[-1]["recovered"] and checks[-1]["afterEdits"])
            self.assertEqual([e["state"] for e in entries if e["kind"] == "verification"], ["fail", "pass"])
            west = self.preview(a, fixed)
            self.assertNotEqual(west, east)
            self.assertEqual(self.post(a, "stop")["state"], "off")
            accept.wait_for(lambda: accept.closed(west), "West preview still listening")
            self.assertEqual(self.preview(b, other), east)
            self.assertEqual(self.post(b, "stop")["state"], "off")
            accept.wait_for(lambda: accept.closed(east), "East preview still listening")

        self.assertEqual((self.home / left.name).read_text().splitlines(), ["<h1>Initial</h1>", broken, fixed])
        self.assertEqual((self.home / right.name).read_text().splitlines(), ["<h1>Initial</h1>", other])
        self.assertFalse(self.codex.exists())
        for record in self.home.rglob("*.json"):
            self.assertNotIn(PRIVATE, record.read_text())
            self.assertNotIn(UPSTREAM, record.read_text())
