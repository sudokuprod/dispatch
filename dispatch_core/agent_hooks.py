"""Observer hooks for Claude Code and interactive Codewhale (formerly DeepSeek-TUI).

Keep only the fields needed by the local event reducer. Commands and their output
are transient input to command_event, never code to run or a public feed row.
"""

from __future__ import annotations

import json
import os
import re
import shlex


_CLAUDE = {"UserPromptSubmit": "start", "PermissionRequest": "waiting", "Stop": "finish",
           "StopFailure": "error", "Interrupt": "error"}
_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit", "Bash")
_CODEWHALE = ("session_busy", "waiting_for_user", "session_error", "turn_end", "tool_call_after")


def hook_config(provider: str, argv: list[str]) -> dict:
    """Return a settings fragment. The caller chooses whether and where to save it."""
    if not argv or not all(_text(arg) for arg in argv):
        raise ValueError("Provide the complete hook command.")
    command = shlex.join(argv)
    if provider == "claude":
        events = {}
        for name in (*_CLAUDE, "PostToolUse", "PostToolUseFailure"):
            group = {"hooks": [{"type": "command", "command": command, "timeout": 5}]}
            if name.startswith("PostTool"):
                group["matcher"] = "^(" + "|".join(_TOOLS) + ")$"
            events[name] = [group]
        return {"hooks": events}
    if provider == "deepseek":
        # State transition payloads have no event name on stdin.
        hooks = [dict(name="dispatch-" + name, event=name,
                      command=f"DISPATCH_CODEWHALE_HOOK={name} {command}", timeout_secs=5)
                 for name in _CODEWHALE]
        return {"hooks": {"enabled": True, "hooks": hooks}}
    raise ValueError("Choose claude or deepseek.")


def hook_text(provider: str, argv: list[str], *, project=False) -> str:
    """Render Claude settings JSON or Codewhale's global or project TOML format."""
    config = hook_config(provider, argv)
    if provider == "claude":
        return json.dumps(config, indent=2)
    lines = [] if project else ["[hooks]", "enabled = true", ""]
    for hook in config["hooks"]["hooks"]:
        lines.append("[[hooks]]" if project else "[[hooks.hooks]]")
        lines.extend(f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in hook.items())
        lines.append("")
    return "\n".join(lines).rstrip()


def _text(value, limit=4096):
    return (isinstance(value, str) and 0 < len(value) <= limit and bool(value.strip())
            and not re.search(r"[\x00-\x1f\x7f\ud800-\udfff]", value))


def _event(session, cwd, kind, key=None):
    if not _text(session, 256) or not _text(cwd) or not os.path.isabs(cwd):
        return None
    if key is not None and not _text(key, 256):
        return None
    row = dict(session=session, cwd=cwd, type=kind)
    if key:
        row["id"] = key
    return row


def _command(row, command, result, code):
    if not row or not isinstance(command, str) or not command.strip() or len(command) > 8192:
        return None
    if "\0" in command or re.search(r"[\ud800-\udfff]", command):
        return None
    row.update(type="command", command=command)
    if type(code) is int and -127 <= code <= 255:
        row["code"] = code
    if not (result.get("stdout_truncated") or result.get("stderr_truncated")):
        row["output"] = "\n".join(s[-32769:] for s in (result.get("stdout"), result.get("stderr"))
                                  if isinstance(s, str))[-32769:]
    return row


def _claude(data):
    name = data.get("hook_event_name")
    if not isinstance(name, str) or data.get("agent_id"):
        return None  # Child agents share the parent's session_id.
    session, cwd = data.get("session_id"), data.get("cwd")
    if name in _CLAUDE:
        return _event(session, cwd, _CLAUDE[name])
    tool, args = data.get("tool_name"), data.get("tool_input")
    if name not in ("PostToolUse", "PostToolUseFailure") or tool not in _TOOLS or not isinstance(args, dict):
        return None
    row = _event(session, cwd, "edit", data.get("tool_use_id"))
    if not row:
        return None
    result = data.get("tool_response")
    if name == "PostToolUseFailure" or isinstance(result, str):
        error = data.get("error", result)
        if tool != "Bash" or not isinstance(error, str) or data.get("is_interrupt"):
            return None
        match = re.match(r"Exit code ([1-9][0-9]{0,2})(?:\r?\n|$)", error)
        return _command(row, args.get("command"), {"stderr": error}, int(match[1]) if match else None)
    if not isinstance(result, dict) or result.get("error") or result.get("success") is False:
        return None
    if tool != "Bash":
        path = args.get("notebook_path" if tool == "NotebookEdit" else "file_path")
        if (not _text(path) or not os.path.isabs(path) or result.get("filePath", path) != path
                or ".." in path.split("/") or os.path.commonpath((cwd, path)) != os.path.normpath(cwd)):
            return None
        return dict(row, path=path)
    if (args.get("run_in_background") or result.get("backgroundTaskId") or result.get("interrupted")
            or result.get("backgroundedByUser") or result.get("backgroundedByAssistant")):
        return None
    code = result.get("exitCode", result.get("exit_code"))
    return _command(row, args.get("command"), result, code)


def _codewhale(data):
    # The TUI supplies session identity in the environment for transitions and
    # shell calls. Never substitute the command's cwd for the approved workspace.
    name = os.environ.get("DISPATCH_CODEWHALE_HOOK", data.get("event"))
    session = os.environ.get("DEEPSEEK_SESSION_ID", data.get("session_id"))
    root = os.environ.get("DEEPSEEK_WORKSPACE", data.get("workspace"))
    if (data.get("event", name) != name or data.get("session_id", session) != session
            or data.get("workspace", root) != root):
        return None
    if name == "session_busy" and data.get("to") == "in_progress":
        return _event(session, root, "start")
    if name == "waiting_for_user" and data.get("to") == "waiting":
        return _event(session, root, "waiting")
    if name == "session_error":
        return _event(session, root, "error")
    if name == "turn_end":
        if (data.get("model_backed") is not True or not _text(data.get("turn_id"), 256)
                or data.get("session_id") != session or data.get("workspace") != root):
            return None
        done = data.get("status") == "completed" and not data.get("error")
        return _event(session, root, "finish" if done else "error", data["turn_id"])
    if name != "tool_call_after" or data.get("tool_name") not in ("bash", "Bash", "exec_shell"):
        return None
    receipt = data.get("execution_receipt")
    if not isinstance(receipt, dict) or any(type(d.get("schema_version")) is not int or
                                            d["schema_version"] != 1 for d in (data, receipt)):
        return None
    if (any(data.get(f + "_truncated") for f in ("session_id", "tool_call_id", "tool_name"))
            or receipt.get("command_truncated") or receipt.get("cwd_truncated")
            or receipt.get("execution") != "started" or receipt.get("cwd") != root):
        return None
    code = receipt.get("exit_code")
    expected = "completed" if code == 0 else "failed"
    if type(code) is not int or receipt.get("completion") != expected:
        return None
    row = _event(session, root, "command", data.get("tool_call_id"))
    return _command(row, receipt.get("command"), receipt, code)


def parse_hook(provider: str, data: dict) -> dict | None:
    """Ignore unrelated events and unverifiable identities, including nested agents."""
    if isinstance(data, dict):
        if provider == "claude":
            return _claude(data)
        if provider == "deepseek":
            return _codewhale(data)
    return None
