"""Project a private workspace into a read model safe for the local UI."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .previews import Previews
from .workspace import Workspace


def version(data, key):
    # Bind an existing process to both the files and the startup recipe.
    value = (data["tasks"][key]["version"], data["commands"])
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class Board:
    def __init__(self, workspace: Workspace, pool: Previews):
        self.workspace = workspace
        self.pool = pool

    def _row(self, data, key):
        row = self.workspace.describe(data, key)
        expected = "" if row["stale"] else version(data, key)
        run = self.pool.status(key, expected=expected).copy()
        stamp = run.pop("stamp")
        if row["stale"] or (stamp and stamp != expected):
            run["url"] = None
            if run["state"] in ("starting", "ready"):
                run["state"] = "outdated"
        return dict(row, preview=run)

    def view(self):
        data = self.workspace.read()
        return {"project": Path(data["repo"]).name, "demo": data["demo"],
                "tasks": [self._row(data, k) for k in data["tasks"]]}

    def task(self, key):
        data = self.workspace.read()
        return dict(self._row(data, key), token=version(data, key))

    def action(self, action, key, *, expected=None):
        data = self.workspace.read()
        self.workspace.get(data, key)
        if expected is not None and version(data, key) != expected:
            raise ValueError("The reviewed task changed.")
        if action == "stop":
            self.pool.stop(key)
        elif action == "start":
            if self.workspace.describe(data, key)["stale"]:
                raise ValueError("Files changed or checkout unavailable. Run a full check first.")
            commands = data["commands"]
            self.pool.start(key, self.workspace.root(key), commands["preview"],
                            commands["route"], version(data, key))
        elif action == "open":
            if self.workspace.describe(data, key)["stale"]:
                raise ValueError("Source changed. Run a full check.")
            self.pool.confirm(key, version(data, key))
        else:
            raise ValueError("Unknown action.")
        row = self._row(self.workspace.read(), key)
        if action == "open" and row["preview"]["state"] != "ready":
            raise ValueError("Preview changed. Check its current status before opening.")
        return row
