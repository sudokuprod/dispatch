"""Private, explicitly trusted Git checkouts and their approved local commands."""

from __future__ import annotations

import fcntl
import math
import os
import re
import stat
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .detect import current_static
from .handoffs import _checks, _open_directory, _read, _text, _validate, _write
from .source import _identity, git

_FILE = "projects.json"
_INVALID = "Cannot read the private project registry. Check its contents and permissions."
_FIELDS = {"id", "root", "identity", "commands", "stack", "smoke", "auto", "connected"}
_CREDENTIAL = re.compile(
    r"(?:^|[\s_?-])(?:api[_-]?key|access[_-]?key|token|password|passwd|secret|authorization)"
    r"(?:$|\s|=|:)|\bbearer\s+|://[^/\s]+@|\b(?:gh[pousr]_|github_pat_|sk-|AKIA)[\w-]{8,}|"
    r"-----BEGIN .*KEY", re.I)


def check_arguments(arguments):
    if any(_CREDENTIAL.search(arg) or not arg.isprintable() for arg in arguments):
        raise ValueError("Keep credentials and control characters out of saved commands.")


def _commands(commands):
    if not isinstance(commands, dict) or set(commands) != {"check", "preview", "route"}:
        raise ValueError("Supply the preview, check and local route.")
    _validate(commands)
    _checks(commands, None)
    check_arguments(commands["check"] + commands["preview"] + [commands["route"]])


def _validated(rows):
    if not isinstance(rows, list):
        raise ValueError(_INVALID)
    seen, roots = set(), set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != _FIELDS | {"gitDir", "folder"}:
            raise ValueError(_INVALID)
        key, root = row["id"], row["root"]
        if (not isinstance(key, str) or str(uuid.UUID(key)) != key or key in seen
                or not isinstance(root, str) or not Path(root).is_absolute() or root in roots
                or not Path(row["gitDir"]).is_absolute()
                or not re.fullmatch(r"[a-f0-9]{64}", row["identity"])
                or type(row["auto"]) is not bool or type(row["smoke"]) is not bool
                or type(row["connected"]) is not float or not math.isfinite(row["connected"])
                or not isinstance(row["folder"], list) or len(row["folder"]) != 2
                or not all(type(value) is int for value in row["folder"])):
            raise ValueError(_INVALID)
        _text(row["stack"], 120)
        _commands(row["commands"])
        roots.add(root)
        seen.add(key)
    return rows


def _has_registry(directory):
    if directory is None:
        return False
    try:
        os.stat(_FILE, dir_fd=directory, follow_symlinks=False)
        return True
    except FileNotFoundError:
        return False


def _load(directory):
    # A JSON null must not be mistaken for an absent file on the next write.
    if not _has_registry(directory):
        return []
    try:
        value = _read(directory, _FILE)
        if isinstance(value, dict) and value.get("schema") == 1:
            return _validated(value["projects"])
    except ValueError:
        raise ValueError(_INVALID) from None
    raise ValueError(_INVALID)


def _project(record):
    # The additional filesystem guards are internal to the registry.
    project = {k: v for k, v in record.items() if k in _FIELDS}
    if project["stack"] in ("Static HTML", "Static HTML (custom preview)"):
        # Resolve built-ins per running installation. Leave the saved registry
        # and explicit overrides untouched, including when forking a checkout.
        commands = project["commands"].copy()
        if project["stack"] == "Static HTML":
            commands["preview"] = current_static(commands["preview"])
        if project["smoke"]:
            commands["check"] = current_static(commands["check"], check=True)
        _commands(commands)
        project["commands"] = commands
    return project


def _checkout(root, git_dir):
    """Match source.snapshot identity without invoking Git or reading project files."""
    if root.resolve(strict=True) != root or git_dir.resolve(strict=True) != git_dir:
        raise ValueError("Use a checkout without symbolic links in its Git path.")
    folder = root.lstat()
    marker = (root / ".git").lstat()
    admin = git_dir.lstat()
    if (not stat.S_ISDIR(folder.st_mode) or not stat.S_ISDIR(admin.st_mode)
            or not (stat.S_ISDIR(marker.st_mode) or stat.S_ISREG(marker.st_mode))
            or any(info.st_uid != os.getuid() for info in (folder, marker, admin))
            or not stat.S_ISREG((git_dir / "HEAD").lstat().st_mode)):
        raise ValueError("Use a Git checkout owned by the current user.")
    return _identity(root, git_dir), [folder.st_dev, folder.st_ino]


def _same_checkout(row):
    try:
        identity, folder = _checkout(Path(row["root"]), Path(row["gitDir"]))
    except (OSError, ValueError, RuntimeError):
        return False  # Missing or replaced folders cannot acquire trust.
    return row["identity"] == identity and row["folder"] == folder


def _nearest(cwd, projects):
    """Never cross a nested repository or follow a replaced subdirectory."""
    if not cwd.startswith("/") or len(cwd) > 4096:
        return None
    path = Path(cwd)
    if ".." in path.parts or any(part.lower() == ".git" for part in path.parts):
        return None
    root = next((p for p in (path, *path.parents) if p in projects), None)
    if root is None:
        return None  # Do not touch the filesystem for unrelated threads.
    directory = root
    for part in path.relative_to(root).parts:
        directory /= part
        if not stat.S_ISDIR(directory.lstat().st_mode):
            return None
        try:
            (directory / ".git").lstat()
            return None  # Unregistered checkout nested in a trusted project.
        except FileNotFoundError:
            pass
    return root


class Projects:
    """A project ID is stable across recipe changes in the same checkout."""

    def __init__(self, directory: Path):
        self.directory = Path(directory).absolute()

    @contextmanager
    def _store(self, *, write=False, create=False):
        try:
            try:
                directory = _open_directory(self.directory, create)
            except FileNotFoundError:
                if create:
                    raise
                yield None
                return
            try:
                info = os.fstat(directory)
                if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
                    raise ValueError("Use a private project directory with mode 0700.")
                # The directory survives atomic file replacement, even on first connect.
                fcntl.flock(directory, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
                yield directory
            finally:
                os.close(directory)
        except (OSError, KeyError, TypeError, RecursionError, UnicodeError):
            raise ValueError(_INVALID) from None

    def connect(self, root: Path, commands: dict, stack: str, smoke: bool = False,
                auto: bool = True, *, expected_checkout=None, expected_head=None) -> dict:
        _commands(commands)
        stack = _text(stack, 120)
        root = Path(root).resolve(strict=True)
        store = self.directory.resolve()
        if root == store or root in store.parents or store in root.parents:
            raise ValueError("Keep project state outside the checkout.")
        if (root / ".git").is_symlink() or not (root / ".git").exists():
            raise ValueError("Select the root of a Git checkout.")
        top, admin, head = git(root, "rev-parse", "--show-toplevel", "--absolute-git-dir", "HEAD").splitlines()
        if top != str(root):
            raise ValueError("Select the root of a Git checkout with a commit.")
        with self._store(write=True, create=True) as directory:
            rows = _load(directory)
            identity, folder = _checkout(root, Path(admin))
            # Bind a dashboard approval to the actual identities being persisted.
            if ((expected_checkout is not None and (identity, folder) != expected_checkout)
                    or (expected_head is not None and head != expected_head)):
                raise ValueError("The selected checkout changed. Review it again.")
            previous = next((r for r in rows if r["root"] == str(root)), None)
            same = previous and previous["identity"] == identity and previous["folder"] == folder
            key = previous["id"] if same else str(uuid.uuid4())
            row = dict(id=key, root=str(root), identity=identity, folder=folder, gitDir=admin,
                       commands=commands, stack=stack, smoke=smoke, auto=auto, connected=time.time())
            rows = [r for r in rows if r is not previous] + [row]
            _write(directory, _FILE, {"schema": 1, "projects": _validated(rows)})
            return _project(row)

    def first_run(self) -> bool:
        # Disconnecting the last project leaves an empty registry on disk.
        with self._store() as directory:
            return not _has_registry(directory)

    def list(self) -> list[dict]:
        """Include unavailable registrations so the user can disconnect them."""
        with self._store() as directory:
            return [_project(row) for row in _load(directory)]

    def remove(self, id: str) -> dict:
        with self._store(write=True) as directory:
            if directory is None:
                raise ValueError("Unknown project ID.")
            rows = _load(directory)
            for i, row in enumerate(rows):
                if row["id"] == id:
                    rows.pop(i)
                    _write(directory, _FILE, {"schema": 1, "projects": rows})
                    return _project(row)
            raise ValueError("Unknown project ID.")

    def match(self, cwd: str) -> dict | None:
        return self.matches({"selected": cwd}).get("selected")

    def matches(self, cwds: dict[str, str]) -> dict[str, dict]:
        with self._store() as directory:
            projects = {Path(row["root"]): row for row in _load(directory)}
        if not projects:
            return {}
        trusted, nearest, result = {}, {}, {}
        for key, cwd in cwds.items():
            if not isinstance(cwd, str):
                continue
            if cwd not in nearest:
                try:
                    nearest[cwd] = _nearest(cwd, projects)
                except (OSError, ValueError):
                    nearest[cwd] = None
            root = nearest[cwd]
            if root is None:
                continue
            if root not in trusted:
                trusted[root] = _same_checkout(projects[root])
            if trusted[root]:
                result[key] = _project(projects[root])
        return result
