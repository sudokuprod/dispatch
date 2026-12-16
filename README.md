# ![Dispatch](docs/dispatch.svg)

**Follow a change from the agent’s first edit to a checked preview.** See which files changed, which tests failed and whether the fix passed. Give two agents separate Git worktrees to compare their versions side by side.

Dispatch runs locally. Follow Codex, [Claude Code and DeepSeek TUI](docs/AGENTS-SETUP.md), other command-line agents and [trusted cloud branches](docs/AGENT.md#cloud-branch). Review the files and test results each client reports alongside a separate check of the actual checkout.

**RC9 quick start.** Extract `dispatch-0.1.0-rc.9.zip` or open this checkout. From the folder containing `dispatch.py`, run `python3 dispatch.py`. Select **Choose folder**, review the commands and open **Agent sources**. If a project is already connected, use **Connect project** to add another. If you already have this folder, you have everything needed to run Dispatch.

[Connect an agent](#connect-an-agent) · [Try the demo](#try-the-demo) · [Connect a project](#connect-a-project) · [Watch the 34-second demo](docs/demo.mp4) · [Verify the release](docs/VERIFY.md)

![Two Tidepool branches with separate preview ports and checks. A Codex session is waiting for input.](docs/projects.png)

*Two live Git checkouts with synthetic Codex activity. Match a session to its project by the folder initials and name. Select a session to see its work and checks.*

## Try the demo

You need **macOS or Linux**, Python 3.9+ with SQLite, Git 2.28+ and a browser. Dispatch needs no extra packages, API keys or accounts.

On first launch, choose **Try demo** beside the folder picker. Once you connect a project, find the demo in **More actions** beside **Connect project**.

To launch the demo directly, open a terminal in the writable folder containing `dispatch.py`. No installer or `pip` step is needed. To go straight to your own Codex sessions, [skip the demo](#connect-a-project).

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
3. Leave both options on. Dispatch checks the project, starts a local preview if the check passes and checks again after a recognized agent completion. Choose **Open preview** to use the app.

Dispatch recognizes static sites and common Next.js, Vite and Astro projects, including dev scripts with a fixed port. Have your app’s dependencies ready. Dispatch assigns its own port without editing your files or installing packages.

**Another stack?** Choose **Use the terminal**. Enter the project folder and paste the generated command in a terminal in the Dispatch folder. Supply any missing commands at the prompts. After approval, choose **Start preview** and then **Open preview**. [See a custom setup](docs/GUIDE.md#what-runs).

**Other clients?** Open **Agent sources**, select the connected project and copy the command for your client. Run it in the Dispatch folder. [Choose a source](docs/AGENT.md#mix-local-and-remote-agents) or [build an adapter](docs/AGENT.md#custom-event-stream). Remote branches require separate approval because incoming code can execute locally.

**Two agents?** Choose **Add worktree**. This creates a sibling checkout from the latest commit. Open a separate agent or chat in each folder and give it a task. If you see **Setup needed**, prepare dependencies in that folder. Choose **Run check** when it says **Ready to check**, then compare under **Side by side**.

Open **Details** on a working chat or **View result** on a linked one. **Work stages** shows file edits, recognized checks, failures and retries automatically. Give Codex an ordinary task. No progress commands are required. Choose **Show all** for older events. The **Checks** panel shows the verdict for the selected checkout. If a link is missing, [ask the agent to run `recheck`](docs/AGENT.md). Editing a tracked file makes the previous check stale.

[Supported projects](docs/GUIDE.md#what-runs) · [Codex sessions](docs/GUIDE.md#review-codex-sessions) · [Troubleshooting](docs/GUIDE.md#limits-and-troubleshooting)

## Follow a change

Start in **Overview** with your connected projects and live sessions. Click a project name or a session to follow the work.

| Open | What you can do |
| --- | --- |
| **Agents** | Filter by checkout. Open a session, follow its plan and jump from a changed file to the last edit the client reported. |
| **Projects** | Compare working files with HEAD, inspect branches and worktrees, then [find the related sessions](docs/INSIGHTS.md). |
| **Quality** | Filter the last 30 completed checks, inspect a failure and rerun the approved check. Only a current pass can open a preview. |
| **Radar** | Compare requested and locked dependencies. [Import existing npm reports](docs/RADAR.md) for available versions or advisories. No automatic registry queries. |
| **Resources** | Find the port of a managed preview, open it or stop it, and see which checks are running. |

## Connect an agent

Use one connected checkout per agent. Run one of these examples from the Dispatch folder. Replace the sample path with your checkout, or copy a project-specific command from **Agent sources**.

| Client | First step |
| --- | --- |
| Codex | Start a task in the connected folder. Existing local sessions appear automatically. |
| Claude Code | `python3 dispatch.py agent launch claude /path/to/app` starts the installed client with temporary hooks. |
| DeepSeek TUI (Codewhale) | `python3 dispatch.py agent add deepseek /path/to/app` prints the [hooks to enable](docs/AGENTS-SETUP.md#deepseek-tui-and-codewhale). |
| Another CLI | `python3 dispatch.py agent run /path/to/app -- my-agent` observes a foreground command until exit. |
| Cloud worker | [Connect its trusted Git branch](docs/AGENT.md#cloud-branch) in a dedicated checkout. Incoming code can run as your user. |

Give the agent its usual task. Open **View result**. Client events show what the agent reported. **Project check** shows what Dispatch verified locally. Choose **Open preview** after it passes. Clients and model credentials are managed separately.

## Project status

[0.1.0-rc.9](docs/VERIFY.md) is a release candidate for macOS and Linux. Windows is unsupported. Dispatch is for one user on a trusted machine. Keep it on localhost. It does not host models, provision cloud agents or require their API keys.

**Updating from RC7 or RC8?** Stop the previous dashboard, extract RC9 into a new folder and run `python3 dispatch.py` there with the same user and state settings. Keep the old folder if you have custom commands or worktrees inside it. [Upgrade notes](docs/GUIDE.md#upgrading-from-rc7).

[User guide](docs/GUIDE.md) · [Architecture](docs/ARCHITECTURE.md) · [Design](docs/DESIGN.md) · [Contributing](CONTRIBUTING.md) · [MIT license](LICENSE)
