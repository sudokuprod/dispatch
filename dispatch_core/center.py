"""On-demand local reports. No arbitrary paths, commands or registry queries over HTTP."""

from __future__ import annotations

import os
import platform
import re
import subprocess
import threading
import time
from collections import OrderedDict
from pathlib import Path

from . import VERSION
from .projects import Projects


def _connected(registry, key):
    project = next((p for p in registry.list() if p["id"] == key), None)
    if not project or registry.match(project["root"]) != project:
        raise LookupError("Reconnect this checkout.")
    return project


def radar_command(args):
    from .radar import import_reports, inspect_project
    from .reviews import local_handoffs
    state = local_handoffs(None).directory
    registry = Projects(state)
    try:
        if args.repo.startswith("@"):
            project = _connected(registry, args.repo[1:])
        else:
            folder = str(Path(args.repo).expanduser().resolve(strict=True))
            project = registry.match(folder)
            if not project or project["root"] != folder:
                raise LookupError
    except (LookupError, OSError, RuntimeError):
        raise ValueError("Choose a connected project folder or @project-id.") from None
    target = Path(project["root"]), state, project["id"]
    if args.outdated or args.audit:
        return import_reports(*target, outdated=args.outdated, audit=args.audit)
    return inspect_project(*target)


def _git_version():
    try:
        output = subprocess.check_output(
            ["git", "--version"], env={"PATH": os.environ.get("PATH", os.defpath)},
            timeout=3, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.match(rb"git version (\d+\.\d+(?:\.\d+)?)", output)
    return match[1].decode("ascii") if match else None


class Center:
    """Bound refresh cost across tabs. Reports never authorize launches or checks."""

    def __init__(self, connections):
        self.connections = connections
        self.cache = OrderedDict()
        self.lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(3)

    def resources(self):
        return dict(dispatch=VERSION, python=platform.python_version(), git=_git_version(),
                    system=platform.system(), architecture=platform.machine())

    def read(self, key, report):
        registry = self.connections.registry
        project = _connected(registry, key)
        marker = key, project["connected"], report
        with self.lock:
            timestamp, data = self.cache.get(marker, (0, None))
        if data is not None and time.monotonic() - timestamp < 1:
            # A change in the check badge triggers an immediate browser refresh.
            # Do not let a cached Git snapshot hide that newly completed run.
            if report != "insights" or data["history"] == self.connections.results.project_history(project):
                return data
        if not self.slots.acquire(timeout=1):
            raise OSError("Busy")
        try:
            if report == "insights":
                from .insights import inspect_project
                data = inspect_project(self.connections, project)
            elif report == "radar":
                from .radar import inspect_project
                data = inspect_project(Path(project["root"]), registry.directory, key)
            else:
                raise LookupError
            if _connected(registry, key) != project:
                raise ValueError("Connection changed.")
            with self.lock:
                self.cache[marker] = time.monotonic(), data
                self.cache.move_to_end(marker)
                if len(self.cache) > 24:
                    self.cache.popitem(last=False)
            return data
        except subprocess.SubprocessError:
            raise OSError("Git unavailable.") from None
        finally:
            self.slots.release()
