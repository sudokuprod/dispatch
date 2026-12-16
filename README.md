# Dispatch

**Compare two agents’ changes to the same app, side by side.** See which conversation needs your answer, which files passed checks and what each Git branch looks like running locally.

[Watch the 34-second demo](docs/demo.mp4) · [Start locally](#start-locally) · [Connect a project](#connect-a-project) · [Agent guide](docs/AGENT.md) · [MIT](LICENSE)

![Dispatch showing two live Git worktrees, a waiting conversation, separate checks and independent preview ports.](docs/projects.png)

*The regular Projects screen with a disposable Git repository and synthetic Codex events. Both charts are live local apps.*

## Start locally

Use Python 3.9+ with SQLite, Git 2.28+ and a modern browser. Download the source or [verify and extract the release archive](#run-from-the-release-archive). In the Dispatch folder run

```sh
python3 dispatch.py
```

On macOS you can also open **Dispatch.command**. Dispatch opens a browser on `127.0.0.1`. No package install, API key, account or other dashboard is required. Use `--no-open` to print the URL. Ctrl+C stops the server and its previews.

- **Try demo** opens two running branches in a temporary workspace. Stop one, open the other, switch to **Review**. Choose **End demo** in the original tab to discard the sample. [Run the same example from the terminal](#try-two-worktrees-in-one-command).
- **Choose folder** connects your own project. With existing projects or sessions, first select **Connect project**.
- **Codex sessions** appear automatically when the local index is available. You can compare projects without Codex.

**0.1.0-rc.6** · Local release candidate tested on macOS. Independent Linux x86_64 verification is pending. [Architecture](docs/ARCHITECTURE.md) · [Design](docs/DESIGN.md) · [Security](SECURITY.md)

## Connect a project

1. Choose the top folder of a **trusted Git checkout** with at least one commit. Review the branch, revision, preview and check. Only approve code you control. Project scripts, including future edits, run as your user.
2. Select **Trust and connect**. Dispatch runs the first check. Leave **Start preview** enabled to see the app when it passes. Use **Open preview** to interact in a separate tab. A failed check includes a next step and stays visible while you debug.
3. Choose **Add worktree**, enter `search` and review the new branch and folder. For an app called `weather`, this creates `weather-search` beside it on branch `dispatch/search`. It starts at the selected commit with the same commands and check mode. Uncommitted edits and installed dependencies stay in the original checkout.
4. Give one folder to each agent. Compare the live cards in **Side by side**. Switch to **Review** to enlarge one version. **Stop** affects only that card. After a restart, **Start both previews** is available when both checks pass and neither preview is running.
5. Look for **Waiting** above the cards. Open a session to inspect its stages, branch, preview and check. After a manual edit use **Run check**, then **Restart preview** if needed. The project menu (**•••**) adds another worktree or disconnects this checkout. Git files and branches remain yours.

### Start with a folder

You can open the same approval screen directly. Replace the example path with your checkout.

```sh
python3 dispatch.py --project /path/to/app
```

The desktop picker uses the Mac folder dialog or an available Linux desktop picker (Zenity, KDialog or Tk). With no picker, use `--project`. For terminal approval, custom commands or automation, use these commands from the Dispatch folder. You can run them before starting the dashboard.

```sh
python3 dispatch.py connect /path/to/app
python3 dispatch.py fork /path/to/app search
```

### What runs

| Project | Preview | Check suggestion |
| --- | --- | --- |
| Static HTML without package.json | Restricted local server for public/index.html or index.html | check.py if present, otherwise a non-empty HTML smoke check |
| Vite, Next.js or Astro with a recognized dev script | Existing package manager and dev script with loopback host and assigned port | check, test or build in that order. Build alone is a smoke check. |
| Other stacks and monorepos | Supply your own foreground command | Supply a check that exits |

Use `python3 dispatch.py inspect /path/to/app` for suggestions without execution. For custom commands, adapt this example for a trusted app with a Python server script. Use single quotes around the commands. A shell pipeline belongs in a project script.

```sh
python3 dispatch.py connect /path/to/app --no-auto \
  --preview 'python3 serve.py --host 127.0.0.1 --port {port}' \
  --check 'python3 -m unittest discover' --route /
```

A **project check** means the approved command exited successfully. Review its coverage. A **smoke check** is only a basic check. Dependencies must already be available in each checkout. If the first check fails, inspect the suggested fix. Run the approved command in the checkout for full output, then choose **Run check**.

**Trust and automatic checks.** Connecting grants permission to run local code, including future edits, under your account. Clear **Check after Codex finishes a turn** or use `connect --no-auto` to disable completion-triggered checks. While the dashboard runs, it looks for a recent, timestamped Codex completion after connection. It skips ambiguous activity and keeps the latest result per checkout. This requires a compatible local event log. No completion is inferred from silence. To link a result now, run `python3 /path/to/dispatch.py recheck` inside the connected checkout from the Codex session. [Security and privacy](SECURITY.md).

```sh
python3 dispatch.py projects
python3 dispatch.py recheck /path/to/app
python3 dispatch.py disconnect /path/to/app
```

Reconnect to change approved commands. Keep the unpacked Dispatch directory in place for the HTML helper. Disconnect each checkout separately. Git worktrees and branches remain yours.

## Review Codex sessions

![The local session list with a waiting question, an active change and completed turns. All session data is synthetic.](docs/sessions.png)

1. Start a chat in Codex on this computer. The visible list refreshes every 1.2 seconds with connected projects and every 2.5 seconds otherwise. **Waiting** comes first, then **Working**, then recent history. Search by name, project or branch.
2. Select a session to see **Work stages**. Look for an agent plan, reported updates or a short history of recognized events. **Open in Codex** goes to the conversation via the local `codex://` handler.
3. Use **Results** to find registered work. Choose **View result**, check the branch, revision and **Checks**, then **Open preview**. Dispatch starts the registered server if necessary and opens its page after checking the version and HTTP response. **Stop** closes only that managed preview.
4. **Done** describes a turn. Read the check label to see the scope of verification. Changed files disable stale previews. **All sessions** returns to the list with your search preserved.

![A session result with a live preview, branch, port, timed project check and four work stages. Synthetic data, real local Git checkout and preview.](docs/review.png)

**Local access.** Dispatch reads the newest numbered `state_*.sqlite` under `CODEX_HOME` (default `~/.codex`) and bounded tails of session event files. It lists unarchived user threads and counts active direct helpers. The local browser can display names, branches, plan text, agent updates, review instructions and check labels. These can be sensitive. Keep secrets out of handoffs. The session list omits transcripts and tool output. A pending connection shows the suggested commands for approval.

Activity is an estimate based on local files. A missing event log gives **History** with no activity data. A session without a safe name gets a short ID. Codex storage formats can change. If the index is missing, set the same `CODEX_HOME` as Codex or try the separate demo. See [the adapter and its limits](docs/ARCHITECTURE.md#codex-discovery).

## Attach a result from a real agent

Codex discovery alone cannot tell Dispatch how to run an app or which tests constitute a full check. For a trusted Git checkout with an existing commit, give the agent the absolute path to this copy of `dispatch.py`. Have it run the following from the root of its own checkout. This example assumes a static site in `public/` with a project check in `check.py`. Substitute your own approved commands.

```sh
CLI=/absolute/path/to/dispatch.py
python3 "$CLI" stage "Checking station search"
python3 "$CLI" result \
  --summary "Search now matches station names and codes." \
  --verify "Search for a code and compare the selected station." \
  --preview 'python3 -m http.server {port} --bind 127.0.0.1 --directory public' \
  --step "Project tests" 'python3 check.py' \
  --step "Whitespace" 'git diff --check'
```

The CLI uses `CODEX_THREAD_ID` or an explicit `--session UUID`. Run `stage` as work progresses. Each `result` runs the full check and replaces the previous handoff for that thread. For a single check use `--check 'python3 check.py'` instead of the named steps. Up to 12 steps run in order, stopping at the first failure or file change. The dashboard updates automatically. A failed check stays visible when opening that exact version for debugging.

The first write creates a private directory at `$XDG_STATE_HOME/dispatch-oss` (default `~/.local/state/dispatch-oss`). To keep data elsewhere, set `DISPATCH_RESULTS_DIR` to the same absolute directory for both CLI and dashboard. Choose a directory outside the reviewed repository, with mode 0700 and no symbolic links. It stores preview arguments, file fingerprints, review text and timings. Connected projects also store the check command and checkout identity. Keep credentials out of commands. After shutting down the dashboard, you can move this dedicated directory to the Trash to forget the handoffs.

**Optional compatibility.** The default launch uses Dispatch's own state. For a compatible external dashboard, explicitly set `DISPATCH_COMPANION_DIR` to its absolute state directory. No companion command is imported or run. [Matching rules](docs/ARCHITECTURE.md#session-review).

## Try two worktrees in one command

The demo and worktree commands also need Git 2.28+ on PATH and a writable directory. No Codex installation or account is required. Demo mode never connects to your sessions.

```sh
python3 dispatch.py demo
```

Open the printed `http://127.0.0.1:…` address. Dispatch creates a sample repository, two linked worktrees and two real HTTP servers. It runs the sample project's full check for each version. The handoffs and tide values are synthetic.

![Tidepool on Dispatch. Next high tide needs input and Daily tidal range is ready for review. Each has a branch, commit, full check, port and separate controls.](docs/demo.png)

1. Read the time zone question under **Next high tide**. Expand **Full check passed** to see its worktree, checked commit and file fingerprint.
2. Open both previews. Choose **Stop** on the first task and open the second again. Restart the first.
3. Switch to **Review** for a larger view of the ready task. Pick the other task in the queue to see its question. Use Tab and Enter throughout.
4. In a second terminal in this directory, change a file without committing. Only the first check should go stale.

```sh
printf '\n<!-- local edit -->\n' >> .dispatch-demo/trees/high-tide/public/index.html
python3 dispatch.py --state .dispatch-demo check high-tide
```

Pause between the two commands to see **Check outdated**. After a successful check, choose **Restart** to serve the new version. A fresh check cannot upgrade a running process.

<details>
<summary>Watch one preview stop, its peer stay live and an edit invalidate the first check</summary>

![Recorded local demo with independent stop, open, restart, edit and restoration of the checked file.](docs/walkthrough.gif)

</details>

**Stop and remove the demo.** Press Ctrl+C in the terminal running Dispatch. The dashboard and its previews exit. A second `demo` run reuses the worktrees. To discard just the sample, move `.dispatch-demo` to the Trash. On macOS with `trash` installed, run `trash .dispatch-demo`. On Linux, use the file manager's Trash or `gio trash .dispatch-demo` if available. All sample Git data lives inside that directory. No service is installed.

## Run from the release archive

Place the archive and trusted checksum sidecar in an empty directory. Verify before extracting. On macOS use `shasum -a 256 -c dispatch-0.1.0-rc.6.tar.gz.sha256`. On Linux use `sha256sum -c dispatch-0.1.0-rc.6.tar.gz.sha256`.

```sh
tar -xzf dispatch-0.1.0-rc.6.tar.gz
cd dispatch-0.1.0-rc.6
python3 dispatch.py
```

You can run from the unpacked folder directly. Keep it in place while using the demo. Use `python3 dispatch.py --state /absolute/path/to/new-folder demo` to put all demo state elsewhere. Always put `--state` before the subcommand.

## Advanced workflow for an explicit task board

Start from the Dispatch directory. Point `init` at a **trusted local repository with a commit**, outside Dispatch. This example assumes a static site in `public/` with a project check in `check.py`. Substitute your own two commands. Each runs in a task's checkout. Install any project dependencies yourself in each checkout.

```sh
python3 dispatch.py init ../my-app \
  --preview 'python3 -m http.server {port} --bind 127.0.0.1 --directory public' \
  --route / --check 'python3 check.py'

python3 dispatch.py task search --title "Search by station"
python3 dispatch.py task units --title "Display metric units"
python3 dispatch.py serve
```

Each `task` prints a checkout path. Give one path to each agent. The branches `dispatch/search` and `dispatch/units` start from the repository's HEAD. Your original working files remain in place. The default local workspace is `.dispatch-state`, separate from the demo. Use a new state directory for each project.

**Choose startup commands deliberately.** Supply a foreground HTTP server that honors `127.0.0.1` and `{port}`. For an existing Vite setup, for example, use `--preview 'npm run dev -- --host 127.0.0.1 --port {port} --strictPort' --check 'npm run check'`. Commands are split into arguments without shell expansion. Put pipelines or setup in a trusted project script. The route must respond directly with HTTP 2xx. Serve only an intended public directory.

With a configured workspace, `serve` opens the worktree board at the printed URL. Use **Codex sessions** to switch views. Run `python3 dispatch.py serve --no-codex` for the worktree board alone. A plain `python3 dispatch.py` opens Projects and Codex sessions and ignores any task workspace in the current directory.

## Ask an agent for an explicit handoff

Any agent that can run local commands can report work. No hook or transcript access is required. In a second terminal in the Dispatch directory, set two absolute paths. Give these values and the task ID to the agent running in its assigned worktree.

```sh
CLI="$PWD/dispatch.py"
STATE="$PWD/.dispatch-state"
python3 "$CLI" --state "$STATE" report search --agent Codex \
  --status waiting --note "Should search include closed stations?"
python3 "$CLI" --state "$STATE" check search
python3 "$CLI" --state "$STATE" check units &&
  python3 "$CLI" --state "$STATE" report units --agent Codex \
    --status ready --note "Compare the units on the station page."
python3 "$CLI" --state "$STATE" status
```

Use `working`, `waiting` or `ready`. These are **self-reported CLI events**. Typing the example yourself creates a manual report under the supplied label. A report with `--agent Codex` uses the caller's `CODEX_THREAD_ID` when available. Run it from the assigned agent or specify `--session UUID` to link a particular thread. Reply through the original agent channel. The latest full check is independent of the report. It returns 0 on success, 1 for a failed or changed run, and 2 for a CLI or setup error. Run it again after every commit or edit you want to review.

Use **Start preview** on either task. Embeddable HTML appears in the card. Choose **Open preview** for an interactive tab. To reserve specific ports, use `--port 8000 --preview-port 8101 --preview-port 8102` after `serve` or `demo` with ports free for your use.

**Finish a real project carefully.** Stop Dispatch, review and integrate each change, then use `git worktree list` in your repository. Remove each finished checkout with `git worktree remove /absolute/path/to/checkout` without force. Branches remain yours. Keep the state directory until you have accounted for all worktrees. Deleting a real workspace can lose uncommitted changes.

## Limits and troubleshooting

![A failed project check identifies an assertion at line 5 in check.py. Run check retries after an edit.](docs/diagnosis.png)

The check panel shows a fixed explanation, the failed step and an exit code or signal when available. It can recognize common test summaries and some line numbers. Raw terminal output stays out of the dashboard. Treat suggestions as clues and reproduce the failure locally for full details.

| What you see | What to do |
| --- | --- |
| No suggested commands | Use `inspect` and supply `connect --preview … --check …` for an unsupported stack. |
| Missing dependencies | Prepare that checkout with your normal trusted setup. Choose **Run check**. Dispatch never installs project dependencies. |
| Separate tab required | The route may reject framing or return a non-HTML response. Choose **Open preview**. Keep the application’s security headers. |
| No result on a finished turn | Confirm the session uses that checkout. Open its linked project or run `recheck` from the agent’s checkout. |
| Check outdated | The version changed. Choose **Run check** for a connected checkout or run `check ID` on a task board. A later failing check supersedes an earlier pass. |
| Worktree unavailable | Restore the original checkout or create a fresh task. A replacement at the same path cannot inherit its check. |
| Preview failed or timed out | Confirm the command is installed, stays in the foreground and returns 2xx on the exact route within 30 seconds. Run it manually in that checkout on a free port to see its output. |
| Port busy or workspace locked | Stop your own prior instance or select another workspace or free port. Dispatch never stops an unrelated listener. |
| Demo interrupted during setup | Pick a fresh `--state` path. Inspect the old directory before moving it to the Trash. |

This is a **single-user local tool**. Only use trusted code, commands and state directories. A local program can reach loopback. Do not expose the dashboard through port forwarding. Dispatch does not sandbox project commands. Detached servers, submodules, nested repositories and Windows are outside this release. Ignored files, symlink destinations and external dependencies are outside the fingerprint. See [process ownership and check semantics](docs/ARCHITECTURE.md).

## Verify and build

```sh
sh tools/verify.sh
```

This runs an offline black-box acceptance test and the integration suite. The acceptance test requires system `python3` and `git` on `/usr/bin:/bin`. It launches with an empty HOME, measures time to the first matching preview, validates both Git branches and HTTP bodies, edits one, checks rejection of browser-supplied commands, stops servers and repeats after a restart. Tests use disposable data.

For **independent Linux x86_64 acceptance**, unpack the verified archive on a dedicated clean runner with those system tools. From the unpacked folder run the following command and save its output and exit status alongside the archive digest and `REVISION`.

```sh
env -i HOME="$(mktemp -d)" PATH=/usr/bin:/bin sh tools/verify.sh --require-linux
```

An architecture check alone cannot establish runner independence. Independent Linux verification remains pending for this candidate.

To produce a source archive from a clean Git checkout, use `python3 -I -S tools/release.py ../release-output`. The output directory must be outside the checkout. The builder checks an explicit file manifest, includes the source commit in `REVISION` and writes a SHA-256 sidecar. See [source and distribution review](docs/PROVENANCE.md).

See [Contributing](CONTRIBUTING.md) for the offline test loop and [Security](SECURITY.md) for private reporting.
