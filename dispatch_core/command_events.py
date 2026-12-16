"""Summarize Codex command records without exposing command text or output."""

import hashlib
import json
import os
import re
import shlex

from .diagnostics import _classify, _test_summary, describe


_SCRIPTS = {
    "test": "Tests", "test:unit": "Unit tests", "test:e2e": "Browser tests",
    "e2e": "Browser tests", "lint": "Lint", "typecheck": "Type check",
    "type-check": "Type check", "check": "Project check", "build": "Build",
}
_RUNNERS = {
    "vitest": "Vitest", "jest": "Jest", "pytest": "pytest", "py.test": "pytest",
    "eslint": "ESLint", "tsc": "TypeScript", "mypy": "mypy", "pyright": "Pyright",
}
_PAIRS = {
    ("playwright", "test"): "Playwright", ("biome", "check"): "Biome",
    ("biome", "lint"): "Biome", ("go", "test"): "Go tests",
    ("cargo", "test"): "Cargo tests", ("cargo", "check"): "Cargo check",
    ("cargo", "build"): "Cargo build", ("ruff", "check"): "Ruff",
    ("node", "--test"): "Node tests", ("bun", "test"): "Bun tests",
    ("next", "build"): "Next.js build", ("vite", "build"): "Vite build",
}
_INFO = {"--help", "-h", "--version", "--list", "--listTests", "--collect-only",
         "--co", "--dry-run", "--if-present", "--no-run", "--fixtures", "--fixtures-per-test",
         "--showConfig", "--show-config", "--init", "-V", "--print-config", "--listFilesOnly"}


def _summarize(argv):
    """Match executable positions only. Never infer a run from a mention in arguments."""
    if not argv or _INFO.intersection(argv):
        return None
    tool, *args = argv
    tool = os.path.basename(tool)
    if tool in ("npm", "pnpm", "yarn") and args:
        if args[0] != "exec":
            if args[0] in ("run", "run-script"):
                args = args[1:]
            if not args:
                return None
            if args[0] in ("test", "t"):
                return tool + " test"
            return _SCRIPTS.get(args[0])
        tool, args = "npx", args[1:]
    if tool == "npx":
        if args and args[0] in ("--", "-y", "--yes", "--no-install"):
            args = args[1:]
        if not args:
            return None
        tool, *args = args
        tool = os.path.basename(tool)
    if tool == "git" and args[:2] == ["diff", "--check"]:
        return "Git diff check"
    if re.fullmatch(r"python(?:3(?:\.\d+)?)?", tool):
        while args and re.fullmatch(r"-[IBSu]+", args[0]):
            args = args[1:]
        if args[:2] == ["-m", "unittest"]:
            return "Python unittest"
        if args[:2] == ["-m", "pytest"]:
            return "pytest"
    if tool == "vitest" and args and args[0] in ("list", "init", "related-files"):
        return None
    return _RUNNERS.get(tool) or _PAIRS.get((tool, args[0] if args else ""))


# Accept a narrowly defined status-preserving wrapper. An arbitrary redirect,
# pipe, tail, or trailing success must never certify a test.
_CAPTURE = re.compile(
    r""">\s*(?P<log>[a-zA-Z0-9_./-]+)\s+2>&1\s*;\s*(?P<rc>[a-zA-Z_]\w*)=\$\?\s*;\s*"""
    r"""tail\s+-(?:n\s*)?\d+\s+(?P=log)\s*;\s*exit\s+\$(?P=rc)\s*;?\s*\Z"""
)
_EXPORT = re.compile(r"""export(?:\s+[a-zA-Z_]\w*=(?:[\w./:@,-]*|"[\w./:@,-]*"|'[\w./:@,-]*'))+\s*(?:;|&&|\n)\s*""")


def inspection_label(command):
    """Only name the leading operation. Never infer its outcome or show arguments."""
    if isinstance(command, list):
        if not command or not isinstance(command[0], str):
            return None
        if (len(command) == 3 and os.path.basename(command[0]) in ("sh", "zsh", "bash", "dash")
                and command[1] in ("-c", "-lc", "-cl")):
            command = command[2]
        else:
            tool = os.path.basename(command[0])
            return _INSPECTIONS.get(tool)
    if isinstance(command, str) and len(command) <= 8192:
        first = re.match(r"\s*([a-z0-9_./-]+)(?=\s|$)", command)
        if first:
            return _INSPECTIONS.get(os.path.basename(first[1]))
    return None


_INSPECTIONS = {
    "rg": "File search", "grep": "File search", "find": "File search", "fd": "File search",
    "pwd": "Project location", "ls": "Directory listing", "tree": "Directory listing",
    "cat": "File inspection", "head": "File inspection", "tail": "File inspection",
    "git": "Git operation", "node": "Node.js command",
}


def _command(command):
    """Allow plain argv or a short chain of checks. Other shell results are ambiguous."""
    if isinstance(command, list):
        if (not command or len(command) > 256 or not all(isinstance(s, str) and "\0" not in s for s in command)
                or sum(map(len, command)) > 8192):
            return None
        if (len(command) == 3 and os.path.basename(command[0]) in ("sh", "zsh", "bash", "dash")
                and command[1] in ("-c", "-lc", "-cl")):
            command = command[2]
    shell = isinstance(command, str)
    if shell:
        if len(command) > 8192 or "\0" in command or command.count("&&") >= 16:
            return None
        command = command.strip()
        for _ in range(8):
            prefix = _EXPORT.match(command)
            if not prefix:
                break
            command = command[prefix.end():]
        command = _CAPTURE.sub("", command)
        # A pipe, substitution or trailing command can hide the actual exit status.
        head = re.split(r"[\n\r;|<>$()#\x60]|(?<!&)&(?!&)", command.strip(), maxsplit=1)
        certain = len(head) == 1
        try:
            groups = [shlex.split(piece) for piece in head[0].split("&&")]
        except ValueError:
            return None
    elif isinstance(command, list):
        groups, certain = [command], True
    else:
        return None
    names = []
    for group in groups:
        if len(group) > 256:
            return None
        env = bool(group and os.path.basename(group[0]) == "env")
        if env:
            group = group[1:]
            if group[:1] == ["-i"]:
                group = group[1:]
        if shell or env:
            while group and re.match(r"[A-Za-z_][A-Za-z0-9_]*=", group[0]):
                group = group[1:]
        if not group:
            return None
        if shell and group[0] == "export" and all(re.fullmatch(r"[a-zA-Z_]\w*=.*", s) for s in group[1:]):
            continue
        if shell and group[0] == "cd" and not names and len(group) == 2:
            names.append("Change directory")
            continue
        name = _summarize(group)
        if not name:
            # Unknown prefixes include echo, grep and interpreters running arbitrary code.
            if not names:
                return (None, True, False) if certain and len(groups) == 1 else None
            certain = False
            break
        names.append(name)
    if not names or names == ["Change directory"]:
        return None
    # Short-circuiting may have skipped later commands. The verdict belongs to
    # the whole invocation, never an individual step or its test count.
    label = " → ".join(names[:4]) + (" → …" if len(names) > 4 else "")
    return label, certain, len(groups) > 1


def _state(item, code):
    status = item.get("status")
    if (item.get("type") in ("exec_command_begin", "item_started")
            or status in ("in_progress", "inProgress", "running")):
        return "running"
    if status in ("cancelled", "canceled", "interrupted", "declined") or code in (-2, -15, 130, 143):
        return "stopped"
    if status == "failed" or code:
        return "fail"
    if code == 0 and status in (None, "completed", "success"):
        return "pass"
    return "unknown"


def _duration(item):
    value = item.get("duration_ms", item.get("durationMs"))
    duration = item.get("duration")
    if isinstance(duration, dict):
        secs, nanos = duration.get("secs"), duration.get("nanos")
        if type(secs) is int and secs >= 0 and type(nanos) is int and 0 <= nanos < 10**9:
            value = secs * 1000 + nanos // 10**6
    if type(value) is int and 0 <= value <= 86400000:
        return value
    return None


def _all_failed(output):
    for line in reversed(output.splitlines()):
        line = line.strip()
        match = re.fullmatch(rb"tests\s+([1-9]\d{0,5}) failed \(\1\)", line)
        if not match:
            match = re.fullmatch(rb"tests:\s+([1-9]\d{0,5}) failed, \1 total", line)
        if match:
            return int(match[1])
    return None


def _passed(output):
    """Only whole, bounded summary lines can contribute a count."""
    match = re.search(rb"(?m)^ran (\d{1,6}) tests? in [\d.]+s\r?\n\r?\nok\r?$", output)
    if match:
        return int(match[1])
    for line in reversed(output.splitlines()):
        line = line.strip(b" =\t")
        match = re.fullmatch(rb"tests\s+(\d{1,6}) passed \((\d{1,6})\)", line)
        if not match:
            match = re.fullmatch(rb"tests:\s+(\d{1,6}) passed, (\d{1,6}) total", line)
        if match and match[1] == match[2]:
            return int(match[1])
        match = re.fullmatch(rb"(\d{1,6}) passed(?: in [\d.]+s| \([\d.]+s\))", line)
        if match:
            return int(match[1])
    return None


def _identity(item):
    cwd = item.get("cwd")
    if not isinstance(cwd, str) or not cwd or len(cwd) > 4096:
        return None
    # Match the entire invocation including flags, filters and explicit environment.
    values = [cwd, item["command"], item.get("env"), item.get("environment"),
              item.get("env_vars"), item.get("envVars")]
    try:
        data = json.dumps(values, sort_keys=True, allow_nan=False).encode("ascii")
    except (TypeError, ValueError, RecursionError):
        return None
    return hashlib.sha256(data).digest()


def _leading_suite(item, command):
    """Recognize a passing test followed by independent inspection commands.

    In a simple AND-list, exit zero proves the first command ran successfully.
    Require a complete matching suite summary before attributing counts. Never
    infer which command failed in a chain with a nonzero exit.
    """
    script = command[-1] if isinstance(command, list) and len(command) == 3 else command
    if not isinstance(script, str) or "&&" not in script:
        return None
    parts = [piece.strip(" ") for piece in script.split("&&")]
    if not all(re.fullmatch(r"[a-zA-Z0-9_./:= +@,-]+", piece) for piece in parts):
        return None
    first = parts[0]
    runner = _summarize(first.split())
    if runner not in ("pnpm test", "npm test", "yarn test", "Vitest", "Unit tests"):
        return None
    # Keep the trailing grammar closed. Wrappers can run another test suite.
    for piece in parts[1:]:
        words = piece.split()
        if words[:2] in (["git", "diff"], ["git", "status"]):
            continue
        if words[0] not in ("cat", "wc", "df", "ls", "pwd", "head", "tail", "stat"):
            return None
    output = item.get("aggregated_output", item.get("aggregatedOutput"))
    if not isinstance(output, str) or len(output) > 32768:
        return None
    sample = output.encode("utf-8", "replace")
    if len(sample) > 32768:
        return None
    # Require one adjacent pair. Don't attribute a later summary to this run.
    lines = re.sub(rb"\x1b\[[\d;]*m", b"", sample).lower()
    summary = re.search(
        rb"(?m)^[ \t]*test files[ \t]+([1-9]\d{0,5}) passed \(\1\)[ \t]*\r?\n"
        rb"[ \t]*tests[ \t]+([1-9]\d{0,5}) passed \(\2\)[ \t]*\r?$", lines)
    if not summary or int(summary[2]) < int(summary[1]):
        return None
    other = lines[:summary.start()] + lines[summary.end():]
    if (re.search(rb"(?m)^[ \t]*(?:test files|tests)\b", other) or
            _test_summary(other) or _passed(other) is not None):
        return None
    argv = [*command[:2], first] if isinstance(command, list) else first
    row = dict(kind="check", title=runner, state="pass", code=0, passed=int(summary[2]))
    return row, _identity(dict(item, command=argv))


def command_event(item):
    """Return a public row and a private retry key, or skip an uninteresting command."""
    if not isinstance(item, dict):
        return None
    parsed = _command(item.get("command"))
    if not parsed:
        return None
    title, certain, sequence = parsed
    code = item.get("exit_code", item.get("exitCode"))
    if type(code) is not int or not -127 <= code <= 255:
        code = None
    state = _state(item, code)
    if not certain:
        if state == "pass":
            suite = _leading_suite(item, item["command"])
            if suite:
                return suite
        return dict(kind="check", title=title, state="unknown"), None
    if not title and state != "fail":
        return None
    row = dict(kind="check" if title else "error", title=title or "Command", state=state)
    ms = _duration(item)
    if ms is not None:
        row["ms"] = ms
    if code is not None and state not in ("running", "unknown"):
        row["code"] = code
    if state not in ("pass", "fail"):
        return row, None
    text = item.get("aggregated_output", item.get("aggregatedOutput"))
    if not isinstance(text, str):
        text = "\n".join(s[-32768:] for s in (item.get("stdout"), item.get("stderr")) if isinstance(s, str))
    # Drop a partial first line when clipping a verbose command.
    tail = text[-32769:].encode("utf-8", "replace")
    if len(tail) > 32768:
        tail = tail[-32768:].partition(b"\n")[2]
    output = re.sub(rb"\x1b\[[\d;]*m", b"", tail).lower()
    failed = _all_failed(output)
    if state == "fail":
        # The synthetic argv prevents diagnostics from resolving or reading local paths.
        issue = describe(_classify(["command"], "", code or 1, tail))
        if not title and issue["category"] in ("exit", "tests"):
            return None
        row["problem"] = issue["title"]
        if not sequence:
            row.update({name: issue[name] for name in ("failed", "passed") if name in issue})
            if failed and title:
                row.update(failed=failed, passed=0, problem="Tests failed")
    elif state == "pass":
        if failed or _test_summary(output):
            # A wrapper returned zero despite a failure summary. No recovery.
            row["state"] = "unknown"
            row["problem"] = "Conflicting test results"
            return row, None
        if not sequence:
            count = _passed(output)
            if count is not None:
                row["passed"] = count
    return row, _identity(item) if title else None
