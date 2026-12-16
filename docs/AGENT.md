# Working with an agent

Give Codex your normal task. The automatic feed uses structured local events. Explicit stage reports are optional.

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
