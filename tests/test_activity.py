"""Public activity summaries from synthetic Codex rollouts."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dispatch_core.activity import ActivityReader


def record(kind, envelope="event_msg", **fields):
    return json.dumps({"type": envelope, "payload": {"type": kind, **fields}}).encode() + b"\n"


class ActivityTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="dispatch-activity-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "sessions"
        self.path = self.root / "2026/01/01/example.jsonl"
        self.path.parent.mkdir(parents=True)
        self.reader = ActivityReader(self.root)
        self.now = 1767311999.0

    def read(self, *records):
        with self.path.open("ab") as out:
            out.writelines(records)
        os.utime(self.path, (self.now, self.now))
        return self.reader.read(self.path, self.now)

    def test_latest_turn_in_file_order_and_across_midnight(self):
        self.assertEqual(self.read(record("task_started"))["status"], "working")
        self.assertEqual(self.reader.read(self.path, self.now + 5)["status"], "working")
        self.assertEqual(self.read(record("task_complete"), record("token_count"))["status"], "done")
        self.assertEqual(self.reader.read(self.path, self.now + 86400)["status"], "done")
        self.assertEqual(self.read(record("task_started"))["status"], "working")
        self.assertEqual(self.read(record("turn_aborted"))["status"], "stopped")
        self.assertEqual(self.reader.read(self.path, self.now + 86400)["status"], "stopped")

    def test_wait_for_progress_after_input_and_approval_requests(self):
        self.read(record("task_started"))
        for request in (
            record("exec_approval_request"),
            record("apply_patch_approval_request"),
            record("request_user_input"),
            record("function_call", "response_item", name="functions.request_user_input"),
        ):
            with self.subTest(request=request):
                self.assertEqual(self.read(request, record("token_count"))["status"], "waiting")
                self.assertEqual(self.read(record("session_meta"))["status"], "waiting")
                result = self.read(record("function_call_output", "response_item", output="hidden"))
                self.assertEqual(result["status"], "working")
        self.assertEqual(self.read(record("approval_request"), record("task_complete"))["status"], "done")

    def test_late_tool_output_cannot_reopen_a_finished_turn(self):
        for marker, expected in (("task_complete", "done"), ("turn_aborted", "stopped")):
            result = self.read(record("task_started"), record(marker),
                               record("function_call_output", "response_item"))
            self.assertEqual(result["status"], expected)
            self.assertEqual(self.read(record("task_started"), record("agent_message"))["status"], "working")

    def test_idle_without_another_write(self):
        self.read(record("task_started"), record("agent_message"))
        self.assertEqual(self.reader.read(self.path, self.now - 86400)["status"], "idle")
        self.assertEqual(self.reader.read(self.path, self.now + 899)["status"], "working")
        self.assertEqual(self.reader.read(self.path, self.now + 900)["status"], "idle")
        self.read(record("request_permissions"))
        self.assertEqual(self.reader.read(self.path, self.now + 900)["status"], "idle")

    def test_only_fixed_labels_leave_the_reader(self):
        private_marker = "synthetic-private-value"
        for item, label in [
            ("CommandExecution", "Ran a command"),
            ("FileChange", "Edited files"),
            ("McpToolCall", "No recent details"),
            ("AgentMessage", "Sent an update"),
        ]:
            event = record("item_completed", item={"type": item, "command": private_marker, "server": private_marker})
            self.assertEqual(self.read(event), {"status": "working", "action": label, "timestamp": self.now})
        for kind, name, label in [
            ("function_call", "exec_command", "Running a command"),
            ("custom_tool_call", "apply_patch", "Editing files"),
            ("function_call", private_marker, "No recent details"),
            ("custom_tool_call", private_marker, "No recent details"),
        ]:
            event = record(kind, "response_item", name=name, arguments=private_marker)
            self.assertEqual(self.read(event), {"status": "working", "action": label, "timestamp": self.now})
        self.assertNotIn(private_marker, repr(vars(self.reader)))

    def test_overview_keeps_last_concrete_event_through_generic_acknowledgements(self):
        ack = record("function_call_output", "response_item", output="private-argument")
        def command(code):
            return record("item_completed", item=dict(type="CommandExecution", exit_code=code,
                          command=["pnpm", "test", "private-argument"], aggregated_output="private-output"))

        self.assertEqual(self.read(record("task_started"), command(1), ack)["action"], "pnpm test · failed")
        edit = record("item_completed", item=dict(type="FileChange", status="completed"))
        self.assertEqual(self.read(edit, ack)["action"], "Edited files")
        self.assertEqual(self.read(command(0), ack, ack)["action"], "pnpm test · passed")
        self.assertEqual(self.read(record("approval_request"))["status"], "waiting")
        self.assertEqual(self.read(ack)["action"], "No recent details")
        self.assertEqual(self.read(command(0), record("task_complete"), ack)["status"], "done")
        self.assertEqual(self.read(record("task_started"), ack)["action"], "Turn started")
        self.assertNotIn("private-", repr(vars(self.reader)))

    def test_overview_only_names_inspections_at_executable_positions(self):
        for command, expected in ((["/usr/bin/git", "diff", "private-arg"], "Git operation"),
                                  (["bash", "-lc", "rg private-arg | head"], "File search"),
                                  ("head private-arg", "File inspection"),
                                  ("echo rg private-arg", "Ran a command"),
                                  ("private-arg $(git diff)", "Ran a command")):
            action = record("exec_command_end", command=command, exit_code=0)
            ack = record("function_call_output", "response_item")
            self.assertEqual(self.read(record("task_started"), action, ack)["action"], expected)
        self.assertNotIn("private-arg", repr(vars(self.reader)))

    def test_overview_shows_a_check_in_progress_without_granting_a_pass(self):
        start = record("exec_command_begin", command=["pytest", "-q"])
        ack = record("function_call_output", "response_item")
        self.assertEqual(self.read(record("task_started"), start, ack)["action"], "pytest · running")
        end = record("exec_command_end", command=["pytest", "-q"], exit_code=130)
        self.assertEqual(self.read(end, ack)["action"], "pytest · stopped")
        self.assertEqual(self.read(start, record("exec_command_end"), ack)["action"], "Ran a command")
        self.assertEqual(self.read(record("turn_aborted"), ack)["status"], "stopped")

    def test_invalid_records_and_untrusted_nested_types_are_ignored(self):
        result = self.read(
            b'[]\n\xff\n{"type":"event_msg","payload":{"type":[]}}\n',
            record("item_completed", item={"type": {}}),
            record("function_call", "response_item", name=[]),
            record("task_started", "session_meta"),
            record("token_count", text='{"type":"task_complete"}'),
        )
        self.assertEqual((result["status"], result["timestamp"]), ("unknown", self.now))

    def test_partial_and_cross_block_records(self):
        end = record("task_complete", last_agent_message="x" * 80000)
        self.assertEqual(self.read(record("task_started"), end[:-3])["status"], "working")
        self.assertEqual(self.read(end[-3:])["status"], "done")
        self.assertEqual(self.read(record("agent_message", text="x" * 900000))["status"], "done")

    def test_bounded_tail_and_expiring_evidence_for_large_turns(self):
        with self.path.open("wb") as out:
            out.write(record("task_started"))
            out.seek(110 << 20)
            out.write(b"\n")
        with patch("dispatch_core.activity.os.pread", wraps=os.pread) as pread:
            self.assertEqual(self.read(record("agent_message"))["status"], "working")
            self.assertEqual(sum(call.args[1] for call in pread.call_args_list), 32 << 10)
            pread.reset_mock()
            self.assertEqual(self.reader.read(self.path, self.now + 120)["status"], "idle")
            self.assertLessEqual(sum(call.args[1] for call in pread.call_args_list), 4 << 20)

    def test_unchanged_files_reuse_state_but_replacements_do_not(self):
        result = self.read(record("task_complete"))
        result["status"] = "modified"
        with patch("dispatch_core.activity.os.pread") as pread:
            self.assertEqual(self.reader.read(self.path, self.now)["status"], "done")
            pread.assert_not_called()
        new = self.path.with_suffix(".tmp")
        new.write_bytes(b" " + record("turn_aborted"))
        os.utime(new, (self.now, self.now))
        self.assertEqual(new.stat().st_size, self.path.stat().st_size)
        new.replace(self.path)
        self.assertEqual(self.reader.read(self.path, self.now)["status"], "stopped")

    def test_paths_must_be_regular_jsonl_files_under_root(self):
        external = self.root.parent / "outside.jsonl"
        external.write_bytes(record("task_started"))
        self.path.symlink_to(external)
        link = self.root / "linked"
        link.symlink_to(self.root.parent, target_is_directory=True)
        fifo = self.root / "pipe.jsonl"
        os.mkfifo(fifo)
        directory = self.root / "folder.jsonl"
        directory.mkdir()
        other = self.root / "other.json"
        other.write_bytes(external.read_bytes())
        for path in (external, self.root / "../outside.jsonl", self.path, link / external.name,
                     self.root / "missing.jsonl", fifo, directory, other):
            with self.subTest(path=path), patch("dispatch_core.activity.os.pread") as pread:
                result = self.reader.read(path, self.now)
                self.assertEqual((result["status"], result["timestamp"]), ("unknown", 0.0))
                pread.assert_not_called()
