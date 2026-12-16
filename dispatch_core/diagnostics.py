"""Reduce a check to a closed set of hints. Never publish or spool its output."""

import os
import re
import select
import stat
import threading

_LIMIT = 32 * 1024
_HINTS = {
    "command": ("Check command not found",
                "Check the command name and make sure Dispatch can find it on PATH."),
    "permission": ("Permission denied",
                   "Check that the command is executable and can read the project files."),
    "launch": ("Check could not start",
               "Verify the command and working directory in a local terminal."),
    "dependency": ("A module or dependency was not found",
                   "Check the project’s dependency setup and the runtime used by Dispatch."),
    "script": ("The check script is missing",
               "Review the scripts in the project manifest and reconnect with the correct check."),
    "syntax": ("Syntax error",
               "Run the check locally and correct the first syntax error it reports."),
    "tests": ("Tests failed",
              "Run the failing tests locally and compare the expected and actual results."),
    "assertion": ("An assertion failed",
                  "Run the check locally and compare the expected and actual values."),
    "whitespace": ("Git found whitespace or conflict markers",
                   "Review the changed lines for stray spaces or unresolved conflicts."),
    "diff": ("Git found differences",
             "Review the diff for unexpected changes or generated files."),
    "index": ("The start page is missing or empty",
              "Check that the site has a readable, non-empty index.html file."),
    "timeout": ("Check timed out",
                "Check for a stalled step or an interactive prompt. The limit is 15 minutes."),
    "cancelled": ("Check cancelled", "Keep Dispatch running and start the check again."),
    "signal": ("A signal stopped the check",
               "Run the check locally and look for resource limits or an interrupted process."),
    "exit": ("Check returned an error",
             "Run the check in this checkout’s terminal and fix the first reported error."),
}
_LINE_ACTIONS = {
    "assertion": "Compare the expected and actual values.",
    "dependency": "Verify that the runtime can import the required module.",
    "syntax": "Correct the syntax and check the surrounding lines.",
    "exit": "Run the check locally to inspect the exception.",
}


def describe(problem):
    """Reconstruct all public text from constants, even for old or edited records."""
    data = problem if isinstance(problem, dict) else {}
    category, code = data.get("category"), data.get("code")
    if not isinstance(category, str) or category not in _HINTS:
        category = "exit"
    if type(code) is not int or not -127 <= code <= 255 or code == 0:
        code = None
    title, action = _HINTS[category]
    result = dict(category=category, code=code, title=title, action=action)
    line = data.get("line")
    if category in _LINE_ACTIONS and type(line) is int and 1 <= line <= 1000000:
        result.update(line=line, action=f"Inspect line {line} in check.py. {_LINE_ACTIONS[category]}")
    if category == "tests":
        for field in ("failed", "passed"):
            value = data.get(field)
            if type(value) is int and 0 <= value <= 999999:
                result[field] = value
    return result


def _drain(fd, tail, done):
    """Keep reading past the sample limit so a verbose command can still exit."""
    ready = select.poll()
    ready.register(fd, select.POLLIN)
    # Do not depend on EOF. A descendant may inherit a writer and keep producing
    # output after the checked process has exited. Limit that final drain to 1 MiB.
    remaining = 1 << 20
    while remaining > 0:
        finished = done.is_set()
        if not ready.poll(0 if finished else 100):
            if finished:
                return
            continue
        chunk = os.read(fd, _LIMIT)
        if not chunk:
            return
        if finished:
            remaining -= len(chunk)
        tail.extend(chunk)
        del tail[:-(_LIMIT + 1)]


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


def _test_summary(output):
    # Only accept entire summary lines. Ignore timings, test names and arbitrary numbers.
    for line in reversed(output.splitlines()):
        line = line.strip(b" =\t")
        match = re.fullmatch(rb"([1-9]\d{0,5}) failed(?:, (\d{1,6}) passed)?"
                             rb"(?:, \d{1,6} (?:skipped|xfailed|warnings?))* in \d+(?:\.\d+)?s", line)
        if match:
            return dict(failed=int(match[1]), passed=int(match[2] or 0))
        match = re.fullmatch(rb"tests:\s+([1-9]\d{0,5}) failed, (\d{1,6}) passed, (\d{1,6}) total", line)
        if not match:
            match = re.fullmatch(rb"tests\s+([1-9]\d{0,5}) failed \| (\d{1,6}) passed \((\d{1,6})\)", line)
        if match and int(match[1]) + int(match[2]) == int(match[3]):
            return dict(failed=int(match[1]), passed=int(match[2]))
    return None


def _checked_line(argv, root, output):
    """Only identify a frame in the directly executed, regular checkout script."""
    script = os.path.join(root, "check.py")
    if (len(argv) < 2 or argv[-1] not in ("check.py", "./check.py", script)
            or not re.fullmatch(r"python(?:3(?:\.\d+)?)?", os.path.basename(argv[0]))
            or not all(re.fullmatch(r"-[IBSu]+", option) for option in argv[1:-1])):
        return None
    try:
        info = os.lstat(script)
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        return None
    # A caller frame in check.py does not locate a failure in an imported file.
    frame = next((line for line in reversed(output.splitlines()) if line.startswith(b'  File "')), b"")
    match = re.fullmatch(rb'  File "(.*)", line ([1-9]\d{0,6})(?:, in .+)?', frame)
    if match and match[1] == os.fsencode(script) and int(match[2]) <= 1000000:
        return int(match[2])
    return None


def _classify(argv, root, code, tail):
    if code < 0:
        return dict(category="signal", code=code)
    sample = re.sub(rb"\x1b\[[\d;]*m", b"", tail[-_LIMIT:])
    output = sample.lower()
    # A clipped summary could start halfway through a count.
    counts = _test_summary(output.partition(b"\n")[2] if len(tail) > _LIMIT else output)
    if counts:
        return dict(category="tests", code=code, **counts)
    if any(hint in output for hint in (b"modulenotfounderror", b"no module named", b"cannot find module",
                                       b"cannot find package", b"err_module_not_found", b"module not found:")):
        category = "dependency"
    elif b"missing script:" in output or b"err_pnpm_no_script" in output:
        category = "script"
    elif b"syntaxerror" in output or b"syntax error" in output or b"indentationerror" in output:
        category = "syntax"
    elif b"assertionerror" in output or b"assertion failed" in output:
        category = "assertion"
    elif b"a readable, non-empty index.html is required" in output:
        category = "index"
    elif b"permission denied" in output:
        category = "permission"
    elif b"command not found" in output or (code == 127 and b": not found" in output):
        category = "command"
    elif os.path.basename(argv[0]) == "git" and argv[1:2] == ["diff"] and code in (1, 2):
        category = "whitespace" if "--check" in argv else "diff"
    else:
        category = "exit"
    problem = dict(category=category, code=code)
    if category in _LINE_ACTIONS and (category == "syntax" or b"Traceback (most recent call last):" in sample):
        line = _checked_line(argv, root, sample)
        if line:
            problem["line"] = line
    return problem


def diagnose(argv, root, env, run, *, counts=None):
    """Return no problem on success, otherwise only fixed identifiers and integers."""
    tail, done = bytearray(), threading.Event()
    try:
        read, write = os.pipe()
        with os.fdopen(read, "rb") as source, os.fdopen(write, "wb") as sink:
            thread = threading.Thread(target=_drain, args=(source.fileno(), tail, done), daemon=True)
            thread.start()
            try:
                code = run(argv, root, env, sink)
            finally:
                done.set()
                sink.close()
                thread.join()
    except FileNotFoundError:
        return dict(category="command", code=None)
    except PermissionError:
        return dict(category="permission", code=None)
    except OSError:
        return dict(category="launch", code=None)
    if code in ("timeout", "cancelled"):
        return dict(category=code, code=None)
    if code:
        return _classify(argv, root, code, tail)
    if counts is not None:
        # Keep the exit status authoritative. Never retain the test output.
        sample = tail[-_LIMIT:].partition(b"\n")[2] if len(tail) > _LIMIT else tail
        output = re.sub(rb"\x1b\[[\d;]*m", b"", sample).lower()
        passed = _passed(output)
        if passed is not None and not (_test_summary(output) or _all_failed(output)):
            counts.update(passed=passed, failed=0)
    return None
