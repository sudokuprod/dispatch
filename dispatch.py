#!/usr/bin/env python3
"""Command-line entry point. Run directly from an unpacked release."""

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from dispatch_core import VERSION
from dispatch_core.demo import prepare, validate
from dispatch_core.server import serve
from dispatch_core.workspace import Workspace, recipe


def port(text):
    number = int(text)
    if not 0 <= number <= 65535:
        raise argparse.ArgumentTypeError("Use a TCP port from 0 to 65535.")
    return number


def parser():
    cli = argparse.ArgumentParser(description="Open your local Codex sessions, or review Git worktrees.")
    cli.add_argument("--version", action="version", version="Dispatch " + VERSION)
    cli.add_argument("--state", type=Path, help="Workspace location (before the subcommand)")
    cli.add_argument("--no-open", action="store_true", help="Print the local URL without opening a browser")
    cli.add_argument("--port", type=port, default=0, help="Local Codex dashboard port")
    commands = cli.add_subparsers(dest="action")
    for name, summary in (("demo", "Run two synthetic tasks with real previews"),
                          ("serve", "Show Codex and any initialized worktrees without opening a browser")):
        server = commands.add_parser(name, help=summary)
        server.add_argument("--port", type=port, default=0, help="Dashboard port (default: automatic)")
        server.add_argument("--preview-port", type=port, action="append",
                            help="Constrain previews to reserved ports (repeat for parallel tasks)")
        if name == "serve":
            server.add_argument("--no-codex", action="store_true", help="Only show the initialized workspace")
    init = commands.add_parser("init", help="Connect a trusted local Git repository")
    init.add_argument("repo", type=Path)
    init.add_argument("--preview", required=True, help="Foreground command containing {port}")
    init.add_argument("--route", default="/", help="Local path to probe and open")
    init.add_argument("--check", required=True, help="Full check command, run in each task tree")
    new = commands.add_parser("task", help="Create a branch and worktree from HEAD")
    new.add_argument("id")
    new.add_argument("--title", required=True)
    check = commands.add_parser("check", help="Run the full check and record the exact version")
    check.add_argument("id")
    report = commands.add_parser("report", help="Post an explicit agent handoff")
    report.add_argument("id")
    report.add_argument("--agent", required=True, help="Self-reported source")
    report.add_argument("--status", required=True, choices=["working", "waiting", "ready"])
    report.add_argument("--note", required=True)
    commands.add_parser("status", help="Print tasks and check evidence as JSON")
    return cli


def main():
    args = parser().parse_args()
    if args.action is None:
        if args.state:
            raise ValueError("Use serve to open a workspace.")
        serve(None, args.port, None, False, codex=True, launch=not args.no_open)
        return 0
    if (args.action == "serve" and not args.no_codex and not args.state
            and not Path(".dispatch-state").exists()):
        serve(None, args.port, None, False, codex=True)
        return 0
    if not shutil.which("git"):
        raise ValueError("Git is required on PATH.")
    demo = args.action == "demo"
    ws = Workspace(args.state or Path(".dispatch-demo" if demo else ".dispatch-state"))
    if demo:
        prepare(ws)
    elif args.action == "init":
        ws.create(args.repo, recipe(args.preview, args.check, args.route))
        print(f"Connected {args.repo.name}. Create a task with the task subcommand.")
        return 0
    data = ws.read()
    if data["demo"]:
        validate(ws, data)
    if args.action in ("serve", "demo"):
        connect = args.action == "serve" and not args.no_codex and not data["demo"]
        serve(ws, args.port, args.preview_port, demo, codex=connect)
    elif args.action == "status":
        print(json.dumps({"project": Path(data["repo"]).name, "demo": data["demo"],
                          "tasks": [ws.describe(data, key) for key in data["tasks"]]}, indent=2))
    elif args.action == "check":
        result = ws.check(args.id)
        print(f"Full check for {args.id}: {result}")
        return int(result != "pass")
    elif data["demo"]:
        raise ValueError("Demo tasks have synthetic sources. Use init for real handoffs.")
    elif args.action == "task":
        print(ws.add(args.id, args.title))
    elif args.action == "report":
        ws.report(args.id, args.status, args.note, args.agent)
        print(f"Handoff recorded for {args.id}.")
    return 0


if __name__ == "__main__":
    os.umask(0o077)
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        print(f"Dispatch: {error}", file=sys.stderr)
        sys.exit(2)
