# Project and check history

Select a connected checkout to see how its working files differ from the current Git commit and which revisions Dispatch has actually checked. Two checkouts on the same commit can have different files, checks and previews.

## Reading Git activity

- A path can have both staged and unstaged changes. Untracked files and unresolved conflicts have their own counts. Renames appear as a deletion and an addition.
- Line totals compare the working files with HEAD in a single diff. Staging and then undoing a change can leave both kinds of activity with no net change. The totals cover up to 60 visible tracked text files. A binary file, a conflict, an untracked path or a hidden filename can leave the line count incomplete.
- The eight most recent commits show their hashes and timestamps. Ahead and behind refer to the **local copy** of the upstream branch. Dispatch does not fetch while preparing this report. If you need fresh remote information, update the tracking refs with your usual Git workflow.
- On Git 2.35 and newer, the report lists up to 16 worktrees, including the current checkout. Branch labels, commit hashes, lock state and stale registration flags come from Git metadata. Listing a second worktree never connects it or authorizes commands there. Older Git versions can omit this list.
- The report filters hidden and potentially sensitive paths. Names and counts can still reveal details of your project. Review the screen before sharing it. Absolute paths, lock reasons, author details, commit messages and diff contents stay off the dashboard.

## Reading check history

Dispatch keeps up to **30 completed project checks** per approval, newest first. An automatic check is one triggered by an agent completion. A setup check or manual retry can have no session. The session feed only uses its own check history. Changing the connected folder or approving a new recipe starts a new project history.

Each entry gives an outcome, start time and duration. Where available, it also records the revision, whether the working tree had edits, a session identifier and recognized test counts. A missing test count means the tool did not provide a recognized summary. Even a passing check only covers the command you approved. The label describes a known tool or script. Inspect the project's configuration for the full command and options.

Only the current check can enable a preview. The history omits checks that were interrupted or whose files changed during the run. A running check retains earlier results, even if the process stops. A matching commit alone cannot establish that the current files passed. Use **Run check** after an edit.

Upgrading from an older build preserves any available per-session history for the same approval. Older records can lack a revision, trigger or test count. Dispatch does not infer missing evidence. The report is local to this workstation. It does not import checks from a hosted CI service.
