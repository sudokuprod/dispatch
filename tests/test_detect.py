"""Offline recipe discovery and real loopback static previews."""

import http.client
import json
import os
import shlex
import subprocess
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from dispatch_core.detect import current_static, detect
from dispatch_core.previews import Previews
from dispatch_core.workspace import recipe


class DetectionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="dispatch detect ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.package = self.root / "package.json"

    def manifest(self, scripts, **fields):
        self.package.write_text(json.dumps(dict(scripts=scripts, **fields)), encoding="utf-8")

    def test_node_suggestions_only_use_known_scripts_and_never_execute_code(self):
        for name, script, lock, expected in (
            ("Vite", "vite", "package-lock.json", "npm run dev -- --host 127.0.0.1 --port {port} --strictPort"),
            ("Vite", "vite dev", "pnpm-lock.yaml", "pnpm run dev --host 127.0.0.1 --port {port} --strictPort"),
            ("Next.js", "next dev --turbo", "yarn.lock", "yarn run dev --hostname 127.0.0.1 --port {port}"),
            ("Astro", "astro dev", "pnpm-lock.yaml", "pnpm run dev --host 127.0.0.1 --port {port}"),
        ):
            with self.subTest(script=script, lock=lock):
                self.manifest({"dev": script, "check": "custom command", "build": "other", "test": "other"})
                marker = self.root / lock
                marker.touch()
                with patch("subprocess.Popen", side_effect=AssertionError("unexpected project execution")):
                    info = detect(self.root)
                marker.rename(self.root / "ignored")
                self.assertEqual((info["stack"], info["preview"]), (name, expected))
                self.assertEqual(info["check"], expected.split()[0] + " run check")
                self.assertFalse(info["smoke"])
                recipe(info["preview"], info["check"], info["route"])

    def test_existing_bindings_use_one_local_executable_and_one_private_port(self):
        for script, expected in (
            ("next dev --port 3300", "next dev --hostname 127.0.0.1 --port {port}"),
            ("next dev --webpack -p 4000 -H 0.0.0.0", "next dev --webpack --hostname 127.0.0.1 --port {port}"),
            ("next dev --hostname=localhost --turbopack", "next dev --turbopack --hostname 127.0.0.1 --port {port}"),
            ("vite --port=10000", "vite --host 127.0.0.1 --port {port} --strictPort"),
            ("vite --host 0.0.0.0", "vite --host 127.0.0.1 --port {port} --strictPort"),
            ("vite serve --strictPort --port 5173 --force", "vite --force --host 127.0.0.1 --port {port} --strictPort"),
            ("vite --host --port 5173", "vite --host 127.0.0.1 --port {port} --strictPort"),
            ("astro dev --host", "astro dev --host 127.0.0.1 --port {port}"),
            ("astro dev --host localhost --port 4321", "astro dev --host 127.0.0.1 --port {port}"),
        ):
            with self.subTest(script=script):
                self.manifest({"dev": script, "test": "vitest run"}, packageManager="pnpm@9.0.0")
                original = self.package.read_bytes()
                with patch("subprocess.Popen", side_effect=AssertionError("unexpected execution")):
                    info = detect(self.root)
                self.assertEqual(info["preview"], "./node_modules/.bin/" + expected)
                self.assertEqual(info["check"], "pnpm run test")
                self.assertFalse(info["smoke"])
                recipe(info["preview"], info["check"], info["route"])
                self.assertEqual(self.package.read_bytes(), original)

    def test_custom_dev_keeps_check_suggestion_but_never_guesses_a_replacement(self):
        for suffix in ("--port", "--port=", "--port 0", "--port 65536", "--port １２", "-p $PORT",
                       "-p 80 --port 81", "--port 80; echo x", "--port 80 && echo x", "--port 80\\nexit",
                       "--hostname", "--port 80 --hostname example.org", "--hostname ::1 -H localhost", "--port 80 --unknown",
                       "--port 80 --turbo --webpack", "--port 80 --", "--port 80 --port=81"):
            with self.subTest(suffix=suffix):
                self.manifest({"dev": "next dev " + suffix, "check": "custom"})
                info = detect(self.root)
                self.assertEqual((info["preview"], info["check"]), ("", "npm run check"))
        for hook in ("predev", "postdev"):
            self.manifest({"dev": "next dev --port 3000", hook: "custom", "test": "vitest run"})
            self.assertEqual(detect(self.root)["preview"], "")

    def test_unknown_ambiguous_or_incomplete_js_requires_overrides(self):
        self.manifest({"dev": "vite", "test": "vitest run"}, packageManager="pnpm@9.0.0")
        self.assertEqual(detect(self.root)["check"], "pnpm run test")
        (self.root / "yarn.lock").touch()
        self.assertEqual(detect(self.root)["preview"], "")
        self.manifest({"dev": "next dev", "test": "echo 'no test specified' && exit 1", "build": "next build"})
        info = detect(self.root)
        self.assertEqual(info["check"], "yarn run build")
        self.assertTrue(info["smoke"])
        self.manifest({"dev": "vite", "test": "vitest"})
        self.assertEqual(detect(self.root)["check"], "")
        for command in ("custom", "vite && something", "next build", "vite --port=$PORT",
                        "vite --host example.org", "astro preview", "vite --open", "vite\n--force",
                        "vite custom", "next dev -p3000"):
            with self.subTest(command=command):
                self.manifest({"dev": command, "check": "custom"})
                self.assertEqual(detect(self.root)["preview"], "")

    def test_missing_and_malformed_manifests(self):
        for content in (None, b"{", b"[]", b'{"scripts":[]}', b"\xff", b" " * (1 << 20) + b"{}"):
            if content:
                self.package.write_bytes(content)
            info = detect(self.root)
            self.assertEqual((info["stack"], info["preview"], info["check"]), ("Unknown", "", ""))
            self.assertIn("--check", " ".join(info["notes"]))
            self.assertIn("--preview", " ".join(info["notes"]))
        other = self.package.rename(self.root / "other.json")
        self.package.symlink_to(other)
        self.assertEqual(detect(self.root)["stack"], "Unknown")

    def test_only_exact_built_in_html_commands_are_portable(self):
        (self.root / "index.html").write_text("Example")
        detected = detect(self.root)
        prior = ["/previous/bin/python3.9", "-IBS", "/old zip/dispatch_core/static_site.py", "--site", "."]
        preview = prior + ["--port", "{port}"]
        check = prior + ["--check"]
        self.assertEqual(current_static(preview), shlex.split(detected["preview"]))
        self.assertEqual(current_static(check, check=True), shlex.split(detected["check"]))
        self.assertEqual(current_static(preview, check=True), preview)
        self.assertEqual(current_static(check), check)
        for index, value in ((0, "python3"), (0, "/custom/tool"), (1, "-B"),
                             (2, "dispatch_core/static_site.py"), (2, "/other/static_site.py"),
                             (2, "/old/../dispatch_core/static_site.py"), (3, "--root"), (4, "private"),
                             (5, "--socket"), (6, "8080")):
            custom = preview.copy()
            custom[index] = value
            self.assertEqual(current_static(custom), custom)
        self.assertEqual(current_static(preview + ["--other"]), preview + ["--other"])

    def test_static_detection_prefers_public_and_explicit_project_check(self):
        (self.root / "index.html").write_text("wrong page")
        (self.root / "public").mkdir()
        (self.root / "public/index.html").write_text("public")
        (self.root / "check.py").write_text("raise SystemExit(4)")
        info = detect(self.root)
        self.assertEqual(info["stack"], "Static HTML")
        self.assertIn("public", shlex.split(info["preview"]))
        self.assertEqual(shlex.split(info["check"])[-1], "check.py")
        self.assertFalse(info["smoke"])

    def test_static_smoke_requires_nonempty_regular_html(self):
        index = self.root / "index.html"
        index.write_text("   ")
        info = detect(self.root)
        self.assertTrue(info["smoke"])
        command = shlex.split(info["check"])

        def check():
            return subprocess.run(command, cwd=self.root, timeout=5, stderr=subprocess.DEVNULL).returncode

        self.assertNotEqual(check(), 0)
        index.write_text("Some page")
        self.assertEqual(check(), 0)
        index.rename(self.root / "other.html")
        index.symlink_to("other.html")
        self.assertNotEqual(check(), 0)
        self.assertEqual(detect(self.root)["stack"], "Unknown")

    def test_static_preview_serves_only_allowed_site_assets(self):
        site = self.root / "public"
        site.mkdir()
        (site / "index.html").write_text("Site")
        (site / "assets").mkdir()
        (site / "assets/main.css").write_text("body {}")
        (site / "assets/no-list").mkdir()
        (site / ".git").mkdir()
        (site / ".git/index.html").write_text("hidden")
        (site / ".env").write_text("hidden")
        (site / "package.json").write_text("{}")
        (site / "assets/credentials.js").write_text("hidden")
        (self.root / "outside.html").write_text("hidden")
        (site / "linked.html").symlink_to(self.root / "outside.html")
        (site / "away").symlink_to(self.root)
        os.link(self.root / "outside.html", site / "alias.html")
        os.mkfifo(site / "pipe.js")
        port = self.start_preview()

        def request(path, **headers):
            with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=2)) as conn:
                conn.request("GET", path, headers=headers)
                with conn.getresponse() as response:
                    return response.status, response.read()

        self.assertEqual(request("/"), (200, b"Site"))
        self.assertEqual(request("/assets/main.css?version=1"), (200, b"body {}"))
        self.assertEqual(request("/", Host="not.local")[0], 403)
        for path in ("/assets/", "/assets/no-list/", "/linked.html", "/alias.html", "/.git/",
                     "/%2Egit/", "/.env", "/assets/credentials.js", "/package.json", "/pipe.js",
                     "/%2E%2E/outside.html", "/away/outside.html", "/%00.html"):
            with self.subTest(path=path):
                self.assertEqual(request(path)[0], 404)

    def test_repository_root_never_exposes_arbitrary_project_scripts(self):
        for file in ("index.html", "app.js", "vite.config.js", "build.js", "check.py", "main.html"):
            (self.root / file).write_text(file)
        port = self.start_preview()
        for path, code in (("/", 200), ("/app.js", 200), ("/vite.config.js", 404),
                           ("/build.js", 404), ("/check.py", 404), ("/main.html", 404)):
            with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=2)) as client:
                client.request("HEAD", path)
                with client.getresponse() as response:
                    self.assertEqual((response.status, response.read()), (code, b""))

    def start_preview(self):
        pool = Previews()
        self.addCleanup(pool.close)
        info = detect(self.root)
        args = recipe(info["preview"], info["check"], info["route"])
        pool.start("sample", self.root, args["preview"], args["route"], "checked")
        deadline = time.monotonic() + 6
        while pool.status("sample")["state"] == "starting" and time.monotonic() < deadline:
            time.sleep(0.03)
        pool.confirm("sample", "checked")
        return pool.status("sample")["port"]
