# How Dispatch makes a review decision

The foreground dashboard can manage multiple connected Git checkouts with or without Codex. The optional task board uses a separate workspace. One workspace describes one Git repository. Explicit session registrations can point to separate existing Git worktrees. Both share the server’s preview pool. The default launcher ignores workspace files.

```text
developer / agent ── CLI ── Workspace ── source.snapshot ── Git + files
                                │
                      private workspace.json
                                │
browser ── loopback HTTP ── Board ── Previews ── supervisor ── app
                    │
                    ├── ProjectSetup ── picker + detect ── Connections
                    └── SessionReviews ── CodexSessions + Timeline
                              │
                              ├── Handoffs ── source.snapshot + Previews
                              ├── Connections ── Projects + Handoffs + Previews
                              └── Companion (opt-in, read only)
```

## Interfaces

| Module | Responsibility | Guarantee |
| --- | --- | --- |
| [Workspace](../dispatch_core/workspace.py) | Create tasks, record reports and run checks | A writer holds a file lock for a short read-modify-replace operation. A separate lock excludes overlapping checks on one task. |
| [source](../dispatch_core/source.py) | Create a fresh branch at a resolved commit and identify the checkout | Reads files and the Git index without refreshing the index on disk. A removed checkout cannot fall back to a parent repository. |
| [Board](../dispatch_core/board.py) | Combine the last report, current files and the live run | No commands, absolute checkout paths, logs or PIDs in the browser model. |
| [Previews](../dispatch_core/previews.py) | Allocate ports, launch, probe, reuse and stop | Only an in-memory run can receive a stop request. |
| [HTTP](../dispatch_core/server.py) | Serve fixed assets, read the board, route actions for projects, tasks and sessions | The browser can select a connected project, existing task or visible session and a fixed action. |
| [Demo](../dispatch_core/demo.py) | Seed two real branches and synthetic reports | Uses the same task, check and process operations. Refuses incomplete or incompatible state. |
| [CodexSessions](../dispatch_core/codex.py) | Project local user threads and count active direct helpers | Read-only SQLite connection. Never registers commands, reports or workspace paths. |
| [ActivityReader](../dispatch_core/activity.py) | Infer turn activity from bounded event tails | Only fixed state labels, timestamps and file identity enter the cache. |
| [SessionReviews](../dispatch_core/reviews.py) | Resolve one visible thread to its result and stages | A project name or a shared folder cannot select a task. |
| [Handoffs](../dispatch_core/handoffs.py) | Register an existing worktree and run a full check | The CLI or a confirmed server proposal supplies a recipe. A preview stays tied to the files and recipe. |
| [Companion](../dispatch_core/companion.py) | Read compatible local handoffs and check records | Never execute imported commands or manage another process. |
| [Detector](../dispatch_core/detect.py) | Suggest static and Node commands from local files | No package execution during inspection. |
| [ProjectSetup](../dispatch_core/setup.py) | Hold a proposal in memory | Only the OS picker or CLI chooses the path. Review a new proposal after an identity or recipe change. |
| [Diagnostics](../dispatch_core/diagnostics.py) | Classify a check failure from a bounded stream | Only fixed categories and numeric details survive. |
| [Projects](../dispatch_core/projects.py) | Store operator-approved recipes and checkout identities | Refuse replaced folders, indirect paths and unknown worktrees. |
| [Connections](../dispatch_core/connections.py) | Schedule trusted checks and attribute results | Deduplicate completions under the result writer lock. |
| [Sample](../dispatch_core/sample.py) | Own one disposable board with synthetic worktrees | A separate loopback listener without a session reader or project registry. |

## Connected checkouts

The CLI accepts `inspect` for suggestions and `connect` for approval (interactive or `--yes`). The browser can request the [system picker](../dispatch_core/picker.py) through `POST /api/setup/choose` with `{}`. Starting with `--project` selects a directory without a picker. The server reads local metadata, builds a recipe and returns a five-minute, single-use proposal in `GET /api/sessions`. Approval uses `POST /api/setup/{ticket}/{manual|auto}` with an optional boolean `startPreview` in the JSON object. Cancellation sends `{}` to the ticket’s `cancel` endpoint. The server rechecks the proposal, checkout identity and HEAD before registration. Only the CLI can supply custom commands. Both modes queue the first check once prerequisites are available. For standard Node recipes a read-only preflight checks the package manager and local framework launcher. A connected checkout awaiting preparation has no test verdict. The initial preview request lives in memory and expires on restart or replacement. The server holds the first preview request only for that registration. On success it verifies the source again under the check writer lock and confirms trust under the preview lock. Leaving the page has no effect on that request. Later checks do not restart a stopped preview.

`POST /api/projects/{uuid}/fork` requires the observed version and a short name. It accepts the same optional preview choice, for example `{"name":"search","startPreview":true}`. The server chooses a sibling path and branch, pins the checked commit and reuses the trusted recipe. `disconnect` accepts `{}`, stops the preview and removes the registration. Git files are left in place. Browser requests cannot specify a folder path or an executable command. All writes require the exact dashboard origin, a local Host, JSON and the Dispatch header.

Built-in static commands resolve to the running installation’s helper when read. A changed helper location invalidates old preview tokens. Explicit overrides are marked separately. A legacy override identical to the generated command is indistinguishable from that command.

Private state holds one registry and a separate last result per checkout. A stable project UUID indexes the card. Git directory identity and the checkout folder identity both have to match. A path inside a symlink or an unregistered nested checkout cannot acquire its parent's approval.

While the dashboard is running, the monitor scans every two seconds. It skips discovery without any automatic project. It groups visible agent sessions by their connected checkout. Active helpers, working or waiting turns, ties and conflicting recent activity defer an automatic check. A candidate needs a timezone-aware `task_complete` in the final 1 MiB of a log after connection. An ambiguous or missing completion requires a manual check. The newest accepted completion time is retained across retries and restarts. A check observes the checkout when it runs. It cannot reconstruct files at the historical instant of a turn. Use a separate worktree for each concurrent agent.

A worker runs the approved command with a 15-minute timeout. Its process group is cancelled on dashboard shutdown. File changes during a run make the evidence stale. Cards show the configured check level, time, branch, revision and preview. `GET /api/projects/{uuid}` returns the selected result. Its preview and check POST actions, `start`, `open`, `stop` and `check`, take an empty object and use the same local request checks as sessions. The UI passes the observed version on launch and open. The project owns its preview even after the linked thread is archived. Disconnecting, losing the checkout or stopping Dispatch releases that preview. A CLI recheck can also record a thread UUID. The browser shows it on the session only if its indexed checkout matches.

The two empty-object POST actions `/api/demo/start` and `/api/demo/stop` manage a temporary demo. Shutdown closes the child listener and preview pool before removing its private temporary directory. The explicit `demo` subcommand instead retains state across restarts.

### Local development center

[Center](../dispatch_core/center.py) reads reports for connected checkout IDs through the existing guarded HTTP handler. The client joins sessions by a resolved checkout identity. Two folders with the same basename can share initials but never share a project filter. The reports delegate actions to the existing card controllers, preserving approval checks and the fresh source fingerprint requirement.

- [Insights](INSIGHTS.md) reads local Git metadata and completed runs. The one-second snapshot cache rechecks history before reuse. A completed check invalidates the previous view. Project history spans owners within one approval. The session feed uses a separate owner-specific chain.
- [Radar](RADAR.md) inspects bounded root manifests and lockfiles on demand. Only the CLI can import matching offline reports. Changes to the manifest or lockfile invalidate imported evidence.
- Resources combines the preview pool state with local tool versions. It does not enumerate unrelated processes or test unrelated ports.

### Live views and failure evidence

The [frame renderer](../web/frames.js) accepts ready HTTP previews on the reported 127.0.0.1 port, distinct from the dashboard port. Connected cards, explicit tasks and managed session results share it. The preview loads directly, without a proxy. Scripts and the app’s origin are enabled for modules and storage. Frames are inert, with form submission, popups and top navigation restricted by the sandbox. The demo uses its own scriptless frames. A route that clearly forbids framing or returns a non-HTML response gets an **Open preview** fallback. Browser policies remain authoritative.

Changing files, stopping or losing the connection removes the live view. A fresh response is required when returning from a session. The version check describes source files and process ownership. It cannot certify every pixel or the current state of a running app. A separate tab gets a fresh server probe before navigation.

For connected and session checks, a reader drains the process output, keeping at most the last 32 KiB in memory. A failed stage may carry a category, exit code or signal, test totals and a line for a recognized direct failure in `check.py`. The public message comes from a fixed vocabulary. The raw output is discarded. Failure hints are estimates. Stale checks hide the old hint and preview errors expire with the affected version.

## External clients

The [CLI](../dispatch_core/agent_cli.py) accepts opt-in [native hooks](../dispatch_core/agent_hooks.py), process observations and JSON lines. [Agents](../dispatch_core/agents.py) records only reduced events in a private directory. A binding includes the project ID and approval time. A new random namespace maps upstream session IDs to local UUIDs. Removing or replacing a binding prevents its old events from acquiring new results. Up to 32 sources, 96 recent external sessions and 64 recent entries per session are retained. The source index and event files use locked, atomic replacements. No adapter sends raw commands or tool output to the browser.

The common monitor joins these sessions with Codex in a checkout, suppresses conflicting activity and schedules a check for the latest unambiguous completion. For external agents the observed HEAD, branch, checkout identity and fingerprint must still match. Before launching an automatic preview Dispatch verifies that the binding and turn are still current. Only the project check can grant a fresh preview. An agent’s test events remain visible as separate historical claims.

A [branch monitor](../dispatch_core/branch_monitor.py) uses a separate worker and per-source lock. [Git polling](../dispatch_core/branch_agent.py) checks a pinned endpoint, clean dedicated local branch and expected old HEAD. Only a fast-forward to the fetched object can produce a delivery. A remote event stream may report progress but cannot choose a revision. The source pauses on an unexpected change. There is no inbound cloud listener or background service after the dashboard exits.

## Codex discovery

The default launcher starts a server and asks the OS browser to open its loopback URL. `--no-open` skips the browser request. Automatic checks continue with the browser closed until the server exits. The visible overview polls every 2.5 seconds without projects and every 1.2 seconds with projects. Pending connections and active checks use shorter 350 ms updates. The background index poll slows to 15 seconds. A configured `serve` enables both views unless given `--no-codex`. A demo workspace always disables discovery.

The adapter selects the highest numbered local state database. A read-only SQLite transaction includes committed changes in the active write-ahead log. A database without a WAL is opened as immutable for that read, avoiding sidecar creation. An unavailable or incompatible index yields a retry state. This is a local storage convention that can change with Codex versions.

The adapter includes unarchived top-level chats opened by a user or created on their behalf (`agent_created_thread`). It excludes known internal reviews and subagents, and filters child IDs using spawn edges when available. Visible threads are ordered by waiting, working and remaining activity, newest first within each group. Names exclude likely copies of the opening prompt. Session rows omit transcripts, tool output, command strings and full workspace paths. The separate setup proposal shows suggested commands or built-in actions for approval. A project can link to a conversation in its folder without attributing another session’s check to it. A valid UUID forms the link to the Codex app. Direct child threads updated within the last day contribute an active count. A child never becomes a separate task.

The event reader follows no symlinks below the local sessions directory. It reads ordinary JSONL files backwards from 32 KiB up to 4 MiB and skips records larger than 512 KiB. A recent progress event can imply work for two minutes without a visible start marker. A start or input request expires after 15 quiet minutes. A completed or interrupted turn is a historical observation. Polling, long turns, missing or truncated logs and changes to event formats can all affect these estimates. Missing activity never proves a turn finished. For generic tool acknowledgements the overview looks for a recent structured check, edit or known command category in the same block, up to 64 records. It never uses this display label to settle a turn or authorize a check.

The browser sends `X-Dispatch: 1` for `GET /api/sessions`. Host, Origin when present and browser fetch metadata must match the local dashboard. The response is marked no-store. Only the theme preference is kept in local storage. All local programs with loopback access remain inside the trust boundary.

## Session review

The list marks registrations without inspecting every checkout. Opening a session refreshes the visible index, then reads only the selected evidence. A native registration keyed by thread UUID takes priority. Next comes the latest check for a connected checkout attributed to this thread, then a managed task linked by its explicit report, or an exact dedicated checkout with only one thread. Finally, a compatible local result can match by UUID. Without a registration, a matching check on a unique working directory can show checkout evidence alone. Multiple sessions sharing the same directory cannot inherit this fallback.

The [work feed](../dispatch_core/activity_feed.py) opens the selected session through the same no-follow reader. It scans at most 16 MiB, eight turns and 1,024 relevant records. Individual records over 512 KiB are skipped. The response retains up to 64 events, with up to 24 paths per change. A bounded cache holds reduced rows, keyed by file identity, metadata, owner and checkout. It never writes the Codex log or raw command output.

[File changes](../dispatch_core/file_events.py) use structured Codex fields only. Path checks are lexical. No path from a journal is opened. [Command events](../dispatch_core/command_events.py) recognize a small grammar for argv and common shell invocations, reporting fixed labels and numeric facts. They never execute the input. A private digest of the command, working directory and explicit environment correlates a failure and retry. For a successful AND-list starting with a test and ending in simple inspections, a single complete Vitest summary allows Dispatch to match the first command alone. It discards the chain duration. A scope change cannot resolve a different command. Inherited environment changes and causality are not observable.

The private connected result retains up to eight earlier completed check summaries for one owner and registration. The feed merges up to eight completed checks, including the latest when available. A changed Git snapshot between a failed check and a pass is evidence of a change, including possible index changes. Old rows never authorize a preview. The result card still checks the current source, registration and token.

The [timeline](../dispatch_core/timeline.py) reads up to 1 MiB from the selected log. It prefers the latest structured plan in that turn, then updates within the turn, then fixed event labels. Older or ambiguous updates appear separately in update history. It never uses message text or tool output as progress. Sensitive-looking labels are filtered on a best-effort basis. Treat the dashboard and private state directory as confidential.

The CLI stores up to 12 explicit stages and one current registration per thread. Writes are atomic and locked. A full check runs one command or up to 12 named steps with no shell. It verifies the snapshot after each step and records timings without storing check commands or output. A lost writer lock with an unfinished check yields **Interrupted**. Only a trusted local user should control the recipe, repository, environment and result directory.

The browser reads `GET /api/sessions/{uuid}` and sends `POST /api/sessions/{uuid}/{start|open|stop}` with an empty JSON object, exact Origin and `X-Dispatch: 1`. For start and open the UI also sends `X-Dispatch-Version` from the reviewed result. A changed recipe or snapshot invalidates an old selection. A confirmed open requires a direct 2xx response. Managed session previews stop on dashboard shutdown or when a successful index refresh no longer includes their thread. Worktree previews remain under their board’s ownership.

Only an explicit absolute `DISPATCH_COMPANION_DIR` enables the companion reader. It uses an exact registration, live process lock, matching clean Git revision and tree, matching recipe and a plain loopback route for direct opening. It reads a bounded tail of local checks and stage events. Missing evidence, unsupported filters, submodules, dirty snapshots or malformed data can prevent confirmation. This external format cannot distinguish a recreated checkout at the same path with identical Git data. The originating dashboard owns any relaunch and its sign-in. No companion authentication data is read.

## Three independent signals

**Handoff** comes from the last explicit CLI report. A person or a process can set the label and say a change is ready. Codex activity alone does not set a task handoff or prove a check passed. A turn completion can trigger an approved check for a connected project.

**Full check** comes from executing the one command selected at initialization. The latest run replaces the previous verdict, including on failure. The runner strips inherited Git overrides. While a check is in progress other tasks can report or run their checks. A leftover running record without its lock shows an interruption when the checked files still match. No agent-supplied verdict or partial run can mark a checkout green.

The snapshot includes the canonical root, Git administrative identity, branch, HEAD, HEAD tree, dirty flag and a SHA-256 fingerprint. The fingerprint covers the staged index and each tracked or visible untracked name, file content, executable bit or symlink target text. A pass requires exit zero, equal snapshots before and after the command, and a match when read. Exact restoration of an earlier checked state can make that same evidence current again. A new commit needs a new check, even if its tree is identical.

**Preview** starts from the task's registered snapshot. Initially this is the new checkout, then the input to the last completed full check. A failing check remains visible for debugging. The board can still run the app for that version. A different version hides the old URL. Run a fresh check and restart the preview. Opening rechecks the current files, the launch recipe and the live HTTP route.

### Agent integrations

The [mixed-agent workflow](AGENT.md#mix-local-and-remote-agents) has two inputs. A trusted local CLI writer can declare a handoff for a task. A developer can bring reviewed files into that task's checkout. Neither input can set the local check verdict. The board and preview supervisor stay on loopback. Keep provider credentials and API clients outside the dashboard process.

When adding a provider, separate the event source from the model. A local adapter needs a stable source identifier, a session identity scoped to that source, a checkout binding and explicit event times. Preserve the difference between claimed completion, observed activity and local verification. A remote result also needs a reviewed repository, base commit and result commit. Reject ambiguous identities, stale deliveries and replayed events before associating the result with a task. Direct third-party session adapters are future work.

## Process ownership

The OS chooses an ephemeral loopback port by default. A caller can supply a private pool using repeated `--preview-port` flags. An in-process lock prevents duplicate allocations, and the dashboard lock excludes a second server for that workspace. An identical repeated start returns the existing run.

A small session leader starts the trusted command without a shell. Its control pipe reaches EOF on stop or dashboard exit. The leader terminates only its own process group and escalates after 150 ms. The dashboard never signals a PID from disk. Initial readiness needs a direct 2xx response within 30 seconds. Redirects fail. A command that exits, times out or fails its probe releases its allocation. A restart of `serve` begins with all previews off. A restart of `demo` starts the matching examples again.

## Use the same core from another dashboard

Pin one unpacked release by SHA-256. Keep a private adapter outside this source tree. It owns the mapping from a local session to an opaque task ID and chooses workspace paths and approved commands. Invoke the pinned CLI for `init`, `task`, `check`, `status` and `report`. The output of `task` is the checkout path. The output of `status` is JSON with task metadata and check evidence.

For a separate local host, keep one `serve` process and consume its loopback interface. The browser shipped here uses that same interface.

| Operation | Request |
| --- | --- |
| Read Git and project check history | `GET /api/projects/<id>/insights` with `X-Dispatch: 1` |
| Read dependency reports | `GET /api/projects/<id>/radar` with `X-Dispatch: 1` |
| Read local runtime versions | `GET /api/resources` with `X-Dispatch: 1` |
| Read session activity when enabled | `GET /api/sessions` with `X-Dispatch: 1` |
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
- A preview receives PATH, HOME, locale and temporary-directory settings when present, plus HOST and PORT. Connected checks use a similar allowlist with PWD and CI. The npm offline and Corepack network settings are hints. Explicit task and session checks inherit the caller's environment except Git overrides. Treat both as local code execution.
- A foreground app must honor the chosen port and bind to 127.0.0.1. Another application could acquire the port after the bind test. Generic app commands cannot inherit a pre-bound socket by contract. A detached child or a forced kill of the supervisor itself is outside cleanup guarantees.
- Ignored files, external symlink contents, environment and dependency caches lie outside the source fingerprint. Use pinned dependencies. Submodules and visible nested repositories are unsupported. The first scan reads all included files. Later scans reuse digests by file metadata. Checks compare endpoints and cannot rule out a temporary edit reverted during execution.
- Local filesystem locking and atomic rename are required. The dashboard polls, so displayed status can briefly lag. Already open preview tabs are outside its control. A live wrapper can outlast its HTTP service. Opening runs another probe.

## Scope after the release candidate

| Capability | Decision |
| --- | --- |
| Configuration releases and rollback | Keep in a separate installer with ownership, backups and explicit consent. |
| Simulator leasing | Optional platform adapter after a cross-process lease contract. Keep platform tooling out of the core. |
| Automatic registry updates | Keep registry credentials, network queries and scheduling outside local Radar. |
| Other agent integrations, hooks and cost reporting | Keep separate from read-only Codex discovery. Explicit reports remain the portable integration. |
| Multi-user access, remote hosting and untrusted code | Require a different trust model with authentication and execution isolation. |
