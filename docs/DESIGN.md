---
name: Dispatch
description: Follow local and cloud agents and review two Git worktrees.
colors:
  bg: "#080808"
  surface: "#1b1b1b"
  soft: "#2b2b2b"
  line: "#393939"
  ink: "#fafafa"
  muted: "#b5b5b5"
  faint: "#a2a2a2"
  hover: "#ffd6c3"
  focus: "#f3b99f"
  action: "#f3b99f"
  on-action: "#271b16"
  ok: "#78e6a9"
  wait: "#ffce72"
  bad: "#ff9b90"
  bg-light: "#f1f1ef"
  surface-light: "#ffffff"
  soft-light: "#e7e7e4"
  line-light: "#d5d5d2"
  ink-light: "#141414"
  muted-light: "#585858"
  faint-light: "#626262"
  hover-light: "#6d2b16"
  focus-light: "#a4421e"
  action-light: "#913e22"
  on-action-light: "#ffffff"
  ok-light: "#126541"
  wait-light: "#925300"
  bad-light: "#a63734"
  folder-orange: "#f3a681"
  folder-pink: "#dfaec1"
  folder-blue: "#9db8d3"
  folder-lime: "#d9ce93"
  folder-mint: "#9ec9b3"
  folder-violet: "#c3b4d7"
  folder-ink: "#111111"
  art-ground: "#141515"
  art-ink: "#dfdfdb"
  art-track: "#707475"
  art-tip: "#f3b99f"
  art-ground-light: "#ffffff"
  art-ink-light: "#292a29"
  art-track-light: "#b4b6b5"
  art-tip-light: "#c76139"
  preview-bg: "#ffffff"
  backdrop: "rgb(0 0 0 / .65)"
typography:
  caption: {fontSize: ".875rem", lineHeight: 1.4}
  ui: {fontSize: ".9375rem", lineHeight: 1.4}
  lead: {fontSize: "1.125rem", lineHeight: 1.4}
  section: {fontSize: "1.375rem", lineHeight: 1.2, letterSpacing: "-.025em"}
  project: {fontSize: "2.5rem", fontWeight: 400, lineHeight: 1.12, letterSpacing: "-.035em"}
  setup-compact: {fontSize: "1.75rem", lineHeight: 1.12, letterSpacing: "-.04em"}
  setup-wide: {fontSize: "3.25rem", lineHeight: 1.12, letterSpacing: "-.04em"}
  task: {fontSize: "1.625rem", fontWeight: 400, lineHeight: 1.12, letterSpacing: "-.03em"}
  body:
    fontFamily: '"Helvetica Neue", Helvetica, Arial, system-ui, sans-serif'
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.4
  reference:
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
    fontSize: ".9375rem"
    lineHeight: 1.5
rounded: {control: "999px", panel: "12px"}
spacing: {panel: "1.25rem", columns: ".5rem", controls: ".5rem"}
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

**First launch, 17 December 2026.** Lead with **Choose folder** and an explanation of what runs. Use the README branch drawing beside it on wide screens and above it on narrow screens. Give the graph an ink-on-paper version in the light theme. On a fresh profile with no sessions, use the whole workspace and offer agent setup and the optional demo in two quiet rows. As soon as sessions arrive, show them in the usual index. Always show index errors. After a successful connection, remove the welcome drawing and keep the demo in **More actions**.

**Checkout review, 17 December 2026.** A reviewer opening one connected project should reach its sessions, current evidence and preview without scrolling through unrelated folders. Put sessions before worktrees and commits. Show a project selector only where it offers a choice. Keep the checkout in report links, including when names collide. Hide empty filters and unsupported import instructions. Keep the last known report readable while returning from a session and check its freshness on return. Preserve expanded sections and keyboard focus during refresh. Agent sources opens above the page, follows the active checkout and closes on Escape.

**Development center, 17 December 2026.** The owner wants deeper project, agent, quality and version information in one place. Keep the compact project index, tight type, quiet navigation and distinct folder colors. Give Overview, Agents, Projects, Quality, Radar and Resources stable local URLs. From a project the reviewer can move between Git changes, matching sessions and evidence without selecting the folder again. A separate-tab site still deserves a useful overview. Use recorded activity and actual verification evidence when a live frame is unavailable. Never manufacture activity for decoration.

Use flat, aligned rows for long lists. The reviewer's next action, branch, revision and verdict should be readable at a glance. Status always has a text label. Distinguish an observed session, a check of the checkout, a cached Git reference and an imported package report. Report missing data honestly. Keep external queries and package installation outside the default dashboard.

**16 December 2026** · [Style tokens](../web/style.css) · [Session list](../web/sessions.js) · [Board behavior](../web/app.js)

**Visual direction, 16–17 December 2026.** The owner chose [PORTO ROCHA](https://www.portorocha.com/) for the visual language and [Astryx](https://astryx.atmeta.com/docs/layout) for precision. A compact index on the left faces the work on the right. Use a centered, tightly set wordmark, neutral fields, small gaps, unframed media and quiet captions. The brightest area should be the work itself. Project symbols are drawn locally and repeat across the session and its checkout. They help locate a project and never encode a check result. Keep the identity and controls legible with previews off. When a session has the name of a connected project but no matching checkout, outline its folder and label it **Unlinked**. Only exact matches count in the project summary.

Use the layout and spacing principles of the Astryx table filter and work item detail templates. Group related controls, align the sources, filter counts and matching rows, and give actions, current selection, focus and press distinct roles. Implement with native HTML and local styles so an unpacked ZIP stays self-contained. No reference artwork, fonts or component code ships.

**README, 17 December 2026.** Lead with what an engineer can verify and a direct ZIP download. Show the real interface in a short animation. Follow one session through a failed check, a correction and the checked preview. Label synthetic activity. Use the branching mark, high-contrast captions and static dashboard artwork for reduced motion. Keep the setup path readable with images disabled.

**Project identity and demo placement, 17 December 2026.** The owner wants the main screen to show real projects and agent work. Offer **Try demo** alongside folder selection until the first project connects. After that, keep all demo actions in **More actions** beside **Connect project**, even while adding a folder or after disconnecting the last project. The demo runs in its own tab. Keep it separate from the live index.

Use a flat folder silhouette with initials from the checkout name. Match the shape, letters and color across the session and project. A folder means a checkout. The branch symbol identifies the Git branch. Dots beside activity and checks carry state with text. A right arrow stays in Dispatch, a diagonal arrow opens a preview. Leave the two-column layout, themes and type intact.

**Launch decision, 16 December 2026.** The owner wants to see real agents automatically when opening Dispatch. Start a local Codex view. A single ordered list puts waiting chats and working agents above history. Keep project, branch, activity, active helper count and freshness in the row. Search and keyboard focus survive polling. Keep synthetic data behind an explicit demo action.

**Multiple agents, 16 December 2026.** The owner wants local and cloud agents to appear in the same list with their work, checks and previews. Identify the source on the project, in each session row and beside its timeline events. Keep Dispatch verification separate from the agent’s own reports. Search includes the agent name. Show the Codex deep link only for Codex sessions. Keep **Agent sources** in the masthead with status and setup instructions available on demand. The browser never configures hooks or approves an incoming cloud branch.

**Session review decision, 16 December 2026.** The owner wants to open previews and see stages and checks directly from the session. Selecting a row now opens [the session review](../web/review.js). Keep the direct link to Codex in the header. Give **Open preview** the primary action, keep its version and independent check nearby, and place the work timeline beside it. At narrow widths, stack result, checks and stages in that order. Show **Details** for sessions without a registered result and **View result** for registrations. Connection loss hides stale controls.

An engineer reviewing two changes needs to spot the open question, identify the exact checkout that passed and open either version. Keep each task’s branch, check and preview controls together. The masthead identifies synthetic demo tasks or local CLI reports.

**Independent launch, 16 December 2026.** The owner wants an engineer's own projects to be as clear as the demo. Start with **Choose folder** and keep **Try demo** secondary. Review the proposed launch and check actions in the dashboard. Keep a terminal option for custom commands or a desktop without a picker. Let the reviewer approve automatic checks and first preview startup independently.

**Project selection, 16 December 2026.** A reviewer should only need to choose a supported folder and approve the proposed commands. Keep both options enabled initially. The first successful check can start a preview even after the reviewer leaves the project view. Keep the app’s usual development port free.

**Connected projects, 16 December 2026.** With one project, show **Add worktree** and place controls next to the live app on wide screens. With two, align each branch, check, port and actions under its preview. Place the first waiting conversation above the cards. Offer a link from each project to its session. Keep a smoke check visibly distinct from a project check. Stack projects on a phone. Keep the larger single-project review one click away.

**Custom setup, 16 December 2026.** A valid Git folder without a recognized recipe should keep the dashboard open. Explain the missing commands in the terminal section. The user reviews and authorizes them in the terminal. The browser never supplies a launch command. Explain the initial check separately from future automatic checks. Clear the setup prompt after registration.

## Colors

The default is near-black with charcoal panels. Light mode uses a cool neutral ground and white panels. Peach marks the main action and keyboard focus on dark surfaces. Use deep copper for the same roles on light surfaces. Amber flags questions and outdated evidence. Green marks a passing check or a ready preview. Red signals failure. Label each state in words. Use the theme’s muted ink for secondary data and faint ink for placeholders. The six folder colors identify projects across themes. Pair them with dark lettering. Keep project colors on the folder silhouettes. Use a neutral header when project activity replaces a preview.

## Typography

Use the local Helvetica Neue stack throughout the interface. At the default browser size, reserve 14px for compact captions and counters. Use 15px for controls and metadata, 16px for reading and form inputs, and 18px for prominent rows. Use the 15px system monospace stack for file paths, branches, commits, ports and commands. Keep questions and notes within 56ch. Let long names wrap.

Reserve a fluid 28–52px heading for the first project on the welcome screen. Use 22px section headings and 26px task titles. Project headings scale from 26 to 40px and page titles from 32 to 40px. Keep the scale in rem so it follows the browser’s text settings. The lettering inside folder symbols scales with the SVG.

## Layout

**Narrow window review, 17 December 2026.** Lead with the selected project, its verdict and the preview action. At 390 × 844, aim to show the first event in a typical connected session. Keep the plan count visible and put revision, timing and commands under Details. Move the file tree after the feed. Keep long titles available in full on request. On Overview keep direct jumps to sessions and put Add worktree under More actions when space is limited. Route keyboard focus to the destination heading, restore the original link on return and keep the source panel close control in reach while it scrolls.

**Side by side** is the default. In the [Tidepool demo](../example/tide.html), the reviewer can read the time zone question, compare the peak and range markers and open either version without changing selection. Two equal columns share the available workspace. Pin the session tools above a scrollable list at desktop widths. Keep both columns independently reachable by keyboard. Place project identity, version, verdict and controls in a single caption next to the live view.

**Review** gives one task twice the width of its queue. The task board selects the first ready task with current files, falling back to the first task. Projects begins with the first connected checkout. The larger chart helps inspect the daily range, but reading the time zone question takes an extra click.

Below desktop width use document scrolling, stack the project and session areas and offer direct jumps between them. At 53rem and below, stack demo tasks with questions first. Review puts its queue above the selected task. At the smallest widths, wrap controls, keep project titles readable and use one column for the task and its check.

## Components

- **Handoff.** Lead with status and task title. Show the branch, short commit and any edits above the check. Expand the verdict for the worktree, checked commit, file fingerprint and timing.
- **Preview.** Show live, passive views of embeddable local pages. Offer a separate tab for interaction and explain framing restrictions. Remove a stale view immediately on detection. Keep the port and **Stop** beside the primary action. If a new tab is blocked, open the preview in the current tab.
- **Failure.** Give **Run check** the primary treatment for a failed or outdated check in a connected project. Show the affected step, cause and next action. Use safe summaries and omit raw logs.
- **Feedback.** Give controls at least 44px of height and a 3px focus outline. Use 160ms transitions and briefly highlight the changed action row (280ms). Skip both with reduced motion.

## Do's and Don'ts

**Kept.** Show the question and check result independently. A task may need a human decision even when all checks pass.

**Rejected for this board.** A combined activity and diagnostics feed buries the question. Keep paths and timestamps in the check details. Use the running previews for comparison. Leave screenshot galleries and pixel baselines out of the review workflow.

### Acceptance

- Keyboard-test all six sections and their disclosures. Use 320 × 568, 390 × 844, 667 × 320 and a wide desktop with normal and enlarged text up to 200%. Check that session titles and times do not collide. In a short landscape window, tab through every client summary in Agent sources and verify focus stays below its pinned heading. Return to the original action with Escape.
- Open a connected session in Safari, switch themes, inspect its plan and check, open its preview, then follow the history link back. Check that the selected folder and the preview agree. Reopen the session with a narrow window and check Details, long titles, file links, back navigation and focus.

- Connect the first project while a demo is open. Find **Open demo** and **End demo** in **More actions**. Check Escape, focus after refresh, setup for a second folder, disconnection of the last folder and a restart. Only a fresh profile should show the welcome illustration.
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

17 December 2026 · “А в самом приложении эта желто-синяя иллюстрация осталась? Давай там тоже приведи всё к единому стилю”. Retire the blue and yellow stripes from first launch. Carry the graphite, ivory and peach of the README into setup and both Tidepool previews. Preserve text and distinct colors for pass, wait and fail.

17 December 2026 · “Это желто синяя вырвиглазная иллюстрация очень плохая”. Keep the README masthead quiet. Set the wordmark and a thin Git graph on one graphite field. A single muted peach commit picks up the color of the preview below. Reserve motion for the product walkthrough.

17 December 2026 · “много мусора и бесполезной информации” and “косячными раскрытиями”. Avoid a redundant single-project rail, an oversized activity chart, repeated verdicts, setup panels that push the page away and disclosures that close on refresh.

17 December 2026 · “На главном экране хочу видеть только реальные проекты и работу агентов”. Keep the demo out of the connected dashboard and additional folder form. “Менее нейрослопно” — avoid interchangeable abstract badges for project identity.

16 December 2026 · A rolling list of generic tool labels as the primary work history. The owner could not identify the work or determine what had passed. Keep the state visible while waiting for recognizable evidence.
