"""Read local Git worktrees without writing their indexes.

A check belongs to the entire snapshot, including worktree identity. The stamp
covers the index and actual tracked and non-ignored untracked files. Symlinks
contribute their link text only. Nested repositories are outside this model.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import subprocess
import time
from functools import lru_cache
from pathlib import Path


def _run(root: Path, *args: str) -> bytes:
    # Never inherit the caller's repository, index, config overrides or traces.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
        GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1",
    )
    command = [
        "git", "-C", str(root), "-c", f"core.hooksPath={os.devnull}",
        "-c", f"core.excludesFile={os.devnull}", "-c", f"core.attributesFile={os.devnull}",
        "-c", "core.fsmonitor=false", "-c", "commit.gpgSign=false", *args,
    ]
    try:
        # Keep Git's diagnostics out of browser-facing errors.
        return subprocess.run(
            command, env=env, stdin=subprocess.DEVNULL, capture_output=True,
            check=True, timeout=60,
        ).stdout
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError("Git failed. Check the repository, revision and permissions.") from error


def git(root: Path, *args: str) -> str:
    """Run a local Git command with explicit arguments."""
    return os.fsdecode(_run(root, *args)).strip()


def add_worktree(repo: Path, root: Path, branch: str, *, expected=None) -> None:
    """Create a fresh branch at HEAD. Never reuse an existing directory or ref."""
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._/-]*", branch) or branch == "HEAD":
        raise ValueError("Use a branch name starting with a letter or digit.")
    if root.exists() or root.is_symlink():
        raise ValueError("Worktree path already exists.")
    # Inspect the exact commit before creating a branch. HEAD could move while
    # another task is being added, and a rejected submodule must leave no tree.
    if not (repo / ".git").exists():
        raise ValueError("Expected the root of a Git repository.")
    revision = git(repo, "rev-parse", "--verify", "HEAD")
    if expected is not None and revision != expected:
        raise ValueError("HEAD changed. Review the current checkout.")
    entries = _run(repo, "ls-tree", "-r", "-z", revision)
    if any(entry.startswith(b"160000 ") for entry in entries.split(b"\0")):
        raise ValueError("Submodules are not supported.")
    try:
        git(repo, "worktree", "add", "-q", "-b", branch, str(root.absolute()), revision)
    except ValueError as error:
        raise ValueError("Cannot create worktree. Check HEAD and choose a new valid branch.") from error


def _identity(root: Path, git_dir: Path) -> str:
    # A linked worktree's .git file is created once. Its ctime also distinguishes
    # a recreated link on filesystems that immediately reuse inode numbers.
    marker = (root / ".git").lstat()
    directory = git_dir.stat()
    created = marker.st_ctime_ns if stat.S_ISREG(marker.st_mode) else None
    key = (str(git_dir), directory.st_dev, directory.st_ino, marker.st_ino, created)
    return hashlib.sha256(os.fsencode(repr(key))).hexdigest()


def _signature(info: os.stat_result) -> tuple:
    return (info.st_dev, info.st_ino, info.st_size, info.st_mode, info.st_mtime_ns, info.st_ctime_ns)


def _digest(path: Path, signature: tuple) -> bytes:
    digest = hashlib.sha256()
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        if _signature(os.fstat(fd)) != signature:
            raise ValueError("File changed during scan. Retry.")
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
        if _signature(os.fstat(fd)) != signature:
            raise ValueError("File changed during scan. Retry.")
    return digest.digest()


_cached_digest = lru_cache(maxsize=16384)(_digest)


def _entry(path: Path) -> bytes:
    try:
        info = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return b"missing"
    if stat.S_ISLNK(info.st_mode):
        return b"link" + hashlib.sha256(os.fsencode(os.readlink(path))).digest()
    if stat.S_ISDIR(info.st_mode):
        return b"directory"
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Only ordinary files and symbolic links can be checked.")
    mode = b"x" if info.st_mode & stat.S_IXUSR else b"-"
    # Skip the cache for recent writes that might share a coarse filesystem tick.
    digest = _digest if time.time_ns() - info.st_ctime_ns < 2_000_000_000 else _cached_digest
    return mode + digest(path, _signature(info))


def _stamp(root: Path) -> str:
    index = _run(root, "ls-files", "--stage", "-z")
    digest = hashlib.sha256(hashlib.sha256(index).digest())
    names = set(_run(root, "ls-files", "--others", "--exclude-standard", "-z").split(b"\0"))
    for entry in index.split(b"\0"):
        if entry:
            if entry.startswith(b"160000 "):
                raise ValueError("Submodules are not supported.")
            names.add(entry.split(b"\t", 1)[1])
    checked = {root}
    names.discard(b"")
    for name in sorted(names):
        if name.endswith(b"/"):
            raise ValueError("Nested repositories are not supported.")
        path = root / os.fsdecode(name)
        if path.parent not in checked:
            if path.parent.resolve() != path.parent:
                raise ValueError("A parent folder was replaced by a symlink.")
            checked.add(path.parent)
        digest.update(name + b"\0" + _entry(path))
    return digest.hexdigest()


def snapshot(root: Path) -> dict:
    """Read an exact worktree root. Reject fallback to an enclosing repository."""
    try:
        root = root.resolve(strict=True)
        fields = git(root, "rev-parse", "--show-toplevel", "--absolute-git-dir",
                     "HEAD", "HEAD^{tree}", "--abbrev-ref", "HEAD").split("\n")
        if len(fields) != 5 or Path(fields[0]).resolve() != root:
            raise ValueError("Expected the root of a Git worktree with a commit.")
        _, directory, rev, tree, branch = fields
        identity = _identity(root, Path(directory))
        stamp = _stamp(root)
        dirty = bool(_run(root, "status", "--porcelain=v1", "--untracked-files=normal", "-z"))
    except (OSError, RuntimeError) as error:
        raise ValueError("Worktree missing or unreadable.") from error
    return dict(root=str(root), identity=identity, rev=rev, tree=tree, branch=branch,
                dirty=dirty, stamp=stamp)
