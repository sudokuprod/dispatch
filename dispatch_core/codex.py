"""Local Codex metadata adapter. No dependency on a Dispatch workspace."""

from __future__ import annotations

import os
import re
import sqlite3
import stat
import threading
import time
from collections import Counter
from contextlib import closing
from pathlib import Path

from .activity import ActivityReader

_DATABASE = re.compile(r"state_([0-9]{1,9})\.sqlite")
_ID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
_UNSAFE = re.compile(r"""[\x00-\x1f\x7f\\\u202a-\u202e\u2066-\u2069]|://|(?:^|[\s=:("'])~?/""")
_PRIORITY = {"waiting": 0, "working": 1}


def _index(home):
    try:
        candidates = [(int(match[1]), f) for f in home.iterdir()
                      if (match := _DATABASE.fullmatch(f.name))]
    except FileNotFoundError:
        return None
    if not candidates:
        return None
    path = max(candidates)[1]
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("Invalid index")
    return path


def _text(value, limit=140):
    if isinstance(value, str) and len(value) <= limit and not _UNSAFE.search(value):
        return value.strip()
    return ""


def _catalog(db, now):
    """Select known metadata only. Older indexes may lack names and spawn edges."""
    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("BEGIN")
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    fields = {r[1] for r in db.execute("PRAGMA table_info(threads)")}
    if ("threads" not in tables or not {"archived", "id"} <= fields
            or not fields.intersection({"updated_at", "updated_at_ms"})):
        raise ValueError("Unrecognized index")
    updated = "t.updated_at" if "updated_at" in fields else "0"
    if "updated_at_ms" in fields:
        updated = f"coalesce(nullif(t.updated_at_ms,0)/1000,{updated})"
    select = ["id", updated]
    # Codex can use the opening prompt as its title. Only show explicit names.
    name = "name" if "name" in fields else "NULL"
    if "first_user_message" in fields:
        name = (f"CASE WHEN length(trim({name}))>0 AND "
                f"instr(trim(first_user_message,char(9,10,13,32)),trim({name}))=1 "
                f"THEN NULL ELSE {name} END")
    select += [name] + [f if f in fields else "NULL" for f in ("cwd", "git_branch", "rollout_path")]
    filters = ["archived=0"]
    if "thread_source" in fields:
        # Codex can open a standalone sidebar chat on the user's behalf.
        # Spawn edges and internal sources still exclude helpers below.
        filters.append("coalesce(thread_source,'') IN ('user','agent_created_thread','')")
        if "source" in fields:
            filters.append("coalesce(source,'') NOT IN ('guardian_review','subagent')")
    elif "source" in fields:
        filters.append("source IN ('cli','vscode','appServer','exec','unknown')")
    edges = "thread_spawn_edges" in tables and {"child_thread_id", "parent_thread_id"} <= {
        r[1] for r in db.execute("PRAGMA table_info(thread_spawn_edges)")}
    if edges:
        filters.append("id NOT IN (SELECT child_thread_id FROM thread_spawn_edges "
                       "WHERE child_thread_id IS NOT NULL)")
    query = "SELECT " + ",".join(select) + " FROM threads AS t WHERE " + " AND ".join(filters)
    parents = list(db.execute(query))
    children = []
    if edges and "rollout_path" in fields:
        children = list(db.execute(
            "SELECT e.parent_thread_id,t.rollout_path FROM thread_spawn_edges e "
            "JOIN threads t ON t.id=e.child_thread_id WHERE t.archived=0 AND "
            + updated + ">?", (int(now) - 86400,)))
    return parents, children


class CodexSessions:
    def __init__(self):
        self.home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser().absolute()
        self.activity = ActivityReader(self.home / "sessions")
        self.lock = threading.Lock()

    def _rows(self, path, locations):
        now = time.time()
        uri = path.as_uri() + "?mode=ro"
        # Include committed WAL records on a running Codex instance.
        for suffix in ("-wal", "-shm", "-journal"):
            sidecar = Path(str(path) + suffix)
            if sidecar.is_symlink():
                raise ValueError("Invalid index companion")
        wal = Path(str(path) + "-wal").is_file()
        if wal and not Path(str(path) + "-shm").is_file():
            raise ValueError("Waiting for index")
        if not wal:
            uri += "&immutable=1"
        with closing(sqlite3.connect(uri, uri=True, timeout=0.25)) as db:
            parents, children = _catalog(db, now)
        helpers = Counter()
        visible = {key for key, *_ in parents if isinstance(key, str) and _ID.fullmatch(key)}
        for parent, log in children:
            if parent in visible and log and self.activity.read(log, now)["status"] in ("working", "waiting"):
                helpers[parent] += 1
        rows = []
        for key, updated, name, cwd, branch, log in parents:
            if key not in visible:
                continue
            if locations is not None:
                # Private join keys never enter the response object.
                locations[key] = (cwd if isinstance(cwd, str) else "", log)
            project = _text(Path(cwd).name) if isinstance(cwd, str) else ""
            activity = self.activity.read(log, now)
            seconds = updated if isinstance(updated, (int, float)) and 0 < updated < 253402300800 else 0
            rows.append({"id": key, "title": _text(name) or "Session " + key[-6:],
                         "project": project or "No project", "branch": _text(branch, 255),
                         "updated": int(max(seconds, activity["timestamp"])),
                         "status": activity["status"], "action": activity["action"],
                         "helpers": helpers[key]})
        return sorted(rows, key=lambda row: (_PRIORITY.get(row["status"], 2), -row["updated"], row["id"]))

    def view(self, *, locations=None):
        with self.lock:
            data = {"source": "codex", "state": "missing", "sessions": []}
            try:
                path = _index(self.home)
                if path:
                    data.update(state="connected", sessions=self._rows(path, locations))
            except (OSError, sqlite3.Error, ValueError, OverflowError):
                data["state"] = "unavailable"
            return data
