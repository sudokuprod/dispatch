"""Replay synthetic desktop and CLI journals. No live Codex state is needed."""

import json
from unittest.mock import patch

from dispatch_core.activity_feed import WorkFeed
from dispatch_core.file_events import file_event
from tests.test_live import LiveCase, PRIVATE


class ActivityFeedTest(LiveCase):
    def setUp(self):
        super().setUp()
        self.initialize()
        self.owner, self.log = self.thread()
        self.root_dir = str(self.root / "sample-app")
        self.feed = WorkFeed(self.codex / "sessions")

    def record(self, kind, n=0, **extra):
        payload = dict(type=kind, **extra)
        event = dict(type="event_msg", payload=payload, timestamp=f"2026-03-04T12:00:{n:02d}Z")
        with self.log.open("a", encoding="utf-8") as out:
            out.write(json.dumps(event) + "\n")

    def command(self, n, code, name=None, suffix="", **extra):
        item = dict(type="CommandExecution", id=name or str(n), cwd="file://" + self.root_dir,
                    command=["/bin/zsh", "-lc", "pnpm run test" + suffix],
                    exit_code=code, status="failed" if code else "completed",
                    aggregated_output=PRIVATE + ("\nTests  1 failed | 6 passed (7)" if code
                                                 else "\nTests  7 passed (7)"),
                    duration={"secs": 1, "nanos": 23000000})
        self.record("item_completed", n, item=dict(item, **extra))

    def edit(self, n, path="src/views/редактор.tsx", name=None):
        change = dict(type="update", unified_diff="@@ -1 +1,2 @@\n-" + PRIVATE + "\n+one\n+two")
        self.record("item_completed", n, item=dict(type="FileChange", id=name or str(n),
                    status="completed", changes={self.root_dir + "/" + path: change},
                    stdout=PRIVATE, stderr=PRIVATE))

    def read(self, history=()):
        feed = self.feed.read(self.log, self.root_dir, self.owner, history)
        public = json.dumps(feed)
        for text in (PRIVATE, str(self.root), self.owner, "aggregated_output", "unified_diff", "call_id"):
            self.assertNotIn(text, public)
        return feed["entries"]

    def test_filtered_retry_with_git_and_file_inspection_after_a_fix(self):
        suite = " src/counter.test.ts"
        self.edit(1, "src/counter.test.ts")
        self.command(2, 1, suffix=suite, aggregated_output="Tests  2 failed | 4 passed (6)")
        self.edit(3, "src/counter.ts")
        self.command(4, 0, suffix=suite + " && git diff --check && git diff && cat a && df -h .",
                     aggregated_output=" Test Files  1 passed (1)\n      Tests  6 passed (6)\n" + PRIVATE)
        self.command(5, 0, command=["/bin/zsh", "-lc",
                     "export CI=1\npnpm lint && pnpm typecheck && pnpm test && pnpm build"])
        rows = [r for r in self.read() if r["kind"] == "check"]
        self.assertEqual([r["state"] for r in rows], ["fail", "pass", "pass"])
        self.assertEqual((rows[0]["failed"], rows[0]["passed"], rows[1]["passed"]), (2, 4, 6))
        self.assertTrue(rows[1]["recovered"] and rows[1]["afterEdits"])
        self.assertNotIn("recovered", rows[2])
        self.assertNotIn("passed", rows[2])

    def test_selected_http_session_reports_real_sequence_without_cli(self):
        self.command(1, 1)
        self.edit(2)
        self.command(3, 0)
        self.record("task_complete", 4, last_agent_message=PRIVATE)
        with self.dashboard("--no-open"):
            self.assertNotIn("feed", self.sessions()[self.owner])
            detail = json.loads(self.get("/api/sessions/" + self.owner))
            self.assertIsNone(detail["result"])
            self.assertEqual(detail["stageSource"], "events")
            rows = detail["feed"]["entries"]
            self.assertEqual([r["kind"] for r in rows], ["turn", "check", "files", "check", "turn"])
            self.assertEqual((rows[1]["state"], rows[1]["failed"], rows[1]["passed"]), ("fail", 1, 6))
            self.assertEqual(rows[2]["files"], [dict(path="src/views/редактор.tsx", action="modified",
                                                       added=2, removed=1)])
            self.assertTrue(rows[3]["recovered"] and rows[3]["afterEdits"])
            self.assertEqual((rows[3]["passed"], rows[3]["ms"]), (7, 1023))

    def test_retries_match_identity_and_never_grant_a_verdict_to_another_command(self):
        self.command(1, 1)
        self.command(2, 0, suffix=" --filter example")
        self.command(3, 0, cwd="/another")
        self.command(4, 0)
        self.command(5, 0)
        rows = self.read()
        self.assertEqual([r.get("recovered", False) for r in rows],
                         [False, False, False, False, True, False])
        self.assertFalse(rows[-2]["afterEdits"])

    def test_history_after_another_turn_and_large_non_event_records(self):
        self.command(1, 1)
        self.record("task_complete", 2)
        with self.log.open("ab") as out:
            out.write(b'{"type":"response_item","text":"' + b"x" * (2 << 20) + b'"}\n')
        self.record("task_started", 3)
        self.edit(4)
        self.command(5, 0)
        self.assertTrue(self.read()[-1]["afterEdits"])
        self.assertEqual([r["kind"] for r in self.read()].count("turn"), 3)

    def test_no_values_or_filenames_from_messages_sensitive_paths_or_external_edits(self):
        for i, name in enumerate((".env", "../app.py", ".git/config", "creds/private_key.pem",
                                  "secrets/db.txt", "api-token.yml", "a\\b", "ui/\u202eb.ts",
                                  "contact@example.com", "x\n<script>", "session" + "0" * 52)):
            self.edit(i, name)
        self.record("agent_message", 12, content=PRIVATE, command="pnpm test")
        self.record("patch_apply_end", 13, success=True, changes={"/other/private": {"type": "add"}})
        self.record("item_completed", 14, thread_id="another", item=dict(
            type="FileChange", changes={"other.py": dict(type="add")}, status="completed"))
        rows = self.read()[1:]
        self.assertEqual(len(rows), 12)
        self.assertTrue(all(not r["files"] and r["hiddenFiles"] == 1 for r in rows))

    def test_list_changes_counts_and_rename(self):
        item = dict(status="completed", changes=[
            {"path": "old.py", "kind": {"type": "update", "movePath": "new.py"},
             "diff": "--- a/old.py\n+++ b/new.py\n@@ -0 +1 @@\n+ok"},
            {"path": "src/added.ts", "kind": "add", "content": "first\nsecond"},
            {"path": "src/removed.ts", "kind": "delete", "content": "gone"}])
        row = file_event(item, self.root_dir)
        self.assertEqual([f["action"] for f in row["files"]], ["renamed", "added", "deleted"])
        self.assertEqual(row["files"][0]["path"], "new.py")
        self.assertEqual(row["files"][0]["added"], 1)
        self.assertEqual(row["files"][1]["added"], 2)
        self.assertEqual(row["files"][2]["removed"], 1)
        self.assertEqual(file_event(dict(item, status="failed"), self.root_dir)["state"], "fail")

    def test_pending_completion_dedup_and_interrupt(self):
        self.record("exec_command_begin", 1, call_id="abc", command=["pytest"], cwd="/app")
        self.assertEqual(self.read()[-1]["state"], "running")
        self.record("exec_command_end", 2, call_id="abc", command=["pytest"], cwd="/app", exit_code=0)
        self.command(2, 0, name="abc")
        self.record("item_started", 3, item=dict(type="CommandExecution", id="def", command=["pytest"]))
        self.record("turn_aborted", 4)
        self.assertEqual([r["state"] for r in self.read()], ["info", "pass", "unknown", "stopped"])

    def test_verifications_remain_distinct_from_agent_checks_and_cached_rows(self):
        self.command(1, 1)
        self.command(3, 0)
        history = [dict(state="fail", at="2026-03-04T12:00:02Z", changedBeforeNext=True,
                        problem=dict(title="Tests failed", code=1, failed=2)),
                   dict(state="pass", at="2026-03-04T12:00:04Z", ms=101)]
        rows = self.read(history)
        self.assertEqual([r["kind"] for r in rows], ["turn", "check", "verification", "check", "verification"])
        self.assertEqual(rows[2]["failed"], 2)
        self.assertTrue(rows[-1]["afterEdits"])
        self.assertFalse(rows[3]["afterEdits"])
        self.assertEqual(len(self.read()), 3)
        self.assertEqual(self.read(history), rows)
        with patch("dispatch_core.activity_feed.os.pread", side_effect=AssertionError):
            self.assertEqual(self.read(history), rows)

    def test_bounded_history_malformed_records_and_refusing_symlinks(self):
        for n in range(90):
            self.edit(n % 60, name=str(n))
        self.record("item_completed", item={"type": []})
        self.record("item_completed", item={"type": "FileChange", "changes": {"bad": []}})
        with self.log.open("ab") as out:
            out.write(b'{"type":"event_msg","payload":{"type":"exec_command_end"')
        rows = self.read()
        self.assertEqual(len(rows), 64)
        self.assertEqual(len(set(x["id"] for x in rows)), 64)
        self.assertTrue(self.feed.read(self.log, self.root_dir, self.owner)["truncated"])
        old = self.log.with_name("old.jsonl")
        self.log.rename(old)
        self.log.symlink_to(old)
        self.assertEqual(self.read(), [])

    def test_record_budget_clips_at_complete_lines(self):
        self.edit(1)
        self.command(2, 0)
        self.record("task_complete", 3)
        with patch("dispatch_core.activity_feed._BYTES", 174):
            self.assertEqual([r["title"] for r in self.read()], ["Turn completed"])


    def test_parallel_runs_and_external_edits_do_not_claim_a_fix(self):
        self.record("exec_command_begin", 1, call_id="already-running", command=["pytest"], cwd="/app")
        self.record("exec_command_end", 2, call_id="failed", command=["pytest"], cwd="/app", exit_code=1)
        self.record("exec_command_end", 3, call_id="already-running", command=["pytest"], cwd="/app", exit_code=0)
        self.assertNotIn("recovered", self.read()[-1])
        self.record("patch_apply_end", 4, cwd="/elsewhere", success=True, changes={"private.py": {"type": "add"}})
        self.assertEqual(self.read()[-1]["files"], [])
        self.record("exec_command_end", 5, call_id="retry", command=["pytest"], cwd="/app", exit_code=0)
        self.assertFalse(self.read()[-1]["afterEdits"])
        self.assertTrue(self.read()[-1]["recovered"])

    def test_desktop_start_times_and_ownership_guard(self):
        self.command(1, 1)
        self.record("item_completed", 2, started_at_ms=1000, item=dict(
            type="CommandExecution", command=["/bin/zsh", "-lc", "pnpm run test"],
            cwd="file://" + self.root_dir, status="completed", exit_code=0))
        self.assertNotIn("recovered", self.read()[-1])
        self.record("patch_apply_end", 3, threadId="other", success=True,
                    changes={"foreign.py": {"type": "add"}})
        self.record("item_completed", 4, item=dict(type="FileChange", thread_id="another",
                    changes={"foreign.py": dict(type="add")}, status="completed"))
        self.assertFalse(any(row["kind"] == "files" for row in self.read()))

    def test_turn_limit_excludes_a_partial_older_failure(self):
        self.command(1, 1)
        self.record("task_complete", 2)
        for i in range(8):
            self.record("task_started", 3 + i * 3)
            self.command(4 + i * 3, 0)
            self.record("task_complete", 5 + i * 3)
        rows = self.read()
        self.assertEqual(len(rows), 24)
        self.assertFalse(any(row.get("recovered") for row in rows))

    def test_introspection_commands_are_not_passing_tests(self):
        for i, command in enumerate(("vitest list", "jest --showConfig", "pytest --fixtures",
                                     "pytest -V", "npx tsc --init")):
            self.command(i, 0, command=["/bin/zsh", "-lc", command])
        self.assertEqual(len(self.read()), 1)
