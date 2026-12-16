# Security and privacy

Dispatch is a single-user review tool for a trusted workstation. Use the most recent candidate. No long-term support policy or third-party security certification exists.

## Before connecting a checkout

- Review its contents, Git configuration, dependency scripts and the exact commands shown in the terminal. Connection authorizes local execution as you, including future edits. A checkout can read your files and use the network. Only connect projects and agents you trust.
- Use `--no-auto` to check only on connection and explicit requests. Use `inspect` to read suggestions without starting commands. Disconnect before checking out untrusted changes. Stop the dashboard first if a check is in progress. Disconnecting forgets the registration and leaves files, branches and historical check records on disk.
- Use a dedicated test account for sensitive work. Keep credentials out of commands, paths, plan text, labels and review instructions. Filters catch only some patterns. The detector never installs dependencies. Offline npm settings do not isolate arbitrary programs.
- Serve a dedicated public directory on 127.0.0.1. The included HTML server limits file types and paths. It cannot identify private content inside an allowed file. An app's own server has its own access rules.
- Keep the dashboard and previews local. Never bind a preview to all interfaces, forward a port or place the dashboard behind a public proxy. The browser checks are no protection against another process on your machine.

## Local data

The default dashboard reads the local Codex index and bounded event tails. Session names, project labels, plans and other metadata can be sensitive. The browser can see them. Avoid screen sharing or screenshots of live sessions. Use the standalone demo for demonstrations. The optional companion is disabled unless an absolute directory is configured.

Private state uses owner-only directories and files. Only the CLI records paths and launch commands. Connected checks retain their command arguments for subsequent runs. Session reports retain preview arguments and check evidence. The UI never needs the application's command strings. The source fingerprint excludes ignored files and external dependencies. Treat a passing result as evidence of the configured check at the time shown.

## Reporting a problem

Use the repository's private vulnerability reporting channel if enabled. Otherwise ask the maintainer for a private channel in a public issue without disclosing details. Provide the affected version, OS, expected behavior and a minimal reproduction with an invented checkout. Do not send live session files, private registry data, environment dumps, tokens or screenshots containing real projects.
