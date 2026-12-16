"""Check the downloadable ZIP contract independently of a Git checkout."""

import io
import unittest
import zipfile

from tools.release import archive


class ReleaseTest(unittest.TestCase):
    def test_reproducible_zip_keeps_launcher_mode_and_revision(self):
        entries = {"REVISION": (0o644, b"abc\n"), "Dispatch.command": (0o755, b"#!/bin/sh\n")}
        data = archive("dispatch-test", entries)
        self.assertEqual(data, archive("dispatch-test", dict(reversed(list(entries.items())))))
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            self.assertEqual(bundle.namelist(), ["dispatch-test/" + key for key in sorted(entries)])
            for name, (mode, contents) in entries.items():
                member = bundle.getinfo("dispatch-test/" + name)
                self.assertEqual(member.external_attr >> 16, 0o100000 | mode)
                self.assertEqual(member.date_time, (1980, 1, 1, 0, 0, 0))
                self.assertEqual(bundle.read(member), contents)
