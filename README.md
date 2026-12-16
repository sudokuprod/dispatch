# ![Dispatch](docs/dispatch.svg)

**Review your coding agents’ work in one local dashboard.** See what changed, which checks passed and how the app looks. Compare two Git branches side by side, each with its own preview and port.

**[Download Dispatch for macOS or Linux (ZIP)](https://github.com/sudokuprod/dispatch/releases/download/v0.1.0-rc.10/dispatch-0.1.0-rc.10.zip)** · [Quick start](#quick-start) · [Agent setup](#connect-an-agent) · [SHA-256](https://github.com/sudokuprod/dispatch/releases/download/v0.1.0-rc.10/dispatch-0.1.0-rc.10.zip.sha256) · [Verify RC10](docs/VERIFY.md)

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/projects.png">
  <img src="docs/dispatch.gif" alt="Two Tidepool previews. The agent finishes, a local assertion fails, then the corrected version passes and is ready to preview." width="100%">
</picture>

*Dispatch running on two local Git checkouts with simulated Codex sessions. The previews, failed check and successful retry are real.* [View the full dashboard](docs/projects.png)

## Quick start

You need **Python 3.9+ with SQLite**, **Git 2.28+** and a browser. Dispatch runs on macOS and Linux using the Python standard library. The demo needs no agent, account or API key.

1. Download [`dispatch-0.1.0-rc.10.zip`](https://github.com/sudokuprod/dispatch/releases/download/v0.1.0-rc.10/dispatch-0.1.0-rc.10.zip) and extract it. If you already cloned this repo, use that folder.
2. Open a terminal in the folder containing `dispatch.py` and run

   ```sh
   python3 dispatch.py
   ```

3. Keep the terminal open. Your browser opens on `127.0.0.1`. Select **Choose folder** for [your project](#connect-a-project). To explore without connecting a folder, select **Try demo** for [two sample branches](#try-the-demo).

Press **Ctrl+C** in the terminal to stop Dispatch and its managed previews.

## Connect a project

Choose a trusted Git repository with at least one commit and its dependencies installed. Dispatch recognizes static HTML and common Next.js, Vite and Astro projects. For another stack or a desktop without a folder picker, see [terminal setup](docs/GUIDE.md#start-with-a-folder).

1. Select **Choose folder**. Already connected a project? Use **Connect project** or **+** on a narrow screen.
2. Review the suggested check and preview commands. Leave both options enabled for automatic checks and the first preview. **Trust and connect** authorizes project code to run as your user, including future edits. [Review the permissions](SECURITY.md).
3. When the check passes, choose **Open preview**. If it fails, open **Quality** to inspect the failure. Fix the issue and select **Run check**.

**Try it with Codex.** Give Codex an ordinary task in that folder, such as “Add a clear button to the search field and test it.” Open its session in **Agents**. Follow the file edits and tests under **Work stages**. When Dispatch recognizes the completed turn, it checks the matching checkout. Choose **View result** from the session list, then **Open preview** to try the change. [Missing a result?](docs/GUIDE.md#attach-a-result-from-a-real-agent)

**Done** means the agent finished its turn. **Project check passed** means the approved command succeeded on that version of the files. A tracked edit makes the old result stale, even before a commit. Check the [suggested command](docs/GUIDE.md#what-runs) to see whether it runs tests, a build or a smoke check.

## Connect an agent

Dispatch reads compatible local Codex sessions automatically. For other clients, open **Agent sources**, select your project and follow the setup instructions. Keep Dispatch running while the agent works.

| Source | How to connect | What you can see |
| --- | --- | --- |
| [Codex](docs/GUIDE.md#review-codex-sessions) | Use the same local Codex home | Sessions, plans, recognized edits and test results |
| [Claude Code](docs/AGENTS-SETUP.md#claude-code) | Launch the installed client with temporary hooks | Turns, permission requests, edits and shell checks |
| [DeepSeek TUI / Codewhale](docs/AGENTS-SETUP.md#deepseek-tui-and-codewhale) | Enable the generated hooks | Turn events, shell results and Git changes |
| [Another CLI](docs/AGENT.md#local-command) | Run it through Dispatch | Process status and changes in the checkout |
| [Cloud agent](docs/AGENT.md#cloud-branch) | Follow a trusted Git branch in a dedicated checkout | Commits and files after each push |
| [Custom integration](docs/AGENT.md#custom-event-stream) | Send JSON lines from an adapter | The events your integration reports |

Using DeepSeek through another client? [Connect the client that edits your files](docs/AGENTS-SETUP.md#deepseek-as-the-model). Your client handles model access and credentials.

Cloud branches require Git 2.29+. **Only follow branches whose writers you trust.** Incoming code can execute locally with your permissions.

## Compare two agents

Choose **Add worktree** to create a second folder from the selected commit. Prepare its dependencies, then give one folder to each agent. Separate folders let Dispatch match each result to the right files.

Open **Side by side** to compare both versions. Select **Review** to focus on one. **Stop** closes only that preview.

| To answer this question | Open |
| --- | --- |
| Which agent needs my input? | **Overview** for waiting sessions and live previews |
| What did the agent edit or retry? | [**Agents**](docs/GUIDE.md#read-the-activity-feed) for the session timeline |
| Which files differ from HEAD? | [**Projects**](docs/INSIGHTS.md) for Git changes, commits and worktrees |
| Did this checkout pass? | **Quality** for the approved command, revision and check history |
| Which versions does the lockfile pin? | [**Radar**](docs/RADAR.md) for requested and locked versions, plus optional npm reports |
| What’s still running? | **Resources** for active checks, preview ports and stop controls |

## Try the demo

Run this in a writable copy of the Dispatch folder and open the printed address.

```sh
python3 dispatch.py demo
```

Dispatch creates a sample Git repo and runs two real previews. Tasks and tide measurements are fictional. This mode leaves your Codex sessions alone.

1. Find the time zone question under **Next high tide**.
2. Stop that preview. Open **Daily tidal range** and reload it. The second version stays live.
3. [Edit a sample file](docs/GUIDE.md#try-two-worktrees-in-one-command) and watch only its check become outdated.

![Tidepool demo board with two previews, separate ports and a time zone question.](docs/demo.png)

[Watch the 34-second demo](docs/demo.mp4) · [Follow the walkthrough](docs/GUIDE.md#try-two-worktrees-in-one-command)

Press **Ctrl+C** to stop. Run the same command to resume, or move `.dispatch-demo` to the Trash to discard the sample. In the main dashboard, **Try demo** moves to **More actions** once you connect a project.

## Release and support

**0.1.0-rc.10** is a release candidate for one user on a trusted workstation. Keep Dispatch on localhost. Windows is unsupported. Client event formats can change, and some commands provide no reliable outcome.

**Upgrading from RC7 or RC8?** Stop the previous dashboard, extract the new ZIP into a separate folder and use the same user and state settings. Keep the old folder if it contains worktrees or custom commands. [Upgrade notes](docs/GUIDE.md#upgrading-from-rc7)

[User guide](docs/GUIDE.md) · [Troubleshooting](docs/GUIDE.md#limits-and-troubleshooting) · [Architecture](docs/ARCHITECTURE.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [MIT license](LICENSE)
