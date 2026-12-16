"""Loopback HTTP previews owned by one foreground Dispatch process.

Each preview has a tiny supervisor at the head of its own process group. Only the
supervisor signals that group. Closing the control pipe (including on a dashboard
crash) shuts it down. Commands must stay in the foreground and bind to HOST:PORT.
"""
from __future__ import annotations

import http.client
import os
import queue
import re
import selectors
import signal
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

_HOST = "127.0.0.1"
_FRAME_SOURCE = re.compile(r"http:|(?:http://)?(?:127\.0\.0\.1|\*)(?::(?:[0-9]+|\*))?/?")
_ERRORS = {
    "missing": "Preview executable not found. Check the start command and PATH.",
    "dependencies": "Preview executable missing. Check the project's local dependencies.",
    "permission": "Cannot run the preview executable. Check execute permissions.",
    "launch": "Cannot launch the preview. Check the executable and permissions.",
    "timeout": "Preview timed out. Check that the server listens on HOST and PORT.",
}
_STOPPED = "Preview stopped unexpectedly. Check the start command and retry."


def validate_preview(argv: list[str], route: str) -> None:
    if not argv or not argv[0] or not any("{port}" in arg for arg in argv):
        raise ValueError("The preview command must contain {port}.")
    if any("\x00" in arg for arg in argv):
        raise ValueError("Invalid preview command.")
    if (not route.startswith("/") or route.startswith("//") or "\\" in route
            or "#" in route or any(not 32 < ord(c) < 127 for c in route)):
        raise ValueError("Use a local URL path, such as /index.html.")


def _embeddable(response: http.client.HTTPResponse) -> bool:
    """Skip obvious iframe failures. The browser still enforces the site's policy."""
    media = response.getheader("Content-Type", "").partition(";")[0].strip().lower()
    if response.status in (204, 205) or media not in ("text/html", "application/xhtml+xml"):
        return False
    if response.getheader("Content-Disposition", "").partition(";")[0].strip().lower() == "attachment":
        return False
    # Dispatch runs on the same host but a different port, hence a different origin.
    options = response.getheader("X-Frame-Options", "").lower().split(",")
    if any(option.strip() in ("deny", "sameorigin") for option in options):
        return False
    for policy in response.getheader("Content-Security-Policy", "").lower().split(","):
        for directive in policy.split(";"):
            words = directive.split()
            if not words or words[0] != "frame-ancestors":
                continue
            # The dashboard port isn't known here. Leave possible matches to the browser.
            if not any(_FRAME_SOURCE.fullmatch(source) for source in words[1:]):
                return False
            break
    return True


def _page(port: int, route: str, timeout: float) -> tuple[int, bool]:
    """Inspect only the headers. Never consult proxies or follow a redirect."""
    connection = http.client.HTTPConnection(_HOST, port, timeout=timeout)
    try:
        connection.request("GET", route)
        with connection.getresponse() as response:
            return response.status, _embeddable(response)
    except (OSError, http.client.HTTPException):
        return 0, False
    finally:
        connection.close()


def _response(port: int, route: str, timeout: float) -> int:
    return _page(port, route, timeout)[0]


def _http_error(status: int) -> str:
    if status == 404:
        hint = "Page not found. Check the preview path and build output."
    elif status in (401, 403):
        hint = "Access denied. Choose a preview path that allows local requests."
    elif 300 <= status < 400:
        hint = "Redirects are disabled. Set the preview path to the final page."
    elif status >= 500:
        hint = "Server error. Check the app build and local server logs."
    elif status in (408, 425, 429):
        hint = "The server is not ready. Wait a moment and retry."
    else:
        hint = "Check that the preview path serves a page directly."
    return f"HTTP {status}. {hint}"


def _retryable(status: int) -> bool:
    return status in (0, 408, 425, 429) or status >= 500


def _probe(port: int, route: str, result: queue.Queue) -> None:
    while True:
        status, embed = _page(port, route, 0.4)
        if status:
            result.put((status, embed))
        if not _retryable(status):
            return
        time.sleep(0.08)


def _diagnostic(event: str) -> str:
    """Only fixed messages and numeric status codes may reach the dashboard."""
    if re.fullmatch(r"http [1-9][0-9]{2}", event):
        return _http_error(int(event[5:]))
    if not re.fullmatch(r"exit -?[0-9]{1,3}", event):
        return _ERRORS.get(event, _STOPPED)
    code = int(event[5:])
    if code < 0:
        return f"Signal {-code} stopped the preview. Check the server logs and retry."
    if code == 0:
        return "The preview command ended. Run the server in the foreground."
    if code == 127:
        hint = "An executable may be missing. Check project dependencies and PATH."
    elif code == 126:
        hint = "Check execute permissions for the start script."
    else:
        hint = "Check the start command and project dependencies."
    return f"Preview exited with code {code}. {hint}"


def _supervise(timeout: float, route: str, argv: list[str]) -> None:
    # Never signal the caller's group when the script is invoked directly.
    if os.getsid(0) != os.getpid():
        raise SystemExit(2)
    signal.signal(signal.SIGTERM, lambda *_: None)  # restored to default on exec
    try:
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        print("dependencies" if "node_modules" in Path(argv[0]).parts else "missing", flush=True)
        return
    except PermissionError:
        print("permission", flush=True)
        return
    except OSError:
        print("launch", flush=True)
        return
    try:
        # Keep the control pipe responsive even if a server stalls mid-header.
        result = queue.Queue()
        threading.Thread(target=_probe, args=(int(os.environ["PORT"]), route, result),
                         daemon=True).start()
        deadline = time.monotonic() + timeout
        ready = False
        status, embed = 0, False
        with selectors.DefaultSelector() as selector:
            selector.register(sys.stdin, selectors.EVENT_READ)
            while not selector.select(0.05):
                code = process.poll()
                if code is not None:
                    print(f"exit {code}", flush=True)
                    break
                if ready:
                    continue
                try:
                    status, embed = result.get_nowait()
                except queue.Empty:
                    pass
                if _retryable(status) and time.monotonic() < deadline:
                    continue
                if not 200 <= status < 300:
                    print(f"http {status}" if status else "timeout", flush=True)
                    break
                print("ready" if embed else "external", flush=True)
                ready = True
    finally:
        # This live session leader keeps the group ID reserved, even after a
        # wrapper exits. The final signal also ends this supervisor.
        os.killpg(os.getpgrp(), signal.SIGTERM)
        time.sleep(0.15)
        process.poll()  # reap the direct child if it exited on SIGTERM
        os.killpg(os.getpgrp(), signal.SIGKILL)


def _pick_port(ports: tuple[int, ...], reserved: set[int]) -> int:
    for candidate in ports:
        if candidate in reserved:
            continue
        with socket.socket() as test:
            test.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                test.bind((_HOST, candidate))
                test.listen(1)
            except OSError:
                continue
            port = test.getsockname()[1]
            if port not in reserved:
                return port
    raise OSError("No available loopback port")


@dataclass
class _Run:
    process: subprocess.Popen
    port: int
    route: str
    stamp: str
    ready: bool = False
    embed: bool = True


class Previews:
    """One in-memory pool. Explicit ports restrict it to a caller's allocation."""

    def __init__(self, ports: Iterable[int] | None = None, timeout: float = 30.0):
        self._ports = tuple(ports) if ports is not None else (0,) * 16
        if ports is not None and any(not 1 <= p <= 65535 for p in self._ports):
            raise ValueError("Invalid preview port.")
        self._timeout = timeout
        self._lock = threading.RLock()
        self._runs: dict[str, _Run] = {}
        self._errors: dict[str, tuple[str, str]] = {}
        self._closed = False

    def start(self, task_id: str, root: Path, argv: list[str], route: str, stamp: str, *, allowed=None) -> dict:
        validate_preview(argv, route)
        with self._lock:
            # Disconnect removes trust before calling stop under this same lock.
            if allowed is not None and not allowed():
                return self.status(task_id)
            if self._closed:
                raise ValueError("The preview pool is closed.")
            previous = self._runs.get(task_id)
            if previous and previous.stamp == stamp:
                return self.status(task_id)
            self.stop(task_id)
            try:
                port = _pick_port(self._ports, {r.port for r in self._runs.values()})
            except OSError:
                self._errors[task_id] = (stamp, "No free preview port. Stop another preview or retry.")
                return self.status(task_id)
            env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR")
                   if k in os.environ}
            env.update(HOST=_HOST, PORT=str(port), npm_config_offline="true", COREPACK_ENABLE_NETWORK="0",
                       NEXT_TELEMETRY_DISABLED="1", ASTRO_TELEMETRY_DISABLED="1")
            command = [arg.replace("{port}", str(port)) for arg in argv]
            try:
                process = subprocess.Popen(
                    [sys.executable, "-I", "-S", str(Path(__file__).resolve()),
                     str(self._timeout), route, *command],
                    start_new_session=True, cwd=root, env=env, stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                )
            except (OSError, ValueError):
                self._errors[task_id] = (stamp, "Cannot start the preview. Check the worktree and command.")
                return self.status(task_id)
            run = _Run(process, port, route, stamp)
            self._runs[task_id] = run
            threading.Thread(target=self._watch, args=(task_id, run), daemon=True).start()
            return self.status(task_id)

    def _watch(self, task_id: str, run: _Run) -> None:
        error = _STOPPED
        with run.process.stdout as messages:
            for line in messages:
                message = line.strip()
                if message not in ("ready", "external"):
                    error = _diagnostic(message)
                    break
                with self._lock:
                    run.ready = True
                    run.embed = message == "ready"
        run.process.wait()
        with self._lock:
            if self._runs.get(task_id) is run:
                self.stop(task_id)
                self._errors[task_id] = (run.stamp, error)

    def status(self, task_id: str, expected: str | None = None) -> dict:
        """Forget a different version's error. Live runs keep their stamp for the caller."""
        with self._lock:
            run = self._runs.get(task_id)
            if not run:
                stamp, error = self._errors.get(task_id, (None, None))
                if error and expected is not None and stamp != expected:
                    self._errors.pop(task_id)
                    error = None
                return dict(state="error" if error else "off", port=None, url=None,
                            message=error or "Preview stopped.", stamp=None)
            preview = dict(state="ready" if run.ready else "starting", port=run.port,
                           url=f"http://{_HOST}:{run.port}{run.route}" if run.ready else None,
                           message="Preview ready." if run.ready else "Starting preview…",
                           stamp=run.stamp)
            if not run.embed:
                preview["embed"] = False
            return preview

    def confirm(self, task_id: str, stamp: str) -> None:
        """A live wrapper alone does not establish that its HTTP server is still up."""
        with self._lock:
            run = self._runs.get(task_id)
            if not run or not run.ready or run.stamp != stamp:
                raise ValueError("Preview changed. Refresh the dashboard.")
        status, embed = _page(run.port, run.route, 2.0)
        with self._lock:
            if self._runs.get(task_id) is not run:
                raise ValueError("Preview changed while opening.")
            if not 200 <= status < 300 or run.process.poll() is not None:
                self.stop(task_id)
                error = (_http_error(status) if status and not 200 <= status < 300
                         else "Preview stopped responding. Retry the launch.")
                self._errors[task_id] = (run.stamp, error)
                raise ValueError(error)
            run.embed = embed

    def stop(self, task_id: str) -> dict:
        with self._lock:
            self._errors.pop(task_id, None)
            run = self._runs.pop(task_id, None)
            if run:
                run.process.stdin.close()
                run.process.wait()
            return self.status(task_id)

    def prune_sessions(self, visible, prefix="session:") -> None:
        """Only release our own session processes after a successful index refresh."""
        with self._lock:
            for task_id in self._runs.keys() | self._errors.keys():
                if task_id.startswith(prefix) and task_id[len(prefix):] not in visible:
                    self.stop(task_id)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            for task_id in list(self._runs):
                self.stop(task_id)
            self._errors.clear()


if __name__ == "__main__":
    _supervise(float(sys.argv[1]), sys.argv[2], sys.argv[3:])
