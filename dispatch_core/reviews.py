"""Join a visible Codex session with one specific worktree or registered result."""

from __future__ import annotations

import os
from collections import Counter
from pathlib import Path

from .activity_feed import WorkFeed
from .codex import CodexSessions
from .companion import Companion
from .handoffs import Handoffs
from .timeline import timeline


def local_handoffs(pool):
    configured = os.environ.get("DISPATCH_RESULTS_DIR")
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    path = Path(configured) if configured else state / "dispatch-oss"
    if not path.is_absolute():
        raise ValueError("Choose an absolute results directory.")
    return Handoffs(path, pool)


class SessionReviews:
    def __init__(self, board, pool):
        self.codex = CodexSessions()
        self.feed = WorkFeed(self.codex.home / "sessions")
        self.local = local_handoffs(pool)
        self.board = board
        from .connections import Connections
        self.connections = Connections(self.local.directory, self.codex, pool)
        directory = os.environ.get("DISPATCH_COMPANION_DIR")
        self.companion = Companion(Path(directory)) if directory and Path(directory).is_absolute() else None
        self.current = os.environ.get("CODEX_THREAD_ID", "")

    def _tasks(self, locations):
        """Auto-match a dedicated checkout only when it belongs to a single thread."""
        tasks = {}
        if self.board:
            workspace = self.board.workspace
            counts = Counter(cwd for cwd, _ in locations.values() if cwd)
            for key, task in workspace.read()["tasks"].items():
                root = str(workspace.root(key))
                linked = task.get("session")
                if linked:
                    tasks.setdefault(linked, []).append(key)
                elif counts[root] == 1:
                    owner = next(s for s, (cwd, _) in locations.items() if cwd == root)
                    tasks.setdefault(owner, []).append(key)
        return {owner: keys[0] for owner, keys in tasks.items() if len(keys) == 1}

    def _source(self, key, tasks, connected):
        if self.local.registered(key):
            return "result"
        if key in connected:
            return "connected"
        if key in tasks:
            return "workspace"
        if self.companion and self.companion.registered(key):
            return "companion"
        return None

    def _index(self):
        view, locations = self.connections.index()
        if view["state"] == "connected":
            self.local.pool.prune_sessions(locations)
        return view, locations

    def view(self):
        view, locations = self._index()
        tasks = self._tasks(locations)
        connected = self.connections.owners(locations)
        for row in view["sessions"]:
            key = row["id"]
            row["current"] = key == self.current
            try:
                row["hasResult"] = self._source(key, tasks, connected) is not None
            except (OSError, ValueError):
                row["hasResult"] = False
        view["projects"] = self.connections.list()
        view["firstRun"] = not view["projects"] and self.connections.registry.first_run()
        if view["projects"]:
            links = {project["id"]: key for key, project in connected.items()}
            matches = self.connections.registry.matches({key: loc[0] for key, loc in locations.items()})
            # A folder match can link activity, never grant another thread its result.
            for row in view["sessions"]:
                match = matches.get(row["id"])
                if match:
                    row["projectId"] = match["id"]
                    links.setdefault(match["id"], row["id"])
            for project in view["projects"]:
                project["sessionId"] = links.get(project["id"])
        return view

    def _workspace_result(self, task, action, expected):
        if action:
            self.board.action(action, task, expected=expected)
        row = self.board.task(task)
        if expected and row["token"] != expected:
            raise ValueError("The reviewed task changed.")
        return {"kind": "workspace", "token": row["token"], "summary": row["title"], "verify": row["note"],
                "check": dict(row["check"], steps=[]), **{k: row[k] for k in
                ("rev", "branch", "preview", "gone", "stale")}}

    def _result(self, key, cwd, tasks, action, expected, connected):
        source = self._source(key, tasks, connected)
        if source == "connected":
            return self.connections.result(connected[key], action, expected, owner=key)
        if source == "result":
            return self.local.action(key, action, expected=expected) if action else self.local.detail(key)
        if source == "workspace":
            return self._workspace_result(tasks[key], action, expected)
        if self.companion and (not action or (source == "companion" and action == "open")):
            result = self.companion.confirm(key, cwd) if action else self.companion.detail(key, cwd)
            if action and (not result or result["preview"]["state"] != "ready"
                           or (expected is not None and result.get("token") != expected)):
                raise ValueError("Preview unavailable. Refresh the session.")
            return result
        if action:
            raise ValueError("No matching managed preview.")
        return None

    def detail(self, key, action=None, expected=None):
        # Refresh the visible set on every action. An archived thread loses access.
        view, locations = self._index()
        if view["state"] != "connected":
            raise OSError("Session index unavailable")
        row = next((s for s in view["sessions"] if s["id"] == key), None)
        if row is None:
            raise LookupError("Unknown session")
        cwd, log = locations[key]
        matched = self.connections.registry.match(cwd) if cwd else None
        checkout = matched["root"] if matched else cwd
        if sum(path == cwd for path, _ in locations.values()) > 1:
            cwd = ""  # A shared folder alone cannot identify a session's check.
        tasks = self._tasks(locations)
        result = self._result(key, cwd, tasks, action, expected, self.connections.owners(locations))
        history = self.connections.history(matched, key, include_last=True) if matched else []
        if result and result["kind"] == "connected" and result["check"]["state"] == "running":
            # A writer can finish while this request is assembling the feed.
            if not any(row["at"] == result["check"]["at"] for row in history):
                history.append(result["check"])
        smoke = bool(matched and matched["smoke"])
        if isinstance(log, dict):
            feed = self.connections.agents.feed(key, history, smoke)
            return dict(row, result=result, feed=feed, projectId=matched["id"] if matched else None,
                        stages=[], stageSource="events", updates=[], updateHistory=[])
        feed = self.feed.read(log, checkout, key, history, smoke=smoke)
        stages = self.local.stages(key)
        if self.companion:
            stages = self.companion.stages(key) + stages
        return dict(row, result=result, feed=feed, projectId=matched["id"] if matched else None,
                    **timeline(self.codex.home / "sessions", log, stages))
