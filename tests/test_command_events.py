"""Synthetic Codex command records. Nothing here executes a recorded command."""

import json
import unittest

from dispatch_core.command_events import command_event


def event(cmd="pnpm run test", code=0, output="", **extra):
    item = dict(type="CommandExecution", command=["/bin/zsh", "-lc", cmd],
                cwd="file:///example/checkout", exit_code=code, aggregated_output=output)
    return command_event(dict(item, **extra))


class CommandEventsTest(unittest.TestCase):
    def test_test_failure_then_the_same_invocation_passes(self):
        failed, retry = event("CI=1 pnpm run test -- spec.ts", 1,
                              "\x1b[31mTests  1 failed | 19 passed (20)\x1b[0m\n",
                              status="failed", duration=dict(secs=1, nanos=23000000))
        self.assertEqual(failed, dict(kind="check", title="pnpm test", state="fail", code=1,
                                     passed=19, failed=1, ms=1023, problem="Tests failed"))
        passed, match = event("CI=1 pnpm run test -- spec.ts", output=" Tests 20 passed (20)\n")
        self.assertEqual(passed, dict(kind="check", title="pnpm test", state="pass", passed=20, code=0))
        self.assertIsNotNone(retry)
        self.assertEqual(retry, match)

    def test_filters_environment_and_other_folders_never_resolve_the_previous_error(self):
        _, retry = event("pnpm test", 1)
        for candidate in (event("pnpm test --filter=site"), event("pnpm test", cwd="/other"),
                          event("CI=1 pnpm test"), event("pnpm test", env={"MODE": "demo"}),
                          event("pnpm test && pnpm build"), event("pnpm test", cwd=None)):
            self.assertNotEqual(candidate[1], retry)
        self.assertIsNone(event("pnpm test", cwd="")[1])

    def test_both_record_dialects_and_direct_argv(self):
        begin, key = command_event(dict(type="exec_command_begin", command=["pytest", "-q"]))
        self.assertEqual(begin["state"], "running")
        self.assertIsNone(key)
        end, key = command_event(dict(type="exec_command_end", command=["pytest", "-q"],
                                      exit_code=1, stdout="1 failed, 5 passed in 1.24s\n"))
        self.assertEqual((end["title"], end["state"], end["failed"], end["passed"]),
                         ("pytest", "fail", 1, 5))
        self.assertIsNone(key)
        item = dict(type="CommandExecution", command="npx playwright test", exitCode=0,
                    aggregatedOutput="  2 passed (4.6s)\n", durationMs=54)
        row, _ = command_event(item)
        self.assertEqual((row["title"], row["passed"], row["ms"]), ("Playwright", 2, 54))

    def test_common_checks_and_group_verdict(self):
        for command, title in (
            ("env CI=1 /bin/npm test", "npm test"), ("yarn run lint", "Lint"),
            ("pnpm exec biome check src", "Biome"), ("npx vitest run", "Vitest"),
            ("pnpm run typecheck", "Type check"), ("pnpm run test:e2e", "Browser tests"),
            ("pnpm exec playwright test", "Playwright"), ("python3 -BS -m unittest discover", "Python unittest"),
            ("python -m pytest -q", "pytest"), ("node --test", "Node tests"),
            ("go test ./...", "Go tests"), ("cargo test", "Cargo tests"),
        ):
            with self.subTest(command=command):
                self.assertEqual(event(command)[0]["title"], title)
        chain = "pnpm lint && pnpm typecheck && pnpm test && pnpm build"
        row, retry = event(chain, 1, "Tests  17 passed (17)\nSyntaxError: private")
        self.assertEqual(row, dict(kind="check", code=1, state="fail", problem="Syntax error",
                                   title="Lint → Type check → pnpm test → Build"))
        five, _ = event(chain + " && pnpm test:e2e", output=" Tests 20 passed (20)")
        self.assertTrue(five["title"].endswith("Build → …"))
        self.assertNotIn("passed", five)
        self.assertIsNotNone(retry)
        self.assertEqual(event(chain)[1], retry)

    def test_exports_and_explicitly_saved_status(self):
        chain = "export CI=1 NO_COLOR=true; pnpm lint && pnpm typecheck && pnpm test && pnpm build"
        row, key = event(chain)
        self.assertEqual(row["title"], "Lint → Type check → pnpm test → Build")
        self.assertNotEqual(key, event(chain.replace("CI=1", "CI=0"))[1])
        cmd = "export A=b C=d; export B=y; pnpm test:e2e -- suite > /tmp/out 2>&1; " \
              "rc=$?; tail -n 10 /tmp/out; exit $rc"
        row, retry = event(cmd, 1)
        self.assertEqual((row["title"], row["state"]), ("Browser tests", "fail"))
        self.assertIsNotNone(retry)
        self.assertEqual(event(cmd)[1], retry)
        self.assertEqual(event(cmd.replace("exit $rc", "exit $other"))[0]["state"], "unknown")
        self.assertEqual(event(cmd.replace("exit $rc", "true"))[0]["state"], "unknown")
        row, _ = event("git diff --check && export CI=yes && pnpm lint && pnpm test")
        self.assertEqual(row["title"], "Git diff check → Lint → pnpm test")

    def test_mentions_and_search_misses_are_not_test_runs(self):
        for command in ("echo npm test", "printf 'pnpm test'", "grep -r pytest ./docs",
                        "rg 'cargo test'", "cat README.md", "python3 -c 'print(\"vitest\")'",
                        "pnpm run test --help", "playwright install", "npx tsc --version",
                        "node script.js --test", "env CI=1 echo '&&' pnpm test"):
            with self.subTest(command=command):
                self.assertIsNone(event(command))
                self.assertIsNone(event(command, 1))

    def test_shell_tail_cannot_turn_a_failure_into_a_pass(self):
        for cmd in ("pnpm test | tail -10", "pytest || true", "pnpm test; echo done",
                    "pnpm test >file 2>&1; code=$?; tail file; exit 0",
                    "npm test && echo done", "pnpm test\ntrue", "pytest | tee log"):
            with self.subTest(cmd=cmd):
                row, key = event(cmd, output="Tests 49 passed (49)\n")
                self.assertEqual(row["state"], "unknown")
                self.assertIsNone(key)
                self.assertNotIn("passed", row)

    def test_failure_messages_are_closed_and_private_even_for_unknown_commands(self):
        body = "SyntaxError: private\n  File /private/details.py"
        for cmd in ("CI=private pnpm run test --grep private", "python3 private.py"):
            row, _ = event(cmd, 1, body)
            self.assertEqual(row["problem"], "Syntax error")
            self.assertNotIn("private", json.dumps(row))
        self.assertEqual(event("python3 private.py", 1, body)[0]["kind"], "error")
        self.assertEqual(event("pytest", 1, "AssertionError: private")[0]["problem"],
                         "An assertion failed")

    def test_focused_failure_and_python_success(self):
        for summary in ("Tests  1 failed (1)", "Tests: 1 failed, 1 total"):
            row, _ = event("npx vitest run", 1, summary)
            self.assertEqual((row["failed"], row["passed"]), (1, 0))
            self.assertEqual(event("npx vitest run", 0, summary)[0]["state"], "unknown")
        row, _ = event("python3 -m unittest", output="Ran 7 tests in 0.027s\n\nOK\n")
        self.assertEqual(row["passed"], 7)

    def test_conflicting_summary_never_recovers_a_failure(self):
        row, key = event("pnpm test", 0, "Tests  1 failed | 19 passed (20)\n")
        self.assertEqual(row["state"], "unknown")
        self.assertIsNone(key)

    def test_incomplete_or_interrupted_records_never_report_success(self):
        for code in (None, True, 900, "0", {}):
            row, key = event(code=code, status="completed")
            self.assertEqual(row["state"], "unknown")
            self.assertIsNone(key)
        for code in (130, -2, 143):
            row, key = event(code=code)
            self.assertEqual(row["state"], "stopped")
            self.assertIsNone(key)
        self.assertEqual(event(status="inProgress")[0]["state"], "running")
        self.assertNotEqual(event(status="failed")[0]["state"], "pass")

    def test_bad_records_and_unreliable_counts(self):
        for value in (None, 42, "", [], "a" * 8200, ["pytest", 4], ["\x00"], ["sh", "-c", "'"]):
            self.assertIsNone(command_event({"command": value, "exitCode": 0}))
        self.assertIsNone(command_event([]))
        for output in ("Tests 900 passed (1)", "Tests 1000000 passed (1000000)",
                       "Bad counts: Tests 19 passed (19)", "9" * 40000 + " passed in 0.1s"):
            self.assertNotIn("passed", event(output=output)[0])
        row, _ = event(duration={"secs": -1, "nanos": 0}, duration_ms=True)
        self.assertNotIn("ms", row)

    def test_test_retry_followed_by_checkout_inspection(self):
        suite = "pnpm test src/format.test.ts"
        chain = suite + " && git diff --check && git diff && cat package.json && wc -l file"
        passed = " Test Files  1 passed (1)\n      Tests  6 passed (6)\n"
        _, failed_key = event(suite, 1, "Tests  2 failed | 4 passed (6)")
        row, key = event(chain, 0, passed, duration_ms=4200)
        self.assertEqual((row["state"], row["passed"], key), ("pass", 6, failed_key))
        self.assertNotIn("ms", row)
        self.assertNotEqual(event(chain.replace("format", "other"), 0, passed)[1], key)
        for cmd, code, output in ((chain, 1, passed), (chain, 0, ""), (chain, 0, passed * 2),
                                  (chain, 0, passed + "Tests  2 failed (2)"),
                                  (chain, 0, passed + "12 passed in 0.1s"),
                                  (chain, 0, passed + "т" * 16360),
                                  (chain + " && custom-runner", 0, passed),
                                  (chain + " && git show", 0, passed),
                                  (chain + " && env pnpm test", 0, passed),
                                  (suite + " && pnpm --filter app test", 0, passed),
                                  (chain + " || true", 0, passed), (chain + "; true", 0, passed),
                                  (chain + " && npm test", 0, passed), (chain + " | cat", 0, passed)):
            with self.subTest(cmd=cmd):
                row, retry = event(cmd, code, output)
                self.assertEqual(row["state"], "unknown")
                self.assertIsNone(retry)

    def test_environment_preamble_on_its_own_line(self):
        row, _ = event("export CI=1 NO_COLOR=true\npnpm lint && pnpm typecheck && pnpm test && pnpm build")
        self.assertEqual(row["state"], "pass")
        self.assertEqual(row["title"], "Lint → Type check → pnpm test → Build")
