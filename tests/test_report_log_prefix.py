#!/usr/bin/env python3
"""`neutron report` must not attach another prefix's log.

_newest_log matched the prefix slug as a substring, so a report for the
"Adobe" prefix picked up the newer log of "My-Adobe" ("-adobe-" is inside
"photoshop-my-adobe-..."): the wrong prefix's log in a bug report.

Run:  python3 -m unittest test_report_log_prefix   (from tests/)
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
import unittest
from unittest import mock

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
_spec = importlib.util.spec_from_loader("neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
N = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(N)


class NewestLogPrefix(unittest.TestCase):
    def test_a_longer_slug_is_not_this_prefix(self):
        os.makedirs(N.NEUTRON_LOGS_DIR, exist_ok=True)
        older = os.path.join(N.NEUTRON_LOGS_DIR, "photoshop-adobe-20261231-100000.log")
        newer = os.path.join(N.NEUTRON_LOGS_DIR, "photoshop-my-adobe-20261231-110000.log")
        for path, mtime in ((older, 1000), (newer, 2000)):
            with open(path, "w") as f:
                f.write("x\n")
            os.utime(path, (mtime, mtime))
        with mock.patch.object(N, "_prefix_slug", return_value="adobe"):
            self.assertEqual(N._newest_log("photoshop", "/x/Adobe"), older)
            self.assertEqual(N._newest_log(None, "/x/Adobe"), older)

    def test_a_program_log_is_found_without_an_app(self):
        # A program's id carries dashes ("program-native-access-..."), so
        # without --app its log must still match its prefix's slug -- while a
        # newer log of a longer slug ("my-nativeaccess") must not.
        os.makedirs(N.NEUTRON_LOGS_DIR, exist_ok=True)
        program = os.path.join(
            N.NEUTRON_LOGS_DIR, "program-native-access-nativeaccess-20261231-100000.log")
        other = os.path.join(
            N.NEUTRON_LOGS_DIR, "photoshop-my-nativeaccess-20261231-110000.log")
        for path, mtime in ((program, 3000), (other, 4000)):
            with open(path, "w") as f:
                f.write("x\n")
            os.utime(path, (mtime, mtime))
        with mock.patch.object(N, "_prefix_slug", return_value="nativeaccess"):
            self.assertEqual(N._newest_log(None, "/x/NativeAccess"), program)
            self.assertEqual(
                N._newest_log("program-native-access", "/x/NativeAccess"), program)


if __name__ == "__main__":
    unittest.main()
