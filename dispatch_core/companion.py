"""Optional, read-only projection of a local Dispatch companion's handoffs."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import stat
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import previews
from .source import git

# These fields are displayed on a local screen. Omit suspect labels entirely.
_PRIVATE = re.compile(
    r"[\x00-\x1f\x7f\\\u202a-\u202e\u2066-\u2069]|://|(?<!\w)(?:~?|\.\.?)/\S|"
    r"\bwww\.|\b(?:mailto|file|data):|-----BEGIN .*KEY|"
    r"\b(?:[\w.-]+[_-])?(?:bearer|passwd|password|token|secret|api[_-]?key|authorization|access[_-]?key)\b|"
    r"\b(?:sk-|gh[pousr]_|github_pat_|AKIA)[\w-]{8,}|[A-Za-z0-9_=-]{40,}|"
    r"[^\s@]+@[^\s@]+\.[^\s@]+", re.I)
_OID = re.compile(r"(?:[a-f0-9]{40}|[a-f0-9]{64})")
_ROUTE = re.compile(r"/(?:[A-Za-z0-9._~-]+/)*[A-Za-z0-9._~-]*")
_FLAGS = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW


def _text(value, limit=120):
    if isinstance(value, str) and len(value) <= limit and value.isprintable() and not _PRIVATE.search(value):
        return value.strip()
    return ""


def _at(value):
    if isinstance(value, str) and len(value) <= 40:
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return dt.astimezone(timezone.utc).isoformat() if dt.tzinfo else None
        except (OverflowError, ValueError):
            pass
    return None


def _ms(value):
    return value if type(value) is int and 0 <= value <= 2**53 - 1 else None


def _oid(value):
    return value if isinstance(value, str) and _OID.fullmatch(value) else ""


def _key(session):
    return hashlib.sha256(session.encode()).hexdigest()


def _owner(fd):
    info = os.fstat(fd)
    if info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise ValueError("Untrusted metadata.")
    return info


@contextmanager
def _file(directory, *names):
    """Use fixed components, never paths chosen by an event or run record."""
    parent = os.open(directory, _FLAGS | os.O_DIRECTORY)
    try:
        _owner(parent)
        for folder in names[:-1]:
            child = os.open(folder, _FLAGS | os.O_DIRECTORY, dir_fd=parent)
            os.close(parent)
            parent = child
            _owner(parent)
        fd = os.open(names[-1], _FLAGS, dir_fd=parent)
        try:
            info = _owner(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("Invalid metadata file.")
            yield fd, info.st_size
        finally:
            os.close(fd)
    finally:
        os.close(parent)


def _decode(raw):
    try:
        value = json.loads(raw.decode("utf-8"))
        if isinstance(value, dict):
            return value
    except (ValueError, RecursionError):
        pass
    return {}


def _record(directory, folder, name):
    try:
        with _file(directory, folder, name) as (fd, size):
            if size <= 64 * 1024:
                return _decode(os.pread(fd, size, 0))
    except (OSError, ValueError):
        pass
    return {}


def _events(directory, name):
    """Read complete journal entries only, newest first."""
    try:
        with _file(directory, name) as (fd, size):
            start = max(0, size - (1 << 20))
            data = os.pread(fd, size - start, start)
            if len(data) != size - start or os.fstat(fd).st_size != size:
                return
            clipped = start > 0 and os.pread(fd, 1, start - 1) != b"\n"
    except (OSError, ValueError):
        return
    for line in reversed(data.split(b"\n")[int(clipped):]):
        if line:
            yield _decode(line)


def _latest_check(directory, path):
    for row in _events(directory, "checks.jsonl"):
        # A corrupt or partially written entry may supersede an earlier pass.
        worktree = row.get("worktree")
        if not isinstance(worktree, str) or not worktree.startswith("/"):
            return None
        if worktree == path:
            if type(row.get("partial", False)) is not bool:
                return None
            if not row.get("partial"):
                return row
    return None


def _locked(directory, folder, name):
    try:
        with _file(directory, folder, name) as (fd, _):
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
    except (OSError, ValueError):
        pass
    return False


def _current(path):
    """Read only the exact registered checkout. Suppress optional Git helpers."""
    root = Path(path)
    if not root.is_absolute() or root.resolve(strict=True) != root or (root / ".git").is_symlink():
        raise ValueError("Invalid checkout.")
    top, rev, tree, branch = git(root, "rev-parse", "--show-toplevel", "HEAD",
                                 "HEAD^{tree}", "--abbrev-ref", "HEAD").splitlines()
    if top != path or not _oid(rev) or not _oid(tree):
        raise ValueError("Unknown version.")
    # A configured clean filter could run project code even in git status.
    names = git(root, "config", "--name-only", "--list").splitlines()
    if (root / ".gitmodules").exists() or any(name.lower().startswith("filter.") for name in names):
        raise ValueError("Submodules and custom Git filters are unsupported.")
    dirty = git(root, "status", "--porcelain", "--untracked-files=normal", "--ignore-submodules=all")
    return rev, tree, _text(branch, 255), bool(dirty)


def _check(row, rev, tree, branch, stale):
    check = dict(state="missing", at=None, ms=None, rev=None, steps=[])
    if not row:
        return check
    recorded = _oid(row.get("rev"))
    check.update(state="stale", at=_at(row.get("at")), rev=recorded or None, ms=_ms(row.get("ms")))
    if (stale or row.get("tree") != tree or recorded != rev or row.get("sourceChanged")
            or row.get("dirty") or (row.get("branch") and row["branch"] != branch)
            or not check["at"] or type(row.get("ok")) is not bool):
        return check
    steps = row.get("steps")
    if isinstance(steps, list):
        if any(not isinstance(s, dict) or type(s.get("ok")) is not bool for s in steps):
            return check
        for i, step in enumerate(steps[:40], 1):
            label = _text(step.get("name"), 64)
            if not re.fullmatch(r"[\w .+#:-]+", label):
                label = f"Step {i}"
            check["steps"].append(dict(name=label, ok=step["ok"], ms=_ms(step.get("ms"))))
    elif steps is not None:
        return check
    check["state"] = "pass" if row["ok"] and all(s["ok"] for s in steps or []) else "fail"
    return check


def _running(directory, path, row):
    key = _key(path)
    task = _record(directory, "project-checks", key + ".json")
    source = task.get("source")
    if (task.get("state") != "running" or not isinstance(source, dict)
            or source.get("root") != path or type(task.get("started")) not in (int, float)):
        return None
    try:
        started = datetime.fromtimestamp(task["started"], timezone.utc)
        finished = _at(row.get("at")) if row else None
        if finished and datetime.fromisoformat(finished) >= started:
            return None
    except (OSError, OverflowError, ValueError):
        return None
    state = "running" if _locked(directory, "project-checks", key + ".lock") else "interrupted"
    return dict(state=state, rev=_oid(source.get("rev")), tree=source.get("tree"),
                dirty=source.get("dirty"), at=started.isoformat())


class Companion:
    """Expose evidence and existing local previews without starting or stopping anything."""

    def __init__(self, directory: Path):
        self.directory = Path(directory).absolute()

    def registered(self, session: str) -> bool:
        try:
            with _file(self.directory, "results", _key(session) + ".json") as (_, size):
                return 0 < size <= 64 * 1024
        except (OSError, ValueError):
            return False

    def stages(self, session: str) -> list:
        stages = []
        for event in _events(self.directory, "events.jsonl"):
            if event.get("event") == "stage" and event.get("session") == session:
                text = _text(event.get("detail"))
                if text:
                    stages.append({"text": text, "at": _at(event.get("at"))})
                    if len(stages) == 12:
                        break
        return stages[::-1]

    def _preview(self, key, record, stamp):
        off = dict(state="off", url=None, port=None)
        run = _record(self.directory, "results", key + ".run.json")
        route = record.get("path")
        recipe = record.get("recipe")
        pid, port = run.get("pid"), run.get("port")
        lock = key + ".process.lock"
        if (type(port) is not int or not 1 <= port <= 65535
                or type(pid) is not int or not 1 <= pid < 2**31
                or not isinstance(route, str) or len(route) > 2000 or not _ROUTE.fullmatch(route)
                or any(part in (".", "..") for part in route.split("/"))
                or len(_oid(recipe)) != 64 or run.get("recipe") != recipe or run.get("stamp") != stamp
                or run.get("lock") != str(self.directory / "results" / lock)
                or not _locked(self.directory, "results", lock)):
            return off
        try:
            os.getpgid(pid)
        except OSError:
            return off
        url = f"http://127.0.0.1:{port}{route}"
        return dict(state="ready", url=url, port=port) if run.get("url") == url else off

    def detail(self, session: str, cwd: str) -> dict | None:
        key = _key(session)
        record = _record(self.directory, "results", key + ".json")
        source = record.get("source") if record.get("session") == session else None
        registered = isinstance(source, dict) and bool(source)
        path = source.get("root") if registered else cwd
        if not isinstance(path, str) or not path.startswith("/"):
            return None
        row = _latest_check(self.directory, path)
        pending = _running(self.directory, path, row)
        if not registered and not row and not pending:
            return None
        try:
            rev, tree, branch, dirty = _current(path)
        except (OSError, ValueError, RuntimeError):
            rev, tree, branch, dirty = "", "", "", True
        stamp = _key(tree)
        preview = dict(state="unavailable", url=None, port=None)
        stale = dirty
        token = None
        if registered:
            # A new commit can keep the same tree stamp and launch recipe.
            token = _key(":".join((_oid(source.get("stamp")), _oid(record.get("recipe")),
                                   _oid(source.get("rev")))))
            stale = (dirty or source.get("dirty") is not False or source.get("rev") != rev
                     or source.get("tree") != tree or source.get("stamp") != stamp)
            if not stale:
                preview = self._preview(key, record, stamp)
        check = _check(pending or row, rev, tree, branch, stale)
        if (pending and not stale and not pending["dirty"] and pending["rev"] == rev
                and pending["tree"] == tree):
            check["state"] = pending["state"]
        return dict(kind="companion" if registered else "checks", token=token,
                    summary=_text(record.get("summary"), 600) if registered else "",
                    verify=_text(record.get("verify"), 1200) if registered else "",
                    rev=_oid(source.get("rev")) if registered else rev, branch=branch,
                    stale=stale, gone=not rev, check=check, preview=preview)

    def confirm(self, session: str, cwd: str) -> dict | None:
        detail = self.detail(session, cwd)
        if detail and detail["preview"]["state"] == "ready":
            preview = detail["preview"]
            port = preview["port"]
            route = preview["url"][len(f"http://127.0.0.1:{port}"):]
            code = previews._response(port, route, 1.5)
            latest = self.detail(session, cwd)
            if latest is None or (200 <= code < 300 and latest == detail):
                return latest
            detail = latest
            detail["preview"] = dict(state="unavailable", url=None, port=None)
        return detail
