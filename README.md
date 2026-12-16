# ![Dispatch](docs/dispatch.svg)

**Compare two agents’ changes to the same app, side by side.** See who needs an answer, open either branch in your browser and check which revision passed. Stop one preview while the other keeps running.

**[Download published RC7 ZIP](https://github.com/sudokuprod/dispatch/releases/download/v0.1.0-rc.7/dispatch-0.1.0-rc.7.zip)** · [Try the demo](#try-the-demo) · [Connect a project](#connect-a-project) · [Watch the 34-second demo](docs/demo.mp4) · [Verify the release](docs/VERIFY.md)

![Two Tidepool branches with separate preview ports and checks. A Codex session is waiting for input.](docs/projects.png)

*Projects view with two live Git worktrees and synthetic Codex activity.*

## Try the demo

You need **macOS or Linux**, Python 3.9+ with SQLite, Git 2.28+ and a browser. Dispatch needs no extra packages, API keys or accounts.

Download the [RC7 release ZIP](https://github.com/sudokuprod/dispatch/releases/download/v0.1.0-rc.7/dispatch-0.1.0-rc.7.zip). Extract it to a writable folder and open a terminal where you see `dispatch.py`. To go straight to your own Codex sessions, [skip the demo](#connect-a-project).

```sh
python3 dispatch.py demo
```

Open the printed `http://127.0.0.1:…` address. Dispatch creates a sample Git repository and starts two previews. The handoffs and tide data are fictional. Demo mode leaves your Codex sessions alone.

1. Find the time zone question under **Next high tide**.
2. Click **Stop** on that card. Open **Daily tidal range** and reload it.
3. Switch to **Review** to inspect the running version and its check.

<details>
<summary>See the demo board and what happens after an edit</summary>

![The two demo tasks with a question, checks, Git revisions and independent controls.](docs/demo.png)

![Stopping one preview, opening its peer and editing a file to invalidate the first check.](docs/walkthrough.gif)

[Reproduce the edit in a second terminal](docs/GUIDE.md#try-two-worktrees-in-one-command)

</details>

Press **Ctrl+C** to stop the dashboard and previews. Run the same command to resume, or move `.dispatch-demo` to the Trash to discard the sample.

## Connect a project

```sh
python3 dispatch.py
```

The dashboard opens in your browser and discovers local Codex sessions when a compatible index is available. You can use projects without Codex.

1. Choose **Connect project → Choose folder** or use **Choose folder** on the welcome screen. Pick a trusted Git checkout with at least one commit.
2. Review the suggested commands. **Trust and connect** runs project code as your user, including future edits. [Review the permissions](SECURITY.md) before approving.
3. Leave both options on. Dispatch checks the project, starts a local preview if the check passes and checks again after a Codex turn. Choose **Open preview** to use the app.

Dispatch recognizes static sites and common Next.js, Vite and Astro projects, including dev scripts with a fixed port. Have your app’s dependencies ready. Dispatch assigns its own port without editing your files or installing packages.

For a second agent, choose **Add worktree**. If a card shows **Setup needed**, follow your project’s setup instructions in that folder. Once you see **Ready to check**, choose **Run check**. Compare the previews under **Side by side**.

Open **Details** on a working chat or **View result** on a linked one. In this checkout, **Work stages** shows file edits, recognized checks, failures and retries automatically. Give Codex an ordinary task. No progress commands are required. Choose **Show all** for older events. The **Checks** panel shows the verdict for the selected checkout. If a link is missing, [ask the agent to run `recheck`](docs/AGENT.md). Editing a tracked file makes the previous check stale.

[Supported projects](docs/GUIDE.md#what-runs) · [Codex sessions](docs/GUIDE.md#review-codex-sessions) · [Troubleshooting](docs/GUIDE.md#limits-and-troubleshooting)

## Project status

The automatic activity feed is in the RC8 working copy. [0.1.0-rc.7](docs/VERIFY.md) is the published release candidate for macOS and Linux. It supports top-level chats created on your behalf in Codex. Dispatch is for one user on a trusted machine. Keep it on localhost. Windows is unsupported.

[User guide](docs/GUIDE.md) · [Architecture](docs/ARCHITECTURE.md) · [Design](docs/DESIGN.md) · [Contributing](CONTRIBUTING.md) · [MIT license](LICENSE)
