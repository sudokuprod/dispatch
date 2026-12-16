# Connect Claude Code or DeepSeek

Choose the client that edits your files. For DeepSeek models, use the [Claude Code](#claude-code), [Codewhale](#deepseek-tui-and-codewhale) or [Codex](#deepseek-as-the-model) instructions for that client. Dispatch needs no model API key.

## Connect the checkout once

Run `python3 dispatch.py` from the Dispatch folder and keep it running. [Connect a trusted Git checkout](GUIDE.md#connect-a-project) with **Check when a connected agent finishes** enabled. Review the project commands first. They run with your permissions, including after future edits. Use a separate checkout per active agent.

Open a second terminal in the Dispatch folder. Replace the example path with the same checkout.

```sh
project='/path/to/project'
```

If you use `DISPATCH_RESULTS_DIR`, export the same absolute directory for the dashboard, setup commands and client. Regenerate hooks if Python or Dispatch moves. The commands contain absolute paths.

## Claude Code

If Claude Code is already installed on PATH, open a fresh session with temporary settings. Use a checkout without existing Dispatch hooks to avoid duplicate events.

```sh
python3 dispatch.py agent launch claude "$project"
```

The command starts your installed client in the connected folder. It leaves a Dispatch source enabled and does not edit Claude settings. To review the settings first, inspect the generated JSON and pass it to [`--settings`](https://code.claude.com/docs/en/cli-reference).

```sh
settings=$(python3 dispatch.py agent add claude "$project")
printf '%s\n' "$settings"
```

```sh
(cd "$project" && claude --settings "$settings")
```

For persistent setup, merge the hook entries into `.claude/settings.local.json` in the checkout, then restart without the flag. Keep existing settings and hooks. Reprint the JSON with `python3 dispatch.py agent config claude`.

[Claude Code hooks](https://code.claude.com/docs/en/hooks) report turns, permission requests, supported file edits and Bash results. Dispatch skips subagent tool events. A command with no exit code can show an unknown outcome.

## DeepSeek TUI and Codewhale

The `deepseek` adapter targets interactive [Codewhale](https://github.com/codewhale-hq/Codewhale/blob/main/docs/HOOKS.md), formerly [DeepSeek-TUI](https://github.com/deepseek-ai/awesome-deepseek-agent/blob/main/docs/deepseek-tui.md). Headless `exec` lacks the full TUI lifecycle.

```sh
python3 dispatch.py agent add deepseek "$project"
```

This prints user-level TOML. Choose **one** setup.

- **One checkout.** Generate project TOML with `python3 dispatch.py agent config deepseek --project`. Merge those `[[hooks]]` entries into the checkout’s `.codewhale/hooks.toml`. Enable hooks in your own config. In the trusted workspace run `/hooks review`, inspect the commands and use `/hooks approve <digest>` with the displayed digest. File changes require fresh approval.
- **User configuration.** Merge the first command’s `[hooks]` settings and `[[hooks.hooks]]` entries into `~/.codewhale/config.toml`. Preserve existing hooks and avoid duplicate tables. Reprint with `python3 dispatch.py agent config deepseek`. [`codewhale --config /absolute/path/config.toml`](https://github.com/codewhale-hq/Codewhale/blob/main/docs/CONFIGURATION.md) selects a separate, complete configuration. Preserve provider and permission settings there too.

Restart `codewhale` in the checkout and inspect `/hooks`. Dispatch reads version 1 shell execution receipts from the workspace root and checks Git changes at turn completion.

## DeepSeek as the model

Configure model access in your client. Review provider settings and scripts before applying them. The client can send code and prompts to the selected provider.

- [DeepSeek through Claude Code](https://api-docs.deepseek.com/quick_start/agent_integrations/claude_code/) uses the Claude hooks above.
- [DeepSeek through Codex](https://api-docs.deepseek.com/quick_start/agent_integrations/codex/) uses [automatic local discovery](GUIDE.md#review-codex-sessions) with a compatible index and events. If you set `CODEX_HOME`, point Dispatch at the same directory.

## Verify and remove

Check **Agent sources** and give the client a normal task. Open the new session’s **Work stages**. After a recognized completion, Dispatch runs the approved check on the matching version. For hook sources, a successful automatic check starts the preview. Choose **Open preview**.

No session? Check the folder, state directory and hook paths. After reconnecting a checkout, remove the previous source and bind it again. Hooks observe new work only. Dispatch ignores malformed hook messages and payloads over 1 MiB.

To remove a source, exit the client and remove only the Dispatch hook entries or temporary flags. Use the source ID from the first column below.

```sh
python3 dispatch.py agent list
python3 dispatch.py agent remove SOURCE_ID
```

Removal forgets the source and its recorded sessions. The project stays connected. To stop project checks too, use `python3 dispatch.py disconnect "$project"`.
