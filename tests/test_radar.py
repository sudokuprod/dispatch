"""Offline inventory, private state and report attribution on disposable inputs."""

import json
import os
import stat
import subprocess
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from dispatch_core import radar
from dispatch_core.projects import Projects
from dispatch_core.source import git
from dispatch_core.workspace import recipe
from tests.test_live import CLI


PRIVATE = "never-echo-private-input"


class RadarTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="dispatch-radar-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.repo = self.base / "checkout"
        self.repo.mkdir()
        self.state = self.base / "private"
        self.key = str(uuid.uuid4())
        self.manifest = self.repo / "package.json"
        self.lock = self.repo / "package-lock.json"
        self.audit = self.base / "audit.json"
        self.outdated = self.base / "outdated.json"

    def inspect(self):
        result = radar.inspect_project(self.repo, self.state, self.key)
        self.assertNotIn(PRIVATE, json.dumps(result))
        self.assertNotIn(str(self.base), json.dumps(result))
        return result

    def load(self, **paths):
        result = radar.import_reports(self.repo, self.state, self.key, **paths)
        self.assertEqual(result, self.inspect())
        return result

    def npm(self):
        self.manifest.write_text(json.dumps({"dependencies": {"alpha": "^2.1.0"},
                                             "devDependencies": {"@scope/tool": "1.2.3"}}))
        self.lock.write_text(json.dumps({"lockfileVersion": 3, "packages": {
            "": {"dependencies": {"alpha": "^2.1.0"}},
            "node_modules/alpha": {"version": "2.2.1", "resolved": PRIVATE},
            "node_modules/@scope/tool": {"version": "1.2.3"},
            "node_modules/alpha/node_modules/helper": {"version": "0.2.0"}}}))
        (self.base / self.lock.name).write_bytes(self.lock.read_bytes())
        self.outdated.write_text(json.dumps({
            "alpha": {"current": "2.2.1", "latest": "3.1.0", "location": PRIVATE}}))
        self.audit.write_text(json.dumps({
            "auditReportVersion": 2, "metadata": {"vulnerabilities": {"total": 2}},
            "vulnerabilities": {
                "alpha": {"name": "alpha", "nodes": ["node_modules/alpha"],
                          "severity": "high", "via": [PRIVATE]},
                "helper": {"name": "helper", "nodes": ["node_modules/alpha/node_modules/helper"],
                           "severity": "critical", "via": [PRIVATE]}}}))

    def test_inventory_never_executes_project_or_contacts_registries(self):
        self.assertIsNone(self.inspect()["manifest"])
        self.npm()
        with patch("socket.socket", side_effect=AssertionError), patch("subprocess.Popen", side_effect=AssertionError):
            data = self.inspect()
        self.assertEqual((data["manager"], data["lockfile"], data["total"]), ("npm", self.lock.name, 2))
        alpha, tool = data["packages"]
        self.assertEqual((alpha["scope"], alpha["declared"], alpha["locked"]), ("runtime", "^2.1.0", "2.2.1"))
        self.assertEqual((tool["scope"], tool["name"]), ("dev", "@scope/tool"))
        self.assertEqual(data["audit"]["state"], "missing")
        self.assertEqual(data["outdated"]["state"], "missing")
        self.assertFalse(self.state.exists())

    def test_pnpm_reads_only_root_importer_in_multi_document_lock(self):
        self.manifest.write_text(json.dumps({"packageManager": "pnpm@11.0.0",
                                             "dependencies": {"alpha": "^2.1.0"},
                                             "devDependencies": {"@scope/tool": "1.2.3"}}))
        (self.repo / "pnpm-lock.yaml").write_text("""---
lockfileVersion: '9.0'
importers:
  .:
    packageManagerDependencies:
      pnpm:
        version: 11.0.0
packages:
  pnpm@11.0.0:
---
lockfileVersion: '9.0'
settings:
  autoInstallPeers: true
importers:
  .:
    dependencies:
      alpha:
        specifier: ^2.1.0
        version: 2.2.1(other@1.2.3)
    devDependencies:
      '@scope/tool':
        specifier: '1.2.3'
        version: '1.2.3(@types/node@20.0.0)'
  unrelated:
    dependencies:
      alpha:
        version: 9.0.0
packages:
  alpha@4.0.0:
    dependencies:
      alpha: 4.0.0
""")
        view = self.inspect()
        self.assertEqual((view["manager"], view["warnings"]), ("pnpm", []))
        self.assertEqual([p["locked"] for p in view["packages"]], ["2.2.1", "1.2.3"])

    def test_lock_drift_and_missing_resolution_are_distinct(self):
        requirements = {"a": "^0.1.0", "b": "~1.2.3", "c": "3.4.5", "d": ">=1.0.0"}
        self.manifest.write_text(json.dumps({"dependencies": requirements}))
        self.assertTrue(all(p["status"] == "declared" for p in self.inspect()["packages"]))
        self.lock.write_text(json.dumps({"lockfileVersion": 1, "dependencies": {
            "a": {"version": "0.2.0"}, "b": {"version": "1.3.0"}, "c": {"version": "3.4.4"}}}))
        self.assertEqual([p["status"] for p in self.inspect()["packages"]],
                         ["mismatch", "mismatch", "mismatch", "unresolved"])
        (self.repo / "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'")
        view = self.inspect()
        self.assertTrue(view["warnings"])
        self.assertFalse(any(row["locked"] for row in view["packages"]))

    def test_local_reports_are_bound_to_root_files_and_omit_unused_fields(self):
        self.npm()
        data = self.load(audit=self.audit, outdated=self.outdated)
        self.assertEqual(data["audit"]["state"], "imported")
        self.assertEqual(data["outdated"]["state"], "imported")
        self.assertTrue(data["audit"]["at"])
        self.assertEqual(data["packages"][0]["latest"], "3.1.0")
        self.assertEqual(data["packages"][0]["severity"], "high")
        self.assertEqual(data["findings"][0], dict(name="helper", severity="critical", direct=False))
        saved = self.state / "radar" / (self.key + ".json")
        self.assertNotIn(PRIVATE, saved.read_text())
        self.assertEqual(stat.S_IMODE(saved.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(saved.parent.stat().st_mode), 0o700)
        for file in (self.lock, self.manifest):
            previous = file.read_bytes()
            file.write_bytes(previous + b"\n")
            stale = self.inspect()
            self.assertEqual(stale["audit"]["state"], "stale")
            self.assertEqual(stale["outdated"]["state"], "stale")
            self.assertIsNone(stale["packages"][0]["latest"])
            self.assertEqual(stale["findings"], [])
            file.write_bytes(previous)
        other = str(uuid.uuid4())
        saved.rename(self.state / "radar" / (other + ".json"))
        self.key = other
        self.assertEqual(self.inspect()["audit"]["state"], "stale")

    def test_invalid_outdated_or_audit_cannot_erase_previous_import(self):
        self.npm()
        previous = self.load(outdated=self.outdated)
        for bad in [{}, {"alpha": {"current": "1.0.0", "latest": "3.0.0"}},
                    {"unknown": {"current": "2.2.1", "latest": "3.0.0"}},
                    {"alpha": {"current": "2.2.1", "latest": "https://" + PRIVATE}}]:
            self.outdated.write_text(json.dumps(bad))
            with self.assertRaises(ValueError) as error:
                self.load(outdated=self.outdated, audit=self.audit)
            self.assertNotIn(PRIVATE, str(error.exception))
            self.assertEqual(self.inspect(), previous)

    def test_invalid_audit_must_match_lockfile_nodes_and_totals(self):
        self.npm()
        witness = self.base / self.lock.name
        original = self.audit.read_text()
        witness.write_text("{}")
        with self.assertRaisesRegex(ValueError, "matching"):
            self.load(audit=self.audit)
        witness.write_bytes(self.lock.read_bytes())
        for wrong in [original.replace('"total": 2', '"total": 1'),
                      original.replace("node_modules/alpha", "node_modules/bravo"),
                      original.replace('"critical"', '"invalid"'), "{}"]:
            self.audit.write_text(wrong)
            with self.assertRaises(ValueError):
                self.load(audit=self.audit)
        self.assertFalse(self.state.exists())

    def test_untrusted_input_is_bounded_and_no_links_are_followed(self):
        external = self.base / PRIVATE
        external.write_text('{"dependencies":{"alpha":"1.0.0"}}')
        self.manifest.symlink_to(external)
        self.assertEqual(self.inspect()["total"], 0)
        self.manifest.rename(self.base / "removed-link")
        os.mkfifo(self.manifest)
        self.assertTrue(self.inspect()["warnings"])
        self.manifest.rename(self.base / "removed-pipe")
        self.manifest.write_bytes(b" " * (1024 * 1024 + 1))
        self.assertTrue(self.inspect()["warnings"])
        self.npm()
        unsafe = self.repo / "linked-report"
        unsafe.symlink_to(self.outdated)
        with self.assertRaises(ValueError):
            self.load(outdated=unsafe)
        with self.assertRaises(ValueError):
            self.load(outdated=external)
        self.assertFalse(self.state.exists())

    def test_urls_credentials_aliases_and_unsafe_versions_are_hidden(self):
        self.manifest.write_text(json.dumps({"dependencies": {
            "alpha": "https://example.invalid/" + PRIVATE,
            "bravo": "file:../" + PRIVATE,
            "@scope/tool": "workspace:*",
            "sk-" + PRIVATE: "1.2.3",
            "npm_" + "Z" * 24: "1.2.3",
            PRIVATE + "/other": "1.2.3",
            "<script>": "1.0.0"}}))
        data = self.inspect()
        self.assertEqual(data["total"], 3)
        self.assertTrue(all(p["declared"] is None for p in data["packages"]))

    def test_concurrent_report_imports_do_not_lose_each_other(self):
        self.npm()
        with ThreadPoolExecutor(2) as pool:
            jobs = [pool.submit(radar.import_reports, self.repo, self.state, self.key, **paths)
                    for paths in ({"audit": self.audit}, {"outdated": self.outdated})]
            for job in jobs:
                job.result()
        result = self.inspect()
        self.assertEqual((result["audit"]["state"], result["outdated"]["state"]), ("imported", "imported"))

    def test_requirements_skip_includes_and_urls(self):
        (self.repo / "requirements.txt").write_text("Alpha==3.1.2\n-r " + PRIVATE + "\n")
        (self.repo / "requirements-dev.txt").write_text("pytest>=8.0\nbravo @ https://" + PRIVATE + "\n")
        data = self.inspect()
        a, b = data["packages"]
        self.assertEqual((a["name"], a["declared"], b["scope"]), ("Alpha", "==3.1.2", "dev"))
        self.assertTrue(data["warnings"])

    def test_collection_cap_and_malformed_lock_do_not_report_a_clean_project(self):
        packages = {f"p{i}": "1.2.3" for i in range(520)}
        self.manifest.write_text(json.dumps({"dependencies": packages}))
        self.lock.write_text('{"lockfileVersion":3, "packages":{},"packages":[]}')
        data = self.inspect()
        self.assertEqual((len(data["packages"]), data["total"]), (512, 520))
        self.assertTrue(data["warnings"])
        self.assertTrue(all(p["status"] == "unresolved" for p in data["packages"]))

    def test_cli_inspects_only_authorized_folder_or_id_and_never_invokes_commands(self):
        self.npm()
        git(self.repo, "init", "-qb", "main")
        git(self.repo, "add", ".")
        git(self.repo, "-c", "user.name=Test", "-c", "user.email=t@example.invalid", "commit", "-qm", "Initial")
        registry = Projects(self.state)
        project = registry.connect(self.repo, recipe("serve {port}", "touch never-run", "/"), "Test")
        id_arg = "@" + project["id"]

        def cli(*args, ok=True):
            result = subprocess.run([*CLI, "radar", *args], cwd=self.base, capture_output=True, text=True,
                                    env={"DISPATCH_RESULTS_DIR": str(self.state), "HOME": str(self.base),
                                         "PATH": os.environ["PATH"]}, timeout=15)
            self.assertEqual(result.returncode == 0, ok, result.stderr)
            for value in (PRIVATE, str(self.base), "never-run", "Traceback"):
                self.assertNotIn(value, result.stdout + result.stderr)
            if ok:
                return json.loads(result.stdout)

        by_id = cli(id_arg)
        self.assertEqual(by_id, cli(self.repo))
        self.assertFalse((self.state / "radar").exists())
        cli(self.base, ok=False)
        cli(self.repo, "--audit", self.base / PRIVATE, ok=False)
        imported = cli(id_arg, "--outdated", self.outdated, "--audit", self.audit)
        self.assertEqual(imported["audit"]["state"], "imported")
        self.assertEqual(imported, cli(self.repo))
        registry.remove(project["id"])
        cli(id_arg, ok=False)
        self.assertFalse((self.repo / "never-run").exists())
