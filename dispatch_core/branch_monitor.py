"""Fetch only dedicated, explicitly approved branches, never from an HTTP handler."""

from __future__ import annotations

import os
import threading
import time
import uuid
from pathlib import Path

from . import branch_agent
from .agents import _enabled, _load, _save
from .handoffs import _lock, _open_directory


class BranchMonitor:
    def __init__(self, agents, stop):
        self.agents = agents
        self.stop = stop
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self._loop, name="dispatch-branches", daemon=True)
        self.thread.start()

    def close(self):
        if self.thread:
            self.thread.join(timeout=3)

    def _one(self, src, project):
        key = src["id"]
        if str(uuid.UUID(key)) != key:
            raise ValueError("Invalid source key.")

        def allowed():
            return (not self.stop.is_set() and self.agents.get()["sources"].get(key) == src
                    and self.agents.projects.match(project["root"]) == project)

        directory = _open_directory(self.agents.store.directory, False)
        try:
            # One writer across dashboards, even when two processes share a profile.
            with _lock(directory, key, writer=True):
                try:
                    if not allowed():
                        return
                    delivery = branch_agent.poll(Path(project["root"]), src["branch"], allowed=allowed)
                    if delivery and allowed():
                        self.agents.record(src, project, {"session": "branch", "type": "finish"},
                                           delivery=delivery)
                        return
                    issue = ""
                except (OSError, ValueError):
                    issue = "Sync paused. Check Git access, local edits and branch history."
                if not self.stop.is_set() and issue != src["issue"]:
                    with self.agents.store._store(write=True) as fd:
                        data = _load(fd)
                        current = data["sources"].get(key)
                        if current == src:
                            current["issue"] = issue
                            _save(fd, data)
        finally:
            os.close(directory)

    def _loop(self):
        due = {}
        while not self.stop.is_set():
            try:
                sources = self.agents.get()["sources"]
                for key, src in sources.items():
                    if self.stop.is_set():
                        return
                    if src["kind"] != "cloud" or due.get(key, 0) > time.monotonic():
                        continue
                    projects = self.agents.projects.list()
                    project = next((p for p in projects if _enabled(src, p)), None)
                    if project:
                        self._one(src, project)
                    due[key] = time.monotonic() + 15
                due = {key: t for key, t in due.items() if key in sources}
            except (OSError, ValueError, KeyError, TypeError):
                pass
            self.stop.wait(2)
