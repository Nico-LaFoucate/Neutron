#!/usr/bin/env python3
"""`neutron plugins install` says "Installed" only when the vendor installer shows it (2026-12-23).

Sapphire's Inno Setup installer, stopped on its first page together with everything in the prefix, exited 0, and the CLI
said "Installed" (lab, 2026-12-21, 2 of 2): Wine can end a program it is told to stop with status 0. And 3010, Windows'
"installed, restart needed", was reported as a failure: Wine passes on the low 8 bits, 194. The status of `wine <exe>`
for the codes below was measured with Wine itself; here a stand-in `wine` script exits with it and writes what the
installer would have left in the prefix.

Run (from tests/):  python3 test_plugin_installer_outcome.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import io
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import test_programs as tp

UNINSTALL = "[Software\\\\Microsoft\\\\Windows\\\\CurrentVersion\\\\Uninstall\\\\%s] 1\n\"DisplayName\"=\"%s\"\n\n"
SESSION = [(11, "wineserver", False), (12, "services.exe", False)]      # what outlives an installer for a few seconds
VST3 = ("Program Files", "Common Files", "VST3")


class PluginInstallerOutcome(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="neutron-test-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.env = {"HOME": self.home, "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
                    "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
                    "XDG_CACHE_HOME": os.path.join(self.home, ".cache")}
        self.cli = tp._load_cli(self.env)
        self.prefix = os.path.join(self.home, "Prefix")
        os.makedirs(os.path.join(self.prefix, "drive_c"))
        self.reg = os.path.join(self.prefix, "system.reg")
        with open(self.reg, "w") as f:
            f.write("WINE REGISTRY Version 2\n\n" + UNINSTALL % ("Old", "Old Plugin"))
        self.wine = os.path.join(self.home, "rt", "bin", "wine")
        os.makedirs(os.path.dirname(self.wine))

    def install(self, does="exit 0", name="setup.exe", procs=SESSION, stages=True, as_json=True):
        """(exit code, the installer's result or the text printed) of `plugins install` with a `wine` that runs `does`."""
        with open(self.wine, "w") as f:
            f.write("#!/bin/sh\n%s\n" % does)
        os.chmod(self.wine, 0o755)
        path = os.path.join(self.home, name)
        open(path, "w").close()
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.env), \
             mock.patch.object(self.cli, "session_display", return_value="wayland"), \
             mock.patch.object(self.cli, "apply_session_display"), \
             mock.patch.object(self.cli, "apply_launch_dpi", return_value=(1.0, "test", 96)), \
             mock.patch.object(self.cli, "resolve_wine", return_value=(self.wine, True)), \
             mock.patch.object(self.cli, "stamp_mismatch", return_value=None), \
             mock.patch.object(self.cli, "_prefix_procs", return_value=procs), \
             mock.patch.object(self.cli, "_wait_installer_stages", return_value=stages), \
             redirect_stdout(out), redirect_stderr(io.StringIO()):
            rc = self.cli.main((["--json"] if as_json else []) + ["plugins", "install", path, "--prefix", self.prefix])
        return rc, (json.loads(out.getvalue())["installed"][0] if as_json else out.getvalue())

    def registers(self, name="Sapphire 2027", then="exit 0"):
        entry = os.path.join(self.home, "entry.reg")
        with open(entry, "w") as f:
            f.write(UNINSTALL % ("New", name))
        return 'cat "%s" >> "%s"; %s' % (entry, self.reg, then)

    def test_an_installer_that_registers_itself_is_installed(self):
        rc, r = self.install(self.registers())
        self.assertEqual((rc, r["ok"], r.get("confirmed"), r["exit_code"]), (0, True, True, 0), r)
        self.assertNotIn("note", r)
        self.assertFalse({"session_closed", "stages_running"} & set(r))
        self.assertIn("[neutron] Installed setup.exe (installer).", self.install(self.registers("Other"), as_json=False)[1])

    def test_an_installer_that_only_adds_a_plugin_file_is_installed(self):
        d = os.path.join(self.prefix, "drive_c", *VST3)
        rc, r = self.install('mkdir -p "%s"; touch "%s/EQ.vst3"' % (d, d))
        self.assertEqual((rc, r.get("confirmed"), r["vst3"]), (0, True, ["EQ.vst3"]), r)
        self.assertEqual(r["note"], self.cli.VST_SCAN_NOTE)

    def test_an_installer_that_only_adds_a_photoshop_plugin_is_installed(self):
        root = os.path.join(self.prefix, "drive_c", "Program Files", "Adobe", "Adobe Photoshop 2025")
        os.makedirs(os.path.join(root, "Plug-ins"))
        open(os.path.join(root, "Photoshop.exe"), "w").close()
        dest = self.cli.plugin_dir(self.prefix, "plugins", "photoshop")
        rc, r = self.install('touch "%s/Filter.8bf"' % dest)
        self.assertEqual((rc, r.get("confirmed")), (0, True), r)

    def test_an_installer_closed_with_the_prefix_is_not_installed(self):
        for procs in ([], [(11, "wineserver", False)]):
            rc, r = self.install("exit 0", procs=procs)
            self.assertEqual((rc, r["ok"], r.get("confirmed")), (1, False, False), r)
            self.assertIn("closed before it finished", r["reason"])
        # Half of its files are there: still not finished.
        d = os.path.join(self.prefix, "drive_c", *VST3)
        rc, r = self.install('mkdir -p "%s"; touch "%s/EQ.vst3"' % (d, d), procs=[])
        self.assertEqual((rc, r["ok"]), (1, False), r)
        text = self.install("exit 0", procs=[], as_json=False)[1]
        self.assertIn("[neutron] Not installed: setup.exe: the installer was closed", text)
        self.assertNotIn("[neutron] Installed", text)

    def test_an_installer_that_finished_before_the_prefix_was_closed_is_installed(self):
        rc, r = self.install(self.registers(), procs=[])
        self.assertEqual((rc, r["ok"], r.get("confirmed")), (0, True, True), r)

    def test_a_session_started_through_another_spelling_of_the_path_is_seen(self):
        link = os.path.join(self.home, "link")
        os.symlink(self.prefix, link)
        self.assertFalse(self.cli._session_alive(self.prefix))
        p = subprocess.Popen(["C:\\Setup\\setup.exe", "30"], executable="/usr/bin/sleep",
                             env={"WINEPREFIX": link + "/", "PATH": os.environ["PATH"]})
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        for _ in range(100):                                    # until the child has its own environment
            if self.cli._session_alive(self.prefix):
                break
            time.sleep(0.05)
        self.assertTrue(self.cli._session_alive(self.prefix))
        self.assertFalse(self.cli._session_alive(self.home))

    def test_nothing_new_is_said_and_is_no_failure(self):
        for does in ("exit 0", self.registers("Microsoft Visual C++ 2015-2022 Redistributable")):
            rc, r = self.install(does)
            self.assertEqual((rc, r["ok"], r.get("confirmed")), (0, True, False), r)
            self.assertIn("same version was installed before", r["note"])
        text = self.install("exit 0", as_json=False)[1]
        self.assertIn("[neutron] Not confirmed: setup.exe (installer).", text)
        self.assertNotIn("to load what was installed", text)
        self.assertNotIn("[neutron] Installed", text)

    def test_restart_needed_is_a_success(self):
        for code, status in ((3010, 194), (1641, 105)):
            for name in ("setup.exe", "setup.msi"):
                with self.subTest(code=code, name=name):
                    rc, r = self.install(self.registers("P%d%s" % (code, name), "exit %d" % status), name=name)
                    self.assertEqual((rc, r["ok"], r.get("confirmed"), r["exit_code"]), (0, True, True, status), r)
                    self.assertEqual(r.get("restart_code"), code)
                    self.assertIn("asks for a restart of Windows to finish (exit code %d)" % code, r["note"])

    def test_errors_are_failures_even_when_something_was_registered(self):
        for status, name, says in ((1, "setup.exe", "code 1 (log"), (67, "setup.exe", "code 67 (log"),
                                   (66, "setup.msi", "1602: it was cancelled"), (67, "setup.msi", "1603: a step of it failed"),
                                   (82, "setup.msi", "1618: another installation"), (102, "setup.msi", "1638: another version")):
            with self.subTest(status=status, name=name):
                rc, r = self.install(self.registers("P%d%s" % (status, name), "exit %d" % status), name=name)
                self.assertEqual((rc, r["ok"], r["exit_code"]), (1, False, status), r)
                self.assertIn(says, r["reason"])
                self.assertNotIn("confirmed", r)

    def test_a_killed_installer_says_so(self):
        rc, r = self.install("kill -9 $$")
        self.assertEqual((rc, r["ok"], r["exit_code"]), (1, False, -9), r)
        self.assertIn("stopped (signal 9) before it finished", r["reason"])

    def test_a_stage_that_never_ends_is_not_a_success(self):
        rc, r = self.install(self.registers(), stages=False)
        self.assertEqual((rc, r["ok"], r.get("confirmed")), (0, True, False), r)
        self.assertIn("still running after an hour", r["note"])

    def test_the_codes_as_wine_passes_them_on(self):
        self.assertEqual(self.cli.INSTALLER_RESTART_CODES, {194: 3010, 105: 1641})
        self.assertEqual({k: v[0] for k, v in self.cli.MSI_EXIT_CODES.items()},
                         {66: 1602, 67: 1603, 82: 1618, 83: 1619, 84: 1620, 97: 1633, 102: 1638})


if __name__ == "__main__":
    unittest.main()
