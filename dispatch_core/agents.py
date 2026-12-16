"""Opt-in client bindings. Only reduced, checkout-scoped evidence goes on disk."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .activity_feed import merge_checks
from .codex import _text
from .command_events import command_event
from .file_events import file_event, _relative
from .handoffs import _lock, _read, _write
from .projects import Projects, check_arguments
from .source import _run, git, snapshot

NAMES = {"claude": "Claude Code", "deepseek": "DeepSeek TUI", "cloud": "Cloud branch",
         "local": "Local agent", "custom": "Event stream"}
_STATE = {"start": "working", "edit": "working", "command": "working", "waiting": "waiting",
          "finish": "done", "error": "stopped"}
_TITLES = {"start": "Turn started", "finish": "Turn completed", "waiting": "Waiting for input",
           "error": "Run stopped"}
_INDEX = "sources.json"


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _load(directory):
    data = _read(directory, _INDEX) if directory is not None else None
    if data is None:
        return {"sources": {}, "sessions": {}}
    if not isinstance(data, dict) or not all(isinstance(data.get(k), dict) for k in ("sources", "sessions")):
        raise ValueError("Invalid agent registry.")
    return data


def _save(directory, data):
    # Bound history even when an adapter creates a new ID on every invocation.
    sessions = data["sessions"]
    while len(sessions) > 96:
        key = min(sessions, key=lambda k: sessions[k]["time"])
        _forget(directory, data, key)
    _write(directory, _INDEX, data)


def _forget(directory, data, key):
    if str(uuid.UUID(key)) != key:
        raise ValueError("Invalid session key.")
    data["sessions"].pop(key)
    try:
        os.unlink(key + ".events.json", dir_fd=directory)
    except FileNotFoundError:
        pass


def _enabled(source, project):
    return bool(project and project["id"] == source["project"]
                and project["connected"] == source["connected"])


def _checkout_changes(root):
    # Keep only safe paths and stat fingerprints, never a diff or file contents.
    raw = _run(root, "status", "--porcelain=v1", "--no-renames", "-z", "--untracked-files=all")
    changes = {}
    for entry in raw.split(b"\0"):
        path = _relative(os.fsdecode(entry[3:]), str(root), str(root)) if entry else None
        if not path:
            continue
        try:
            stat = (root / path).lstat()
            changes[path] = [stat.st_mtime_ns, stat.st_size]
        except OSError:
            changes[path] = None
        if len(changes) == 128:
            break
    return changes


def observed(root, before):
    """Changes relative to a run's start, including files committed during the run."""
    head = git(root, "rev-parse", "HEAD")
    paths = _checkout_changes(root)
    if not before:
        return {"head": head, "dirty": paths}, []
    base = before.get("head")
    edits = {p for p in paths if p not in before["dirty"] or paths[p] != before["dirty"][p]}
    edits.update(before["dirty"].keys() - paths.keys())
    if head != base and isinstance(base, str) and re.fullmatch(r"[a-f0-9]{40,64}", base):
        diff = _run(root, "diff", "--no-ext-diff", "--no-textconv", "--name-only", "-z", base, head, "--")
        edits.update(os.fsdecode(name) for name in diff.split(b"\0") if name)
    return {"head": head, "dirty": paths}, sorted(edits)[:128]


def _append(log, event, root, at, paths):
    entries = log["entries"]
    kind = event["type"]
    if paths:
        files = file_event({"success": True, "changes": [
            {"path": p, "type": "update"} for p in paths[:128]]}, root, cwd=event.get("cwd", root) if kind == "edit" else root)
        if files:
            files["title"] = "Checkout changes" if kind != "edit" else files["title"]
            entries.append(dict(files, id=uuid.uuid4().hex, at=at))
    if kind == "command":
        line = event.get("command")
        if not isinstance(line, str) or not 0 < len(line) <= 8192:
            return
        result = command_event(dict(command=line, cwd=event.get("cwd", root), exit_code=event.get("code"),
                                    aggregated_output=event.get("output"), duration_ms=event.get("ms")))
        if result:
            row, retry = result
            if retry:
                tag = retry.hex()
                for past in reversed(entries):
                    if past.get("_run") == tag:
                        if past["state"] == "fail" and row["state"] == "pass":
                            row.update(recovered=True, afterEdits=any(
                                item["kind"] == "files" for item in entries[entries.index(past)+1:]))
                        break
                row["_run"] = tag
            entries.append(dict(row, id=uuid.uuid4().hex, at=at))
    elif kind in _TITLES:
        title = _TITLES[kind]
        if kind == "finish" and event.get("delivery") and isinstance(event["delivery"], str):
            title = "Received commit " + event["delivery"][:8]
        entries.append(dict(id=uuid.uuid4().hex, at=at, title=title, kind="turn",
                            state="stopped" if kind == "error" else "info"))
    while len(entries) > 64 or len(json.dumps(log)) > 108000:
        if not entries:
            raise ValueError("Agent record too large.")
        entries.pop(0)
        log["truncated"] = True


def _activity(entries):
    for entry in reversed(entries):
        if entry["kind"] == "files":
            files = entry.get("files", [])
            if len(files) == 1:
                return "Changed " + files[0]["path"][:90]
            return entry["title"]
        if entry["kind"] in ("check", "error"):
            status = {"pass": "passed", "fail": "failed", "stopped": "stopped"}
            return entry["title"] + " · " + status.get(entry["state"], "outcome unknown")
        if entry["title"] != "Turn completed":
            return entry["title"]
    return "Turn completed"


class Agents:
    """All producers enter here, outside the browser. No event supplies a project command."""

    def __init__(self, directory):
        self.projects = Projects(directory)
        self.store = Projects(Path(directory) / "agents")

    def get(self):
        with self.store._store() as directory:
            return _load(directory)

    def bind(self, project, provider, name=None, *, branch=None):
        name = name or NAMES[provider]
        if (not re.fullmatch(r"[\w .+-]{1,40}", name) or name.strip() != name
                or name.lower() in ("codex", "dispatch") or not name.strip()):
            raise ValueError("Use a short agent name with letters, digits, spaces, dots or dashes.")
        if any(name.casefold() == label.casefold() and kind != provider for kind, label in NAMES.items()):
            raise ValueError("Choose a name distinct from other agent types.")
        check_arguments([name])
        with self.store._store(write=True, create=True) as directory:
            data = _load(directory)
            sources = data["sources"]
            for src in sources.values():
                if (src["project"] == project["id"] and src["kind"] == provider
                        and not _enabled(src, project)):
                    raise ValueError(f"Remove expired source {src['id']} with agent remove, then add it again.")
                if not _enabled(src, project):
                    continue
                if provider == src["kind"] and name == src["name"] and branch == src.get("branch"):
                    return src
                if provider in ("cloud", src["kind"]) or src["kind"] == "cloud":
                    raise ValueError("Use a separate checkout or remove the existing agent binding.")
            if len(sources) >= 32:
                raise ValueError("Remove an unused source before adding another.")
            key = str(uuid.uuid4())
            source = dict(id=key, project=project["id"], connected=project["connected"],
                          kind=provider, name=name, issue="")
            if branch:
                source["branch"] = branch
            sources[key] = source
            _save(directory, data)
            return source

    def remove(self, key):
        if str(uuid.UUID(key)) != key:
            raise ValueError("Choose an ID from agent list.")
        with self.store._store(write=True, create=True) as directory:
            try:
                with _lock(directory, key, writer=True):
                    data = _load(directory)
                    if not data["sources"].pop(key, None):
                        raise ValueError("No matching source.")
                    for session, row in list(data["sessions"].items()):
                        if row["source"] == key:
                            _forget(directory, data, session)
                    _save(directory, data)
            except BlockingIOError:
                raise ValueError("Branch sync in progress. Retry in a moment.") from None

    def find(self, provider, cwd):
        project = self.projects.match(cwd)
        if project:
            for src in self.get()["sources"].values():
                if src["kind"] == provider and _enabled(src, project):
                    return src, project
        return None

    def record(self, src, project, event, *, delivery=None):
        kind, raw = event.get("type"), event.get("session")
        event = {k: v for k, v in event.items() if k != "delivery"}
        if (not isinstance(raw, str) or not raw.strip() or len(raw) > 512 or not raw.isprintable()
                or not isinstance(kind, str) or kind not in _STATE):
            raise ValueError("Expected a session and a supported event type.")
        root = Path(project["root"])
        if not _enabled(src, project) or self.projects.match(str(root)) != project:
            raise ValueError("Reconnect this checkout before sending events.")
        key = str(uuid.uuid5(uuid.UUID(src["id"]), raw))
        event_id = event.get("id")
        marker = _digest(kind + ":" + event_id) if isinstance(event_id, str) and event_id else None
        # Git I/O stays outside the registry lock. At completion bind the future
        # check to the actual tree, even if the dashboard isn't running yet.
        telemetry = src["kind"] == "cloud" and not delivery
        start = observed(root, None)[0] if kind == "start" and not telemetry else None
        version = snapshot(root) if kind == "finish" and not telemetry else None
        if version and (version["identity"] != project["identity"] or
                        (delivery and version["rev"] != delivery["rev"])):
            raise ValueError("Checkout changed during delivery.")
        with self.store._store(write=True) as directory:
            data = _load(directory)
            live = data["sources"].get(src["id"])
            if not live or live.get("branch") != src.get("branch"):
                raise ValueError("Source no longer active.")
            row = data["sessions"].get(key)
            log = _read(directory, key + ".events.json") or {"entries": [], "seen": [], "truncated": False}
            if marker and marker in log["seen"]:
                return False
            if not delivery and (not row or row["status"] in ("done", "stopped")) and kind != "start":
                return False  # A late tool acknowledgement cannot resurrect a closed turn.
            if marker:
                log["seen"] = (log["seen"] + [marker])[-128:]
            paths = [event["path"]] if kind == "edit" and isinstance(event.get("path"), str) else []
            if start and (not row or row["status"] not in ("working", "waiting")):
                log["baseline"] = start
            if telemetry:
                # A remote report cannot set a revision, finish a local check or
                # grant preview access. Only the pinned Git delivery does that.
                if kind == "finish":
                    event = dict(event, type="waiting")
            elif delivery:
                paths = delivery["files"]
                live["branch"]["rev"] = delivery["rev"]
                event = dict(event, delivery=delivery["rev"])
            elif kind in ("finish", "error") and log.get("baseline"):
                _, changed = observed(root, log.pop("baseline"))
                reported = set()
                for entry in reversed(log["entries"]):
                    if entry["kind"] == "turn" and entry["title"] == "Turn started":
                        break
                    reported.update(f["path"] for f in entry.get("files", ()))
                paths = [p for p in changed if p not in reported]
            moment = time.time()
            at = datetime.fromtimestamp(moment, timezone.utc).isoformat(timespec="microseconds")
            _append(log, event, str(root), at, paths)
            if not telemetry:
                live["issue"] = ""
            current = dict(source=src["id"], status=_STATE[kind], time=moment,
                           action=_activity(log["entries"]))
            if telemetry and kind == "finish":
                current.update(status="waiting", awaiting=True)
                log["entries"][-1]["title"] = "Waiting for Git delivery"
            if version:
                current.update(rev=version["rev"], stamp=version["stamp"], branch=version["branch"],
                               turn=uuid.uuid4().hex)
            data["sessions"][key] = current
            _write(directory, key + ".events.json", log)
            _save(directory, data)
        return True

    def extend(self, view, locations, *, data=None):
        data = self.get() if data is None else data
        sources = data["sources"]
        projects = self.projects.list() if sources else []
        trusted = self.projects.matches({p["id"]: p["root"] for p in projects}) if projects else {}
        visible = []
        for src in sources.values():
            project = trusted.get(src["project"])
            active = _enabled(src, project)
            label = _text(Path(project["root"]).name) if project else ""
            visible.append(dict(name=src["name"], kind=src["kind"], active=active,
                                project=label or "Unavailable", issue=src["issue"] if active else
                                "Checkout disconnected or replaced. Remove this source and add it again."))
        view["agents"] = dict(count=len(visible), sources=visible, codex=view["state"])
        for key, row in data["sessions"].items():
            src = sources[row["source"]]
            project = trusted.get(src["project"])
            if key in locations or not _enabled(src, project):
                continue
            locations[key] = (project["root"], row)
            status = row["status"]
            if status in ("working", "waiting") and row["time"] < time.time() - 1800:
                status = "idle"
            view["sessions"].append(dict(id=key, project=_text(Path(project["root"]).name) or "Checkout",
                                         title=src["name"] + " · " + key[-6:], agent=src["name"],
                                         provider=src["kind"], branch=_text(row.get("branch") or src.get("branch", {}).get("local", ""), 200),
                                         status=status, updated=int(row["time"]), helpers=0,
                                         action=("Waiting for Git delivery" if row.get("awaiting") else "Waiting for input")
                                         if status == "waiting" else row.get("action", "")))
            view.update(source="agents", state="connected")
        if view["source"] == "agents":
            priority = {"waiting": 0, "working": 1}
            view["sessions"].sort(key=lambda s: (priority.get(s["status"], 2), -s["updated"], s["id"]))

    def feed(self, key, history, smoke):
        with self.store._store() as directory:
            if key not in _load(directory)["sessions"]:
                raise LookupError("Source removed.")
            data = _read(directory, key + ".events.json")
        rows = [{k: v for k, v in row.items() if not k.startswith("_")} for row in data["entries"]]
        return merge_checks(rows, data["truncated"], history, smoke)
