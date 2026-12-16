#!/usr/bin/env python3
"""Command-line entry point. Run directly from an unpacked release."""

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from dispatch_core import VERSION
from dispatch_core import onboarding, agent_cli
from dispatch_core.demo import prepare, validate
from dispatch_core.server import serve
from dispatch_core.workspace import Workspace, recipe


def port(text):
    number = int(text)
    if not 0 <= number <= 65535:
        raise argparse.ArgumentTypeError("Use a TCP port from 0 to 65535.")
    return number


def parser():
    cli = argparse.ArgumentParser(description="Open your local and cloud agent sessions, or review Git worktrees.")
    cli.add_argument("--version", action="version", version="Dispatch " + VERSION)
    cli.add_argument("--state", type=Path, help="Workspace location (before the subcommand)")
    cli.add_argument("--no-open", action="store_true", help="Print the local URL without opening a browser")
    cli.add_argument("--port", type=port, default=0, help="Local Codex dashboard port")
    cli.add_argument("--project", type=Path, help="Open the dashboard and review this Git folder before connecting")
    commands = cli.add_subparsers(dest="action")
    onboarding.register(commands)
    agent_cli.register(commands)
    radar = commands.add_parser("radar", help="Inspect a connected project or import local npm reports")
    radar.add_argument("repo", help="Connected folder or @project-id")
    radar.add_argument("--outdated", type=Path, help="Local npm outdated JSON file")
    radar.add_argument("--audit", type=Path, help="Local npm audit JSON file beside its matching lockfile")
    stage = commands.add_parser("stage", help="Record a progress update for this Codex session")
    stage.add_argument("text", help="Short progress update, visible on the local dashboard")
    result = commands.add_parser("result", help="Check and register the current worktree for session review")
    result.add_argument("--preview", required=True, help="Foreground command containing {port}")
    checks = result.add_mutually_exclusive_group(required=True)
    checks.add_argument("--check", help="Full check command, run now")
    checks.add_argument("--step", action="append", nargs=2, metavar=("NAME", "COMMAND"),
                        help="Named part of the full check, run in order (repeatable)")
    result.add_argument("--route", default="/", help="Local path to probe and open")
    result.add_argument("--summary", required=True, help="What changed")
    result.add_argument("--verify", default="", help="What to try in the preview")
    for sub in (stage, result):
        sub.add_argument("--session", help="Codex thread UUID (default: CODEX_THREAD_ID)")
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
    report.add_argument("--session", help="Link this task to a Codex thread UUID")
    report.add_argument("--status", required=True, choices=["working", "waiting", "ready"])
    report.add_argument("--note", required=True)
    commands.add_parser("status", help="Print tasks and check evidence as JSON")
    return cli


def main():
    args = parser().parse_args()
    if args.project and (args.action or args.state):
        raise ValueError("Use --project with the dashboard only.")
    if args.action == "radar":
        from dispatch_core.center import radar_command
        if args.state:
            raise ValueError("Radar uses connected projects. Omit --state.")
        print(json.dumps(radar_command(args), indent=2))
        return 0
    if args.action == "agent":
        return agent_cli.run(args)
    if args.action in onboarding.ACTIONS:
        return onboarding.run(args)
    if args.action in ("stage", "result"):
        from dispatch_core.reviews import local_handoffs
        if args.state:
            raise ValueError("Session handoffs use DISPATCH_RESULTS_DIR. Omit --state.")
        key = args.session or os.environ.get("CODEX_THREAD_ID")
        if not key:
            raise ValueError("Run inside a Codex session or pass --session with the thread UUID.")
        handoffs = local_handoffs(None)
        if args.action == "stage":
            handoffs.stage(key, args.text)
            print("Stage recorded.")
            return 0
        steps = None
        if args.step:
            steps = [(name, recipe(args.preview, command, args.route)["check"])
                     for name, command in args.step]
        commands = recipe(args.preview, args.check or args.step[0][1], args.route)
        verdict = handoffs.publish(key, Path.cwd().resolve(), commands, args.summary, args.verify, steps=steps)
        print(f"Session result recorded. Full check: {verdict}.")
        if verdict == "fail":
            problem = handoffs.problem(key)
            if problem:
                print(problem["title"], problem["action"])
        return int(verdict != "pass")
    if args.action is None:
        if args.state:
            raise ValueError("Use serve to open a workspace.")
        serve(None, args.port, None, False, codex=True, launch=not args.no_open, project=args.project)
        return 0
    if (args.action == "serve" and not args.no_codex and not args.state
            and not Path(".dispatch-state").exists()):
        serve(None, args.port, args.preview_port, False, codex=True)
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
        session = args.session
        if not session and args.agent.lower() == "codex":
            session = os.environ.get("CODEX_THREAD_ID")
        ws.report(args.id, args.status, args.note, args.agent, session)
        print(f"Handoff recorded for {args.id}.")
    return 0


if __name__ == "__main__":
    os.umask(0o077)
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        print(f"Dispatch: {error}", file=sys.stderr)
        sys.exit(2)
