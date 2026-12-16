"""Follow one trusted Git branch into an explicitly assigned checkout.

Only the named remote tip can advance the pinned local HEAD. No remote URL,
commit message, author, Git diagnostics or credentials enter the event stream.
Callers serialize polls per checkout and persist the returned revision.
"""

from __future__ import annotations

import hashlib
import os
import re
import signal
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from .file_events import _relative
from .projects import check_arguments
from .source import _identity


_LOCAL = "Use a clean dedicated local branch other than main, master or trunk."
_CHANGED = "Checkout, branch or remote changed. Review it and reconnect."
_REMOTE = "Cannot read this remote branch. Check access and the exact branch name."
_GIT = "Git could not update the clean checkout. Review it before retrying."
_SHA = re.compile(r"(?:[a-f0-9]{40}|[a-f0-9]{64})")


def _git(root, *args, error=_GIT):
    # Use the selected repository only. Git and its SSH child must never
    # prompt, run checkout hooks, update a submodule or trust an unknown host.
    env = {k: os.environ[k] for k in ("PATH", "HOME", "SSH_AUTH_SOCK", "TMPDIR") if k in os.environ}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0",
               GIT_ALLOW_PROTOCOL="file:https:ssh", GIT_NO_REPLACE_OBJECTS="1",
               GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0", GIT_ASKPASS="/usr/bin/false",
               GIT_SSH_COMMAND="ssh -o BatchMode=yes -o StrictHostKeyChecking=yes")
    cmd = ["git", "-C", str(root), "-c", f"core.hooksPath={os.devnull}",
           "-c", "core.fsmonitor=false", "-c", "submodule.recurse=false",
           "-c", "http.followRedirects=false", "-c", "credential.interactive=false", *args]
    try:
        with subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, start_new_session=True) as proc:
            try:
                output, _ = proc.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                raise ValueError("Git timed out. Check remote access.") from None
            if proc.returncode:
                raise ValueError(error)
            return os.fsdecode(output).rstrip("\n")
    except OSError:
        raise ValueError(error) from None


def _endpoint(root, remote):
    # Resolve once and fetch by URL, so configured refspecs and a changed
    # remote name cannot select destinations in another namespace.
    url = _git(root, "remote", "get-url", "--all", remote, error=_REMOTE)
    if not url.isprintable():
        raise ValueError(_REMOTE)
    if url.startswith("/"):
        try:
            path = Path(url).resolve(strict=True)
            st = path.stat()
        except (OSError, RuntimeError):
            raise ValueError(_REMOTE) from None
        return str(path), (st.st_dev, st.st_ino)
    if re.fullmatch(r"[\w.-]+@[\w.-]+:[\w./-]+", url):
        return url, ()
    try:
        parts = urlsplit(url)
        if (parts.scheme in ("https", "ssh") and parts.hostname and parts.password is None
                and (parts.scheme == "ssh" or "@" not in parts.netloc)
                and not (parts.query or parts.fragment)):
            return url, ()
    except ValueError:
        pass
    raise ValueError("Use SSH, HTTPS without embedded credentials or an absolute local path.")


def _inspect(root, remote, branch):
    if (not isinstance(remote, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}", remote)
            or not isinstance(branch, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._/-]{0,199}", branch)):
        raise ValueError(_REMOTE)
    _git(root, "check-ref-format", "refs/heads/" + branch, error=_REMOTE)
    fields = _git(root, "rev-parse", "--show-toplevel", "--absolute-git-dir", "HEAD").splitlines()
    head = _git(root, "symbolic-ref", "HEAD", error=_LOCAL)
    local = head.removeprefix("refs/heads/")
    if (not head.startswith("refs/heads/") or len(fields) != 3 or Path(fields[0]) != root or (root / ".git").is_symlink()
            or local.lower() in ("main", "master", "trunk")
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._/-]{0,199}", local)):
        raise ValueError(_LOCAL)
    check_arguments([local, remote, branch])
    directory = Path(fields[1])
    busy = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-apply", "rebase-merge", "sequencer")
    if (any((directory / f).exists() for f in busy)
            or _git(root, "status", "--porcelain=v1", "--untracked-files=normal", "-z")):
        raise ValueError(_LOCAL)
    # A clean status can hide edits in sparse or assume-unchanged paths.
    index = _git(root, "ls-files", "-v", "--stage", "-z")
    if any(entry and (not entry.startswith("H ") or entry.startswith("H 160000 "))
           for entry in index.split("\0")):
        raise ValueError("Use a full checkout without skipped paths or submodules.")
    try:
        identity = _identity(root, directory)
    except OSError:
        raise ValueError(_CHANGED) from None
    url, folder = _endpoint(root, remote)
    fingerprint = hashlib.sha256(os.fsencode(repr((url, folder)))).hexdigest()
    return dict(remote=remote, branch=branch, local=local, identity=identity,
                fingerprint=fingerprint, rev=fields[2]), url


def _root(root):
    try:
        return Path(root).resolve(strict=True)
    except (OSError, RuntimeError, TypeError):
        raise ValueError(_CHANGED) from None


def pin(root: Path, remote: str, branch: str) -> dict:
    """Bind the current clean branch and destination without contacting the remote."""
    return _inspect(_root(root), remote, branch)[0]


def poll(root: Path, binding: dict, *, allowed=None) -> dict | None:
    """Fast-forward once. Persist delivery['rev'] as binding['rev'] on success."""
    if not isinstance(binding, dict):
        raise ValueError(_CHANGED)
    root = _root(root)
    current, url = _inspect(root, binding.get("remote"), binding.get("branch"))
    if current != binding or (allowed and not allowed()):
        raise ValueError(_CHANGED)
    ref = "refs/heads/" + current["branch"]
    target, _, name = _git(root, "ls-remote", "--refs", "--exit-code", "--", url, ref,
                           error=_REMOTE).partition("\t")
    if name != ref or not _SHA.fullmatch(target):
        raise ValueError(_REMOTE)
    old = current["rev"]
    if target == old:
        return None

    if allowed and not allowed():
        raise ValueError(_CHANGED)
    # Fetch only objects. No tags, tracking refs, FETCH_HEAD or pruning.
    _git(root, "fetch", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules",
         "--no-prune", "--no-auto-gc", "--refmap=", "--", url, target, error=_REMOTE)
    _git(root, "merge-base", "--is-ancestor", old, target,
         error="Remote branch rewound or diverged. Review its history before reconnecting.")
    tree = _git(root, "ls-tree", "-r", "-z", target)
    if any(entry.startswith("160000 ") for entry in tree.split("\0")):
        raise ValueError("Submodules are not supported.")
    paths = _git(root, "diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", old, target, "--")
    files = []
    for path in paths.split("\0"):
        safe = _relative(path, str(root), str(root))
        if safe:
            files.append(safe)
        if len(files) == 64:
            break

    if pin(root, current["remote"], current["branch"]) != current or (allowed and not allowed()):
        raise ValueError(_CHANGED)
    _git(root, "-c", "merge.autoStash=false", "-c", "branch." + current["local"] + ".mergeOptions=",
         "merge", "--ff-only", "--no-autostash", "--no-overwrite-ignore", "--no-edit", "--", target)
    if pin(root, current["remote"], current["branch"]) != dict(current, rev=target):
        raise ValueError(_CHANGED)
    return dict(rev=target, files=files)
