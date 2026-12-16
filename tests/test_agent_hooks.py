"""Synthetic provider contracts. No agent, provider account or personal settings needed."""

import json
import os
import shlex
import unittest
from unittest.mock import patch

from dispatch_core.agent_hooks import hook_config, hook_text, parse_hook
from dispatch_core.command_events import command_event


ROOT = "/workspace/My app"
PRIVATE = "do-not-export-this-message"
CLAUDE = dict(session_id="abc123", cwd=ROOT, prompt=PRIVATE, last_assistant_message=PRIVATE)
WHALE = dict(DEEPSEEK_SESSION_ID="sess_1", DEEPSEEK_WORKSPACE=ROOT)


def claude(name, **values):
    return parse_hook("claude", dict(CLAUDE, hook_event_name=name, **values))


def receipt(**values):
    fields = dict(schema_version=1, execution="started", completion="completed", command="pytest",
                  cwd=ROOT, exit_code=0, stdout="4 passed in 1.0s", stderr="")
    return dict(schema_version=1, session_id="sess_1", event="tool_call_after", tool_name="bash",
                tool_call_id="call_17", execution_receipt={**fields, **values})


class ClaudeHooksTest(unittest.TestCase):
    def test_only_top_level_lifecycle_metadata(self):
        for name, kind in (("UserPromptSubmit", "start"), ("Stop", "finish"),
                           ("StopFailure", "error"), ("Interrupt", "error"),
                           ("PermissionRequest", "waiting")):
            self.assertEqual(claude(name), dict(session="abc123", cwd=ROOT, type=kind))
            self.assertIsNone(claude(name, agent_id="child"))
        self.assertIsNone(claude("SubagentStop"))
        self.assertIsNone(claude("SessionStart"))

    def test_edit_requires_an_absolute_path_and_success(self):
        path = ROOT + "/src/index.js"
        args = dict(tool_name="Write", tool_use_id="w1",
                    tool_input=dict(file_path=path, content=PRIVATE),
                    tool_response=dict(type="create", filePath=path))
        self.assertEqual(claude("PostToolUse", **args),
                         dict(session="abc123", cwd=ROOT, type="edit", path=path, id="w1"))
        self.assertIsNone(claude("PostToolUseFailure", **args))
        for result in (PRIVATE, None, dict(success=False), dict(filePath=path + ".other")):
            self.assertIsNone(claude("PostToolUse", **{**args, "tool_response": result}))
        for invalid in ("index.js", ROOT + "-other/index.js", ROOT + "/../escape.js"):
            self.assertIsNone(claude("PostToolUse", tool_name="Edit", tool_input=dict(file_path=invalid),
                                     tool_response={}))

    def test_test_failure_and_success_emit_no_message_or_description(self):
        args = dict(tool_name="Bash", tool_input=dict(command="pytest", description=PRIVATE))
        failure = claude("PostToolUseFailure", **args, error="Exit code 1\n1 failed, 3 passed in 1.2s")
        success = claude("PostToolUse", **args, tool_response=dict(exitCode=0, stdout="4 passed in 1.1s"))
        for event, code in ((failure, 1), (success, 0)):
            self.assertEqual((event["type"], event["command"], event["code"]), ("command", "pytest", code))
            self.assertNotIn(PRIVATE, json.dumps(event))
        bad, retry = command_event(dict(failure, exit_code=failure["code"], aggregated_output=failure["output"]))
        good, key = command_event(dict(success, exit_code=success["code"], aggregated_output=success["output"]))
        self.assertEqual((bad["state"], good["state"], good["passed"]), ("fail", "pass", 4))
        self.assertTrue(retry)
        self.assertEqual(retry, key)

    def test_unknown_status_does_not_make_a_green_check(self):
        args = dict(tool_name="Bash", tool_input=dict(command="pytest"))
        for result in (dict(interrupted=True), dict(backgroundTaskId="t_12", exitCode=0)):
            self.assertIsNone(claude("PostToolUse", **args, tool_response=result))
        for result in (dict(stdout="OK"), dict(exit_code=False), dict(exitCode="0")):
            self.assertNotIn("code", claude("PostToolUse", **args, tool_response=result))
        self.assertIsNone(claude("PostToolUseFailure", **args, error="Exit code 1", is_interrupt=True))


@patch.dict(os.environ, WHALE, clear=True)
class CodewhaleHooksTest(unittest.TestCase):
    def test_transitions_take_identity_from_environment(self):
        for name, target, kind in (("session_busy", "in_progress", "start"),
                                   ("waiting_for_user", "waiting", "waiting"),
                                   ("session_error", None, "error")):
            with patch.dict(os.environ, DISPATCH_CODEWHALE_HOOK=name):
                self.assertEqual(parse_hook("deepseek", {"to": target, "error": PRIVATE}),
                                 dict(session="sess_1", cwd=ROOT, type=kind))

    def test_only_a_completed_model_turn_finishes(self):
        turn = dict(event="turn_end", session_id="sess_1", workspace=ROOT, turn_id="turn_1",
                    model_backed=True, status="completed", usage={"tokens": 10})
        self.assertEqual(parse_hook("deepseek", turn), dict(session="sess_1", type="finish", cwd=ROOT, id="turn_1"))
        self.assertEqual(parse_hook("deepseek", dict(turn, status="failed"))["type"], "error")
        for changed in (dict(model_backed=False), dict(workspace="/other"), dict(session_id="sess_2")):
            self.assertIsNone(parse_hook("deepseek", {**turn, **changed}))

    def test_stdin_receipt_honors_execution_identity_and_status(self):
        good = parse_hook("deepseek", receipt())
        self.assertEqual((good["id"], good["command"], good["code"]), ("call_17", "pytest", 0))
        bad = parse_hook("deepseek", receipt(completion="failed", exit_code=1, stdout_truncated=True))
        self.assertEqual(bad["code"], 1)
        self.assertNotIn("output", bad)
        for changed in (dict(cwd="/unrelated"), dict(execution="unknown"), dict(command_truncated=True),
                        dict(exit_code=False), dict(exit_code=1), dict(completion="killed"), dict(schema_version=2)):
            self.assertIsNone(parse_hook("deepseek", receipt(**changed)))
        self.assertIsNone(parse_hook("deepseek", dict(receipt(), session_id_truncated=True)))
        self.assertIsNone(parse_hook("deepseek", dict(receipt(), tool_name="write_file")))


class HookConfigurationTest(unittest.TestCase):
    def test_config_preserves_command_boundaries(self):
        argv = ["/usr/bin/python3", "-BS", "/my team's tools/dispatch.py", "agent", "hook", "claude"]
        settings = json.loads(hook_text("claude", argv))
        for matchers in settings["hooks"].values():
            self.assertEqual(shlex.split(matchers[0]["hooks"][0]["command"]), argv)
        argv[-1] = "deepseek"
        config = hook_config("deepseek", argv)
        for item in config["hooks"]["hooks"]:
            self.assertEqual(shlex.split(item["command"]), ["DISPATCH_CODEWHALE_HOOK=" + item["event"], *argv])
        global_text = hook_text("deepseek", argv)
        project_text = hook_text("deepseek", argv, project=True)
        self.assertIn("[[hooks.hooks]]", global_text)
        self.assertIn("[[hooks]]", project_text)
        self.assertNotIn("enabled", project_text)
        try:
            import tomllib
        except ImportError:
            return  # Python 3.9/3.10 have no TOML parser in the standard library.
        self.assertEqual(tomllib.loads(global_text), config)
        self.assertEqual(tomllib.loads(project_text)["hooks"], config["hooks"]["hooks"])

    @patch.dict(os.environ, {}, clear=True)
    def test_missing_and_malformed_references(self):
        for provider in ("claude", "deepseek", "unknown"):
            for value in (None, {}, [], dict(event=[], hook_event_name=[])):
                self.assertIsNone(parse_hook(provider, value))
        for provider, args in (("unknown", ["program"]), ("claude", []), ("deepseek", ["line\nbreak"])):
            with self.assertRaises(ValueError):
                hook_config(provider, args)
        for key in ("session_id", "cwd"):
            for value in (None, False, [], "\0", "", "  "):
                self.assertIsNone(parse_hook("claude", {**CLAUDE, key: value, "hook_event_name": "Stop"}))
        self.assertIsNone(parse_hook("claude", dict(CLAUDE, hook_event_name="Stop", cwd="relative")))
        self.assertIsNone(parse_hook("deepseek", receipt()))
