---
name: Dispatch
description: Follow local and cloud agents and review two Git worktrees.
colors:
  bg: "#191b1f"
  surface: "#22252a"
  soft: "#2b2f36"
  line: "#393e46"
  ink: "#f0f2f5"
  muted: "#b1b8c2"
  action: "#b5cfea"
  on-action: "#152537"
  ok: "#88d9b3"
  wait: "#f5c074"
  bad: "#ffa8a0"
  bg-light: "#f5f3ee"
  surface-light: "#fffefa"
  soft-light: "#eeeee9"
  line-light: "#d8d8d1"
  ink-light: "#1c232b"
  muted-light: "#515c66"
  action-light: "#3c5571"
  on-action-light: "white"
  ok-light: "#126541"
  wait-light: "#925300"
  bad-light: "#a63734"
typography:
  project: {fontSize: "2.75rem", fontWeight: 630, lineHeight: 1.12, letterSpacing: "-.038em"}
  task: {fontSize: "1.75rem", fontWeight: 630, lineHeight: 1.12, letterSpacing: "-.03em"}
  body:
    fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif'
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.5
  reference:
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
    fontSize: ".875rem"
    lineHeight: 1.5
rounded: {control: "9px", panel: "16px"}
spacing: {panel: "1.65rem", columns: "1.4rem", controls: ".5rem"}
components:
  preview-button:
    backgroundColor: "{colors.action}"
    textColor: "{colors.on-action}"
    rounded: "{rounded.control}"
    padding: ".5rem 1.15rem"
  task-panel:
    backgroundColor: "{colors.surface}"
    rounded: "{rounded.panel}"
---

# Dispatch review board

## Overview

**16 December 2026** · [Style tokens](../web/style.css) · [Session list](../web/sessions.js) · [Board behavior](../web/app.js)

**Launch decision, 16 December 2026.** The owner wants to see real agents automatically when opening Dispatch. Start a local Codex view. A single ordered list puts waiting chats and working agents above history. Keep project, branch, activity, active helper count and freshness in the row. Search and keyboard focus survive polling. Keep synthetic data behind an explicit demo action.

**Multiple agents, 16 December 2026.** The owner wants local and cloud agents to appear in the same list with their work, checks and previews. Identify the source on the project, in each session row and beside its timeline events. Keep Dispatch verification separate from the agent’s own reports. Search includes the agent name. Show the Codex deep link only for Codex sessions. Keep **Agent sources** in the masthead with status and setup instructions available on demand. The browser never configures hooks or approves an incoming cloud branch.

**Session review decision, 16 December 2026.** The owner wants to open previews and see stages and checks directly from the session. Selecting a row now opens [the session review](../web/review.js). Keep the direct link to Codex in the header. Give **Open preview** the blue primary action, keep its version and independent check nearby, and place the work timeline beside it. At narrow widths, stack result, checks and stages in that order. Show **Details** for sessions without a registered result and **View result** for registrations. Connection loss hides stale controls.

An engineer reviewing two changes needs to spot the open question, identify the exact checkout that passed and open either version. Keep each task’s branch, check and preview controls together. The masthead identifies synthetic demo tasks or local CLI reports.

**Independent launch, 16 December 2026.** The owner wants an engineer's own projects to be as clear as the demo. Start with **Choose folder** next to **Try demo**. Review the proposed launch and check actions in the dashboard. Keep a terminal option for custom commands or a desktop without a picker. Let the reviewer approve automatic checks and first preview startup independently.

**Project selection, 16 December 2026.** A reviewer should only need to choose a supported folder and approve the proposed commands. Keep both options enabled initially. The first successful check can start a preview even after the reviewer leaves the project view. Keep the app’s usual development port free.

**Connected projects, 16 December 2026.** With one project, show **Add worktree** and place controls next to the live app on wide screens. With two, align each branch, check, port and actions under its preview. Place the first waiting conversation above the cards. Offer a link from each project to its session. Keep a smoke check visibly distinct from a project check. Stack projects on a phone. Keep the larger single-project review one click away.

**Custom setup, 16 December 2026.** A valid Git folder without a recognized recipe should keep the dashboard open. Explain the missing commands in the terminal section. The user reviews and authorizes them in the terminal. The browser never supplies a launch command. Explain the initial check separately from future automatic checks. Clear the setup prompt after registration.

## Colors

Graphite is the default. The light theme uses warm paper and brighter task panels. Blue marks the main action, keyboard focus and review readiness. Amber flags questions and outdated evidence. Green marks a passing check or a ready preview. Red signals failure. Label each state in words.

## Typography

Use the system sans serif for project and task titles. Limit the width of questions and review notes to 56ch. Use monospace for branches, commits, ports and check details. Let long names wrap.

## Layout

**Side by side** is the default. In the [Tidepool demo](../example/tide.html), the reviewer can read the time zone question, compare the peak and range markers and open either version without changing selection. Two equal columns align the preview controls on a board up to 72rem wide.

**Review** gives one task twice the width of its queue. The task board selects the first ready task with current files, falling back to the first task. Projects begins with the first connected checkout. The larger chart helps inspect the daily range, but reading the time zone question takes an extra click.

At 53rem and below, stack tasks with questions first. Review puts its queue above the selected task. Project and task titles shrink to 2.125rem and 1.5rem.

## Components

- **Handoff.** Lead with status and task title. Show the branch, short commit and any edits above the check. Expand the verdict for the worktree, checked commit, file fingerprint and timing.
- **Preview.** Show live, passive views of embeddable local pages. Offer a separate tab for interaction and explain framing restrictions. Remove a stale view immediately on detection. Keep the port and **Stop** beside the primary action. If a new tab is blocked, open the preview in the current tab.
- **Failure.** Show the affected step, cause and next action next to **Run check**. Use safe summaries and omit raw logs.
- **Feedback.** Give controls at least 44px of height and a 3px focus outline. Use 160ms transitions and briefly highlight the changed action row (280ms). Skip both with reduced motion.

## Do's and Don'ts

**Kept.** Show the question and check result independently. A task may need a human decision even when all checks pass.

**Rejected for this board.** A combined activity and diagnostics feed buries the question. Keep paths and timestamps in the check details. Use the running previews for comparison. Leave screenshot galleries and pixel baselines out of the review workflow.

### Acceptance

- Begin with no session index. Open and end the disposable demo. Review a proposal, cancel once and then approve it. Create a second checkout via **Add worktree**. Inspect both cards and test the waiting link with the keyboard. Start both previews, open one from the associated session, edit its source, recheck, restart and stop it. Confirm the other still responds.

- Open **Agent sources**, inspect enabled, inactive and unavailable sources, expand setup instructions with the keyboard and dismiss them. Filter a synthetic mixed list by agent name, review a local agent and a cloud agent and compare their events to the Dispatch check. Verify that only Codex has a chat link, including after navigating back and opening a different session.
- Open the session list with a changing synthetic index. Check sorting, search, missing logs, empty and disconnected states, automatic recovery and keyboard focus when a row moves. Keep real conversations out of captures.
- Compare both layouts in both themes at 1600, 1000 and 390px. Try long names, enlarged text and keyboard navigation. Keep focus visible across updates.
- Start both previews. Stop one and verify the other still opens. Check launch progress, failure and retry.
- Edit a checked file. Replace the old pass with **Check outdated**. Require a fresh check before opening and offer **Restart** if the preview still serves older files.
- When offline, mark the check unavailable and disable preview actions. On an empty board, show the command to create the first task.

**Two-agent review, 16 December 2026.** A reviewer opening a session needs the latest turn’s work and the check for that checkout. Keep earlier updates in a collapsed **Update history**. Show **Setup needed** in a neutral style until the local tools are available. Then offer **Run check** as the primary action. Reserve a failed check for a command that actually ran.

**Automatic activity feed, 16 December 2026.** A reviewer needs to see which files changed, which checks ran and whether a previous failure passed on retry without prompting the agent to report progress. Keep the primary preview action next to the current verdict. Show the newest seven events first with their source and time, let the reviewer expand the rest, and preserve focus across refreshes. Use filenames, line counts and fixed diagnostic labels. Never put command lines, patches or transcripts on the screen. Keep the structured plan and explicit updates separate.

### Rejected

16 December 2026 · A rolling list of generic tool labels as the primary work history. The owner could not identify the work or determine what had passed. Keep the state visible while waiting for recognizable evidence.
