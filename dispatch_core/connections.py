"""Trusted checkout checks, independent of any pre-existing agent dashboard."""

from __future__ import annotations

import hashlib
import json
import os
import signal
import shutil
import stat
import subprocess
import threading
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from .activity import _open
from .agents import Agents
from .branch_monitor import BranchMonitor
from .codex import _text
from .handoffs import ChangedAfterTurn, Handoffs
from .projects import Projects
from .source import git


def _completion(sessions, log):
    """Key the last actual completion by file position, never by a chat title or a tool call."""
    try:
        fd = _open(sessions, Path(log))
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                return None
            offset = max(0, info.st_size - (1 << 20))
            data = os.pread(fd, info.st_size - offset, offset)
        finally:
            os.close(fd)
    except (OSError, ValueError, TypeError):
        return None
    end = offset + len(data)
    for line in reversed(data.split(b"\n")[int(bool(offset)):]):
        end -= len(line) + 1
        if b"event_msg" not in line or len(line) > 512 * 1024:
            continue
        try:
            e = json.loads(line.decode())
            p = e.get("payload")
            if e.get("type") != "event_msg" or not isinstance(p, dict):
                continue
            if p.get("type") in ("task_started", "turn_aborted"):
                return None
            if p.get("type") != "task_complete":
                continue
            stamp = e.get("timestamp")
            if not isinstance(stamp, str):
                return None
            try:
                date = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                if date.utcoffset() is None:
                    return None
                at = date.timestamp()
            except (ValueError, OverflowError, OSError):
                return None
            fingerprint = f"{info.st_dev}/{info.st_ino}/{end}/{p.get('turn_id', '')}"
            return at, hashlib.sha256(fingerprint.encode()).hexdigest()
        except (ValueError, AttributeError, RecursionError, TypeError, OSError, OverflowError):
            continue
    return None


def _summary(project):
    if not project["smoke"]:
        return "Project check"
    if project["stack"] in ("Static HTML", "Static HTML (custom preview)"):
        return "Static site smoke check"
    return "Build check"


def run_check(argv, root, env, cancelled, sink=subprocess.DEVNULL, timeout=900):
    """Own only this command group. A shutdown or timeout must not abandon its children."""
    env = {k: env[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "PWD") if k in env}
    env.update(CI="1", npm_config_offline="true", COREPACK_ENABLE_NETWORK="0",
               NEXT_TELEMETRY_DISABLED="1", ASTRO_TELEMETRY_DISABLED="1")
    with subprocess.Popen(argv, cwd=root, env=env, stdin=subprocess.DEVNULL,
                          stdout=sink, stderr=subprocess.STDOUT,
                          start_new_session=True) as process:
        deadline = time.monotonic() + timeout
        try:
            while not cancelled.is_set() and time.monotonic() < deadline:
                try:
                    return process.wait(timeout=min(0.25, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if process.returncode is None:
                for sig in (signal.SIGTERM, signal.SIGKILL):
                    try:
                        os.killpg(process.pid, sig)
                    except ProcessLookupError:
                        break
                    except PermissionError:
                        # macOS can return EPERM when only the unreaped leader remains.
                        # Check for exit only after signalling the group, never reuse a reaped PID.
                        if process.poll() is not None:
                            break
                        raise
                    if sig == signal.SIGTERM:
                        time.sleep(0.15)
                process.wait()
        return "cancelled" if cancelled.is_set() else "timeout"


def node_setup(project):
    """Preflight conventional Node recipes without executing tools or installing anything.

    None means a custom or non-Node command. An empty string means ready.
    """
    cli = {"Next.js": "next", "Vite": "vite", "Astro": "astro"}.get(project["stack"])
    check, preview = (project["commands"][key] for key in ("check", "preview"))
    manager = check[0]
    if (not cli or manager not in ("npm", "pnpm", "yarn") or len(check) != 3
            or check[1] != "run" or check[2] not in ("test", "check", "build")):
        return None
    local = "./node_modules/.bin/" + cli
    if preview[0] != local and preview[:3] != [manager, "run", "dev"]:
        return None
    root = Path(project["root"])
    if not shutil.which(manager):
        return f"Start Dispatch with {manager} on PATH, then run the check."
    if manager == "yarn" and preview[0] != local and any((root / p).is_file() for p in (".pnp.cjs", ".pnp.js")):
        return ""
    if not (root / local).is_file() or not os.access(root / local, os.X_OK):
        return (f"Prepare dependencies with {manager} in this folder using the project’s setup instructions. "
                f"Dispatch needs node_modules/.bin/{cli} here. No packages were installed.")
    return ""


class Connections:
    def __init__(self, directory, codex, pool):
        self.registry = Projects(directory)
        self.results = Handoffs(Path(directory) / "checks", pool, namespace="project")
        self.codex = codex
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.agents = Agents(directory)
        self.branches = BranchMonitor(self.agents, self.stop)
        self.jobs = {}
        self.errors = set()
        self.blocked_turns = {}
        self.first_previews = {}
        self.monitor = None

    def _live(self, project):
        return self.registry.match(project["root"]) == project

    def check(self, project, owner=None, turn=None, completed=None, *, start_preview=False):
        if not self._live(project):
            raise ValueError("This checkout changed. Reconnect it explicitly.")
        key = project["id"]
        attribution = dict(owner=owner, turn=turn, completed=completed, automatic=bool(turn),
                           connected=project["connected"])
        label = _summary(project)
        expected = None
        summary = "Checked after Codex completed a turn." if turn else "Checked from the connected checkout."
        if turn and turn.startswith("agent:"):
            event = self.agents.get()["sessions"].get(owner)
            if not event or event.get("turn") != turn[6:]:
                return
            expected = (event["rev"], event["stamp"], event["branch"])
            start_preview = True
            summary = "Checked after the agent finished."

        def allowed():
            if self.stop.is_set() or not self._live(project):
                return False
            if expected:
                latest = self.agents.get()["sessions"].get(owner, {})
                return latest.get("turn") == turn[6:]
            return True

        def run(argv, root, env, sink):
            if not allowed():
                return "cancelled"
            return run_check(argv, root, env, self.stop, sink)
        return self.results.publish(
            key, Path(project["root"]), project["commands"],
            summary, expected_snapshot=expected,
            attribution=attribution, identity=project["identity"], runner=run,
            preview_allowed=allowed if start_preview else None,
            steps=[(label, project["commands"]["check"])],
        )

    def begin(self, project, *, start_preview=False):
        """Start the initial check using only the current, trusted registration."""
        registered = self.registry.match(project["root"])
        if not registered or registered != project:
            raise ValueError("This checkout changed. Reconnect it explicitly.")
        if node_setup(registered):
            with self.lock:
                if start_preview:
                    self.first_previews[registered["id"]] = registered["connected"]
            return
        self._queue(registered, start_preview=start_preview)

    def _queue(self, project, owner=None, turn=None, completed=None, *, start_preview=False):
        key = project["id"]
        with self.lock:
            if self.stop.is_set():
                return
            if self.first_previews.get(key) == project["connected"]:
                start_preview = True
                self.first_previews.pop(key)
            if key in self.jobs:
                # Reconnecting preserves the ID but replaces the registration. Run
                # only the newest one once the current writer releases its lock.
                worker, latest, _ = self.jobs[key]
                if project != latest and self._live(project):
                    self.jobs[key] = worker, project, start_preview
                return
            self._start_locked(project, owner, turn, completed, start_preview=start_preview)

    def _start_locked(self, project, owner=None, turn=None, completed=None, *, start_preview=False):
        key = project["id"]

        def work():
            try:
                self.check(project, owner, turn, completed, start_preview=start_preview)
            except (ValueError, OSError) as exc:
                with self.lock:
                    self.errors.add(key)
                    if isinstance(exc, ChangedAfterTurn):
                        self.blocked_turns[key] = turn
            finally:
                with self.lock:
                    _, latest, launch = self.jobs.pop(key)
                    if latest != project and not self.stop.is_set():
                        self._start_locked(latest, start_preview=launch)

        self.errors.discard(key)
        worker = threading.Thread(target=work, daemon=True)
        self.jobs[key] = worker, project, start_preview
        worker.start()

    def index(self):
        locations = {}
        view = self.codex.view(locations=locations)
        self.agents.extend(view, locations)
        return view, locations

    def scan(self):
        projects = self.registry.list()
        live = self.registry.matches({p["id"]: p["root"] for p in projects})
        self.results.pool.prune_sessions(set(live), prefix="project:")
        with self.lock:
            for key, stamp in list(self.first_previews.items()):
                if live.get(key, {}).get("connected") != stamp:
                    self.first_previews.pop(key)
        if not any(p["auto"] for p in projects):
            return
        view, locations = self.index()
        if view["state"] != "connected":
            return
        matches = self.registry.matches({key: loc[0] for key, loc in locations.items()})
        groups = defaultdict(list)
        for row in view["sessions"]:
            project = matches.get(row["id"])
            if project and project["auto"]:
                groups[project["id"]].append(row)
        for key, rows in groups.items():
            if any(row["status"] in ("working", "waiting") or row["helpers"] for row in rows):
                continue
            project = matches[rows[0]["id"]]
            candidates = []
            for row in rows:
                if row["status"] != "done" or row["updated"] < int(project["connected"]):
                    continue
                location = locations[row["id"]][1]
                if isinstance(location, dict):
                    event = (location["time"], "agent:" + location["turn"])
                else:
                    event = _completion(self.codex.home / "sessions", location)
                if event and project["connected"] < event[0] <= time.time() + 5:
                    candidates.append((*event, row["id"]))
            if not candidates:
                continue
            candidates.sort(reverse=True)
            if len(candidates) > 1 and candidates[0][0] == candidates[1][0]:
                continue  # Concurrent edits cannot be attributed by a timestamp tie.
            at, turn, owner = candidates[0]
            with self.lock:
                if self.blocked_turns.get(key) == turn:
                    continue
            def conflict(row):
                if row["id"] == owner:
                    return False
                evidence = locations[row["id"]][1]
                if isinstance(evidence, dict):
                    return evidence["time"] >= at
                return row["updated"] >= int(at)

            if any(conflict(row) for row in rows):
                continue
            try:
                prior = self.results.metadata(key)
            except (ValueError, OSError):
                with self.lock:
                    self.errors.add(key)
                continue
            if (prior.get("connected") == project["connected"]
                    and (prior.get("turn") == turn or at <= (prior.get("completed") or 0))):
                continue
            if prior.get("connected") != project["connected"] and node_setup(project):
                continue
            self._queue(project, owner, turn, at)

    def start(self):
        def loop():
            while not self.stop.is_set():
                try:
                    self.scan()
                except (ValueError, OSError):
                    pass  # The foreground view will show invalid storage. Retry when repaired.
                self.stop.wait(2)
        self.monitor = threading.Thread(target=loop, name="dispatch-checkouts", daemon=True)
        self.monitor.start()
        self.branches.start()

    def close(self):
        self.stop.set()
        self.branches.close()
        if self.monitor:
            self.monitor.join(timeout=3)
        with self.lock:
            jobs = [worker for worker, _, _ in self.jobs.values()]
        for job in jobs:
            job.join(timeout=3)

    def owners(self, locations):
        matches = self.registry.matches({key: loc[0] for key, loc in locations.items()})
        owners = {}
        for project in self.registry.list():
            try:
                meta = self.results.metadata(project["id"])
            except (ValueError, OSError):
                continue
            owner = meta.get("owner")
            if matches.get(owner) == project and meta.get("connected") == project["connected"]:
                owners[owner] = project
        return owners

    def list(self):
        entries = []
        projects = self.registry.list()
        live = self.registry.matches({p["id"]: p["root"] for p in projects})
        for project in projects:
            key = project["id"]
            valid = live.get(key) == project
            with self.lock:
                issue = key in self.errors
                queued = key in self.jobs
            entries.append(dict(id=key, name=_text(Path(project["root"]).name) or "Local checkout",
                                stack=project["stack"], auto=project["auto"], smoke=project["smoke"],
                                available=valid, issue=issue, queued=queued))
        return entries

    def history(self, project, owner, *, include_last=False):
        if not project or not owner or not self._live(project):
            return []
        try:
            return self.results.history(project, owner, include_last=include_last)
        except (OSError, ValueError):
            return []  # A concurrent reconnect can replace the result.

    def result(self, project, action=None, expected=None, *, owner=None):
        key = project["id"]
        meta = self.results.metadata(key)
        if action == "stop":
            self.results.pool.stop("project:" + key)
        if not self._live(project):
            raise ValueError("Checkout unavailable.")
        if meta.get("connected") != project["connected"]:
            # Setup may have stopped before publishing even its running record.
            # Only a project action can start the first check, never a session.
            if not owner and action in (None, "check"):
                with self.lock:
                    if key in self.jobs:
                        return None
                    launch = self.first_previews.get(key) == project["connected"]
                setup = node_setup(project)
                if action == "check" and not setup:
                    self.begin(project)
                    return None
                if setup is not None:
                    root = Path(project["root"])
                    branch = _text(git(root, "rev-parse", "--abbrev-ref", "HEAD"), 255)
                    return dict(kind="preparation", projectId=key, setup=setup, startPreview=launch,
                                branch=branch, rev=git(root, "rev-parse", "HEAD"),
                                queued=False, check={"state": "setup"}, preview={"state": "off"})
            raise ValueError("Registration changed.")
        if owner and meta.get("owner") != owner:
            raise ValueError("Registration changed.")
        if action == "check":
            self._queue(project, meta.get("owner"))
        if action in ("start", "open"):
            result = self.results.action(key, action, expected, project=project)
        else:
            result = self.results.detail(key, project=project)
        if not result or (owner and self.results.metadata(key).get("owner") != owner):
            raise ValueError("Result changed.")
        from .insights import labels
        commands = labels(project)
        result.update(kind="connected", projectId=key, smoke=project["smoke"], auto=project["auto"],
                      checkLabel=commands["check"], previewLabel=commands["preview"])
        with self.lock:
            result["queued"] = key in self.jobs
            result["issue"] = key in self.errors
        if result["queued"]:
            result["check"].pop("problem", None)
        return result

    def detail(self, key, action=None, expected=None):
        project = next((p for p in self.registry.list() if p["id"] == key), None)
        if not project:
            raise LookupError("Unknown project")
        return self.result(project, action, expected)
