"""Suggest a launch recipe using local files only. Nothing here runs project code."""

from __future__ import annotations

import json
import os
import re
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
    """Recognize a simple framework invocation, never an arbitrary shell script."""
    words = script.split()
    if not script.isprintable() or not words or words[0] not in _SERVERS:
        return None
    tool = words[0]
    if tool != "vite" and words[1:2] != ["dev"]:
        return None
    start = 2 if words[1:2] in (["dev"], ["serve"]) else 1
    allowed = {"vite": {"--force", "--strictPort"}, "next": {"--turbo", "--turbopack", "--webpack"},
               "astro": set()}
    options = {"--port": "port", "--host": "host"}
    if tool == "next":
        options = {"--port": "port", "-p": "port", "--hostname": "host", "-H": "host"}
    flags, bindings = [], set()
    i = start
    while i < len(words):
        word = words[i]
        i += 1
        if word in allowed[tool]:
            if word in flags or (tool == "next" and flags):
                return None
            flags.append(word)
            continue
        name, sep, value = word.partition("=")
        key = options.get(name)
        if not key or key in bindings:
            return None
        # A bare --host is valid for Vite and Astro. Never forward it.
        if name == "--host" and not sep and (i == len(words) or words[i].startswith("-")):
            bindings.add(key)
            continue
        if not sep:
            if i == len(words):
                return None
            value = words[i]
            i += 1
        if key == "port":
            if not re.fullmatch("[0-9]{1,5}", value) or not 1 <= int(value) <= 65535:
                return None
        elif value not in ("localhost", "127.0.0.1", "0.0.0.0", "::", "::1"):
            return None
        bindings.add(key)
    return tool, flags if bindings else None


def _preview(scripts, manager, result):
    server = _server(scripts.get("dev", ""))
    if not server:
        return
    tool, flags = server
    stack, binding = _SERVERS[tool]
    result["stack"] = stack
    if flags is None:
        result["preview"] = manager + " run dev " + ("-- " if manager == "npm" else "") + binding
        return
    # Appending a second port is ambiguous. Rebuild only the recognized invocation
    # using the executable in this checkout, without dropping lifecycle hooks.
    if "predev" in scripts or "postdev" in scripts:
        result["notes"].append("Review the dev lifecycle scripts and supply a custom preview.")
        return
    argv = ["./node_modules/.bin/" + tool]
    if tool != "vite":
        argv.append("dev")
    argv.extend(flag for flag in flags if flag != "--strictPort")
    result["preview"] = " ".join([*argv, binding])
    result["notes"].append("The local framework CLI will use a private loopback port for this preview.")


def _node(root, scripts, declared, result):
    manager = _manager(root, declared)
    if not manager:
        result["notes"].append("Package manager markers conflict or are unsupported.")
        return
    _preview(scripts, manager, result)
    result["notes"].append("Use trusted scripts with an installed package manager and dependencies.")
    run = manager + " run "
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


def _static_base(folder):
    helper = Path(__file__).resolve().with_name("static_site.py")
    if not _regular(helper):
        raise ValueError("Restore the built-in HTML helper from the Dispatch archive.")
    return [sys.executable, "-IBS", str(helper), "--site", folder]


def current_static(argv, *, check=False):
    """Relocate only the exact static command shape shipped by Dispatch.

    Never open the previous installation, search PATH, or redetect the checkout.
    The approved choice of public/ versus the repository root must not change.
    """
    ending = ["--check"] if check else ["--port", "{port}"]
    if (len(argv) == 5 + len(ending) and argv[1] == "-IBS" and argv[3] == "--site"
            and argv[4] in ("public", ".") and argv[5:] == ending
            and Path(argv[0]).is_absolute()
            and (argv[0] == sys.executable or re.fullmatch(r"(?:python|pypy)(?:3(?:\.\d+)?)?[dt]?",
                                                         Path(argv[0]).name, re.I))
            and Path(argv[2]).is_absolute() and ".." not in Path(argv[2]).parts
            and argv[2].endswith("/dispatch_core/static_site.py")):
        return _static_base(argv[4]) + ending
    return argv


def _static(root, result):
    for folder in ("public", "."):
        site = root / folder
        if site.is_symlink() or not _regular(site / "index.html"):
            continue
        base = shlex.join(_static_base(folder))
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
