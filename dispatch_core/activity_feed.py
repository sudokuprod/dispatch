"""A bounded, read-only view of completed work for one Codex session."""

from __future__ import annotations

import json
import os
import stat
import threading
from collections import OrderedDict
from pathlib import Path

from .activity import _open
from .command_events import command_event
from .file_events import file_event
from .timeline import _timestamp

_BYTES = 16 << 20
_LINE = 512 << 10
_ENTRIES = 64
_TURNS = 8
_TITLES = {"task_started": "Turn started", "task_complete": "Turn completed",
           "turn_aborted": "Turn interrupted"}
_INTERESTING = (b"CommandExecution", b"FileChange", b"task_started", b"task_complete",
                b"turn_aborted", b"patch_apply_end", b"exec_command_")


def _records(fd, size, owner):
    """Scan backward for a bounded set of relevant records, then replay in log order."""
    offset = max(0, size - _BYTES)
    data = os.pread(fd, size - offset, offset)
    end = len(data)
    turns = 0
    clipped = bool(offset)
    records = []
    while end > 0:
        local = data.rfind(b"\n", 0, end) + 1
        if not local and offset:
            break
        line = data[local:end]
        start = local + offset
        end = local - 1
        if b'"event_msg"' not in line or not any(marker in line for marker in _INTERESTING):
            continue
        if len(line) > _LINE:
            clipped = True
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
        if any(obj.get(field, owner) != owner for obj in (event, payload, payload.get("item"))
               if isinstance(obj, dict) for field in ("thread_id", "threadId")):
            continue
        kind = payload.get("type")
        if not isinstance(kind, str):
            continue
        if kind in ("item_started", "item_completed"):
            item = payload.get("item")
            if not isinstance(item, dict) or item.get("type") not in ("CommandExecution", "FileChange"):
                continue
        elif kind not in _TITLES and kind not in ("exec_command_begin", "exec_command_end", "patch_apply_end"):
            continue
        if kind == "task_started":
            turns += 1
        if len(records) >= 1024:
            clipped = True
            break
        at = _timestamp(event.get("timestamp"))
        records.append((str(start), at.isoformat() if at else None, payload))
        if turns == _TURNS:
            clipped |= start > 0
            break
    records.reverse()
    return records, clipped


def _before_start(at, ms):
    if ms is None:
        return True
    when = _timestamp(at)
    return type(ms) is int and when is not None and when.timestamp() * 1000 < ms


def _reduce(records, checkout):
    """Only public rows survive this pass. Retry identities stay in memory."""
    rows = []
    failures = {}
    seen = set()
    pending = {}
    last_edit = None
    for key, at, payload in records:
        event = payload["type"]
        if event in _TITLES:
            for index in pending.values():
                rows[index]["state"] = "unknown"
            pending.clear()
            seen.clear()
            rows.append(dict(id=key, at=at, title=_TITLES[event], kind="turn",
                             state="stopped" if event == "turn_aborted" else "info"))
            continue

        item = payload["item"] if event.startswith("item_") else payload
        is_file = item.get("type") in ("patch_apply_end", "FileChange")
        raw_id = item.get("id") or item.get("call_id") or item.get("callId")
        identity = (is_file, raw_id) if isinstance(raw_id, str) and 0 < len(raw_id) <= 256 else None
        if identity in seen:
            continue
        begin = event in ("item_started", "exec_command_begin")
        if begin and (not identity or identity in pending or is_file):
            continue
        if is_file:
            row = file_event(item, checkout, cwd=payload.get("cwd", checkout))
            if not row:
                continue
            if row.get("files"):
                last_edit = (len(rows), at)
        else:
            if begin:
                item = dict(item, status="running")
            result = command_event(item)
            if not result:
                if identity in pending:
                    rows[pending.pop(identity)]["state"] = "unknown"
                continue
            row, retry = result
            if retry and row["state"] == "fail":
                failures[retry] = (len(rows), at)
            elif retry and row["state"] == "pass" and retry in failures:
                failed, failed_at = failures[retry]
                # A concurrent run finishing later is not a retry. Desktop may
                # provide the start time only on the completion event.
                start = pending.get(identity, len(rows))
                ms = payload.get("started_at_ms", payload.get("startedAtMs"))
                if failed < start and _before_start(failed_at, ms):
                    changed = (last_edit is not None and failed < last_edit[0] < start
                               and _before_start(last_edit[1], ms))
                    row.update(recovered=True, afterEdits=changed)
                    del failures[retry]

        if begin:
            pending[identity] = len(rows)
        elif identity:
            seen.add(identity)
            if identity in pending:
                rows[pending.pop(identity)] = None
        rows.append(dict(row, id=key, at=at))
    return [row for row in rows if row]


def _verifications(history, smoke):
    previous = None
    for check in history:
        state, at = check["state"], check["at"]
        stamp = _timestamp(at)
        if not stamp:
            continue
        row = dict(id=f"check-{stamp.isoformat()}", kind="verification", state=state,
                   title="Smoke check" if smoke else "Project check", at=stamp.isoformat(), ms=check.get("ms"))
        if previous and previous["state"] == "fail" and state == "pass":
            row.update(recovered=True, afterEdits=previous.get("changedBeforeNext", False))
        if state == "fail":
            issue = check.get("problem") or {}
            row["problem"] = issue.get("title", "Project check failed")
            row.update({name: issue[name] for name in ("code", "failed", "passed") if name in issue})
        previous = check
        yield row


class WorkFeed:
    """Cache sanitized snapshots only. Always re-open the log under the Codex root."""

    def __init__(self, root):
        self.root = root
        self.cache = OrderedDict()
        self.lock = threading.Lock()

    def _read(self, log, checkout, owner):
        fd = _open(self.root, Path(log))
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                return [], False
            key = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
                   info.st_ctime_ns, checkout, owner)
            with self.lock:
                if key in self.cache:
                    self.cache.move_to_end(key)
                    return self.cache[key]
            records, clipped = _records(fd, info.st_size, owner)
        finally:
            os.close(fd)
        rows = _reduce(records, checkout)
        snapshot = (rows[-_ENTRIES:], clipped or len(rows) > _ENTRIES)
        with self.lock:
            self.cache[key] = snapshot
            if len(self.cache) > 12:
                self.cache.popitem(last=False)
        return snapshot

    def read(self, log, checkout, owner, history=(), *, smoke=False):
        try:
            rows, clipped = self._read(log, checkout, owner)
        except (OSError, ValueError, TypeError):
            rows, clipped = [], False
        return merge_checks(rows, clipped, history, smoke)


def merge_checks(rows, clipped, history, smoke):
    # The result card remains the sole authority on freshness. A timestamp
    # on a historical verification says only when that command ran.
    merged = list(rows)
    for verification in _verifications(history, smoke):
        index = next((i for i, row in enumerate(merged)
                      if row["at"] and row["at"] > verification["at"]), len(merged))
        merged.insert(index, verification)
    return dict(entries=merged[-_ENTRIES:], truncated=clipped or len(merged) > _ENTRIES)
