# Source and distribution review

This release candidate starts with a new Git history. An existing private dashboard informed the workflow, review hierarchy, and regression scenarios. No source file, commit, configuration, agent rule, registry, credential, conversation, third-party skill or journal was imported. The product has its own English implementation and synthetic example.

The exact archive allowlist is [FILES in the builder](../tools/release.py). The builder reads ordinary blobs from a clean Git revision and adds one generated file, `REVISION`. It refuses extra tracked paths, missing entries, links, skipped files and a dirty checkout. It writes a ZIP with fixed timestamps and Unix modes, then writes the digest beside the archive. A digest only establishes identity relative to a trusted copy of that digest.

| Files | Origin and distribution |
| --- | --- |
| CLI, `Dispatch.command` and `dispatch_core/` | New shell launcher and Python source. Python standard library and the installed Git executable. The optional folder chooser calls system-provided osascript, Zenity, KDialog or Tk. The optional local index and event files stay outside the release. |
| `web/` | New HTML, JavaScript, CSS and inline SVG paths. System fonts. No CDN or bundled library. |
| `example/` | Original synthetic Tidepool HTML, chart geometry, sample values and validation code. |
| `docs/dispatch.gif` | Original animated walkthrough using cropped RC10 browser captures, captions and the Dispatch mark. Codex activity is scripted. The two local Git copies, HTTP previews, deliberate assertion failure and successful retry are real. |
| `docs/dispatch.svg` | Original vector paths for the Dispatch mark, lettering and Git branch diagram. No external fonts or images. |
| `docs/demo.png` | Browser capture of the live synthetic board. |
| `docs/sessions.png`, `docs/review.png` | Browser captures with an invented Codex index and scripted events. The session preview uses a real disposable Git checkout of the sample app and its local project check. |
| `docs/diagnosis.png` | A synthetic session with an intentional assertion failure in the temporary checkout. |
| `docs/walkthrough.gif` | Eight browser captures of that board and its second preview, encoded as a short GIF. Only the demo checkout was edited. |
| `docs/projects.png` | Synthetic Codex metadata, two checked Git copies of Tidepool with separate local branches and live previews captured in a browser. |
| `docs/demo.mp4` | Original screen recording of the synthetic demo with captions. An offline script edits one worktree and reruns the check off screen. No third-party footage, music or voices. |
| Issue forms and pull request template | Original contribution prompts. |
| `.github/workflows/` | Verification workflow for the public repository. Uses Git and runner-provided system tools. |
| `tests/`, `tools/` | New local tests, offline runner and source builder. |
| Markdown and ignore rules | New project documentation and repository hygiene. |

The browser, automation runner, accessibility scanner and GIF encoder used for documentation and review are development tools. Their packages, fonts and source code are absent from this distribution. Python and Git are prerequisites supplied by the operator.

## License

The maintainer approved the [MIT License](../LICENSE) for this candidate on 16 December 2026. Copyright (c) 2026 Dispatch contributors.
