"""Build the reviewed source archive from Git objects, without checkout metadata."""

import argparse
import ast
import hashlib
import io
import os
import re
import subprocess
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FILES = frozenset("""
.github/ISSUE_TEMPLATE/bug_report.yml
.github/ISSUE_TEMPLATE/feature_request.yml
.github/pull_request_template.md
.github/workflows/verify.yml
.gitignore
CONTRIBUTING.md
Dispatch.command
LICENSE
PRODUCT.md
README.md
SECURITY.md
dispatch.py
dispatch_core/__init__.py
dispatch_core/activity.py
dispatch_core/activity_feed.py
dispatch_core/agent_cli.py
dispatch_core/agent_hooks.py
dispatch_core/agents.py
dispatch_core/board.py
dispatch_core/branch_agent.py
dispatch_core/branch_monitor.py
dispatch_core/center.py
dispatch_core/codex.py
dispatch_core/command_events.py
dispatch_core/companion.py
dispatch_core/connections.py
dispatch_core/demo.py
dispatch_core/detect.py
dispatch_core/diagnostics.py
dispatch_core/file_events.py
dispatch_core/handoffs.py
dispatch_core/insights.py
dispatch_core/onboarding.py
dispatch_core/picker.py
dispatch_core/previews.py
dispatch_core/projects.py
dispatch_core/radar.py
dispatch_core/reviews.py
dispatch_core/sample.py
dispatch_core/server.py
dispatch_core/setup.py
dispatch_core/source.py
dispatch_core/static_site.py
dispatch_core/timeline.py
dispatch_core/workspace.py
docs/AGENT.md
docs/AGENTS-SETUP.md
docs/ARCHITECTURE.md
docs/DESIGN.md
docs/GUIDE.md
docs/INSIGHTS.md
docs/RADAR.md
docs/PROVENANCE.md
docs/VERIFY.md
docs/demo.mp4
docs/demo.png
docs/diagnosis.png
docs/dispatch.gif
docs/dispatch.svg
docs/projects.png
docs/review.png
docs/sessions.png
docs/walkthrough.gif
example/check.py
example/tide.html
tests/__init__.py
tests/test_activity_feed.py
tests/test_agent_hooks.py
tests/test_agent_interop.py
tests/test_branch_agent.py
tests/test_center.py
tests/test_cloud_dashboard.py
tests/test_external_agents.py
tests/test_mixed_dashboard.py
tests/test_first_run.py
tests/test_check_history.py
tests/test_command_events.py
tests/test_activity.py
tests/test_companion.py
tests/test_detect.py
tests/test_diagnostics.py
tests/test_handoffs.py
tests/test_insights.py
tests/test_live.py
tests/test_picker.py
tests/test_preview_errors.py
tests/test_previews.py
tests/test_projects.py
tests/test_radar.py
tests/test_review.py
tests/test_release.py
tests/test_server.py
tests/test_setup.py
tests/test_source.py
tests/test_standalone.py
tests/test_timeline.py
tests/test_workspace.py
tools/accept.py
tools/release.py
tools/verify.sh
web/app.js
web/base.js
web/center.css
web/center.js
web/compare.css
web/compare.js
web/connect.js
web/frames.js
web/index.html
web/reports.js
web/review.css
web/review.js
web/sessions.css
web/sessions.html
web/sessions.js
web/setup.css
web/setup.js
web/style.css
""".split())


def git(*args):
    env = {"PATH": os.environ.get("PATH", os.defpath), "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1"}
    return subprocess.check_output(
        ["git", "--no-replace-objects", "-c", "core.fsmonitor=false", *args],
        cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
    )


def clean_head():
    if not (ROOT / ".git").exists():
        raise ValueError("Build from a complete Git checkout.")
    revision = git("rev-parse", "--verify", "HEAD^{commit}").strip()
    if git("status", "--porcelain", "-z", "--untracked-files=all"):
        raise ValueError("Commit or set aside local changes before building.")
    if any(not entry.startswith(b"H ") for entry in git("ls-files", "-v", "-z").split(b"\0") if entry):
        raise ValueError("Use a full checkout without skipped or hidden changes.")
    return revision


def manifest(revision):
    entries = {}
    for entry in git("ls-tree", "-r", "-z", revision).split(b"\0"):
        if not entry:
            continue
        meta, name = entry.split(b"\t", 1)
        mode, kind, oid = meta.split()
        if kind != b"blob" or mode not in (b"100644", b"100755"):
            raise ValueError("Only ordinary files can be released.")
        entries[os.fsdecode(name)] = (int(mode, 8) & 0o777, oid)
    if entries.keys() != FILES:
        raise ValueError("Tracked files differ from FILES. Review the release manifest.")
    return {path: (mode, git("cat-file", "blob", oid)) for path, (mode, oid) in entries.items()}


def version(contents):
    # Read the committed literal without importing code from the working copy.
    for node in ast.parse(contents).body:
        if isinstance(node, ast.Assign) and [getattr(t, "id", None) for t in node.targets] == ["VERSION"]:
            value = ast.literal_eval(node.value)
            if isinstance(value, str) and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[a-z0-9.]+)?", value):
                return value
    raise ValueError("Missing or invalid dispatch_core.VERSION.")


def archive(prefix, entries):
    output = io.BytesIO()
    # Stored entries keep the digest independent of the platform's zlib version.
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as bundle:
        for name, (mode, data) in sorted(entries.items()):
            member = zipfile.ZipInfo(f"{prefix}/{name}", date_time=(1980, 1, 1, 0, 0, 0))
            member.create_system = 3
            member.external_attr = (0o100000 | mode) << 16
            bundle.writestr(member, data)
    return output.getvalue()


def build(destination):
    destination = destination.resolve()
    if destination.is_relative_to(ROOT):
        raise ValueError("Choose an output directory outside this checkout.")
    revision = clean_head()
    entries = manifest(revision)
    entries["REVISION"] = (0o644, revision + b"\n")
    prefix = "dispatch-" + version(entries["dispatch_core/__init__.py"][1])
    payload = archive(prefix, entries)
    if clean_head() != revision:
        raise ValueError("HEAD moved while building. Retry.")
    destination.mkdir(parents=True, exist_ok=True)
    artifact = destination / (prefix + ".zip")
    sidecar = artifact.with_suffix(".zip.sha256")
    checksum = f"{hashlib.sha256(payload).hexdigest()}  {artifact.name}\n"
    if sidecar.exists() or sidecar.is_symlink():
        raise FileExistsError
    with artifact.open("xb") as out:
        out.write(payload)
    with sidecar.open("x", encoding="ascii") as out:
        out.write(checksum)
    print(f"Revision {revision.decode('ascii')}")
    print(checksum, end="")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("destination", type=Path, help="External directory for a new ZIP and SHA-256")
    args = cli.parse_args()
    try:
        build(args.destination)
    except FileExistsError:
        cli.error("Output exists. Choose a fresh directory.")
    except ValueError as error:
        cli.error(str(error))
    except (OSError, subprocess.SubprocessError):
        cli.error("Release failed. Check Git availability, permissions and free space.")
