"""Session progress comes from structured fields only, never raw messages."""

import json
from unittest.mock import patch

from dispatch_core.reviews import SessionReviews
from dispatch_core.previews import Previews
from dispatch_core.timeline import timeline
from tests.test_live import LiveCase, PRIVATE


class TimelineTest(LiveCase):
    def setUp(self):
        super().setUp()
        self.initialize()
        self.key, self.log = self.thread()
        self.logs = self.codex / "sessions"
        self.env["DISPATCH_COMPANION_DIR"] = str(self.root / "companion")
        self.env["DISPATCH_RESULTS_DIR"] = str(self.root / "publishing")
        self.pool = Previews()
        self.addCleanup(self.pool.close)
        with patch.dict("os.environ", self.env):
            self.reviews = SessionReviews(None, self.pool)

    def plan(self, label):
        steps = [{"step": label, "status": "in_progress"},
                 {"step": "file=/" + PRIVATE, "status": "pending"},
                 {"step": "https://example.invalid/" + PRIVATE, "status": "completed"}]
        event = {"type": "response_item", "payload": {
            "type": "function_call", "name": "update_plan",
            "arguments": json.dumps({"explanation": PRIVATE, "plan": steps})}}
        with self.log.open("a") as out:
            out.write(json.dumps(event) + "\n")

    def test_latest_plan_and_stage_coexist_until_next_turn(self):
        self.plan("First plan")
        self.plan("Check the range")
        self.reviews.local.stage(self.key, "Working on the chart")
        detail = self.reviews.detail(self.key)
        self.assertEqual(detail["stageSource"], "plan")
        self.assertEqual([s["text"] for s in detail["stages"]],
                         ["Check the range", "Plan step 2", "Plan step 3"])
        self.assertEqual(detail["updates"][0]["text"], "Working on the chart")
        self.assertNotIn(PRIVATE, json.dumps(detail))
        self.append(self.log, "task_complete")
        self.append(self.log, "task_started")
        followup = self.reviews.detail(self.key)
        self.assertEqual(followup["stageSource"], "events")
        self.assertEqual([s["text"] for s in followup["stages"]], ["Turn started"])
        self.assertEqual(followup["updates"], [])
        self.assertEqual(followup["updateHistory"], detail["updates"])

    def start_next_turn(self, timestamp):
        self.append(self.log, "task_complete")
        event = {"type": "event_msg", "timestamp": timestamp, "payload": {"type": "task_started"}}
        with self.log.open("a") as out:
            print(json.dumps(event), file=out)

    def test_second_turn_separates_old_cli_and_companion_updates_from_new_work(self):
        self.start_next_turn("2026-03-04T10:00:12.500Z")
        self.append(self.log, "exec_command_begin")
        earlier = [{"text": "Untimed", "at": None},
                   {"text": "Previous", "at": "2026-03-04T10:00:12+00:00"},
                   {"text": "Tie", "at": "2026-03-04T11:00:12.500000+01:00"}]
        fresh = {"text": "Checking new changes", "at": "2026-03-04T10:00:12.500001+00:00"}
        with patch.object(self.reviews.companion, "stages", return_value=earlier[::2]), \
                patch.object(self.reviews.local, "stages", return_value=[earlier[1]]) as local:
            event = self.reviews.detail(self.key)
            self.assertEqual(event["stageSource"], "events")
            self.assertEqual(event["stages"][-1]["text"], "Running a command")
            self.assertEqual(event["updateHistory"], earlier)
            local.return_value.append(fresh)
            detail = self.reviews.detail(self.key)
            self.assertEqual(detail["stageSource"], "reported")
            self.assertEqual(detail["stages"], [fresh])
            self.assertEqual(detail["updateHistory"], earlier)
            self.plan("Current plan")
            for _ in range(4):
                self.append(self.log, "exec_command_begin")
                self.append(self.log, "exec_command_end")
            planned = self.reviews.detail(self.key)
            self.assertEqual(planned["stageSource"], "plan")
            self.assertEqual(planned["updates"], [fresh])
            self.assertEqual(planned["updateHistory"], earlier)
            self.assertNotIn(PRIVATE, json.dumps(planned))

    def test_cli_writes_subsecond_times_and_keeps_a_legacy_report_on_the_correct_turn(self):
        self.start_next_turn("2000-04-04T12:00:00Z")
        self.reviews.local.stage(self.key, "New step")
        stored = self.reviews.local.stages(self.key)
        self.assertRegex(stored[0]["at"], r"\.\d{6}\+00:00$")
        older = {"text": "Legacy step", "at": "2000-04-04T12:00:01+00:00"}
        with patch.object(self.reviews.local, "stages", return_value=[older, *stored]):
            self.assertEqual(self.reviews.detail(self.key)["stages"], [older, *stored])

    def test_missing_turn_boundary_does_not_promote_old_reports(self):
        self.reviews.local.stage(self.key, "Previous step")
        earlier = self.reviews.local.stages(self.key)
        for stamp in ("not a timestamp", None, "2000-01-01T10:00:00"):
            with self.subTest(stamp=stamp):
                self.start_next_turn(stamp)
                self.append(self.log, "patch_apply_begin")
                detail = self.reviews.detail(self.key)
                self.assertEqual(detail["stageSource"], "events")
                self.assertEqual(detail["stages"][-1]["text"], "Editing files")
                self.assertEqual(detail["updateHistory"], earlier)
        with self.log.open("ab") as out:
            out.write(b"x" * (1024 * 1024) + b"\n")
        self.append(self.log, "exec_command_end")
        tail = self.reviews.detail(self.key)
        self.assertEqual([s["text"] for s in tail["stages"]], ["Ran a command"])
        self.assertEqual(tail["updateHistory"], earlier)
        missing = timeline(self.logs, self.logs / "missing.jsonl", earlier)
        self.assertEqual(missing["stages"], [])
        self.assertEqual(missing["updateHistory"], earlier)

    def test_event_fallback_and_oversized_or_partial_items(self):
        self.append(self.log, "exec_command_begin")
        self.append(self.log, "exec_command_begin")
        with self.log.open("ab") as out:
            out.write(b'{"type":"response_item","payload":{"type":"function_call","arguments":')
        data = self.reviews.detail(self.key)
        self.assertEqual(data["stageSource"], "events")
        self.assertEqual([s["text"] for s in data["stages"]], ["Turn started", "Running a command"])
        self.assertNotIn(PRIVATE, json.dumps(data))
        with self.log.open("ab") as out:
            out.write(b"a" * (1024 * 1024) + b"\n")
        clipped = timeline(self.logs, self.log)
        self.assertEqual(clipped, dict(stages=[], stageSource="events", updates=[], updateHistory=[]))

    def test_cwd_only_evidence_is_withheld_for_a_shared_checkout(self):
        with patch.object(self.reviews.companion, "detail", return_value=None) as detail:
            self.reviews.detail(self.key)
            self.assertEqual(detail.call_args.args[1], str(self.root / "sample-app"))
            self.thread("Another turn")
            self.reviews.detail(self.key)
            self.assertEqual(detail.call_args.args, (self.key, ""))
