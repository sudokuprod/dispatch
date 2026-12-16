"""Suggest a launch recipe using local files only. Nothing here runs project code."""

from __future__ import annotations

import json
import os
import shlex
import stat
import sys
from pathlib import Path

_LIMIT = 1024 * 1024
_LOCKS = {"package-lock.json": "npm", "npm-shrinkwrap.json": "npm",
          "pnpm-lock.yaml": "pnpm", "yarn.lock": "yarn"}
_SERVERS = {
    "vite": ("Vite", "--host 127.0.0.1 --port {port} --strictPort"),
    "next": ("Next.js", "--hostname 127.0.0.1 --port {port}"),
    "astro": ("Astro", "--host 127.0.0.1 --port {port}"),
}


def _regular(path):
    try:
        return stat.S_ISREG(path.lstat().st_mode)
    except OSError:
        return False


def _scripts(path):
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError
        raw = stream.read(_LIMIT + 1)
    if len(raw) > _LIMIT:
        raise ValueError
    package = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(package, dict) or not isinstance(package.get("scripts", {}), dict):
        raise ValueError
    scripts = {k: v.strip() for k, v in package.get("scripts", {}).items()
               if isinstance(v, str) and v.strip()}
    manager = package.get("packageManager", "")
    return scripts, manager.split("@", 1)[0] if isinstance(manager, str) else ""


def _manager(root, declared):
    managers = {manager for marker, manager in _LOCKS.items() if _regular(root / marker)}
    if declared:
        managers.add(declared)
    if _regular(root / "bun.lock") or _regular(root / "bun.lockb"):
        return None
    if not managers:
        return "npm"
    if len(managers) == 1 and managers <= set(_LOCKS.values()):
        return managers.pop()
    return None


def _server(script):
    # Only conventional dev scripts can be given our loopback and port flags.
    words = script.split()
    if not words or words[0] not in _SERVERS:
        return None
    if words[0] in ("next", "astro") and words[1:2] != ["dev"]:
        return None
    flags = words[2:] if words[1:2] in (["dev"], ["serve"]) else words[1:]
    supported = {"vite": {"--force", "--strictPort"}, "next": {"--turbo", "--turbopack", "--webpack"},
                 "astro": set()}
    if not script.isprintable() or not set(flags) <= supported[words[0]]:
        return None
    return _SERVERS[words[0]]


def _node(root, scripts, declared, result):
    server = _server(scripts.get("dev", ""))
    if not server:
        return
    stack, flags = server
    result["stack"] = stack
    manager = _manager(root, declared)
    if not manager:
        result["notes"].append("Package manager markers conflict or are unsupported.")
        return
    run = manager + " run "
    result["preview"] = run + "dev " + ("-- " if manager == "npm" else "") + flags
    result["notes"].append("Use trusted scripts with an installed package manager and dependencies.")
    for key in ("check", "test", "build"):
        script = scripts.get(key, "")
        if not script or "no test specified" in script or "--watch" in script:
            continue
        if key == "test" and (script.startswith("react-scripts test")
                              or (script.split()[0] == "vitest" and "run" not in script.split())):
            continue
        result["check"] = run + key
        if key == "build":
            result["smoke"] = True
            result["notes"].append("Build only. Supply --check to run the project's full test suite.")
        break


def _static(root, result):
    for folder in ("public", "."):
        site = root / folder
        if site.is_symlink() or not _regular(site / "index.html"):
            continue
        helper = str(Path(__file__).with_name("static_site.py").resolve())
        base = shlex.join([sys.executable, "-IBS", helper, "--site", folder])
        result["stack"] = "Static HTML"
        result["preview"] = base + " --port {port}"
        result["notes"].append("Serves a restricted set of web assets. Keep private data outside the site.")
        if _regular(root / "check.py"):
            result["check"] = shlex.join([sys.executable, "-B", "check.py"])
        else:
            result["smoke"] = True
            result["check"] = base + " --check"
            result["notes"].append("Smoke check only. Reads a non-empty index.html. Use --check for project tests.")
        break


def detect(root: Path) -> dict:
    """Return CLI command strings for inspection before the user authorizes them."""
    root = Path(root)
    result = dict(stack="Unknown", preview="", check="", route="/", notes=[], smoke=False)
    package = root / "package.json"
    if _regular(package):
        try:
            scripts, declared = _scripts(package)
        except (OSError, ValueError, RecursionError):
            result["notes"].append("Cannot read package.json as a small, valid JSON object.")
        else:
            _node(root, scripts, declared, result)
    elif not package.is_symlink():
        _static(root, result)
    if not result["preview"]:
        result["notes"].append("Supply --preview with a loopback command containing {port}.")
    if not result["check"]:
        result["notes"].append("Supply --check with the project's full check command.")
    return result
