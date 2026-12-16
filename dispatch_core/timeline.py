"""A bounded look at a selected turn. Never expose raw event payloads."""

from __future__ import annotations

import json
import os
import re
import stat
from datetime import datetime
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


def _timestamp(value):
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).isoformat(timespec="seconds")
    except ValueError:
        return None


def timeline(root, log):
    """Prefer a structured plan. Otherwise show observed event kinds for this turn."""
    try:
        fd = _open(root, Path(log))
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                return [], []
            offset = max(0, info.st_size - _LIMIT)
            data = os.pread(fd, _LIMIT, offset)
        finally:
            os.close(fd)
    except (OSError, TypeError, ValueError):
        return [], []
    plan, activity = [], []
    for line in reversed(data.split(b"\n")[int(bool(offset)) :]):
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
            activity.append({"text": label, "at": _timestamp(event.get("timestamp"))})
        if payload.get("type") == "task_started" or (plan and len(activity) == 6):
            break
    return plan, list(reversed(activity))
