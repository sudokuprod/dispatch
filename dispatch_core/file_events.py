"""Reduce Codex patches to safe relative paths and numeric change sizes."""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from urllib.parse import unquote

# No filesystem lookups. A removed file may no longer be present, and a
# journal path must never become an instruction to follow a link.
_SECRET = re.compile(
    r"(?i)(?:secret|token|keychain|credential|password|passwd|authorization|"
    r"api[_-]?key|private[_-]?key|id_(?:rsa|dsa|ecdsa|ed25519)|"
    r"sk-|gh[pousr]_|github_pat_|AKIA[A-Z0-9]{12}|[a-z0-9_-]{48,}|"
    r"(?:^|[. _-])env(?:[. _-]|$)|\.(?:key|pem|pfx|p12|jks|kdbx|keystore)$)"
)
_ACTION = {"add": "added", "create": "added", "update": "modified",
           "modify": "modified", "delete": "deleted", "remove": "deleted"}


def _relative(value, root, cwd):
    if not isinstance(value, str) or not value or len(value) > 2048:
        return None
    if value.startswith("file:///"):
        value = unquote(value[7:])
    if not value.isprintable() or "\\" in value or "//" in value or ".." in value.split("/"):
        return None
    path = PurePosixPath(value)
    if not root or root == "/" or not root.startswith("/") or ".." in PurePosixPath(root).parts:
        return None
    if not path.is_absolute():
        if not isinstance(cwd, str):
            return None
        if cwd.startswith("file:///"):
            cwd = unquote(cwd[7:])
        if not cwd.startswith("/") or ".." in PurePosixPath(cwd).parts:
            return None
        path = PurePosixPath(cwd) / path
    try:
        path = path.relative_to(root)
    except ValueError:
        return None
    if not path.parts or len(str(path)) > 240 or len(path.parts) > 20:
        return None
    for part in path.parts:
        if (part.startswith(".") or part != part.strip() or _SECRET.search(part)
                or not re.fullmatch(r"[\w .+()[\]-]+", part)):
            return None
    return str(path)


def _counts(change, action):
    patch = change.get("unified_diff", change.get("unifiedDiff", change.get("diff")))
    if isinstance(patch, str) and patch:
        lines = patch.splitlines()
        # The file headers in a unified diff precede its first hunk.
        start = next((i for i, line in enumerate(lines) if line.startswith("@@")), 0)
        if not start and lines[0].startswith(("--- ", "diff ")):
            return {}
        added = sum(line.startswith("+") for line in lines[start:])
        removed = sum(line.startswith("-") for line in lines[start:])
        if added or removed:
            return dict(added=added, removed=removed)
    content = change.get("content")
    if isinstance(content, str) and action in ("added", "deleted"):
        return {"added" if action == "added" else "removed": len(content.splitlines())}
    return {}


def file_event(item, root, *, cwd=None):
    """Support keyed CLI changes and the list form of desktop file events."""
    status = item.get("status")
    if status in ("failed", "declined", "cancelled", "aborted") or item.get("success") is False:
        return dict(kind="error", title="File edit failed", state="fail")
    if status not in ("completed", "succeeded", "success") and item.get("success") is not True:
        return None
    cwd = item.get("cwd", cwd if cwd is not None else root)
    changes = item.get("changes")
    if isinstance(changes, list):
        entries = ((change.get("path"), change) for change in changes if isinstance(change, dict))
    elif isinstance(changes, dict):
        entries = changes.items()
    else:
        return None
    files, hidden = [], 0
    for path, change in entries:
        if not isinstance(change, dict):
            continue
        kind = change.get("kind", change)
        if isinstance(kind, str):
            kind = {"type": kind}
        if not isinstance(kind, dict) or not isinstance(kind.get("type"), str):
            continue
        action = _ACTION.get(kind["type"].lower())
        if not action:
            continue
        name = _relative(path, root, cwd)
        moved = kind.get("move_path") or kind.get("movePath")
        if moved and name:
            name, action = _relative(moved, root, cwd), "renamed"
        if not name or len(files) >= 24:
            hidden += 1
            continue
        files.append(dict(path=name, action=action, **_counts(change, action)))
    total = len(files) + hidden
    if total:
        title = "Edited 1 file" if total == 1 else f"Edited {total} files"
        return dict(kind="files", title=title, state="info", files=files, hiddenFiles=hidden)
    return None
