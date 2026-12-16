"""An unpacked release, a new Git checkout and system Python. No Dispatch imports."""

import json
import shutil
import subprocess
import time
from urllib.parse import urlsplit

from tests.test_live import LiveCase
from tools import accept


CLI = ("python3", "-BS", str(accept.ROOT / "dispatch.py"))
ORIGINAL = b"<!doctype html><h1>Shipping schedule</h1>"
REPAIRED = b"<!doctype html><h1>Updated shipping schedule</h1>"


class FirstRunTest(LiveCase):
    def setUp(self):
        super().setUp()
        self.env = {"HOME": str(self.home), "PATH": accept.PATH, "TMPDIR": str(self.root),
                    "GIT_CONFIG_NOSYSTEM": "1", "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1"}
        for exe in ("codex", "dispatch"):
            self.assertIsNone(shutil.which(exe, path=self.env["PATH"]))
        self.repo = self.root / "Shipping schedule"
        self.trace = self.home / "checks"

    def project(self, page, script):
        self.page = self.repo / page
        self.page.parent.mkdir(parents=True)
        self.page.write_bytes(ORIGINAL)
        (self.repo / script).write_text(f"""
from pathlib import Path
html = Path({page!r}).read_bytes()
with (Path.home() / "checks").open("ab") as trace:
    trace.write(html + b"\\n")
raise SystemExit(0 if b"<h1>" in html and b"</h1>" in html else 1)
""")
        git = ("git", "-C", str(self.repo), "-c", "user.name=Test", "-c", "user.email=t@example.invalid")
        for args in (("init", "-qb", "main"), ("add", "."), ("commit", "-qm", "Initial")):
            accept.output(self.env, *git, *args)
        self.rev = accept.output(self.env, *git, "rev-parse", "HEAD")
        self.assertFalse(any(self.home.iterdir()))

    def post(self, path, status=200, **payload):
        code, raw = accept.request(self.origin + path, payload, origin=self.origin)
        self.assertEqual(code, status)
        return json.loads(raw)

    def checked(self, path, state="pass", *, ready=False):
        deadline = time.monotonic() + accept.TIMEOUT
        while time.monotonic() < deadline:
            result = json.loads(self.get(path))["result"]
            if result and not result["queued"] and result["check"]["state"] == state:
                self.assertEqual(result["rev"], self.rev)
                self.assertFalse(result["smoke"])
                if not ready or result["preview"]["state"] == "ready":
                    return result
                self.assertNotEqual(result["preview"]["state"], "error")
            time.sleep(0.05)
        self.fail(f"Timed out waiting for check={state}, preview required={ready}")

    def read_preview(self, path, content, route="/"):
        self.checked(path, ready=True)
        preview = self.post(path + "/open")["result"]["preview"]
        url = urlsplit(preview["url"])
        self.assertEqual((url.hostname, url.port, url.path), (accept.HOST, preview["port"], route))
        self.assertEqual(accept.get(preview["url"]), content)
        return url.port

    def stop_preview(self, path, port):
        self.assertEqual(self.post(path + "/stop")["result"]["preview"]["state"], "off")
        accept.wait_for(lambda: accept.closed(port), "Preview port still accepts connections")

    def test_from_folder_approval_to_repaired_preview(self):
        self.project("public/index.html", "check.py")
        launched = time.monotonic()
        with self.dashboard("--project", self.repo, "--no-open", cli=CLI):
            view = json.loads(self.get())
            self.assertEqual((view["state"], view["sessions"], view["projects"]), ("missing", [], []))
            proposal = view["setup"]["proposal"]
            self.assertEqual((proposal["name"], proposal["rev"]), (self.repo.name, self.rev))
            setup = "/api/setup/" + proposal["ticket"] + "/auto"
            self.assertFalse(self.trace.exists())

            approved = time.monotonic()
            path = "/api/projects/" + self.post(setup, startPreview=True)["id"]
            # The first preview must open without a separate start request.
            port = self.read_preview(path, ORIGINAL)
            opened = time.monotonic()
            timings = {"project_launch_to_preview_ms": round(1000 * (opened - launched), 1),
                       "project_approval_to_preview_ms": round(1000 * (opened - approved), 1)}
            print("\n" + json.dumps(timings), flush=True)

            broken = b"<!doctype html><h1>Missing end tag"
            self.page.write_bytes(broken)
            self.assertTrue(self.checked(path, "stale")["auto"])
            self.post(path + "/open", 409)
            self.post(path + "/check")
            failed = self.checked(path, "fail")
            self.assertFalse(failed["check"]["steps"][0]["ok"])
            self.assertIsNone(failed["preview"]["url"])
            self.post(path + "/open", 409)
            self.stop_preview(path, port)

            self.page.write_bytes(REPAIRED)
            self.post(path + "/check")
            self.checked(path)
            self.post(path + "/start")
            port = self.read_preview(path, REPAIRED)
            self.stop_preview(path, port)
            self.assertEqual(self.trace.read_bytes().splitlines(), [ORIGINAL, broken, REPAIRED])
        self.assertFalse((self.home / ".codex").exists())

    def test_explicit_commands_and_route_for_an_unrecognized_layout(self):
        self.project("site pages/report.html", "validate page.py")
        args = (*CLI, "connect", self.repo, "--no-auto", "--route", "/report.html",
                "--preview", "python3 -IBS -m http.server {port} --bind 127.0.0.1 --directory 'site pages'",
                "--check", "python3 -IBS 'validate page.py'")
        denied = subprocess.run(args, cwd=self.root, env=self.env, stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=accept.TIMEOUT)
        self.assertEqual(denied.returncode, 2)
        self.assertIn(b"--yes", denied.stderr)
        self.assertFalse(self.trace.exists())
        self.assertFalse(accept.output(self.env, *CLI, "projects"))

        accept.output(self.env, *args, "--yes")
        with self.dashboard("--no-open", cli=CLI):
            project, = json.loads(self.get())["projects"]
            self.assertFalse(project["auto"])
            path = "/api/projects/" + project["id"]
            self.assertEqual(self.checked(path)["preview"]["state"], "off")
            self.post(path + "/start")
            port = self.read_preview(path, ORIGINAL, "/report.html")
            self.stop_preview(path, port)
            self.assertEqual(self.trace.read_bytes().splitlines(), [ORIGINAL])
