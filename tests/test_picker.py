"""Exercise the desktop chooser contract without a display or a real dialog."""

import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from dispatch_core import picker


class PickerTest(unittest.TestCase):
    def setUp(self):
        self.start(patch.dict(os.environ, {"PATH": "/checkout/bin", "DISPLAY": ":1"}, clear=True))
        self.start(patch.object(sys, "platform", "linux"))
        self.run_dialog = self.start(patch.object(subprocess, "run"))
        self.which = self.start(patch.object(picker.shutil, "which", return_value=None))
        self.module = self.start(patch.object(picker, "find_spec", return_value=None))

    def start(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def result(self, code, output=b"", error=b""):
        self.run_dialog.return_value = subprocess.CompletedProcess([], code, output, error)

    def test_macos_uses_fixed_script_and_preserves_folder_name(self):
        sys.platform = "darwin"
        self.which.return_value = "/usr/bin/osascript"
        self.assertTrue(picker.availability())
        self.run_dialog.assert_not_called()
        folder = "/sample/Git projects/é $(test) "
        self.result(0, (folder + "/\n").encode())
        self.assertEqual(picker.choose(), Path(folder))
        self.which.assert_called_with("/usr/bin/osascript")
        args, kwargs = self.run_dialog.call_args
        self.assertEqual(args[0][:2], ["/usr/bin/osascript", "-e"])
        self.assertIn("choose folder", args[0][2])
        self.assertIn("on error number -128", args[0][2])
        self.assertNotIn(folder, args[0][2])
        self.assertFalse(kwargs.get("shell"))
        self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
        self.assertTrue(kwargs["capture_output"])
        self.assertEqual(kwargs["timeout"], 120)
        self.result(0, b"\n")
        self.assertIsNone(picker.choose())
        self.result(1, error=b"private OS error")
        self.assert_failed()

    def test_linux_desktop_tools_ignore_path_and_handle_cancel(self):
        os.environ.pop("DISPLAY")
        os.environ["WAYLAND_DISPLAY"] = "wayland-0"
        for tool, option in (("zenity", "--directory"), ("kdialog", "--getexistingdirectory")):
            with self.subTest(tool=tool):
                binary = "/usr/bin/" + tool
                self.which.side_effect = lambda name, path: binary if name == tool else None
                self.assertTrue(picker.availability())
                self.result(0, b"/sample/project\n")
                self.assertEqual(picker.choose(), Path("/sample/project"))
                self.which.assert_called_with(tool, path="/usr/bin:/bin")
                command = self.run_dialog.call_args.args[0]
                self.assertEqual(command[0], binary)
                self.assertIn(option, command)
                self.result(1)
                self.assertIsNone(picker.choose())
                self.result(1, error=b"cannot open private display")
                self.assert_failed()
        self.module.assert_not_called()

    def test_tk_needs_both_modules_and_runs_in_an_isolated_process(self):
        self.module.side_effect = lambda name: name == "tkinter"
        self.assertFalse(picker.availability())
        self.module.side_effect = None
        self.module.return_value = True
        self.assertTrue(picker.availability())
        self.run_dialog.assert_not_called()
        self.result(0, b"/sample/desktop\n")
        self.assertEqual(picker.choose(), Path("/sample/desktop"))
        command = self.run_dialog.call_args.args[0]
        self.assertEqual(command[:2], [sys.executable, "-IBS"])
        script = command[command.index("-c") + 1]
        compile(script, "<tk-dialog>", "exec")
        self.assertIn("askdirectory", script)
        self.result(0, b"\n")
        self.assertIsNone(picker.choose())

    def test_unavailable_never_launches_a_process(self):
        for platform in ("linux", "darwin", "unsupported"):
            sys.platform = platform
            with self.subTest(platform=platform):
                self.assertFalse(picker.availability())
                with self.assertRaisesRegex(ValueError, "No folder picker"):
                    picker.choose()
        sys.platform = "linux"
        os.environ.pop("DISPLAY")
        self.which.return_value = "/usr/bin/zenity"
        self.module.return_value = True
        self.assertFalse(picker.availability())
        self.run_dialog.assert_not_called()

    def assert_failed(self):
        with self.assertRaises(ValueError) as error:
            picker.choose()
        self.assertEqual(str(error.exception),
                         "Could not choose a folder. Try again or connect the project from a terminal.")

    def test_bad_output_failures_and_timeouts_are_private(self):
        self.which.return_value = "/usr/bin/zenity"
        for output in (b"", b"relative", b"/private\0", b"/one\n/two\n", b"/private\xff"):
            with self.subTest(output=output):
                self.result(0, output)
                self.assert_failed()
        self.result(2, b"/private\n", b"private details")
        self.assert_failed()
        for error in (PermissionError("private"), subprocess.TimeoutExpired("private", 120)):
            self.run_dialog.side_effect = error
            self.assert_failed()
