"""A bounded look at a selected turn. Never expose raw event payloads."""

from __future__ import annotations

import json
import os
import re
import stat
from datetime import datetime, timezone
from pathlib import Path

from .activity import _open, _signal
from .codex import _text

_LIMIT = 1024 * 1024
_PHASES = {"pending", "in_progress", "completed"}
_PRIVATE = re.compile(r"(?:token|password|secret|authorization|api[_-]?key)\s*[:=]|"
                      r"\b(?:sk-|ghp_|github_pat_|bearer\s)\S{8,}|[\w.+-]+@[\w.-]+", re.I)


def _plan(payload):
    if payload.get("type") == "function_call" and payload.get("name") in ("update_plan", "functions.update_plan"):
        args = payload.get("arguments")
        if isinstance(args, str):
            args = json.loads(args)
    elif payload.get("type") in ("plan_update", "update_plan"):
        args = payload
    else:
        return []
    steps = args.get("plan") if isinstance(args, dict) else None
    if not isinstance(steps, list):
        return []
    plan = []
    for item in steps[:24]:
        if not isinstance(item, dict):
            continue
        status = item.get("status")
        if not isinstance(status, str) or status not in _PHASES:
            continue
        label = _text(item.get("step"), 200)
        if not label or _PRIVATE.search(label):
            label = "Plan step " + str(len(plan) + 1)
        plan.append({"text": label, "status": status, "at": None})
    return plan


_EARLIEST = datetime.min.replace(tzinfo=timezone.utc)


def _timestamp(value):
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp.astimezone(timezone.utc) if stamp.tzinfo else None
    except (ValueError, OverflowError):
        return None


def _turn(root, log):
    """Return displayable evidence and the latest turn boundary in the same read."""
    try:
        fd = _open(root, Path(log))
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                return [], [], None
            offset = max(0, info.st_size - _LIMIT)
            data = os.pread(fd, _LIMIT, offset)
        finally:
            os.close(fd)
    except (OSError, TypeError, ValueError):
        return [], [], None
    plan, activity, started = [], [], None
    lines = data.split(b"\n")
    for i in range(len(lines) - 1, int(bool(offset)) - 1, -1):
        line = lines[i]
        # A plan and the six visible signals can precede the start marker in
        # this reverse scan. Keep looking for that boundary before stopping.
        if plan and len(activity) == 6 and b"task_started" not in line:
            continue
        if not line or len(line) > 256 * 1024:
            continue
        try:
            event = json.loads(line.decode("utf-8"))
            if not isinstance(event, dict) or event.get("type") not in ("response_item", "event_msg"):
                continue
            payload = event.get("payload")
            if not isinstance(payload, dict):
                continue
            if not plan:
                plan = _plan(payload)
            signal = _signal(event)
        except (ValueError, RecursionError):
            continue
        if not signal:
            continue
        label = signal[1]
        if len(activity) < 6 and (not activity or activity[-1]["text"] != label):
            at = _timestamp(event.get("timestamp"))
            activity.append({"text": label, "at": at.isoformat(timespec="seconds") if at else None})
        if payload.get("type") == "task_started":
            started = _timestamp(event.get("timestamp"))
            # A legacy, untimed first line cannot have a previous turn in this
            # log. An untimed follow-up or a clipped tail is ambiguous.
            if i == 0 and "timestamp" not in event:
                started = _EARLIEST
            break
    return plan, list(reversed(activity)), started


def timeline(root, log, reports=()):
    """Keep earlier and unassignable reports out of the selected turn."""
    plan, activity, started = _turn(root, log)
    current, history = [], []
    for report in sorted(reports, key=lambda s: _timestamp(s.get("at")) or _EARLIEST)[-12:]:
        at = _timestamp(report.get("at"))
        if started and at and at > started:
            current.append(report)
        else:
            history.append(report)
    source = "plan" if plan else "reported" if current else "events"
    return dict(stages=plan or current or activity, stageSource=source,
                updates=current if plan else [], updateHistory=history)
