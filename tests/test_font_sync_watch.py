#!/usr/bin/env python3
"""Adobe Fonts syncing when Core Sync reports in before the account data (GitHub Neutron#99, 2027-01-01): Core Sync is
ended once, after the data has arrived, and only then. Nothing here starts wine: the processes are made up.

Run:  python3 tests/test_font_sync_watch.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
import shutil
import signal
import tempfile
import threading
import time
import unittest
from unittest import mock

_CLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
spec = importlib.util.spec_from_loader("neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
N = importlib.util.module_from_spec(spec)
spec.loader.exec_module(N)

START = "01/01/27 | [INFO] | ADCS | ******* START Adobe Desktop Service. Version: 6.11.0.483 *******\n"
CORE = "01/01/27 | [INFO] | ADCS | FontsPanel_BL | Inside coreSyncLaunched\n"
DATA = "01/01/27 | [INFO] | ADCS | fetchAndDispatchUserContextData: Complete - dispatched 382 features, 6 applets\n"
ON = "01/01/27 | [INFO] | ADCS | Send Update Preferences to LiveType: ON\n"
OFF = ON.replace("ON\n", "OFF\n")
ADS, CORESYNC, OTHER = 101, 102, 103


class State(unittest.TestCase):
    def test_states(self):
        for text, want in (("", None), (START, None), (START + CORE, None), (START + DATA, None),
                           (START + CORE + DATA, "missed"), (START + DATA + CORE + ON, "decided"),
                           (START + DATA + CORE + OFF, "decided"), (START + DATA + CORE, "missed"),
                           (START + DATA + CORE + ON + START + CORE, None), (START + CORE + DATA + START, None)):
            self.assertEqual(N.font_sync_state(text), want, repr(text))


class Watch(unittest.TestCase):
    def setUp(self):
        self.prefix = tempfile.mkdtemp(prefix="neutron-fontsync-")
        self.addCleanup(shutil.rmtree, self.prefix)
        d = os.path.join(self.prefix, "drive_c", "users", "artist", "AppData", "Local", "Temp", "CreativeCloud", "ACC")
        os.makedirs(d)
        self.log = os.path.join(d, "ACC.log")
        self.exes = {ADS: "C:/Program Files (x86)/Common Files/Adobe/Adobe Desktop Common/ADS/Adobe Desktop Service.exe",
                     CORESYNC: "C:/Program Files (x86)/Adobe/Adobe Sync/CoreSync/CoreSync.exe", OTHER: "C:/a/App.exe"}
        self.killed = []
        for p in (mock.patch.object(N, "_prefix_procs", lambda prefix: [(p, "x", True) for p in self.exes]),
                  mock.patch.object(N, "_proc_win_exe", lambda pid: self.exes[pid]),
                  mock.patch.object(N.os, "kill", lambda pid, sig: self.killed.append((pid, sig)))):
            p.start()
            self.addCleanup(p.stop)

    def write(self, text, mode="ab"):
        with open(self.log, mode) as f:
            f.write(text.encode("utf-16-le"))

    def watch(self, pid=None, watch_for=1.0):
        return N.watch_font_sync(self.prefix, pid or os.getpid(), poll=0.02, watch_for=watch_for, settle=0.05)

    def later(self, *steps):
        def run():
            for wait, what in steps:
                time.sleep(wait)
                what()
        t = threading.Thread(target=run)
        t.start()
        self.addCleanup(t.join)

    def test_missed_is_restarted_once(self):
        self.write(START + CORE + DATA)
        self.assertEqual(self.watch(), "restarted")
        self.assertEqual(self.killed, [(CORESYNC, signal.SIGTERM)])

    def test_data_arriving_late(self):
        self.write(START + CORE)
        self.later((0.3, lambda: self.write(DATA)))
        self.assertEqual(self.watch(), "restarted")
        self.assertEqual(self.killed, [(CORESYNC, signal.SIGTERM)])

    def test_decided_on_or_off_is_left_alone(self):
        for answer in (ON, OFF):
            self.write(START + DATA + CORE + answer, "wb")
            self.assertEqual(self.watch(), "decided")
        self.assertEqual(self.killed, [])

    def test_answer_just_after_the_report(self):
        self.write(START + DATA + CORE)
        self.later((0.02, lambda: self.write(ON)))
        self.assertEqual(self.watch(), "decided")
        self.assertEqual(self.killed, [])

    def test_offline_never_ends_anything(self):
        self.write(START + CORE)
        self.assertEqual(self.watch(watch_for=0.2), "no answer")
        self.assertEqual(self.killed, [])

    def test_an_earlier_start_is_not_read(self):
        """The service is not running yet: the last start's lines are old. Then it starts, in the same file or afresh."""
        ads = self.exes.pop(ADS)
        self.write(START + CORE + DATA)
        self.later((0.15, lambda: (self.exes.update({ADS: ads}), self.write(START + DATA + CORE + ON))))
        self.assertEqual(self.watch(), "decided")
        del self.exes[ADS]
        self.later((0.15, lambda: (self.write(START, "wb"), self.exes.update({ADS: ads}), self.write(CORE + DATA))))
        self.assertEqual(self.watch(), "restarted")
        self.assertEqual(len(self.killed), 1)

    def test_no_log_and_app_gone(self):
        self.assertEqual(self.watch(watch_for=0.1), "no answer")
        with mock.patch.object(N, "_proc_start_time", side_effect=["1", None]):
            self.assertEqual(self.watch(), "app closed")
        self.assertEqual(self.killed, [])

    def test_started_only_with_adobes_font_service(self):
        base = os.path.join(self.prefix, "drive_c", "Program Files (x86)")
        files = [os.path.join(base, "Common Files", "Adobe", "Adobe Desktop Common", "ADS", "Adobe Desktop Service.exe"),
                 os.path.join(base, "Adobe", "Adobe Sync", "CoreSync", "CoreSync.exe")]
        with mock.patch.object(N, "_start_detached_watch") as start:
            for n, f in enumerate(files):
                N._start_font_sync_watch(self.prefix, 1)
                self.assertEqual(start.call_count, 0, n)
                os.makedirs(os.path.dirname(f))
                open(f, "w").close()
            with mock.patch.dict(os.environ, {N.FONT_SYNC_GATE: "0"}):
                N._start_font_sync_watch(self.prefix, 1)
            self.assertEqual(start.call_count, 0)
            N._start_font_sync_watch(self.prefix, 1)
            self.assertEqual(start.call_count, 1)


if __name__ == "__main__":
    unittest.main()
