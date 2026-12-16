"""Infer a Codex turn's state from event kinds. Never return or cache event bodies."""

from __future__ import annotations

import json
import os
import stat
import threading
from collections import OrderedDict
from pathlib import Path

from .command_events import command_event, inspection_label

_NO_DETAIL = "No recent details"
_RECENT = 120
_STALE = 15 * 60
_MAX_SCAN = 4 << 20
_MAX_RECORD = 512 << 10
_TURN_BOUNDARIES = (b"task_started", b"task_complete", b"turn_aborted")
_UNKNOWN = ("unknown", "No activity data")
_IDLE = ("idle", "No recent activity")

# A progress signal without a start marker is weaker than an explicit turn.
_EVENTS = {
    "task_started": ("working", "Turn started"),
    "task_complete": ("done", "Turn completed"),
    "turn_aborted": ("stopped", "Turn interrupted"),
    "request_user_input": ("waiting", "Needs your input"),
    "request_permissions": ("waiting", "Needs approval"),
    "exec_command_begin": ("progress", "Running a command"),
    "exec_command_end": ("progress", "Ran a command"),
    "patch_apply_begin": ("progress", "Editing files"),
    "patch_apply_end": ("progress", "Edited files"),
    "agent_message": ("progress", "Sent an update"),
    "agent_reasoning": ("progress", "Thinking"),
    "user_message": ("progress", "Received input"),
}
_ITEMS = {
    "CommandExecution": "Ran a command",
    "FileChange": "Edited files",
    "McpToolCall": _NO_DETAIL,
    "AgentMessage": "Sent an update",
    "Reasoning": "Thinking",
    "WebSearch": "Searched the web",
}
_CALLS = {
    "request_user_input": ("waiting", "Needs your input"),
    "request_permissions": ("waiting", "Needs approval"),
    "exec_command": ("progress", "Running a command"),
    "apply_patch": ("progress", "Editing files"),
    "update_plan": ("progress", "Updating the plan"),
}


def _signal(record):
    if not isinstance(record, dict):
        return None
    payload = record.get("payload")
    if not isinstance(payload, dict) or not isinstance(payload.get("type"), str):
        return None
    kind = payload["type"]
    if record.get("type") == "event_msg":
        if kind == "approval_request" or kind.endswith("_approval_request"):
            return "waiting", "Needs approval"
        if kind == "item_completed":
            item = payload.get("item")
            if isinstance(item, dict) and isinstance(item.get("type"), str) and item["type"]:
                return "progress", _ITEMS.get(item["type"], _NO_DETAIL)
        return _EVENTS.get(kind)
    if record.get("type") == "response_item":
        if kind in ("function_call", "custom_tool_call"):
            name = payload.get("name")
            if isinstance(name, str):
                return _CALLS.get(name.rsplit(".", 1)[-1], ("progress", _NO_DETAIL))
        if kind in ("function_call_output", "custom_tool_call_output"):
            return "progress", _NO_DETAIL
    return None


def _recent_work(lines):
    """Prefer a concrete event over its generic tool acknowledgement.

    Only inspect the block already fetched for status. This label has no say
    in whether a turn ended, needs approval or can trigger an automatic check.
    """
    fallback = None
    for line in reversed(lines[-64:]):
        if b'"event_msg"' not in line or len(line) > _MAX_RECORD:
            continue
        try:
            event = json.loads(line.decode("utf-8"))
        except (ValueError, RecursionError):
            continue
        if not isinstance(event, dict) or event.get("type") != "event_msg":
            continue
        payload = event.get("payload")
        if not isinstance(payload, dict):
            continue
        kind = payload.get("type")
        if not isinstance(kind, str):
            continue
        if kind == "task_started":
            return fallback or "Turn started"
        if kind == "agent_message":
            fallback = fallback or "Sent an update"
        if kind in ("task_complete", "turn_aborted", "request_user_input",
                    "request_permissions", "approval_request") or kind.endswith("_approval_request"):
            break
        item = payload.get("item") if kind in ("item_started", "item_completed") else payload
        if not isinstance(item, dict):
            continue
        if item.get("type") in ("FileChange", "patch_apply_end"):
            if kind == "item_started":
                return "Editing files"
            if item.get("success") is False or item.get("status") in ("failed", "declined", "cancelled", "aborted"):
                return "File edit failed"
            if item.get("success") is True or item.get("status") in ("completed", "succeeded", "success"):
                return "Edited files"
            break
        if item.get("type") in ("CommandExecution", "exec_command_begin", "exec_command_end"):
            result = command_event(dict(item, status="running") if kind == "item_started" else item)
            if not result:
                activity = inspection_label(item.get("command"))
                # A later unrecognized command can be the end of a previously
                # running check. Don't keep displaying an old status.
                running = kind in ("item_started", "exec_command_begin")
                return activity or ("Running a command" if running else "Ran a command")
            row, _ = result
            title = row["title"] if len(row["title"]) <= 15 else "Checks"
            state = {"pass": "passed", "fail": "failed", "running": "running",
                     "unknown": "no verdict", "stopped": "stopped"}[row["state"]]
            return title + " · " + state
    return fallback


def _signals(fd, size, short_scan):
    """Newest first. Never parse a clipped fragment at the scan boundary."""
    floor = max(0, size - _MAX_SCAN)
    end, block_size, carry = size, 32 << 10, b""
    while end > floor:
        start = max(floor, end - block_size)
        block = os.pread(fd, end - start, start)
        if len(block) != end - start:
            return  # The writer truncated the file during this read.
        lines = (block + carry).split(b"\n")
        carry = lines.pop(0) if start else b""
        if len(carry) > _MAX_RECORD:
            carry = b"\xff"  # Discard this oversized line, including its unseen prefix.
        found = False
        for line in reversed(lines):
            if found and not any(marker in line for marker in _TURN_BOUNDARIES):
                continue
            if len(line) > _MAX_RECORD or not (b"event_msg" in line or b"response_item" in line):
                continue
            try:
                signal = _signal(json.loads(line.decode("utf-8")))
            except (ValueError, RecursionError):
                continue  # Malformed record or partially written last line.
            if signal:
                if not found and signal[1] in (_NO_DETAIL, "Ran a command", "Edited files"):
                    signal = signal[0], _recent_work(lines) or signal[1]
                found = True
                yield signal
        if found and short_scan:
            return
        end, block_size = start, min(2 * block_size, 256 << 10)


def _latest(fd, size, recent, stale):
    action = None
    # Check for a turn boundary in the same block even after seeing progress.
    # A late tool result alone cannot reopen a finished turn.
    for status, label in _signals(fd, size, short_scan=recent or stale):
        if status in ("done", "stopped"):
            return status, label
        if status == "waiting" and action is None:
            return _IDLE if stale else (status, label)
        if status == "working":
            return _IDLE if stale else ("working", action or label)
        if status == "progress":
            action = action or label
    if not action:
        return _UNKNOWN
    # A large active turn can put its start well beyond the tail.
    return ("working", action) if recent else _IDLE


def _open(root: Path, path: Path) -> int:
    """Resolve each component beneath root without following symlinks."""
    if path.is_absolute():
        path = path.relative_to(root)
    if path.suffix != ".jsonl" or ".." in path.parts:
        raise ValueError("Invalid event path.")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    directory = os.open(root, flags | os.O_DIRECTORY)
    try:
        for folder in path.parts[:-1]:
            child = os.open(folder, flags | os.O_DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = child
        return os.open(path.name, flags, dir_fd=directory)
    finally:
        os.close(directory)


class ActivityReader:
    """Read bounded tails of ordinary JSONL files in the local sessions directory."""

    def __init__(self, sessions_dir: Path):
        self._root = Path(sessions_dir).absolute()
        self._cache = OrderedDict()
        self._lock = threading.Lock()

    def _read(self, fd, now):
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return _UNKNOWN, 0.0
        age = now - info.st_mtime
        recent = -_RECENT <= age < _RECENT
        stale = age >= _STALE or age < -_RECENT
        # Include the time band so a quiet turn ages out without another write.
        key = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
               info.st_ctime_ns, recent, stale)
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key], info.st_mtime
        state = _latest(fd, info.st_size, recent, stale)
        with self._lock:
            self._cache[key] = state
            if len(self._cache) > 4096:
                self._cache.popitem(last=False)
        return state, info.st_mtime

    def read(self, path: Path, now: float) -> dict:
        """Return a fixed vocabulary and file mtime in Unix seconds."""
        try:
            fd = _open(self._root, Path(path))
            try:
                (status, action), timestamp = self._read(fd, now)
            finally:
                os.close(fd)
        except (OSError, ValueError, TypeError):
            (status, action), timestamp = _UNKNOWN, 0.0
        return {"status": status, "action": action, "timestamp": timestamp}
