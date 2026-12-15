#!/usr/bin/env python3
"""`launch` deletes the CLI's own logs older than a week (2026-12-15).

A tester asked for it (12-13: "clear any logs older than a week to save disk space"); the owner's logs folder had grown
to 351 files, 949 MB. The CLI capped session logs at 20 per app+prefix, and never removed wineboot logs, installer logs
or the older per-app names at all. prune_old_logs deletes only names the CLI writes, last written more than
NEUTRON_LOG_KEEP_DAYS days ago (default 7, 0 keeps everything), keeps the newest two of each app+prefix whatever their
age, and never a file a running process has open.

Run:  python3 -m unittest test_log_retention   (from tests/)
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import inspect
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
_spec = importlib.util.spec_from_loader("neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
N = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(N)

DAY = 86400
NOW = 1_800_000_000.0


class LogRetention(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="neutron-logs-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def make(self, name, age_days, body=b"x"):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as f:
            f.write(body)
        t = NOW - age_days * DAY
        os.utime(path, (t, t))
        return path

    def prune(self, days=7, **kw):
        with mock.patch.object(N, "_files_open_in", return_value=kw.pop("held", set())):
            return N.prune_old_logs(self.dir, days=days, now=NOW, **kw)

    def left(self):
        return sorted(os.listdir(self.dir))

    def test_old_logs_of_every_kind_go_the_newest_two_of_each_stay(self):
        for i, age in enumerate((20, 15, 10, 9, 1)):
            self.make("premiere-adobe2026-202611%02d-101010.log" % (10 + i), age)
        for i, age in enumerate((40, 30, 20)):
            self.make("wineboot-202610%02d-090000.log" % (10 + i), age)
            self.make("premiere-202609%02d-090000.log" % (10 + i), age)             # the older per-app name
        self.make("program-install-Setup_1.2-20261001-120000.log", 60)
        self.make("program-install-Setup_1.2-20261001-120000-msi.log", 60)
        self.make("program-install-Setup_1.2-20261101-120000.log", 30)
        self.make("program-install-Setup_1.2-20261101-120000-msi.log", 30)
        self.make("program-install-Setup_1.2-20261201-120000.log", 20)
        self.make("program-install-Setup_1.2-20261201-120000-msi.log", 20)
        gone = self.prune()
        self.assertEqual(self.left(), [
            "premiere-20260911-090000.log", "premiere-20260912-090000.log",
            "premiere-adobe2026-20261113-101010.log", "premiere-adobe2026-20261114-101010.log",
            "program-install-Setup_1.2-20261101-120000-msi.log", "program-install-Setup_1.2-20261101-120000.log",
            "program-install-Setup_1.2-20261201-120000-msi.log", "program-install-Setup_1.2-20261201-120000.log",
            "wineboot-20261011-090000.log", "wineboot-20261012-090000.log"])
        self.assertEqual(len(gone), 3 + 1 + 1 + 2)

    def test_a_recent_log_stays_however_many_there_are(self):
        for i in range(6):
            self.make("photoshop-adobe2027-202612%02d-101010.log" % (1 + i), 6.9)
        self.assertEqual(self.prune(), [])
        self.assertEqual(len(self.left()), 6)

    def test_only_its_own_names(self):
        keep = ["notes.txt", "my-trace.log", "premiere-adobe2026-latest.log", ".last-launch-premiere-adobe2026.json",
                "premiere-adobe2026-20261101-101010.log.gz", "msiexec-ABC"]
        for name in keep:
            self.make(name, 100)
        os.mkdir(os.path.join(self.dir, "x-20261101-101010.log"))           # a folder with a log's name
        for i in range(3):                                                   # make the groups old enough to prune
            self.make("premiere-adobe2026-202601%02d-101010.log" % (1 + i), 100)
        os.symlink("/nonexistent", os.path.join(self.dir, "premiere-adobe2026-20250101-101010.log"))
        self.prune()
        for name in keep + ["x-20261101-101010.log", "premiere-adobe2026-20250101-101010.log"]:
            self.assertTrue(os.path.lexists(os.path.join(self.dir, name)), name)

    def test_a_log_a_running_session_writes_stays(self):
        for i in range(4):
            self.make("aftereffects-adobe2026-202611%02d-101010.log" % (1 + i), 30)
        held = {os.path.realpath(os.path.join(self.dir, "aftereffects-adobe2026-20261101-101010.log"))}
        self.prune(held=held)
        self.assertIn("aftereffects-adobe2026-20261101-101010.log", self.left())
        self.assertNotIn("aftereffects-adobe2026-20261102-101010.log", self.left())

    def test_open_files_are_found_in_proc(self):
        path = self.make("bridge-adobe2027-20261101-101010.log", 30)
        with open(path, "rb"):
            self.assertIn(os.path.realpath(path), N._files_open_in(self.dir))
        self.assertNotIn(os.path.realpath(path), N._files_open_in(self.dir))

    def test_proc_is_read_only_when_something_is_old_enough(self):
        self.make("illustrator-adobe2026-20261201-101010.log", 1)
        with mock.patch.object(N, "_files_open_in") as scan:
            N.prune_old_logs(self.dir, days=7, now=NOW)
        scan.assert_not_called()

    def test_zero_keeps_everything(self):
        for i in range(5):
            self.make("premiere-adobe2026-202601%02d-101010.log" % (1 + i), 300)
        self.assertEqual(self.prune(days=0), [])
        self.assertEqual(len(self.left()), 5)

    def test_the_environment_variable(self):
        for raw, want in (("", 7), ("14", 14), ("0", 0), ("-3", 0), ("1.5", 1.5), ("a week", 7)):
            with mock.patch.dict(os.environ, {"NEUTRON_LOG_KEEP_DAYS": raw}), mock.patch.object(N, "log"):
                self.assertEqual(N.log_keep_days(), want, raw)
        for i in range(4):
            self.make("lightroom-adobe2026-202601%02d-101010.log" % (1 + i), 10)
        with mock.patch.dict(os.environ, {"NEUTRON_LOG_KEEP_DAYS": "14"}), \
             mock.patch.object(N, "_files_open_in", return_value=set()):
            self.assertEqual(N.prune_old_logs(self.dir, now=NOW), [])
        with mock.patch.dict(os.environ, {"NEUTRON_LOG_KEEP_DAYS": "0"}), \
             mock.patch.object(N, "_files_open_in", return_value=set()):
            self.assertEqual(N.prune_old_logs(self.dir, now=NOW), [])
        with mock.patch.dict(os.environ, {"NEUTRON_LOG_KEEP_DAYS": "9"}), \
             mock.patch.object(N, "_files_open_in", return_value=set()):
            self.assertEqual(len(N.prune_old_logs(self.dir, now=NOW)), 2)

    def test_a_missing_folder_is_no_error(self):
        self.assertEqual(N.prune_old_logs(os.path.join(self.dir, "none"), days=7, now=NOW), [])

    def test_launch_prunes_once_whether_or_not_it_logs(self):
        src = inspect.getsource(N.cmd_launch)
        self.assertEqual(src.count("prune_old_logs("), 1)
        self.assertLess(src.index("prune_old_logs("), src.index("if want_log:"))


if __name__ == "__main__":
    unittest.main()
