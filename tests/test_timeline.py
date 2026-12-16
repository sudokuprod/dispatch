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
        self.assertEqual(self.reviews.detail(self.key)["stageSource"], "reported")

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
        self.assertEqual(timeline(self.logs, self.log), ([], []))

    def test_cwd_only_evidence_is_withheld_for_a_shared_checkout(self):
        with patch.object(self.reviews.companion, "detail", return_value=None) as detail:
            self.reviews.detail(self.key)
            self.assertEqual(detail.call_args.args[1], str(self.root / "sample-app"))
            self.thread("Another turn")
            self.reviews.detail(self.key)
            self.assertEqual(detail.call_args.args, (self.key, ""))
