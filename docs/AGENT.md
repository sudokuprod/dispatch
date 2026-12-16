# Working with an agent

Give Codex your normal task. The automatic feed uses structured local events. Explicit stage reports are optional. For other tools, [mix local and remote agents](#mix-local-and-remote-agents) without giving them access to the dashboard.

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

Choose the integration by how the work arrives. A model name alone does not identify a session, a checkout or a completed test.

| What you have | What to connect | What you see |
| --- | --- | --- |
| Codex writing compatible local events | A trusted project folder | Session feed, automatic check on a recognized completion and a preview |
| A local editor, CLI or agent using any model | One checkout per task | Local checks and previews. Optionally publish a short handoff with `report` |
| A cloud job returning a branch or commit | Review the exact Git result in a separate local checkout | Evidence for the files checked locally. No remote transcript or automatic cloud status |

For example, a DeepSeek-backed client that writes files can work in a local checkout. A Claude Code user can hand off a Git branch. No provider credentials or cloud callbacks are required by Dispatch. It does not launch those services, fetch private branches or discover third-party sessions. For remote changes, review the source, dependencies and scripts before authorizing execution. A checkout can run code with your account.

### Review two different sources

For an occasional review, bring each trusted version into a separate checkout with your usual Git workflow. Connect each folder in **Projects** and clear **Check after Codex finishes a turn**. The first check still runs on connection. Choose **Run check** after further changes. **Side by side** shows both previews.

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
