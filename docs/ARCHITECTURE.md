# How Dispatch makes a review decision

One workspace describes one trusted Git repository. The CLI writes state. A foreground dashboard reads it and owns its preview processes. Either can restart without teaching the other about a particular editor or agent.

```text
developer / agent ── CLI ── Workspace ── source.snapshot ── Git + files
                                │
                      private workspace.json
                                │
browser ── loopback HTTP ── Board ── Previews ── supervisor per task
                                                     │
                                             foreground app
```

## Interfaces

| Module | Responsibility | Guarantee |
| --- | --- | --- |
| [Workspace](../dispatch_core/workspace.py) | Create tasks, record reports and run checks | A writer holds a file lock for a short read-modify-replace operation. A separate lock excludes overlapping checks on one task. |
| [source](../dispatch_core/source.py) | Create a fresh branch at a resolved commit and identify the checkout | Reads files and the Git index without refreshing the index on disk. A removed checkout cannot fall back to a parent repository. |
| [Board](../dispatch_core/board.py) | Combine the last report, current files and the live run | No commands, absolute checkout paths, logs or PIDs in the browser model. |
| [Previews](../dispatch_core/previews.py) | Allocate ports, launch, probe, reuse and stop | Only an in-memory run can receive a stop request. |
| [HTTP](../dispatch_core/server.py) | Serve fixed assets, read the board, accept three actions | Only an existing task ID crosses the write interface. |
| [Demo](../dispatch_core/demo.py) | Seed two real branches and synthetic reports | Uses the same task, check and process operations. Refuses incomplete or incompatible state. |

## Three independent signals

**Handoff** comes from the last explicit CLI report. A person or a process can set the label and say a change is ready. This is a self-reported message. The board does not inspect chat history, infer agent activity or send replies.

**Full check** comes from executing the one command selected at initialization. The latest run replaces the previous verdict, including on failure. The runner strips inherited Git overrides. While a check is in progress other tasks can report or run their checks. A leftover running record without its lock shows an interruption when the checked files still match. No agent-supplied verdict or partial run can mark a checkout green.

The snapshot includes the canonical root, Git administrative identity, branch, HEAD, HEAD tree, dirty flag and a SHA-256 fingerprint. The fingerprint covers the staged index and each tracked or visible untracked name, file content, executable bit or symlink target text. A pass requires exit zero, equal snapshots before and after the command, and a match when read. Exact restoration of an earlier checked state can make that same evidence current again. A new commit needs a new check, even if its tree is identical.

**Preview** starts from the task's registered snapshot. Initially this is the new checkout, then the input to the last completed full check. A failing check remains visible for debugging. The board can still run the app for that version. A different version hides the old URL. Run a fresh check and restart the preview. Opening rechecks the current files, the launch recipe and the live HTTP route.

## Process ownership

The OS chooses an ephemeral loopback port by default. A caller can supply a private pool using repeated `--preview-port` flags. An in-process lock prevents duplicate allocations, and the dashboard lock excludes a second server for that workspace. An identical repeated start returns the existing run.

A small session leader starts the trusted command without a shell. Its control pipe reaches EOF on stop or dashboard exit. The leader terminates only its own process group and escalates after 150 ms. The dashboard never signals a PID from disk. Initial readiness needs a direct 2xx response within 30 seconds. Redirects fail. A command that exits, times out or fails its probe releases its allocation. A restart of `serve` begins with all previews off. A restart of `demo` starts the matching examples again.

## Use the same core from another dashboard

Pin one unpacked release by SHA-256. Keep a private adapter outside this source tree. It owns the mapping from a local session to an opaque task ID and chooses workspace paths and approved commands. Invoke the pinned CLI for `init`, `task`, `check`, `status` and `report`. The output of `task` is the checkout path. The output of `status` is JSON with task metadata and check evidence.

For a separate local host, keep one `serve` process and consume its loopback interface. The browser shipped here uses that same interface.

| Operation | Request |
| --- | --- |
| Read tasks and previews | `GET /api/board` |
| Start or reuse a preview | `POST /api/start` |
| Revalidate before navigating | `POST /api/open` |
| Stop the task's own process | `POST /api/stop` |

A POST takes exactly `{"id":"search"}` with `Content-Type: application/json`, `X-Dispatch: 1` and the dashboard's exact HTTP origin. A private UI should call its own backend. The backend can use this interface on loopback. Keep the approved origin check intact. A 409 means the task or version needs attention. Refresh state before retrying.

An embedded Python host can instead import `Workspace`, `Board` and `Previews` from the pinned release. Keep a single owner and close its pool in a `finally` block.

```python
from pathlib import Path
from dispatch_core.workspace import Workspace
from dispatch_core.board import Board
from dispatch_core.previews import Previews

workspace = Workspace(Path("team-state"))
with workspace.lock("dashboard"):
    previews = Previews()  # or Previews(ports=reserved_ports)
    try:
        board = Board(workspace, previews)
        print(board.view()["project"])
        # Route validated UI actions to board.action("start", task_id).
    finally:
        previews.close()
```

Adopt one new project first. Compare read-only task projections before replacing the old launch action. Stop the previous owner before switching. Keep old check records independent until checks have run through this core. Roll back by stopping the new owner and restoring the previous route. No background migration, home-directory scan or synchronization is required.

## Limits of this model

- A trusted single-user workstation is the security boundary. Loopback and browser origin checks do not authenticate local programs. Commands and repository code run as the user. Protect the state directory and never forward its port or import untrusted state.
- A preview receives PATH, HOME, locale and temporary-directory settings when present, plus HOST and PORT. Full checks inherit the caller's environment except Git overrides. Treat both as local code execution.
- A foreground app must honor the chosen port and bind to 127.0.0.1. Another application could acquire the port after the bind test. Generic app commands cannot inherit a pre-bound socket by contract. A detached child or a forced kill of the supervisor itself is outside cleanup guarantees.
- Ignored files, external symlink contents, environment and dependency caches lie outside the source fingerprint. Use pinned dependencies. Submodules and visible nested repositories are unsupported. The first scan reads all included files. Later scans reuse digests by file metadata. Checks compare endpoints and cannot rule out a temporary edit reverted during execution.
- Local filesystem locking and atomic rename are required. The dashboard polls, so displayed status can briefly lag. Already open preview tabs are outside its control. A live wrapper can outlast its HTTP service. Opening runs another probe.

## Scope after the release candidate

| Capability | Decision |
| --- | --- |
| Configuration releases and rollback | Keep in a separate installer with ownership, backups and explicit consent. |
| Simulator leasing | Optional platform adapter after a cross-process lease contract. Keep platform tooling out of the core. |
| Dependency radar | Separate opt-in service. Network access, registry credentials and refresh schedules need their own policy. |
| Session discovery, agent hooks and cost reporting | Private adapters only. Explicit reports remain the portable integration. |
| Multi-user access, remote hosting and untrusted code | Require a different trust model with authentication and execution isolation. |
