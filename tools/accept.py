"""Exercise the unpacked release as a CLI and HTTP client. No Dispatch imports."""

import argparse
import errno
import http.client
import json
import os
import platform
import re
import selectors
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
PATH = "/usr/bin:/bin"
HOST = "127.0.0.1"
TIMEOUT = 30
COMMAND = ("python3", "-S", "dispatch.py", "--state", "{state}", "demo", "--port", "0")


class Failure(Exception):
    """Only print fixed descriptions, never server output or private paths."""


def require(condition, message):
    if not condition:
        raise Failure(message)


def output(env, *args):
    return subprocess.check_output(args, cwd=ROOT, env=env, text=True, timeout=TIMEOUT,
                                   stderr=subprocess.DEVNULL).strip()


def read_origin(pipe):
    deadline = time.monotonic() + TIMEOUT
    data = b""
    with selectors.DefaultSelector() as selector:
        selector.register(pipe, selectors.EVENT_READ)
        while b"\n" not in data:
            require(selector.select(deadline - time.monotonic()), "Board startup timed out")
            chunk = os.read(pipe.fileno(), 512)
            require(chunk and len(data) < 512, "No board URL from demo")
            data += chunk
    origin = data.splitlines()[0].decode("ascii").rstrip("/")
    require(re.fullmatch(r"http://127\.0\.0\.1:[0-9]+", origin), "Invalid board URL")
    return origin


def request(url, payload=None, *, origin=None):
    parsed = urlsplit(url)
    require(parsed.scheme == "http" and parsed.hostname == HOST and parsed.port,
            "Expected loopback HTTP")
    client = http.client.HTTPConnection(HOST, parsed.port, timeout=5)
    try:
        if payload is None:
            client.request("GET", parsed.path or "/")
        else:
            headers = {"Origin": origin, "Content-Type": "application/json", "X-Dispatch": "1"}
            client.request("POST", parsed.path, json.dumps(payload), headers)
        response = client.getresponse()
        return response.status, response.read()
    finally:
        client.close()


def get(url):
    code, body = request(url)
    require(code == 200 and body, "Expected HTTP 200 and nonempty content")
    return body


def board(origin):
    data = json.loads(get(origin + "/api/board"))
    tasks = data["tasks"]
    require(data["demo"] is True and len(tasks) == 2 and all(t["source"] == "demo" for t in tasks),
            "Expected two explicitly synthetic tasks")
    require(len({t["id"] for t in tasks}) == 2, "Task IDs must be unique")
    return {task["id"]: task for task in tasks}


def wait_for(predicate, message):
    deadline = time.monotonic() + TIMEOUT
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise Failure(message)


def closed(port):
    with socket.socket() as sock:
        sock.settimeout(0.25)
        return sock.connect_ex((HOST, port)) == errno.ECONNREFUSED


def read_previews(origin, state, started, report):
    pages = {}

    def ready():
        tasks = board(origin)
        for key, task in tasks.items():
            preview = task["preview"]
            require(preview["state"] != "error", "Demo preview failed to start")
            if preview["state"] != "ready" or key in pages:
                continue
            require(urlsplit(preview["url"]).port == preview["port"], "Wrong preview port")
            body = get(preview["url"])
            elapsed = round(1000 * (time.monotonic() - started), 1)
            root = (state / task["worktree"]).resolve()
            page = (root / "public/index.html").resolve()
            require(root.is_relative_to(state) and page.is_relative_to(root), "Unexpected demo path")
            require(body == page.read_bytes(), "Preview content differs from its worktree")
            report.setdefault("first_preview_ms", elapsed)
            report["both_previews_ms"] = elapsed
            pages[key] = (task, page, body)
        return len(pages) == 2

    wait_for(ready, "Both previews must become ready")
    require(len({body for _, _, body in pages.values()}) == 2, "Expected distinct demo HTML")
    return pages


def check_git(pages, env):
    revisions = {}
    repos = set()
    for key, (task, page, _) in pages.items():
        root = page.parents[1]
        git = ("git", "-C", str(root))
        repo = (root / output(env, *git, "rev-parse", "--git-common-dir")).resolve()
        repos.add(repo)
        rev = output(env, *git, "rev-parse", "HEAD")
        branch = output(env, *git, "branch", "--show-current")
        require((root / ".git").is_file() and branch and task["branch"] == branch,
                "Task branch does not match a linked worktree")
        require(len(task["rev"]) >= 7 and rev.startswith(task["rev"]), "Wrong task revision")
        require(not task["stale"] and task["check"]["state"] == "pass", "Missing full check")
        revisions[key] = (root.stat().st_ino, branch, rev)
    require(len(repos) == 1 and len({r[1] for r in revisions.values()}) == 2,
            "Expected two branches of one repository")
    return revisions


def exercise(origin, pages):
    first, other = sorted(pages)
    task, page, body = pages[first]
    peer, _, other_body = pages[other]
    start = origin + "/api/start"
    payload = {"id": first}
    code, _ = request(start, payload, origin=origin)
    require(200 <= code < 300 and board(origin)[first]["preview"]["url"] == task["preview"]["url"],
            "Repeat start did not reuse the preview")
    try:
        page.write_bytes(body + b"\n<!-- local edit -->\n")
        changed = board(origin)
        require(changed[first]["stale"] and changed[first]["check"]["state"] == "stale",
                "Local edit kept an old check valid")
        require(changed[other]["check"]["state"] == "pass", "Local edit invalidated the peer")
        code, _ = request(origin + "/api/stop", payload, origin=origin)
        require(200 <= code < 300, "Stop failed")
        wait_for(lambda: closed(task["preview"]["port"]), "Stopped port still accepts connections")
        code, _ = request(start, payload, origin=origin)
        require(400 <= code < 500, "Stale result could be launched")
        require(get(peer["preview"]["url"]) == other_body, "Stopping one preview affected its peer")
    finally:
        page.write_bytes(body)
    require(board(origin)[first]["check"]["state"] == "pass", "Restored version lost its check")
    code, _ = request(start, {"id": first, "command": "false"}, origin=origin)
    require(400 <= code < 500, "Server allowed browser-supplied command")
    peer_origin = f"http://{HOST}:{peer['preview']['port']}"
    code, _ = request(start, payload, origin=peer_origin)
    require(code == 403, "Server allowed cross-origin control")
    require(board(origin)[first]["preview"]["state"] == "off", "Rejected request started preview")


def run(env, state, report):
    args = [arg.format(state=state) for arg in COMMAND]
    started = time.monotonic()
    with subprocess.Popen(args, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as process:
        try:
            origin = read_origin(process.stdout)
            pages = read_previews(origin, state, started, report)
            ports = {urlsplit(origin).port, *(t["preview"]["port"] for t, _, _ in pages.values())}
            require(len(ports) == 3, "Board and previews need distinct ports")
            require(b"Dispatch" in get(origin), "Missing dashboard")
            revisions = check_git(pages, env)
            exercise(origin, pages)
            require(process.poll() is None, "Demo exited early")
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                raise Failure("Demo did not exit on SIGTERM")
    require(process.returncode == 0, "Unclean SIGTERM exit")
    wait_for(lambda: all(closed(port) for port in ports), "A port survived shutdown")
    report["verified"] = ["distinct_worktrees", "matching_previews", "repeat_start", "stale_edit",
                          "isolated_stop", "restore", "command_and_origin_rejected", "ports_closed"]
    return revisions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-linux", action="store_true", help="Require a Linux x86_64 host")
    options = parser.parse_args()
    report = {"os": platform.system(), "release": platform.mac_ver()[0] or platform.release(),
              "arch": platform.machine(), "path": PATH, "command": " ".join(COMMAND),
              "timing": "CLI launch through HTTP 200 with matching worktree HTML", "runs": []}
    try:
        if options.require_linux:
            require((report["os"], report["arch"]) == ("Linux", "x86_64"),
                    "This run requires Linux x86_64")
        require(not shutil.which("dispatch", path=PATH), "A system Dispatch is already on PATH")
        require(all(shutil.which(exe, path=PATH) for exe in ("python3", "git")),
                "Need system python3 and git on /usr/bin:/bin")
        with tempfile.TemporaryDirectory(prefix="dispatch-accept-") as directory:
            base = Path(directory).resolve()
            home, temp, state = base / "home", base / "tmp", base / "state"
            home.mkdir()
            temp.mkdir()
            env = {"HOME": str(home), "PATH": PATH, "TMPDIR": str(temp), "GIT_CONFIG_NOSYSTEM": "1",
                   "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
            report["python"] = output(env, "python3", "-S", "--version")
            report["git"] = output(env, "git", "--version")
            require(not any(home.iterdir()), "HOME must start empty")
            for name in ("cold", "restart"):
                result = {"mode": name}
                report["runs"].append(result)
                revisions = run(env, state, result)
                if name == "cold":
                    initial = revisions
                else:
                    require(initial == revisions, "Restart replaced worktrees or revisions")
        report["ok"] = True
    except Exception as error:
        report["ok"] = False
        report["error"] = str(error) if isinstance(error, Failure) else type(error).__name__
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
