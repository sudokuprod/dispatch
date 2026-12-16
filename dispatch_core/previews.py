"""Loopback HTTP previews owned by one foreground Dispatch process.

Each preview has a tiny supervisor at the head of its own process group. Only the
supervisor signals that group. Closing the control pipe (including on a dashboard
crash) shuts it down. Commands must stay in the foreground and bind to HOST:PORT.
"""
from __future__ import annotations

import http.client
import os
import queue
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


def validate_preview(argv: list[str], route: str) -> None:
    if not argv or not argv[0] or not any("{port}" in arg for arg in argv):
        raise ValueError("The preview command must contain {port}.")
    if any("\x00" in arg for arg in argv):
        raise ValueError("Invalid preview command.")
    if (not route.startswith("/") or route.startswith("//") or "\\" in route
            or "#" in route or any(not 32 < ord(c) < 127 for c in route)):
        raise ValueError("Use a local URL path, such as /index.html.")


def _response(port: int, route: str, timeout: float) -> int:
    """Check the actual page. Never consult proxies or follow a redirect."""
    connection = http.client.HTTPConnection(_HOST, port, timeout=timeout)
    try:
        connection.request("GET", route)
        with connection.getresponse() as response:
            return response.status
    except (OSError, http.client.HTTPException):
        return 0
    finally:
        connection.close()


def _probe(port: int, route: str, result: queue.Queue) -> None:
    while True:
        status = _response(port, route, 0.4)
        if 200 <= status < 300:
            result.put("ready")
            return
        if status and status < 500 and status not in (408, 425, 429):
            result.put(f"HTTP {status}. Check the preview path.")
            return
        time.sleep(0.08)


def _supervise(timeout: float, route: str, argv: list[str]) -> None:
    # Never signal the caller's group when the script is invoked directly.
    if os.getsid(0) != os.getpid():
        raise SystemExit(2)
    signal.signal(signal.SIGTERM, lambda *_: None)  # restored to default on exec
    try:
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        print("Cannot launch the preview. Check the executable and permissions.", flush=True)
        return
    try:
        # Keep the control pipe responsive even if a server stalls mid-header.
        result = queue.Queue()
        threading.Thread(target=_probe, args=(int(os.environ["PORT"]), route, result),
                         daemon=True).start()
        deadline = time.monotonic() + timeout
        ready = False
        with selectors.DefaultSelector() as selector:
            selector.register(sys.stdin, selectors.EVENT_READ)
            while not selector.select(0.05):
                code = process.poll()
                if code is not None:
                    print(f"Preview exited with code {code}. Check the start command.", flush=True)
                    break
                if ready:
                    continue
                try:
                    message = result.get_nowait()
                except queue.Empty:
                    if time.monotonic() < deadline:
                        continue
                    message = "Preview timed out. Check the port and start command."
                print(message, flush=True)
                ready = message == "ready"
                if not ready:
                    break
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


class Previews:
    """One in-memory pool. Explicit ports restrict it to a caller's allocation."""

    def __init__(self, ports: Iterable[int] | None = None, timeout: float = 30.0):
        self._ports = tuple(ports) if ports is not None else (0,) * 16
        if ports is not None and any(not 1 <= p <= 65535 for p in self._ports):
            raise ValueError("Invalid preview port.")
        self._timeout = timeout
        self._lock = threading.RLock()
        self._runs: dict[str, _Run] = {}
        self._errors: dict[str, str] = {}
        self._closed = False

    def start(self, task_id: str, root: Path, argv: list[str], route: str, stamp: str) -> dict:
        validate_preview(argv, route)
        with self._lock:
            if self._closed:
                raise ValueError("The preview pool is closed.")
            previous = self._runs.get(task_id)
            if previous and previous.stamp == stamp:
                return self.status(task_id)
            self.stop(task_id)
            try:
                port = _pick_port(self._ports, {r.port for r in self._runs.values()})
            except OSError:
                self._errors[task_id] = "No free preview port. Stop another preview or retry."
                return self.status(task_id)
            env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR")
                   if k in os.environ}
            env.update(HOST=_HOST, PORT=str(port), npm_config_offline="true", COREPACK_ENABLE_NETWORK="0")
            command = [arg.replace("{port}", str(port)) for arg in argv]
            try:
                process = subprocess.Popen(
                    [sys.executable, "-I", "-S", str(Path(__file__).resolve()),
                     str(self._timeout), route, *command],
                    start_new_session=True, cwd=root, env=env, stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                )
            except (OSError, ValueError):
                self._errors[task_id] = "Cannot start the preview. Check the worktree and command."
                return self.status(task_id)
            run = _Run(process, port, route, stamp)
            self._runs[task_id] = run
            threading.Thread(target=self._watch, args=(task_id, run), daemon=True).start()
            return self.status(task_id)

    def _watch(self, task_id: str, run: _Run) -> None:
        error = "Preview stopped unexpectedly."
        with run.process.stdout as messages:
            for line in messages:
                if line.strip() != "ready":
                    error = line.strip()
                    break
                with self._lock:
                    run.ready = True
        run.process.wait()
        with self._lock:
            if self._runs.get(task_id) is run:
                self.stop(task_id)
                self._errors[task_id] = error

    def status(self, task_id: str) -> dict:
        with self._lock:
            run = self._runs.get(task_id)
            if not run:
                error = self._errors.get(task_id)
                return dict(state="error" if error else "off", port=None, url=None,
                            message=error or "Preview stopped.", stamp=None)
            return dict(state="ready" if run.ready else "starting", port=run.port,
                        url=f"http://{_HOST}:{run.port}{run.route}" if run.ready else None,
                        message="Preview ready." if run.ready else "Starting preview…",
                        stamp=run.stamp)

    def confirm(self, task_id: str, stamp: str) -> None:
        """A live wrapper alone does not establish that its HTTP server is still up."""
        with self._lock:
            run = self._runs.get(task_id)
            if not run or not run.ready or run.stamp != stamp:
                raise ValueError("Preview changed. Refresh the dashboard.")
        status = _response(run.port, run.route, 2.0)
        with self._lock:
            if self._runs.get(task_id) is not run:
                raise ValueError("Preview changed while opening.")
            if not 200 <= status < 300 or run.process.poll() is not None:
                self.stop(task_id)
                self._errors[task_id] = "Preview stopped responding. Retry the launch."
                raise ValueError(self._errors[task_id])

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
            for task_id in list(self._runs):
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
