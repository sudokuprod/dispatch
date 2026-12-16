"""One disposable, synthetic dashboard per interactive dashboard."""

import tempfile
import threading
from contextlib import ExitStack
from pathlib import Path

from .board import Board
from .demo import prepare
from .previews import Previews
from .workspace import Workspace


class Sample:
    def __init__(self):
        self.lock = threading.Lock()
        self.resources = ExitStack()
        self.url = None

    def start(self):
        from .server import Server
        with self.lock:
            if self.url:
                return self.url
            with ExitStack() as stack:
                path = stack.enter_context(tempfile.TemporaryDirectory(prefix="dispatch-demo-"))
                workspace = Workspace(Path(path).resolve() / "workspace")
                prepare(workspace)
                pool = Previews()
                stack.callback(pool.close)
                board = Board(workspace, pool)
                server = stack.enter_context(Server(board, 0))
                for key in workspace.read()["tasks"]:
                    board.action("start", key)
                worker = threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True)
                worker.start()
                stack.callback(worker.join)
                stack.callback(server.shutdown)
                self.resources = stack.pop_all()
                self.url = "http://" + server.address
                return self.url

    def close(self):
        with self.lock:
            self.url = None
            self.resources.close()
