"""Read local checkout facts for the dashboard. No raw commands or user paths."""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from pathlib import Path

from .command_events import _summarize
from .file_events import _relative
from .source import _run

_FILES = 60
_WORKTREES = 16
_SCRIPTS = {"test", "check", "lint", "build", "typecheck", "test:unit", "test:e2e", "dev", "start", "preview"}


def _command(argv, *, preview=False):
    """Only recognize known program and script positions. Never join arbitrary argv."""
    tool, *args = argv
    tool = os.path.basename(tool)
    if tool in ("npm", "pnpm", "yarn", "bun"):
        script = args[1:] if args[:1] in (["run"], ["run-script"]) else args
        if script and script[0] in _SCRIPTS:
            run = " run " if script != args and script[0] not in ("start", "test") else " "
            return tool + run + script[0]
    if preview:
        if tool == "vite":
            return "Vite"
        if tool in ("next", "astro") and args[:1] == ["dev"]:
            return tool + " dev"
        if tool in ("uvicorn", "gunicorn", "serve"):
            return tool
        if tool in ("go", "cargo", "flask", "dotnet") and args[:1] == ["run"]:
            return tool + " run"
        if re.fullmatch(r"python(?:3(?:\.\d+)?)?", tool) and args[:2] == ["-m", "http.server"]:
            return "Python HTTP server"
        return "Custom preview"
    if re.fullmatch(r"python(?:3(?:\.\d+)?)?", tool):
        if [a for a in args if not re.fullmatch(r"-[IBSu]+", a)] in (["check.py"], ["./check.py"]):
            return "Python project check"
    return _summarize(argv) or "Custom check"


def labels(project):
    """Human-readable labels for approved commands, including the built-in HTML server."""
    static = project["stack"] == "Static HTML"
    smoke = static or project["stack"] == "Static HTML (custom preview)"
    commands = project["commands"]
    return dict(check="Static HTML smoke check" if smoke and project["smoke"] else _command(commands["check"]),
                preview="Static HTML server" if static else _command(commands["preview"], preview=True))


def _git(root, *args):
    return _run(root, "-c", "protocol.allow=never", "--literal-pathspecs", *args)


def _branch(raw):
    if raw == b"(detached)":
        return "HEAD"
    # Apply the same exclusion policy to refs as to relative file names.
    return _relative(os.fsdecode(raw), "/repo", "/repo") or ""


def _sha(value):
    return value.decode("ascii") if re.fullmatch(b"(?:[a-f0-9]{40}|[a-f0-9]{64})", value) else None


def _status(root):
    # Disable renames in both queries so a path has the same meaning in each.
    raw = _git(root, "status", "--porcelain=v2", "--branch", "-z", "--untracked-files=all",
               "--no-renames", "--ignore-submodules=all")
    headers, files = {}, []
    counts = dict(changed=0, staged=0, unstaged=0, untracked=0, conflicts=0, hiddenFiles=0)
    for entry in raw.split(b"\0"):
        if not entry:
            continue
        if entry.startswith(b"# "):
            name, _, value = entry[2:].partition(b" ")
            headers[name] = value
            continue
        staged = unstaged = False
        if entry.startswith(b"? "):
            name, status = entry[2:], "untracked"
            counts["untracked"] += 1
        elif entry.startswith(b"u "):
            name, status = entry.split(b" ", 10)[-1], "conflict"
            counts["conflicts"] += 1
        elif entry.startswith(b"1 "):
            parts = entry.split(b" ", 8)
            name, codes = parts[-1], parts[1]
            staged, unstaged = codes[:1] != b".", codes[1:] != b"."
            counts["staged"] += staged
            counts["unstaged"] += unstaged
            if b"D" in codes:
                status = "deleted"
            elif b"A" in codes:
                status = "added"
            else:
                status = "typechange" if b"T" in codes else "modified"
        else:
            raise ValueError("Unsupported Git status record.")
        counts["changed"] += 1
        path = _relative(os.fsdecode(name), str(root), str(root))
        if not path:
            counts["hiddenFiles"] += 1
        elif len(files) < _FILES:
            files.append(dict(path=path, status=status, staged=staged, unstaged=unstaged,
                              added=None, removed=None))
    head = _sha(headers.get(b"branch.oid", b""))
    if not head:
        raise ValueError("The checkout needs a readable commit.")
    upstream = None
    if b"branch.upstream" in headers:
        ab = re.fullmatch(rb"\+(\d+) -(\d+)", headers.get(b"branch.ab", b""))
        upstream = dict(branch=_branch(headers[b"branch.upstream"]),
                        ahead=int(ab[1]) if ab else None, behind=int(ab[2]) if ab else None)
    return dict(branch=_branch(headers.get(b"branch.head", b"")), rev=head, upstream=upstream,
                dirty=bool(counts["changed"]), files=files, **counts,
                truncated=len(files) + counts["hiddenFiles"] < counts["changed"])


def _lines(root, status):
    # The net diff to HEAD avoids double counting a staged edit undone in the working tree.
    files = {f["path"]: f for f in status["files"] if f["status"] not in ("conflict", "untracked")}
    if files:
        stats = _git(root, "-c", "core.bigFileThreshold=4m", "diff", "--numstat", "-z",
                     "--no-ext-diff", "--no-textconv",
                     "--no-renames", "--ignore-submodules=all", status["rev"], "--", *files)
        for line in stats.split(b"\0"):
            if not line:
                continue
            plus, minus, name = line.split(b"\t", 2)
            entry = files.get(os.fsdecode(name))
            if entry and plus.isdigit() and minus.isdigit():
                entry.update(added=int(plus), removed=int(minus))
    status["added"] = sum(f["added"] or 0 for f in files.values())
    status["removed"] = sum(f["removed"] or 0 for f in files.values())
    status["lineCountsComplete"] = sum(f["added"] is not None for f in files.values()) == status["changed"]


def _commits(root, head):
    raw = _git(root, "log", "-8", "--no-show-signature", "--no-notes", "--no-decorate",
               "--format=%H %ct", head, "--")
    rows = []
    for line in raw.splitlines():
        sha, _, seconds = line.partition(b" ")
        rev = _sha(sha)
        if rev and seconds.isdigit() and len(seconds) <= 12 and int(seconds) < 253402300800:
            rows.append(dict(rev=rev, at=datetime.fromtimestamp(int(seconds), timezone.utc).isoformat()))
    return rows


def _worktrees(root):
    # NUL framing prevents a path or lock reason containing a newline injecting fake rows.
    try:
        raw = _git(root, "worktree", "list", "--porcelain", "-z")
    except ValueError:
        # Git before 2.35 does not support -z. Never try to parse unescaped paths.
        return []
    rows = []
    for block in raw.split(b"\0\0"):
        if not block:
            continue
        props = {}
        for line in block.split(b"\0"):
            field, _, value = line.partition(b" ")
            props[field] = value
        if b"bare" in props:
            continue
        rev = _sha(props.get(b"HEAD", b""))
        branch = props.get(b"branch", b"(detached)").removeprefix(b"refs/heads/")
        current = props.get(b"worktree") == os.fsencode(root)
        row = dict(rev=rev, branch=_branch(branch), current=current,
                   locked=b"locked" in props, prunable=b"prunable" in props)
        if current:
            rows.insert(0, row)
        elif len(rows) < _WORKTREES:
            rows.append(row)
    return rows[:_WORKTREES]


def inspect_project(connections, project: dict) -> dict:
    """A read-only summary, never proof that a particular version passed."""
    if not connections._live(project):
        raise ValueError("Checkout unavailable.")
    root = Path(project["root"])
    git = _status(root)
    _lines(root, git)
    git["commits"] = _commits(root, git["rev"])
    git["worktrees"] = _worktrees(root)
    history = connections.results.project_history(project)
    moved = any(t["current"] and t["rev"] != git["rev"] for t in git["worktrees"])
    if moved or not connections._live(project):
        raise ValueError("Checkout changed.")
    return dict(git=git, commands=labels(project), history=history)
