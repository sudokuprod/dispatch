# Security and privacy

Dispatch is a single-user review tool for a trusted workstation. Use the most recent candidate. No long-term support policy or third-party security certification exists.

## Before connecting a checkout

- Review its contents, Git configuration, dependency scripts and the proposed actions in the confirmation dialog or terminal. The dialog labels built-in static serving and smoke checks in plain English. Connection authorizes local execution as you, including future edits. A checkout can read your files and use the network. Only connect projects and agents you trust.
- Clear **Check when a connected agent finishes** or use `connect --no-auto` to check only on connection and explicit requests. Use `inspect` to read suggestions without starting commands. Disconnect before checking out untrusted changes. Stop the dashboard first if a check is in progress. Disconnecting forgets the registration and leaves files, branches and historical check records on disk.
- Use a dedicated test account for sensitive work. Keep credentials out of commands, paths, plan text, labels and review instructions. Filters catch only some patterns. The detector never installs dependencies. Offline npm settings do not isolate arbitrary programs.
- Serve a dedicated public directory on 127.0.0.1. The included HTML server limits file types and paths. It cannot identify private content inside an allowed file. An app's own server has its own access rules.
- Keep the dashboard and previews local. Never bind a preview to all interfaces, forward a port or place the dashboard behind a public proxy. The browser checks are no protection against another process on your machine.

## Agent connections

- Native hooks run locally as the client user. Generate them in a trusted, stable Dispatch folder. Commands include absolute local paths. Keep generated configuration out of version control. The foreground launcher passes the terminal and user environment to your installed client. Each client controls what it sends to its provider.
- Local adapter events are claims. Another process with access to the same account could submit them. A completion may trigger the already approved checkout commands. Only Dispatch’s own fresh check controls a preview. The dashboard accepts no hook payloads, repository addresses or shell commands.
- Cloud mode uses **outbound Git access** to the chosen remote while the dashboard runs. Before trusting a branch, review who can push there and the code they can change. Incoming changes may execute immediately as your user, including through a live development server. Branch pinning and fast-forward checks protect continuity, not code safety. Use an isolated account or VM. Never point it at unknown contributions. Review changes manually if this level of trust is inappropriate.
- To revoke access, stop the dashboard and any foreground clients, remove the source with `agent remove`, remove your client hooks and disconnect the project. Removing a source cannot undo a checkout update or terminate a command already running.

## Browser controls

Only a local folder picker or the CLI supplies a path. A proposal expires after five minutes. The dashboard can confirm or cancel it once. Custom commands require the CLI. Creating a worktree writes a sibling checkout, creates a branch and authorizes the same commands there. The dashboard can check, start and stop trusted projects. Origin checks and one-use tickets do not authenticate other local processes.

Treat the preview like visiting the app locally. A passive frame still runs JavaScript and can issue network requests or access the app’s own storage. Cookies on one host may span ports. The dashboard and app are separate origins. Dispatch does not bypass framing headers. Use a separate browser profile for sensitive work. **Open preview** opens an interactive page with its own permissions.

## Local data

The default dashboard reads the local Codex index and bounded event tails. Session names, project labels, plans and other metadata can be sensitive. The browser can see them. Work stages also exposes filtered relative filenames, change counts, check labels, timings and fixed diagnostic categories. Sensitive filenames may evade the filter. Review the screen before sharing it. Command arguments, patches and raw output are excluded from feed responses. Avoid screen sharing or screenshots of live sessions. Use the standalone demo for demonstrations. The optional companion is disabled unless an absolute directory is configured.

Private state uses owner-only directories and files. The local service records approved paths and commands. Connected checks retain their command arguments for subsequent runs. Session reports retain preview arguments and check evidence. The pending proposal shows suggested actions. Failure summaries can include an exit code, test counts or a line number. Raw check output is discarded. The source fingerprint excludes ignored files and external dependencies. Treat a passing result as evidence of the configured check at the time shown.

The local project reports can show relative filenames, branch and tracking names, revision IDs, timestamps, package names, versions and check counts. Review them before sharing a screenshot. File contents, commit messages and arbitrary command arguments are excluded from these reports. Project history retains up to 30 completed runs per approval. Legacy records can have fewer fields.

Radar reads local files. A CLI import saves selected package metadata and a fingerprint under the private state directory. Keep report exports outside the repository. Producing a new report with a package manager may send dependency data to a registry. Dispatch never performs that step for you.

## Reporting a problem

Use the repository's private vulnerability reporting channel if enabled. Otherwise ask the maintainer for a private channel in a public issue without disclosing details. Provide the affected version, OS, expected behavior and a minimal reproduction with an invented checkout. Do not send live session files, private registry data, environment dumps, tokens or screenshots containing real projects.
