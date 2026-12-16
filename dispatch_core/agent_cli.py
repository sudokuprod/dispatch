"""Connect local hooks, a foreground CLI, a JSONL producer or a trusted Git branch."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

from .agent_hooks import hook_text, parse_hook
from .agents import Agents, NAMES, observed
from .reviews import local_handoffs

_LIMIT = 1024 * 1024
_NATIVE = ("claude", "deepseek")


def register(commands):
    cli = commands.add_parser("agent", help="Connect other agents to trusted project checkouts")
    sub = cli.add_subparsers(dest="operation", required=True)
    add = sub.add_parser("add", help="Enable an event source in a connected checkout")
    add.add_argument("provider", choices=tuple(NAMES))
    add.add_argument("folder", type=Path)
    add.add_argument("--name", help="Short display name")
    add.add_argument("--remote", default="origin")
    add.add_argument("--branch", help="Specific remote branch, for cloud only")
    add.add_argument("--trust-branch", action="store_true",
                     help="Permit future fast-forwards and execution of code delivered by this branch")
    sub.add_parser("list", help="List source IDs, project names and availability")
    sub.add_parser("remove", help="Stop observing a source and forget its events").add_argument("id")
    config = sub.add_parser("config", help="Print hook settings without changing the client")
    config.add_argument("provider", choices=_NATIVE)
    config.add_argument("--project", dest="project_hooks", action="store_true", help="Print project TOML for Codewhale")
    hook = sub.add_parser("hook", help="Receive a single native hook on stdin")
    hook.add_argument("provider", choices=_NATIVE)
    stream = sub.add_parser("stream", help="Read JSON lines from a custom adapter on stdin")
    stream.add_argument("folder", type=Path)
    stream.add_argument("--cloud", action="store_true", help="Attach telemetry to a trusted cloud branch")
    native = sub.add_parser("launch", help="Launch Claude Code for one session with temporary settings")
    native.add_argument("provider", choices=("claude",))
    native.add_argument("folder", type=Path)
    launch = sub.add_parser("run", help="Observe a foreground CLI until it exits")
    launch.add_argument("--name", help="Set the source name on first launch")
    launch.add_argument("folder", type=Path)
    launch.add_argument("argv", nargs=argparse.REMAINDER)


def _config(provider, project=False):
    script = Path(__file__).resolve().parents[1] / "dispatch.py"
    argv = [sys.executable, "-EsBS", str(script)]
    return hook_text(provider, [*argv, "agent", "hook", provider], project=project)


def _hook(agents, provider):
    # A monitoring failure must never block the client's work or emit its input.
    try:
        raw = sys.stdin.buffer.read(_LIMIT + 1)
        if not raw or len(raw) > _LIMIT:
            return
        data = json.loads(raw)
        event = parse_hook(provider, data) if isinstance(data, dict) else None
        if event:
            matched = agents.find(provider, event["cwd"])
            if matched:
                agents.record(*matched, event)
    except (ValueError, KeyError, TypeError, OSError, RecursionError, OverflowError):
        return


def _stream(agents, source, project):
    while True:
        line = sys.stdin.buffer.readline(_LIMIT + 1)
        if not line:
            return
        if len(line) > _LIMIT:
            raise ValueError("Adapter event too large.")
        try:
            event = json.loads(line)
            if not isinstance(event, dict):
                raise ValueError()
            event["cwd"] = project["root"]
            if source["kind"] == "cloud":
                event["session"] = "branch"
            agents.record(source, project, event)
        except (ValueError, TypeError, RecursionError, OverflowError, UnicodeError):
            raise ValueError("Invalid adapter event or unavailable project.") from None


def _environment(root):
    env = dict(os.environ, PWD=str(root))
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                 "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES"):
        env.pop(name, None)
    return env


def _run(agents, source, project, argv):
    if not argv:
        raise ValueError("Pass a foreground agent after --.")
    key = uuid.uuid4().hex
    root = Path(project["root"])

    def report(kind, **fields):
        agents.record(source, project, dict(session=key, type=kind, **fields))

    before, _ = observed(root, None)
    report("start")
    code = 1
    try:
        # Keep the caller's TTY and authentication in the client. Never record
        # arguments, stdin or stdout, and never reconstruct a shell command.
        with subprocess.Popen(argv, cwd=root, env=_environment(root)) as child:
            while True:
                try:
                    code = child.wait(timeout=1)
                    break
                except subprocess.TimeoutExpired:
                    try:
                        before, paths = observed(root, before)
                        for path in paths[:24]:
                            report("edit", path=path)
                    except (OSError, ValueError):
                        pass
                except KeyboardInterrupt:
                    child.terminate()
                    try:
                        child.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        child.kill()
                    code = 130
                    break
    finally:
        report("finish" if code == 0 else "error")
    return code if code >= 0 else 128 - code


def _trust(project, args):
    from .branch_agent import pin
    if not args.branch:
        raise ValueError("Cloud agents require --branch and a dedicated local branch.")
    branch = pin(Path(project["root"]), args.remote, args.branch)
    if not args.trust_branch:
        if not sys.stdin.isatty():
            raise ValueError("Review the remote first. Non-interactive cloud setup needs --trust-branch.")
        print(f"Follow {args.remote}/{args.branch} in {project['root']} ({branch['local']}).")
        print("Future commits can replace files and execute code with your account, including tests and previews.")
        if input("Type the remote branch name to trust its future contents: ").strip() != args.branch:
            raise ValueError("Cloud connection cancelled.")
    return branch


def run(args):
    if args.state:
        raise ValueError("Agent connections use DISPATCH_RESULTS_DIR. Omit --state.")
    operation = args.operation
    if operation == "config":
        print(_config(args.provider, args.project_hooks))
        return 0
    agents = Agents(local_handoffs(None).directory)
    if operation == "hook":
        _hook(agents, args.provider)
        return 0
    if operation == "list":
        view = dict(state="missing", source="codex", sessions=[])
        data = agents.get()
        agents.extend(view, {}, data=data)
        for key, row in zip(data["sources"], view["agents"]["sources"]):
            print(key, row["name"], row["project"], row["issue"] or "Enabled", sep="\t")
        return 0
    if operation == "remove":
        agents.remove(args.id)
        print("Source removed. Remove any corresponding hook from your client settings.")
        return 0

    if str(args.folder).startswith("@"):
        identifier = str(args.folder)[1:]
        folder = next((p["root"] for p in agents.projects.list() if p["id"] == identifier), "")
        if not folder:
            raise ValueError("This project is no longer connected. Refresh Agent sources.")
    else:
        folder = str(args.folder.expanduser().resolve(strict=True))
    project = agents.projects.match(folder)
    if not project or project["root"] != folder:
        raise ValueError("Connect this exact Git checkout with dispatch.py connect first.")
    if operation == "launch":
        binary = shutil.which("claude")
        if not binary or not os.path.isabs(binary):
            raise ValueError("Install Claude Code separately and make it available on PATH.")
        if not agents.find("claude", folder):
            agents.bind(project, "claude")
        print("Starting Claude Code with Dispatch hooks for this launch only.", file=sys.stderr)
        os.chdir(folder)
        os.execve(binary, [binary, "--settings", _config("claude")], _environment(folder))
    if operation == "stream":
        matched = agents.find("cloud" if args.cloud else "custom", folder)
        if not matched:
            raise ValueError("Enable this adapter with agent add cloud or agent add custom first.")
        _stream(agents, *matched)
        return 0
    if operation == "run":
        if not args.argv:
            raise ValueError("Pass a foreground agent after --.")
        existing = agents.find("local", folder)
        src = existing[0] if existing and not args.name else agents.bind(project, "local", args.name)
        return _run(agents, src, project, args.argv)

    if args.provider != "cloud" and (args.trust_branch or args.branch or args.remote != "origin"):
        raise ValueError("Branch options are for cloud agents only.")
    branch = _trust(project, args) if args.provider == "cloud" else None
    src = agents.bind(project, args.provider, args.name, branch=branch)
    print(f"Enabled {src['name']} for {Path(folder).name}. Source ID {src['id']}.", file=sys.stderr)
    if project["auto"]:
        print("Dispatch will run the approved check and start a local preview on success.", file=sys.stderr)
    else:
        print("Automatic checks are off for this project. Reconnect it to enable them.", file=sys.stderr)
    if args.provider in _NATIVE:
        print("Merge the following into your client settings and restart the client.", file=sys.stderr)
        print(_config(args.provider))
    return 0
