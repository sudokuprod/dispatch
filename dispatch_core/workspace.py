"""State shared by short-lived CLI writers and the foreground dashboard."""

from __future__ import annotations

import fcntl
import json
import os
import re
import shlex
import subprocess
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .previews import validate_preview
from .source import add_worktree, git, snapshot


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def label(value: str, limit: int) -> str:
    if not value.strip() or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError(f"Use 1–{limit} printable characters.")
    return value.strip()


def recipe(preview: str, check: str, route: str) -> dict:
    run, test = shlex.split(preview), shlex.split(check)
    validate_preview(run, route)
    if not test or not test[0] or any("\x00" in word for word in test):
        raise ValueError("Supply the full check command.")
    return {"preview": run, "check": test, "route": route}


class Workspace:
    """One trusted project per private state directory. No machine-wide registry."""

    def __init__(self, path: Path):
        self.path = path.absolute()
        self.file = self.path / "workspace.json"

    def create(self, repo: Path, commands: dict, *, demo=False):
        repo = repo.resolve(strict=True)
        if str(repo) != git(repo, "rev-parse", "--show-toplevel"):
            raise ValueError("Pass the root of a Git working tree.")
        git(repo, "rev-parse", "--verify", "HEAD")
        if repo in self.path.resolve().parents:
            raise ValueError("Keep state outside the project you are attaching.")
        self.path.mkdir(mode=0o700, parents=True, exist_ok=demo)
        (self.path / "trees").mkdir()
        self._save({"schema": 1, "repo": str(repo), "demo": demo,
                    "commands": commands, "tasks": {}})

    def read(self):
        if not self.file.is_file():
            raise ValueError("Workspace not initialized. Run init or demo first.")
        if (self.path.is_symlink() or self.file.is_symlink()
                or self.path.stat().st_uid != os.getuid() or self.path.stat().st_mode & 0o077):
            raise ValueError("Use a private state directory (mode 0700) without symlinks.")
        data = json.loads(self.file.read_text(encoding="utf-8"))
        if data.get("schema") != 1:
            raise ValueError("Unsupported workspace format.")
        return data

    def _save(self, data):
        tmp = self.path / "workspace.tmp"
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.file)

    @contextmanager
    def lock(self, name, *, wait=False):
        with (self.path / (name + ".lock")).open("a") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
            except BlockingIOError:
                raise ValueError(f"{name} already running for this workspace.") from None
            yield

    @contextmanager
    def update(self):
        with self.lock("writer", wait=True):
            data = self.read()
            yield data
            self._save(data)

    def root(self, key):
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", key):
            raise ValueError("Use a short lowercase task ID with letters, digits or hyphens.")
        return self.path / "trees" / key

    def add(self, key, title):
        root = self.root(key)
        title = label(title, 160)
        with self.update() as data:
            if key in data["tasks"]:
                raise ValueError("That task already exists.")
            add_worktree(Path(data["repo"]), root, "dispatch/" + key)
            data["tasks"][key] = {
                "title": title, "version": snapshot(root), "check": None,
                "event": {"agent": "", "status": "working", "note": "", "at": now()},
            }
        return root

    @staticmethod
    def get(data, key):
        if key not in data["tasks"]:
            raise ValueError("Unknown task ID.")
        return data["tasks"][key]

    def report(self, key, status, note, agent, session=None):
        if status not in ("waiting", "working", "ready"):
            raise ValueError("Expected waiting, working or ready.")
        with self.update() as data:
            task = self.get(data, key)
            if session:
                if not re.fullmatch(r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}", session):
                    raise ValueError("Expected a Codex thread UUID.")
                task["session"] = session
            else:
                task.pop("session", None)
            task["event"] = {"agent": label(agent, 60), "status": status,
                             "note": label(note, 500), "at": now()}

    def check(self, key, *, quiet=False):
        """Only this operation can record a new full check. Never trust a reported verdict."""
        root = self.root(key)
        with self.lock("check-" + key):
            with self.update() as data:
                task = self.get(data, key)
                before = snapshot(root)
                if before["identity"] != task["version"]["identity"]:
                    raise ValueError("Worktree replaced. Create a new task.")
                task["check"] = {"state": "running", "version": before, "at": now()}
            started = time.monotonic()
            result = "fail"
            try:
                # Git hooks and agents may export a different repository or index.
                env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
                env["PWD"] = str(root)
                code = subprocess.run(data["commands"]["check"], cwd=root, env=env,
                                      stdin=subprocess.DEVNULL,
                                      stdout=subprocess.DEVNULL if quiet else None).returncode
                if before != snapshot(root):
                    result = "stale"
                elif code == 0:
                    result = "pass"
            finally:
                with self.update() as data:
                    task = self.get(data, key)
                    task["version"] = before
                    task["check"] = {"state": result, "version": before, "at": now(),
                                     "ms": round((time.monotonic() - started) * 1000)}
            return result

    def describe(self, data, key):
        task = self.get(data, key)
        saved, check = task["version"], task["check"]
        try:
            current = snapshot(self.root(key))
        except (ValueError, OSError, subprocess.SubprocessError):
            current = None
        stale = current != saved
        state = "missing"
        if check:
            matches = check["version"] == current
            state = check["state"] if matches and (not stale or check["state"] == "running") else "stale"
            if state == "running":
                try:
                    with self.lock("check-" + key):
                        state = "interrupted"
                except ValueError:
                    pass
        event = task["event"]
        return {
            "id": key, "title": task["title"], "worktree": "trees/" + key,
            "source": "demo" if data["demo"] else "cli", **event,
            "stale": stale, "gone": current is None,
            "branch": (current or saved)["branch"], "rev": (current or saved)["rev"],
            "dirty": (current or saved)["dirty"],
            "check": {"state": state, "at": (check or {}).get("at"),
                      "ms": (check or {}).get("ms"),
                      "rev": check["version"]["rev"] if check else None,
                      "stamp": check["version"]["stamp"] if check else None},
        }
