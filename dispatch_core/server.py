"""Loopback HTTP adapter. Paths and executable arguments stay on the host."""

from __future__ import annotations

import json
import re
import signal
import threading
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .board import Board
from .previews import Previews
from .sample import Sample
from .setup import ProjectSetup, SetupError

WEB = Path(__file__).resolve().parents[1] / "web"
ASSETS = {"/style.css": ("style.css", "text/css"), "/base.js": ("base.js", "text/javascript"),
          "/review.js": ("review.js", "text/javascript"), "/review.css": ("review.css", "text/css"),
          "/app.js": ("app.js", "text/javascript"), "/sessions.css": ("sessions.css", "text/css"),
          "/sessions.js": ("sessions.js", "text/javascript"),
          "/setup.css": ("setup.css", "text/css"), "/setup.js": ("setup.js", "text/javascript"),
          "/connect.js": ("connect.js", "text/javascript"),
          "/frames.js": ("frames.js", "text/javascript"),
          "/compare.js": ("compare.js", "text/javascript"),
          "/reports.js": ("reports.js", "text/javascript"),
          "/center.js": ("center.js", "text/javascript"),
          "/center.css": ("center.css", "text/css"),
          "/compare.css": ("compare.css", "text/css")}
ACTIONS = {"/api/start": "start", "/api/stop": "stop", "/api/open": "open"}
SESSION = r"/api/sessions/([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})"
PROJECT = SESSION.replace("/sessions/", "/projects/")
DECISION = r"/api/setup/([0-9a-f]{32})/(auto|manual|cancel)"


def unique_keys(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate JSON key.")
    return dict(pairs)


class Handler(BaseHTTPRequestHandler):
    server_version = "Dispatch"
    sys_version = ""
    timeout = 8

    def log_message(self, *args):
        pass  # Avoid writing request contents to disk.

    def send(self, code, body, kind="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; "
                         "frame-ancestors 'none'; object-src 'none'; frame-src http://127.0.0.1:*")
        self.send_header("Content-Length", str(len(body)))
        try:
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            # Navigation can cancel an in-flight poll after its work has completed.
            self.close_connection = True

    def allowed(self, write=False):
        if self.headers.get_all("Host") != [self.server.address]:
            return False
        origin = self.headers.get_all("Origin")
        if write or origin:
            return origin == ["http://" + self.server.address]
        return True

    def session_request(self, key=None, action=None, group="sessions"):
        if (self.headers.get_all("X-Dispatch") != ["1"]
                or self.headers.get_all("Sec-Fetch-Site") not in (None, ["same-origin"])):
            return self.send(403, {"error": "Use the local dashboard."})
        try:
            sessions = self.server.sessions
            expected = self.headers.get("X-Dispatch-Version") if action in ("start", "open") else None
            if group in ("insights", "radar"):
                data = self.server.center.read(key, group)
            elif group == "resources":
                data = self.server.center.resources()
            elif group == "projects":
                data = {"id": key, "result": sessions.connections.detail(key, action, expected)}
            elif group == "demo":
                sample = self.server.sample
                data = {"url": sample.start() if action == "start" else sample.close()}
            elif key:
                data = sessions.detail(key, action, expected)
            else:
                data = dict(sessions.view(), demoUrl=self.server.sample.url, setup=self.server.setup.view())
        except LookupError:
            return self.send(404, {"error": "Session unavailable. It may have been archived."})
        except ValueError:
            return self.send(409, {"error": "Result changed or unavailable. Refresh the session."})
        except OSError:
            return self.send(503, {"error": "Cannot read the session or its result. Retry shortly."})
        return self.send(200, data)

    def setup_request(self, decision, manage, payload):
        setup = self.server.setup
        try:
            fork = manage and manage[2] == "fork"
            start = False
            if fork or (decision and decision[2] != "cancel"):
                if not isinstance(payload, dict) or type(payload.get("startPreview", False)) is not bool:
                    return self.send(400, {"error": "Choose whether to start a preview."})
                start = payload.pop("startPreview", False)
            if fork:
                if set(payload) != {"name"}:
                    return self.send(400, {"error": "Supply just the worktree name and preview choice."})
                result = setup.fork(manage[1], payload["name"], self.headers.get("X-Dispatch-Version"),
                                    start_preview=start)
            elif payload != {}:
                return self.send(400, {"error": "Setup actions take an empty object."})
            elif manage:
                result = setup.disconnect(manage[1])
            elif decision:
                result = setup.decide(decision[1], decision[2], start_preview=start)
            else:
                setup.choose()
                result = setup.view()
        except SetupError as error:
            return self.send(409, {"error": str(error)})
        except (ValueError, OSError, RuntimeError):
            return self.send(409, {"error": "Check the selected folder and its permissions, then try again."})
        return self.send(200, result)

    def do_GET(self):
        if not self.allowed():
            return self.send(403, {"error": "Local requests only."})
        path = urlsplit(self.path).path
        sessions = self.server.sessions
        board = self.server.board
        if path == "/":
            path = "/worktrees" if board else "/sessions"
        if (path == "/sessions" and sessions) or (path == "/worktrees" and board):
            page = "sessions.html" if path == "/sessions" else "index.html"
            body = (WEB / page).read_bytes()
            if board and sessions:
                body = body.replace(b' data-switch hidden', b' data-switch')
            return self.send(200, body, "text/html")
        if path in ASSETS:
            name, mime = ASSETS[path]
            return self.send(200, (WEB / name).read_bytes(), mime)
        if path == "/api/sessions" and sessions:
            return self.session_request()
        if sessions and path == "/api/resources":
            return self.session_request(group="resources")
        report = re.fullmatch(PROJECT + "/(insights|radar)", path)
        if sessions and report:
            return self.session_request(report[1], group=report[2])
        project = re.fullmatch(PROJECT, path)
        if project and sessions:
            return self.session_request(project[1], group="projects")
        match = re.fullmatch(SESSION, path)
        if match and sessions:
            return self.session_request(match[1])
        if path == "/api/board" and board:
            try:
                view = self.server.board.view()
            except (OSError, ValueError):
                return self.send(503, {"error": "Workspace unavailable. Check the CLI."})
            return self.send(200, view)
        self.send(404, {"error": "Unknown route."})

    def do_POST(self):
        if (not self.allowed(True) or self.headers.get_all("X-Dispatch") != ["1"]
                or self.headers.get_all("Sec-Fetch-Site") not in (None, ["same-origin"])):
            return self.send(403, {"error": "Use the local dashboard."})
        match = re.fullmatch(SESSION + "/(start|open|stop)", self.path) if self.server.sessions else None
        project = re.fullmatch(PROJECT + "/(start|open|stop|check)", self.path) if self.server.sessions else None
        demo = re.fullmatch(r"/api/demo/(start|stop)", self.path) if self.server.sessions else None
        decision = re.fullmatch(DECISION, self.path) if self.server.sessions else None
        manage = re.fullmatch(PROJECT + "/(fork|disconnect)", self.path) if self.server.sessions else None
        setup = self.server.sessions and (decision or manage or self.path == "/api/setup/choose")
        if not (match or project or demo or setup) and (not self.server.board or self.path not in ACTIONS):
            return self.send(404, {"error": "Unknown action."})
        try:
            if ("Transfer-Encoding" in self.headers or self.headers.get_content_type() != "application/json"
                    or len(self.headers.get_all("Content-Length", [])) != 1):
                raise ValueError
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 256:
                raise ValueError
            payload = json.loads(self.rfile.read(size), object_pairs_hook=unique_keys)
            if setup:
                return self.setup_request(decision, manage, payload)
            if match or project or demo:
                if payload != {}:
                    return self.send(400, {"error": "Session actions take an empty object."})
                if project:
                    return self.session_request(project[1], project[2], "projects")
                if demo:
                    return self.session_request(action=demo[1], group="demo")
                return self.session_request(match[1], match[2])
            if (not isinstance(payload, dict) or set(payload) != {"id"}
                    or not isinstance(payload["id"], str)):
                raise ValueError
        except ValueError:
            return self.send(400, {"error": "Expected a single task ID."})
        try:
            result = self.server.board.action(ACTIONS[self.path], payload["id"])
        except ValueError as exc:
            return self.send(409, {"error": str(exc)})
        except OSError:
            return self.send(503, {"error": "Workspace unavailable. Check the CLI."})
        self.send(200, result)


class Server(ThreadingHTTPServer):
    request_queue_size = 32
    daemon_threads = False

    def __init__(self, board, port, sessions=None, project=None):
        self.board = board
        self.sessions = sessions
        if sessions:
            from .center import Center
            self.center = Center(sessions.connections)
        self.setup = ProjectSetup(sessions.connections, project) if sessions else None
        self.sample = Sample()
        super().__init__(("127.0.0.1", port), Handler)
        self.address = "127.0.0.1:" + str(self.server_port)


def serve(workspace, port, ports, demo, *, codex=False, launch=False, project=None):
    stopping = threading.Event()
    pool = Previews(ports=ports)
    board = Board(workspace, pool) if workspace else None
    sessions = None
    if codex:
        from .reviews import SessionReviews
        sessions = SessionReviews(board, pool)
    lock = workspace.lock("dashboard") if workspace else nullcontext()
    with lock, Server(board, port, sessions, project) as server:
        server.timeout = 0.15
        for signum in (signal.SIGTERM, signal.SIGINT):
            signal.signal(signum, lambda *_: stopping.set())
        try:
            if sessions:
                sessions.connections.start()
            if demo:
                for key in workspace.read()["tasks"]:
                    try:
                        board.action("start", key)
                    except ValueError:
                        continue  # Keep stale and missing tasks visible after restart.
            url = "http://" + server.address
            print(url, flush=True)
            if launch:
                import webbrowser
                threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
            while not stopping.is_set():
                server.handle_request()
        finally:
            if sessions:
                sessions.connections.close()
            server.server_close()
            server.sample.close()
            pool.close()
