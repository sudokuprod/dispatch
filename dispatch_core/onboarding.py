"""Explicit trust boundary for automatically checked local Git checkouts."""

import os
import re
import shlex
import sys
import uuid
from pathlib import Path

from .connections import Connections, node_setup
from .detect import detect
from .projects import check_arguments
from .reviews import local_handoffs
from .source import add_worktree
from .workspace import recipe

ACTIONS = ("inspect", "connect", "fork", "projects", "disconnect", "recheck")


def register(commands):
    for name, description in (
        ("inspect", "Suggest commands without running them"),
        ("connect", "Trust one Git checkout and run its first check"),
    ):
        cmd = commands.add_parser(name, help=description)
        cmd.add_argument("repo", type=Path)
        cmd.add_argument("--preview", help="Foreground loopback command containing {port}")
        cmd.add_argument("--check", help="Project check command (must exit)")
        cmd.add_argument("--route", default="/", help="Local path to probe and open")
        if name == "connect":
            cmd.add_argument("--yes", action="store_true", help="Trust this checkout without a prompt")
            cmd.add_argument("--no-auto", action="store_true", help="Run the first check at connection, then check only on request")
    fork = commands.add_parser("fork", help="Create and check a worktree using a connected project's commands")
    fork.add_argument("repo", type=Path)
    fork.add_argument("name")
    fork.add_argument("--path", type=Path, help="New directory (default: sibling of the repository)")
    fork.add_argument("--no-auto", action="store_true", help="Run the first check in the new worktree, then check only on request")
    commands.add_parser("projects", help="List connected checkouts")
    disconnect = commands.add_parser("disconnect", help="Forget a checkout, keeping its files and branch")
    disconnect.add_argument("repo", help="Checkout root or project ID")
    check = commands.add_parser("recheck", help="Check a connected checkout, optionally linking a Codex session")
    check.add_argument("repo", nargs="?", type=Path, default=Path("."))
    check.add_argument("--session", help="Codex thread UUID (default: CODEX_THREAD_ID)")


def _ask_command(flag, text):
    try:
        value = input(text).strip()
    except (EOFError, KeyboardInterrupt):
        raise ValueError("Cancelled. Nothing was connected.") from None
    if not value:
        raise ValueError("Cancelled. Nothing was connected.")
    argv = shlex.split(value)
    check_arguments([value, *argv])
    if not argv or not argv[0]:
        raise ValueError(f"Supply a command for {flag}.")
    if flag == "--preview" and not any("{port}" in arg for arg in argv):
        raise ValueError("Include {port} in the preview command. Nothing was connected.")
    return value


def _suggest(args):
    root = args.repo.expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Choose a project directory.")
    proposal = detect(root)
    preview, check = args.preview or proposal["preview"], args.check or proposal["check"]
    check_arguments([str(root), preview, check, args.route] + shlex.split(preview) + shlex.split(check))
    print(f"Checkout   {root}\nStack      {proposal['stack']}")
    if args.action == "connect" and (not preview or not check):
        if args.yes or not sys.stdin.isatty():
            missing = [flag for flag, value in (("--preview", preview), ("--check", check)) if not value]
            raise ValueError("Supply " + " and ".join(missing) + " or run connect in an interactive terminal.")
        print("Enter the missing commands for this checkout. Leave a line blank to cancel.")
        print("Commands run directly. Put shell pipelines in a project script.")
        if not preview:
            print("Run a foreground server on 127.0.0.1 with {port} for the assigned port.")
            print("Example for a public/ folder: python3 -m http.server {port} --bind 127.0.0.1 --directory public")
            args.preview = preview = _ask_command("--preview", "Preview command > ")
        if not check:
            print("Use a check that exits with zero on success, for example python3 -m unittest discover.")
            args.check = check = _ask_command("--check", "Check command > ")
        print("Review the commands before connecting.")
    print(f"Preview    {preview or 'Supply --preview'}\nRoute      {args.route}\nCheck      {check or 'Supply --check'}")
    for note in proposal["notes"]:
        if ((args.check and ("--check" in note or "Smoke check" in note))
                or (args.preview and "--preview" in note)):
            continue
        print(note)
    if args.action == "inspect":
        return None
    commands = recipe(preview, check, args.route)
    auto = not args.no_auto
    print("Allow this checkout to run local code with your account, including future edits.")
    print("Run the first check on connection when dependencies are ready.")
    print("Then check after a connected agent finishes." if auto else "Then check only on request.")
    if not args.yes:
        if not sys.stdin.isatty():
            raise ValueError("Review the commands first, then use --yes for non-interactive setup.")
        try:
            if input("Trust this project? [y/N] ").strip().lower() not in ("y", "yes"):
                raise ValueError("Cancelled. Nothing was connected.")
        except (EOFError, KeyboardInterrupt):
            raise ValueError("No confirmation. Nothing was connected.") from None
    stack = proposal["stack"]
    if args.preview and stack == "Static HTML":
        stack = "Static HTML (custom preview)"
    return root, commands, stack, proposal["smoke"] and not args.check, auto


def fork_checkout(projects, project, name, *, path=None, manual=False, expected=None):
    root = Path(project["root"])
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}", name):
        raise ValueError("Use a short worktree name with letters, digits, hyphens or underscores.")
    path = (path or root.with_name(root.name + "-" + name)).expanduser().absolute()
    if path.is_symlink() or root in path.resolve().parents:
        raise ValueError("Choose a new directory outside the original checkout.")
    add_worktree(root, path, "dispatch/" + name, expected=expected)
    return projects.connect(path, project["commands"], project["stack"],
                            project["smoke"], project["auto"] and not manual)


def run(args):
    if args.state:
        raise ValueError("Connected projects use DISPATCH_RESULTS_DIR. Omit --state.")
    if args.action == "inspect":
        _suggest(args)
        return 0
    service = Connections(local_handoffs(None).directory, None, None)
    projects = service.registry
    owner = None
    if args.action == "projects":
        for row in projects.list():
            mode = "auto" if row["auto"] else "manual"
            print(f"{row['id']}  {mode}  {row['stack']}  {row['root']}")
        return 0
    if args.action == "disconnect":
        path = str(Path(args.repo).expanduser().resolve())
        target = next((p for p in projects.list() if p["id"] == args.repo or p["root"] == path), None)
        if not target:
            raise ValueError("Unknown project. Run projects to see connected checkouts.")
        projects.remove(target["id"])
        print("Disconnected. Git files and branches are unchanged.")
        return 0
    if args.action == "connect":
        project = projects.connect(*_suggest(args))
    else:
        root = args.repo.expanduser().resolve(strict=True)
        project = projects.match(str(root))
        if not project or project["root"] != str(root):
            raise ValueError("Connect this exact checkout first.")
        if args.action == "fork":
            project = fork_checkout(projects, project, args.name, path=args.path, manual=args.no_auto)
            print(f"Created {project['root']} from HEAD. Open the new agent in this directory.")
        else:
            owner = args.session or os.environ.get("CODEX_THREAD_ID") or None
            if owner:
                try:
                    owner = str(uuid.UUID(owner))
                except ValueError:
                    raise ValueError("Supply a valid Codex session UUID.") from None
    if args.action in ("connect", "fork"):
        setup = node_setup(project)
        if setup:
            print("Connected. No check has run yet.")
            print(setup)
            print("When ready, choose Run check or run python3 dispatch.py recheck " + shlex.quote(project["root"]))
            return 2
    verdict = service.check(project, owner)
    label = "Smoke check" if project["smoke"] else "Project check"
    print(f"{label}: {verdict}. Open Projects in Dispatch or run python3 dispatch.py.")
    if verdict != "pass":
        problem = service.results.problem(project["id"])
        if problem:
            print(problem["title"], problem["action"])
        else:
            print("Run the check again after your files stop changing.")
    return int(verdict != "pass")
