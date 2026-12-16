"""Session results from an explicit CLI check in a trusted, existing checkout."""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import re
import stat
import subprocess
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

from .detect import current_static
from .diagnostics import describe, diagnose
from .previews import Previews, validate_preview
from .source import snapshot
from .workspace import label, now

_LIMIT = 128 * 1024
_HISTORY = 12
_CHECK_HISTORY = 8
_PROJECT_HISTORY = 30
_MAX_STEPS = 12
_PRIVATE = re.compile(
    r"(?<![\w.-])~?/|\\|://|\bwww\.|\b(?:mailto|file|data):|"
    r"\bbearer\s+|(?:api[_-]?key|access[_-]?key|token|passwd|password|secret|authorization)\s*[:=]|"
    r"(?:gh[pousr]_|github_pat_|sk-|AKIA)[a-z0-9_-]{8,}|-----BEGIN .*KEY|[^\s@]+@[^\s@]+\.[^\s@]+", re.I)
_INVALID = "Invalid or inaccessible session result. Register it again from the CLI."


class ChangedAfterTurn(ValueError):
    """The reported version is no longer available for an automatic check."""


def _text(value, limit):
    if not isinstance(value, str) or not value.isprintable() or _PRIVATE.search(value):
        raise ValueError("Use plain text without paths, URLs or credentials.")
    return label(value, limit)


def _regular(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600):
        raise ValueError(_INVALID)


def _read(directory, name, attempts=3):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not info.st_nlink and attempts:
            # A concurrent atomic replacement retired this descriptor after open.
            return _read(directory, name, attempts - 1)
        _regular(info)
        data = stream.read(_LIMIT + 1)
    if len(data) > _LIMIT:
        raise ValueError(_INVALID)
    return json.loads(data)


def _write(directory, name, data):
    body = json.dumps(data).encode()
    if len(body) > _LIMIT:
        raise ValueError("Result metadata is too large.")
    try:
        _regular(os.stat(name, dir_fd=directory, follow_symlinks=False))
    except FileNotFoundError:
        pass
    temp = uuid.uuid4().hex + ".tmp"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
    with os.fdopen(fd, "wb") as stream:
        stream.write(body)
    os.replace(temp, name, src_dir_fd=directory, dst_dir_fd=directory)


@contextmanager
def _lock(directory, name, *, writer=False, wait=False):
    flags = os.O_RDWR | os.O_CREAT if writer else os.O_RDONLY
    fd = os.open(name + ".lock", flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=directory)
    try:
        _regular(os.fstat(fd))
        mode = fcntl.LOCK_EX if writer else fcntl.LOCK_SH
        fcntl.flock(fd, mode if wait else mode | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _stages(directory, session):
    data = _read(directory, session + ".stages.json") or []
    return [{"text": _text(step["text"], 240), "at": _text(step["at"], 48)}
            for step in data[-_HISTORY:]]


def _validate(recipe):
    argv, route = recipe["preview"], recipe["route"]
    if (not isinstance(argv, list) or not all(isinstance(arg, str) for arg in argv)
            or not isinstance(route, str)):
        raise ValueError(_INVALID)
    validate_preview(argv, route)
    if _PRIVATE.search(unquote(route[1:])):
        raise ValueError("Use a preview route without external links or credentials.")


def _checks(commands, steps):
    """Validate the entire plan before launching even its first command."""
    plan = [(None, commands["check"])] if steps is None else steps
    if not isinstance(plan, (list, tuple)) or not 1 <= len(plan) <= _MAX_STEPS:
        raise ValueError("Supply between 1 and 12 check steps.")
    checks = []
    for pair in plan:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError("Each step needs a name and a command.")
        name, argv = pair
        if (not isinstance(argv, list) or not argv or not argv[0]
                or not all(isinstance(arg, str) and "\x00" not in arg for arg in argv)):
            raise ValueError("Supply a valid command for each check step.")
        checks.append((_text(name, 80) if steps is not None else None, argv.copy()))
    return checks


def _step_results(record):
    steps = record.get("steps", [])
    if not isinstance(steps, list) or len(steps) > _MAX_STEPS:
        raise ValueError(_INVALID)
    rows = []
    for step in steps:
        if type(step["ok"]) is not bool or type(step["ms"]) is not int or step["ms"] < 0:
            raise ValueError(_INVALID)
        rows.append({"name": _text(step["name"], 80), "ok": step["ok"], "ms": step["ms"]})
    return rows


def _attribution(record):
    data = record.get("attribution", {})
    if not isinstance(data, dict):
        raise ValueError(_INVALID)
    for field in ("owner", "turn"):
        if data.get(field) is not None and not isinstance(data[field], str):
            raise ValueError(_INVALID)
    for field in ("connected", "completed"):
        value = data.get(field)
        if value is not None and (type(value) not in (float, int) or not 0 < value < 253402300800
                                  or not math.isfinite(value)):
            raise ValueError(_INVALID)
    return data


def _counts(data):
    return {k: data[k] for k in ("passed", "failed")
            if type(data.get(k)) is int and 0 <= data[k] <= 999999}


def _completed_check(row):
    """Select bounded facts only. Never copy a recipe, output or free-form diagnostic."""
    if not isinstance(row, dict) or row.get("state") not in ("pass", "fail"):
        return None
    at, ms = row.get("at"), row.get("ms")
    if (type(ms) is not int or not 0 <= ms <= 86400000
            or not isinstance(at, str) or not re.fullmatch(r"[0-9T:.-]{19,26}\+00:00", at)):
        return None
    try:
        datetime.fromisoformat(at)
    except ValueError:
        return None
    check = dict(state=row["state"], at=at, ms=ms)
    if row["state"] == "fail":
        problem = describe(row.get("problem"))
        check["problem"] = {k: problem[k] for k in ("category", "code", "passed", "failed", "line")
                            if k in problem}
        check.update(_counts(problem))
    else:
        check.update(_counts(row))
    return check


def _completed_checks(record):
    """Keep the per-session chain separate from the cross-session project history."""
    prior = record.get("history")
    rows = prior[-_CHECK_HISTORY:] if isinstance(prior, list) else []
    if record.get("state") in ("pass", "fail"):
        rows.append(dict(record, stamp=record["version"]["stamp"]))
    checks = []
    for row in rows:
        check = _completed_check(row)
        if check:
            stamp = row.get("stamp")
            if isinstance(stamp, str) and re.fullmatch(r"[a-f0-9]{64}", stamp):
                checks.append(dict(check, stamp=stamp))
    return checks


def _project_checks(record):
    """Collect completed runs for one approval. Historical rows never grant launch rights."""
    attribution = _attribution(record)
    prior = record.get("projectHistory")
    if prior is None:
        # Legacy chains were scoped to one owner and had no historical revisions.
        prior = [dict(check, sessionId=attribution.get("owner"))
                 for check in _completed_checks({"history": record.get("history")})]
    rows = prior[-_PROJECT_HISTORY:] if isinstance(prior, list) else []
    if record.get("state") in ("pass", "fail"):
        version = record["version"]
        rows.append(dict(record, rev=version.get("rev"), dirty=version.get("dirty"),
                         sessionId=attribution.get("owner"), automatic=attribution.get("automatic")))
    checks = []
    for row in rows:
        check = _completed_check(row)
        if not check:
            continue
        owner, rev = row.get("sessionId"), row.get("rev")
        if not isinstance(owner, str) or not re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", owner):
            owner = None
        if not isinstance(rev, str) or not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", rev):
            rev = None
        check.update(sessionId=owner, rev=rev)
        for key in ("automatic", "dirty"):
            check[key] = row.get(key) if type(row.get(key)) is bool else None
        checks.append(check)
    return checks[-_PROJECT_HISTORY:]


def _stamp(record):
    # A running preview also depends on the selected command and route.
    parts = record["version"], record["preview"], record["route"]
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def _current(root):
    try:
        return snapshot(root)
    except (OSError, ValueError):
        return None


def _run(argv, root, env, sink):
    return subprocess.run(argv, cwd=root, env=env, stdin=subprocess.DEVNULL,
                          stdout=sink, stderr=subprocess.STDOUT).returncode


def _open_directory(path, write):
    """Keep creation and lookup anchored to directories opened without following links."""
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    parent = os.open(path.anchor, flags)
    try:
        for folder in path.parts[1:]:
            if folder == "..":
                raise ValueError(_INVALID)
            try:
                child = os.open(folder, flags, dir_fd=parent)
            except FileNotFoundError:
                if not write:
                    raise
                try:
                    os.mkdir(folder, mode=0o700, dir_fd=parent)
                except FileExistsError:
                    pass  # Another publisher may have created the directory.
                child = os.open(folder, flags, dir_fd=parent)
            os.close(parent)
            parent = child
        return parent
    except BaseException:
        os.close(parent)
        raise


class Handoffs:
    """Only CLI writers create state. HTTP readers can select a session, never a command."""

    def __init__(self, directory: Path, pool: Previews | None, *, namespace="session"):
        self.directory = Path(directory).absolute()
        self.pool = pool
        self.prefix = namespace + ":"

    @contextmanager
    def _directory(self, session, write=False):
        if not isinstance(session, str) or str(uuid.UUID(session)) != session:
            raise ValueError("Expected a canonical session UUID.")
        try:
            try:
                fd = _open_directory(self.directory, write)
            except FileNotFoundError:
                if write:
                    raise
                yield None
                return
            try:
                info = os.fstat(fd)
                if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
                    raise ValueError("Use a private session result directory with mode 0700.")
                yield fd
            finally:
                os.close(fd)
        except BlockingIOError:
            raise ValueError("A result is already being checked. Try again shortly.") from None
        except (OSError, KeyError, TypeError, RecursionError, UnicodeError, json.JSONDecodeError):
            raise ValueError(_INVALID) from None

    def stage(self, session: str, text: str):
        text = _text(text, 240)
        with self._directory(session, write=True) as directory:
            with _lock(directory, session + ".stages", writer=True, wait=True):
                stages = _stages(directory, session)
                # Two turns may straddle a CLI update within the same second.
                at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
                stages.append({"text": text, "at": at})
                _write(directory, session + ".stages.json", stages[-_HISTORY:])

    def stages(self, session: str) -> list:
        with self._directory(session) as directory:
            return [] if directory is None else _stages(directory, session)

    def registered(self, session: str) -> bool:
        with self._directory(session) as directory:
            if directory is None:
                return False
            try:
                _regular(os.stat(session + ".json", dir_fd=directory, follow_symlinks=False))
            except FileNotFoundError:
                return False
            return True

    def metadata(self, session):
        """Return private attribution, never recipe arguments or checkout paths."""
        with self._directory(session) as directory:
            record = _read(directory, session + ".json") if directory is not None else None
            if not record or record["session"] != session:
                return {}
            return dict(_attribution(record), at=record["at"], state=record["state"])

    def history(self, project, owner, *, include_last=False):
        """Keep historical evidence separate from the current preview authorization."""
        key = project["id"]
        with self._directory(key) as directory:
            if directory is None or not owner:
                return []
            record = self._result_record(directory, key, project)
            if not record or record["session"] != key or _attribution(record).get("owner") != owner:
                return []
            checks = _completed_checks(record)
            for i, check in enumerate(checks):
                stamp = check.pop("stamp")
                if i + 1 < len(checks):
                    next_check = checks[i + 1]
                    check.update(changedBeforeNext=stamp != next_check["stamp"], nextAt=next_check["at"])
                if check["state"] == "fail":
                    check["problem"] = describe(check["problem"])
            if not include_last and record["state"] in ("pass", "fail"):
                checks = checks[:-1]
            return checks[-_CHECK_HISTORY:]

    def project_history(self, project):
        """Project-only, newest first. No command, path, stamp or turn identifier."""
        key = project["id"]
        with self._directory(key) as directory:
            record = _read(directory, key + ".json") if directory is not None else None
            if (not record or record["session"] != key
                    or _attribution(record).get("connected") != project["connected"]
                    or record["version"]["identity"] != project["identity"]
                    or record["version"]["root"] != project["root"]):
                return []
            checks = _project_checks(record)
            for check in checks:
                if check["state"] == "fail":
                    check["problem"] = describe(check["problem"])
            return checks[::-1]

    def problem(self, session, expected=None):
        """Return a current failure hint to the CLI without starting a preview pool."""
        with self._directory(session) as directory:
            record = _read(directory, session + ".json") if directory is not None else None
            if (not record or record["session"] != session or record["state"] != "fail"
                    or (expected is not None and _stamp(record) != expected)
                    or not Path(record["version"]["root"]).is_absolute()
                    or _current(Path(record["version"]["root"])) != record["version"]):
                return None
            return describe(record.get("problem"))

    def publish(self, session: str, root: Path, commands: dict, summary: str, verify: str = "",
                *, steps=None, attribution=None, identity=None, runner=None, preview_allowed=None,
                expected_snapshot=None) -> str:
        root, store = Path(root).resolve(), self.directory.resolve()
        if root == store or root in store.parents or store in root.parents:
            raise ValueError("Keep session results outside the checkout.")
        _validate(commands)
        checks = _checks(commands, steps)
        record = {"session": session, "summary": _text(summary, 600),
                  "verify": _text(verify, 1200) if verify else "",
                  "preview": commands["preview"], "route": commands["route"], "steps": []}
        with self._directory(session, write=True) as directory:
            with _lock(directory, session, writer=True):
                if attribution:
                    prior = _read(directory, session + ".json")
                    previous = _attribution(prior or {})
                    if previous.get("connected") == attribution["connected"]:
                        if attribution["automatic"]:
                            if (previous.get("turn") == attribution["turn"]
                                    or attribution["completed"] <= (previous.get("completed") or 0)):
                                return prior["state"]
                        else:
                            # Preserve the latest observed completion across manual retries.
                            attribution.update(turn=previous.get("turn"), completed=previous.get("completed"))
                        if (prior["session"] == session and prior["version"]["identity"] == identity
                                and prior["version"]["root"] == str(root)):
                            # Preserve prior completions even if this runner is interrupted.
                            record["projectHistory"] = _project_checks(prior)
                            if attribution.get("owner") and previous.get("owner") == attribution["owner"]:
                                record["history"] = _completed_checks(prior)[-_CHECK_HISTORY:]
                    record["attribution"] = attribution
                version = snapshot(root)
                if expected_snapshot and (version["rev"], version["stamp"], version["branch"]) != expected_snapshot:
                    raise ChangedAfterTurn("The checkout changed since the agent finished.")
                # Several rapid retries can share a second. Preserve their order in the feed.
                at = datetime.now(timezone.utc).isoformat(timespec="microseconds") if attribution else now()
                record.update(version=version, state="running", at=at, ms=None)
                if identity and record["version"]["identity"] != identity:
                    raise ValueError("Checkout replaced. Reconnect it explicitly.")
                _write(directory, session + ".json", record)
                started = time.monotonic()
                # Only preview arguments persist. Check output and argv stay out of the store.
                env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
                env["PWD"] = str(root)
                state = "pass"
                for name, argv in checks:
                    before = time.monotonic()
                    counts = {} if attribution and len(checks) == 1 else None
                    problem = diagnose(argv, root, env, runner or _run, counts=counts)
                    elapsed = round((time.monotonic() - before) * 1000)
                    if record["version"] != _current(root):
                        state = "stale"
                        record["steps"].clear()
                        break
                    if name:
                        record["steps"].append({"name": name, "ok": problem is None, "ms": elapsed})
                    if problem:
                        record["problem"] = problem
                        state = "fail"
                        break
                    if counts:
                        record.update(_counts(counts))
                    if len(record["steps"]) < len(checks) and name:
                        _write(directory, session + ".json", record)
                record.update(state=state, ms=round((time.monotonic() - started) * 1000))
                _write(directory, session + ".json", record)
                # Honor a one-time setup request under the same writer lock. The
                # browser may already have left, or the checkout may have changed.
                if state == "pass" and preview_allowed and _current(root) == record["version"]:
                    self.pool.start(self.prefix + session, root, record["preview"], record["route"],
                                    _stamp(record), allowed=preview_allowed)
                return state

    def _view(self, directory, session, record):
        if record["session"] != session:
            raise ValueError(_INVALID)
        _validate(record)
        version, state = record["version"], record["state"]
        if (state not in ("running", "pass", "fail", "stale")
                or not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", version["rev"])
                or not Path(version["root"]).is_absolute()
                or (record["ms"] is not None and type(record["ms"]) is not int)):
            raise ValueError(_INVALID)
        current = _current(Path(version["root"]))
        stale = state == "stale" or current != version
        if stale:
            state = "stale"
        elif state == "running":
            try:
                with _lock(directory, session):
                    # The writer may have finished during the snapshot above.
                    # Only a still-unfinished record without its writer was interrupted.
                    latest = _read(directory, session + ".json")
                    if not latest:
                        raise ValueError(_INVALID)
                    if latest["state"] != "running":
                        return self._view(directory, session, latest)
                    state = "interrupted"  # No publisher holds the lock anymore.
            except BlockingIOError:
                pass
        token = _stamp(record)
        expected = token if state in ("pass", "fail") else ""
        preview = self.pool.status(self.prefix + session, expected=expected)
        stamp = preview.pop("stamp")
        if stamp and stamp != expected:
            preview.update(state="outdated", url=None, message="Restart the preview after a fresh check.")
        branch = version["branch"]
        if not isinstance(branch, str) or not branch.isprintable() or len(branch) > 255 or _PRIVATE.search(branch):
            branch = ""
        check = {"state": state, "at": _text(record["at"], 48), "ms": record["ms"],
                 "rev": version["rev"], "steps": [] if stale else _step_results(record)}
        if state == "fail":
            check["problem"] = describe(record.get("problem"))
            check.update(_counts(check["problem"]))
        elif state == "pass":
            check.update(_counts(record))
        return {"kind": "result", "token": token, "summary": _text(record["summary"], 600),
                "verify": _text(record["verify"], 1200) if record["verify"] else "",
                "rev": version["rev"], "branch": branch,
                "stale": stale, "gone": current is None, "preview": preview, "check": check}

    @staticmethod
    def _result_record(directory, session, project):
        record = _read(directory, session + ".json")
        if not record or project is None:
            return record
        # Existing results also contain an absolute preview command. Bind both
        # the version token and the launch to the active, trusted registration.
        _validate(record)
        commands = project["commands"]
        if (_attribution(record).get("connected") != project["connected"]
                or record["version"]["identity"] != project["identity"]
                or record["version"]["root"] != project["root"]
                or record["route"] != commands["route"]):
            raise ValueError("Registration changed.")
        if project["stack"] == "Static HTML":
            record["preview"] = current_static(record["preview"])
        if record["preview"] != commands["preview"]:
            raise ValueError("Preview changed. Run a fresh check.")
        return record

    def detail(self, session: str, *, project=None) -> dict | None:
        with self._directory(session) as directory:
            if directory is None:
                return None
            record = self._result_record(directory, session, project)
            return self._view(directory, session, record) if record is not None else None

    def action(self, session: str, action: str, expected: str | None = None, *, project=None) -> dict:
        if action not in ("start", "open", "stop"):
            raise ValueError("Unknown preview action.")
        with self._directory(session) as directory:
            key = self.prefix + session
            if action == "stop":
                self.pool.stop(key)
                row = self.detail(session)
                if row is None:
                    raise ValueError("No registered result.")
                return row
            if directory is None:
                raise ValueError("No registered result.")
            with _lock(directory, session):
                record = self._result_record(directory, session, project)
                if not record:
                    raise ValueError("No registered result.")
                if expected is not None and expected != _stamp(record):
                    raise ValueError("Preview changed. Review the current result first.")
                row = self._view(directory, session, record)
                if row["check"]["state"] not in ("pass", "fail"):
                    raise ValueError("Run a fresh check before opening this result.")
                if action == "start":
                    self.pool.start(key, Path(record["version"]["root"]), record["preview"],
                                    record["route"], _stamp(record))
                else:
                    self.pool.confirm(key, _stamp(record))
                row = self._view(directory, session, record)
                if action == "open" and row["preview"]["state"] != "ready":
                    raise ValueError("Preview changed. Check its current status before opening.")
                return row
