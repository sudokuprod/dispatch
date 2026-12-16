# Working with an agent

Give your agent a normal task. Choose **Agent sources** in Dispatch for a project-specific command. You can [connect Claude Code or DeepSeek](AGENTS-SETUP.md), [watch a local process](#local-command), [follow a cloud branch](#cloud-branch) or [connect an event stream](#custom-event-stream). Codex discovery needs no additional setup.

Use one trusted checkout per task. The developer runs Dispatch and approves the checkout. The agent works in that checkout. No agent configuration, hooks or plugins are installed.

## Developer

Run `python3 dispatch.py`. Choose **Connect project** if needed, then **Choose folder**. Trust the commands only after reviewing the repository. Select **Add worktree** for the second agent. You can also use **•••** on the original project to create another worktree. Compare the live cards side by side or switch to **Review** for a larger view.

To connect the original and create two more checkouts for agents, run these commands from the Dispatch folder. Replace the path with the root of your Git repository.

```sh
python3 dispatch.py connect /path/to/app
python3 dispatch.py fork /path/to/app search
python3 dispatch.py fork /path/to/app units
python3 dispatch.py
```

This registers three checkouts. Approved checks can write files in the original. The two forks start at HEAD. They have separate files, branches and preview ports. Make any required dependencies available in each checkout. Run **Run check** again if a dependency was missing. Start each Codex chat in its assigned directory. Ask one agent to implement search and the other to change the units. Keep the dashboard process running. The browser can be closed.

When a turn completes, look for **View result** next to its session. If the turn could not be linked automatically, ask the agent to run `recheck` as shown below. Inspect **Checks**, **Work stages** and the branch. Open both previews. Stop one and reload the other. To verify freshness, change a tracked file, observe **Check outdated** and run the check again. A new approval is needed if the checkout is replaced or the commands change.

## Optional instructions for the agent

Give the agent the absolute path to the same `dispatch.py` and the same state location. Substitute the path below. The commands run in the assigned Git checkout.

> Stay in this checkout. Summarize progress using short, non-sensitive labels. Keep the app in the foreground when testing it locally. Do not start a permanent preview server. Dispatch owns the review preview.

```sh
python3 /path/to/dispatch.py stage "Checking empty search results"
python3 /path/to/dispatch.py recheck
```

Use these commands for manual checks or an immediate review before the turn ends. The session ID defaults to `CODEX_THREAD_ID`. A developer outside the chat can pass `--session UUID` to link an existing Codex thread in this checkout. If several sessions share a checkout, use separate forks before assigning more work.

For a custom review with named steps, use [an explicit session result](GUIDE.md#attach-a-result-from-a-real-agent). That result takes precedence over an automatic card for the same thread. Other agents can use the [task report interface](GUIDE.md#ask-an-agent-for-an-explicit-handoff) without Codex.

## Mix local and remote agents

A model name alone does not identify a session, a checkout or a completed test. Connect the tool that edits files. Keep the dashboard running. Connect each trusted checkout once and enable **Check when a connected agent finishes**. After an external completion, Dispatch checks the exact version and starts a preview when that check passes. A manual project waits for **Run check**. An agent's own test report and the independent project verdict have separate labels.

| Source | Setup | Visible work |
| --- | --- | --- |
| Codex | Compatible local index | Local sessions and recognized work events |
| Claude Code | [Temporary launch or hooks](AGENTS-SETUP.md#claude-code) | Turns, permission requests, edits and shell checks |
| DeepSeek TUI / Codewhale | [Enable hooks once](AGENTS-SETUP.md#deepseek-tui-and-codewhale) | TUI transitions, recognized shell receipts and Git changes |
| Other local CLI | [Run in foreground](#local-command) | Process lifetime and observable checkout changes |
| Cloud worker | [Follow a Git branch](#cloud-branch) | Delivered commits and files, plus any [streamed events](#custom-event-stream) |
| Custom client | [Send JSON lines](#custom-event-stream) | Events supplied by your adapter |

Examples use a checkout path. **Agent sources** can substitute an `@project-uuid` reference instead. Use the same user and state directory in all terminals. A source must be enabled for the checkout. After reconnecting a project, remove the old source and add it again.

### Local command

From the Dispatch folder, replace `my-agent` with your installed client and pass arguments after the separator.

```sh
python3 dispatch.py agent run --name "Local worker" /path/to/project -- my-agent
```

The client keeps its terminal, environment and account. Dispatch watches Git changes roughly once a second and again at exit. A successful process exit ends this run. An interactive process may span many turns. For per-turn checks or internal test results use hooks or an adapter. Use one process per checkout. A process that detaches can finish before its work does.

### Cloud branch

Use a **dedicated, clean checkout** with Git 2.29+ on a local branch other than main, master or trunk. Start it at a known ancestor of the remote result. Use **Add worktree** in Dispatch and prepare its dependencies. Check which repository `origin` names. Never enable this for an untrusted pull request. **You authorize future code from everyone who can write to this branch to run as your local account.**

```sh
python3 dispatch.py agent add cloud /path/to/review --remote origin --branch feature/search --name "Cloud search"
```

Type the remote branch name in the terminal after review. Only use `--trust-branch` for preapproved unattended runs. The dashboard checks the named remote periodically, about every 15 seconds plus Git operations. It fetches new commits and advances the local branch only by fast-forward. It does not push, reset a dirty tree, resolve conflicts or install dependencies. Keep local edits and other agents out of this checkout. If **Agent sources** shows a sync issue, stop the dashboard and inspect the local branch, uncommitted changes, remote access and history before rebinding.

Supported transports include a local absolute Git path, public HTTPS without embedded credentials and SSH with an existing key and known host. SSH must work non-interactively. Dispatch polls your Git server. Your provider credentials stay in your client. For a service such as [Claude Code in the cloud](https://code.claude.com/docs/en/claude-code-on-the-web), use the branch where the service pushes work. A branch exposes changes after delivery. A branch alone cannot tell Dispatch what the remote worker did before pushing.

### Custom event stream

An adapter can consume a tool's native events or run on your side of an authenticated transport. Feed UTF-8 JSON lines to the local CLI. The example below assumes your own `my-adapter` command.

```sh
python3 dispatch.py agent add custom /path/to/project --name "Studio"
my-adapter | python3 dispatch.py agent stream /path/to/project
```

Send one object per line, up to 1 MiB. Use a short opaque session ID, one `start` per turn and a unique optional `id` per event. Emit `edit` after a successful edit. In `command`, provide the actual exit code when known. Commands are parsed as data and never executed. Optional `output` is used transiently for test counts. Send only the relevant summary.

```jsonl
{"session":"run-42","type":"start","id":"a"}
{"session":"run-42","type":"command","id":"b","command":"pytest","code":1}
{"session":"run-42","type":"edit","id":"c","path":"src/search.py"}
{"session":"run-42","type":"command","id":"d","command":"pytest","code":0}
{"session":"run-42","type":"finish","id":"e"}
```

Other event types are `waiting` and `error`. Only `finish` schedules a project check on a local stream. To report remote progress on a checkout already bound with `agent add cloud`, use `my-adapter | python3 dispatch.py agent stream /path/to/review --cloud`. Send one worker's events per branch in order. Remote events share the branch session. A remote finish waits for a new Git delivery. A reported revision or successful command cannot authorize a preview.

### Remove a source

```sh
python3 dispatch.py agent list
python3 dispatch.py agent remove SOURCE_ID
```

This removes the binding and recorded agent events. It leaves the connected project, Git files, client settings and existing project check in place. Stop previews and remove any client hooks you installed. To disable the project too, disconnect it.

### Review two different sources

For an occasional review, bring each trusted version into a separate checkout with your usual Git workflow. Connect each folder in **Projects** and clear **Check when a connected agent finishes**. The first check still runs on connection. Choose **Run check** after further changes. **Side by side** shows both previews.

To label the agents and their handoffs, use an explicit task board instead. From the Dispatch directory, point `init` at your trusted project. This example assumes a dedicated `public/` folder and a project test script named `check.py`. Replace those commands with your own.

```sh
python3 dispatch.py init /path/to/app \
  --preview 'python3 -m http.server {port} --bind 127.0.0.1 --directory public' \
  --check 'python3 check.py'
python3 dispatch.py task local --title "Update the layout"
python3 dispatch.py task remote --title "Revise the heading"
python3 dispatch.py serve --no-codex
```

1. Give the first printed folder to the local agent. Keep the second folder for the Git delivery. Leave the dashboard running.
2. Review the remote change against the second folder's base commit. Check that the folder is clean. Bring the reviewed commit into that folder using your normal Git tooling. For a commit already available locally, `git merge --ff-only <reviewed-sha>` prevents a divergent merge. Confirm `git rev-parse HEAD` equals the intended commit. Stop if it does not match.
3. In a second terminal in the Dispatch directory, record short, non-sensitive labels and run the checks after review. The person reviewing the work or a trusted local integration can make these calls.

```sh
python3 dispatch.py report local --agent "Editor A" --status ready --note "Review layout"
python3 dispatch.py report remote --agent "Worker B" --status ready --note "Review heading"
python3 dispatch.py check local
python3 dispatch.py check remote
python3 dispatch.py status
```

`ready` is a self-reported handoff. Only a passing check of the current files earns a current pass. Open the dashboard URL printed by `serve`. Start each preview separately. Use `status` for JSON and [the task board guide](GUIDE.md#advanced-workflow-for-an-explicit-task-board) for state directories and cleanup.

### Verify the integration offline

Run `python3 -BS -m unittest -v tests.test_agent_interop` in the extracted ZIP. It uses two worktrees and a separate local producer clone with network Git protocols disabled. It exercises a failing Git delivery, a corrected commit and an independent local edit. This verifies the Git and CLI contract. Testing a particular hosted service requires a separate integration test with that provider.
