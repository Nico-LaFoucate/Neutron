#!/usr/bin/env python3
"""`neutron uninstall` and `prefix remove` leave what is in use alone (2026-12-23).

  * uninstall that keeps the prefixes (the default) deleted the Wine runtime under open apps: only --delete-prefixes
    looked for them. Now both refuse while an app is open, close Adobe's leftover helpers first, and refuse while
    anything still runs from Neutron's runtimes.

The "processes" are copies of `sleep`; nothing starts wine.

Run:  python3 tests/test_uninstall_while_open.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import json
import os
import shutil
import subprocess
import unittest

import test_runtime_prune_and_uninstall as base

PHOTOSHOP = "C:\\Program Files\\Adobe\\Adobe Photoshop 2026\\Photoshop.exe"
IPCBROKER = "C:\\Program Files (x86)\\Common Files\\Adobe\\Adobe Desktop Common\\IPCBox\\AdobeIPCBroker.exe"


class Case(base.FakeHome):
    def setUp(self):
        super().setUp()
        self.wine = os.path.join(self.runtime("neutron-wine-11.10-256", 4000), "bin")
        self.adobe = self.prefix("Adobe", 4000)
        exe = os.path.join(self.adobe, "drive_c", *PHOTOSHOP[3:].split("\\"))
        os.makedirs(os.path.dirname(exe))
        open(exe, "wb").close()

    def run_from_runtime(self, argv0, prefix=None):
        """A process running from the runtime's loader, as every Wine process does."""
        loader = os.path.join(self.wine, "wine-preloader")
        if not os.path.exists(loader):
            shutil.copy("/usr/bin/sleep", loader)
        p = subprocess.Popen([argv0, "60"], executable=loader, env=dict(os.environ, WINEPREFIX=prefix or self.adobe))
        self.procs.append(p)
        return p

    def refused(self, *argv):
        rc, text = self.call("--json", *argv)
        self.assertEqual(rc, self.cli.EX_RUNNING, text)
        self.assertTrue(os.path.isdir(self.rt), "the runtime was deleted")
        self.assertTrue(os.path.isdir(self.adobe), "the prefix was removed")
        return json.loads(text)


class OpenApps(Case):
    def test_refused_while_an_app_is_open(self):
        app = self.run_from_runtime(PHOTOSHOP)
        for extra in ((), ("--delete-prefixes",)):
            out = self.refused("uninstall", "--yes", *extra)
            self.assertEqual(out["running"], ["photoshop"])
            self.assertIn(self.adobe, out["reason"])
        self.assertIsNone(app.poll())

    def test_leftover_helpers_are_closed_first(self):
        helper = self.run_from_runtime(IPCBROKER)
        rc, text = self.call("--json", "uninstall", "--yes")
        self.assertEqual(rc, 0, text)
        self.assertIsNotNone(helper.wait(timeout=5))
        self.assertFalse(os.path.exists(self.rt))
        self.assertTrue(os.path.isdir(self.adobe))

    def test_refused_while_another_prefix_runs_on_the_runtime(self):
        """A prefix Neutron did not record: nothing in it is closed, and its Wine is not deleted."""
        app = self.run_from_runtime("C:\\Tool\\tool.exe", prefix=os.path.join(self.home, "by-hand"))
        out = self.refused("uninstall", "--yes")
        self.assertEqual(out["running"], ["tool.exe"])
        self.assertIsNone(app.poll())

    def test_the_plan_is_shown_with_an_app_open(self):
        self.run_from_runtime(PHOTOSHOP)
        rc, text = self.call("--json", "uninstall")
        self.assertEqual(rc, self.cli.EX_FAIL)
        self.assertIn(self.rt, json.loads(text)["remove"])


if __name__ == "__main__":
    unittest.main()
