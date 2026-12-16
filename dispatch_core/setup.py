"""A local folder selection is a proposal. Only the server can build a recipe."""

from __future__ import annotations

import secrets
import threading
import time
from pathlib import Path

from . import picker
from .codex import _text
from .detect import detect
from .onboarding import fork_checkout
from .projects import _checkout, check_arguments
from .source import git
from .workspace import recipe


class SetupError(ValueError):
    """Fixed, browser-safe instructions."""


class ManualSetup(SetupError):
    """A valid checkout needs a command supplied through the local terminal."""


def _markers(root):
    # Replacing a manifest, lock file or check script requires a fresh review.
    result = []
    for name in ("package.json", "pnpm-lock.yaml", "package-lock.json", "npm-shrinkwrap.json",
                 "yarn.lock", "check.py", "index.html", "public"):
        try:
            s = (root / name).lstat()
            result.append((name, s.st_dev, s.st_ino, s.st_ctime_ns, s.st_size))
        except FileNotFoundError:
            pass
    return result


def _inspect(folder):
    root = Path(folder).expanduser().resolve(strict=True)
    if not root.is_dir() or (root / ".git").is_symlink() or not (root / ".git").exists():
        raise SetupError("Choose the top folder of a Git project with at least one commit.")
    try:
        top, admin, rev, branch = git(root, "rev-parse", "--show-toplevel", "--absolute-git-dir",
                                      "HEAD", "--abbrev-ref", "HEAD").splitlines()
        if Path(top).resolve(strict=True) != root:
            raise ValueError
        identity = _checkout(root, Path(admin))
    except (OSError, ValueError):
        raise SetupError("Check that Git is installed and this checkout has a commit and belongs to you.") from None
    marks = _markers(root)
    suggested = detect(root)
    if not suggested["preview"] or not suggested["check"]:
        raise ManualSetup("This project needs custom commands. Run connect in a terminal to supply them.")
    commands = recipe(suggested["preview"], suggested["check"], suggested["route"])
    check_arguments(commands["preview"] + commands["check"])
    stack, smoke = suggested["stack"], suggested["smoke"]
    if stack == "Static HTML":
        site = commands["preview"][commands["preview"].index("--site") + 1]
        preview = "Serve " + ("public/" if site == "public" else "site files") + " on 127.0.0.1"
        check = "Read index.html" if smoke else "python3 -B check.py"
    else:
        preview, check = suggested["preview"], suggested["check"]
    public = dict(name=_text(root.name) or "Selected checkout", stack=stack, smoke=smoke,
                  branch=_text(branch, 255), rev=rev, check=check, preview=preview)
    return root, identity, marks, commands, public


class ProjectSetup:
    def __init__(self, service, folder=None):
        self.service = service
        self.lock = threading.Lock()
        self.picker = picker.availability()
        self.busy = False
        self.notice = ""
        self.manual = None
        self.pending = None
        if folder is not None:
            self.propose(folder)

    def _registration(self, root):
        row = self.service.registry.match(root)
        return row["connected"] if row and row["root"] == root else None

    def propose(self, folder):
        try:
            inspected = _inspect(folder)
        except ManualSetup as exc:
            # Keep the path private. No approval ticket exists for a custom recipe.
            root = str(Path(folder).expanduser().resolve(strict=True))
            with self.lock:
                self.manual = (root, self._registration(root))
                self.notice = str(exc)
                self.pending = None
            return
        with self.lock:
            self.manual = None
            self.pending = (secrets.token_hex(16), time.monotonic() + 300, inspected)
            self.notice = ""

    def view(self):
        with self.lock:
            if self.pending and time.monotonic() > self.pending[1]:
                self.pending = None
                self.notice = "The confirmation expired. Choose the folder again."
            if self.manual:
                root, before = self.manual
                current = self._registration(root)
                if current is not None and current != before:
                    self.manual = None
                    self.notice = ""
            proposal = None
            if self.pending:
                proposal = dict(self.pending[2][-1], ticket=self.pending[0])
            return dict(picker=self.picker, choosing=self.busy, proposal=proposal, notice=self.notice,
                        needsCommands=self.manual is not None)

    def choose(self):
        with self.lock:
            if not self.picker:
                raise SetupError("No system folder picker. Use the terminal option.")
            if self.busy or self.pending:
                raise SetupError("Finish the current folder selection first.")
            self.busy, self.notice, self.manual = True, "", None

        def work():
            error = ""
            try:
                folder = picker.choose()
                if folder is not None:
                    self.propose(folder)
            except SetupError as exc:
                error = str(exc)
            except (OSError, ValueError, RuntimeError):
                error = "Could not open that folder. Try again or use the terminal option."
            finally:
                with self.lock:
                    self.busy = False
                    if error:
                        self.notice = error

        threading.Thread(target=work, daemon=True, name="dispatch-picker").start()

    def decide(self, ticket, action, *, start_preview=False):
        with self.lock:
            if (not self.pending or not secrets.compare_digest(ticket, self.pending[0])
                    or time.monotonic() > self.pending[1]):
                raise SetupError("This selection has expired. Choose the folder again.")
            inspected = self.pending[2]
            self.pending = None
        if action == "cancel":
            return {}
        if action not in ("manual", "auto"):
            raise SetupError("Choose a check mode.")
        root, checkout, _, commands, info = inspected
        if _inspect(root) != inspected:
            raise SetupError("The project changed. Select the folder again and review its commands.")
        project = self.service.registry.connect(root, commands, info["stack"], info["smoke"], action == "auto",
                                                expected_checkout=checkout, expected_head=info["rev"])
        self.service.begin(project, start_preview=start_preview)
        return {"id": project["id"]}

    def fork(self, key, name, token, *, start_preview=False):
        if not isinstance(name, str) or not token:
            raise SetupError("Review the current checkout first.")
        project = next((p for p in self.service.registry.list() if p["id"] == key), None)
        if not project or self.service.registry.match(project["root"]) != project:
            raise SetupError("Reconnect this checkout before adding a worktree.")
        result = self.service.detail(key)
        if (not result or token != result["token"] or result["queued"]
                or result["check"]["state"] not in ("pass", "fail")):
            raise SetupError("The project is changing. Review its latest check before continuing.")
        try:
            added = fork_checkout(self.service.registry, project, name, expected=result["rev"])
        except (ValueError, OSError):
            raise SetupError("Could not add that worktree. Check the branch and sibling folder are free.") from None
        self.service.begin(added, start_preview=start_preview)
        return {"id": added["id"]}

    def disconnect(self, key):
        self.service.registry.remove(key)
        self.service.results.pool.stop("project:" + key)
        return {}
