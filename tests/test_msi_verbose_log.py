#!/usr/bin/env python3
"""An MSI installer runs with Windows Installer's verbose log (2026-11-05, Topaz Photo 1.7.1).

`neutron programs install TopazPhoto-1.7.1.msi` ended with "Setup Wizard ended prematurely" and only "the installer
exited with code 67" (msiexec's 1603, cut to 8 bits). Nothing said which step failed: Wine does not write the log a
package asks for with its MsiLogging property, and the CLI ran `msiexec /i` without one. With `/l*v` the log named the
failing custom action (CachePackage: "Unable to enumerate products ... 259"), which led to the msi.dll fix. MSI installs
now always get `/l*v <install log>-msi.log`; the result names it as `msi_log`, and a failure's reason points to it.
An .exe installer is run as before. The installer itself runs in Wine; that part is covered by the lab (PgI-topaz2..5),
here `subprocess.run` is a stand-in that writes the log where msiexec would.

Run (from tests/):  python3 test_msi_verbose_log.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import os
import shutil
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import test_programs as tp


class MsiVerboseLog(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="neutron-test-")
        self.addCleanup(shutil.rmtree, self.home, True)
        env = {"HOME": self.home, "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
               "XDG_CONFIG_HOME": os.path.join(self.home, ".config"), "XDG_CACHE_HOME": os.path.join(self.home, ".cache")}
        self.cli = tp._load_cli(env)
        self.prefix = os.path.join(self.home, "Neutron-Prefixes", "Adobe2026")
        os.makedirs(os.path.join(self.prefix, "drive_c"))
        self.dl = os.path.join(self.home, "Downloads")
        os.makedirs(self.dl)

    def run_installer(self, name, rc, writes_log=True):
        path = os.path.join(self.dl, name)
        open(path, "w").close()
        seen = {}

        def fake_run(cmd, **kw):
            seen["cmd"] = cmd
            if "/l*v" in cmd and writes_log:
                # msiexec gets the Z: form of the Linux path; write the file it names.
                win = cmd[cmd.index("/l*v") + 1]
                self.assertTrue(win.startswith("Z:\\"), win)
                with open(win[2:].replace("\\", "/"), "w") as f:
                    f.write("Action start 4:28:46: CachePackage.\n")
            return subprocess.CompletedProcess(cmd, rc)

        with mock.patch.object(self.cli, "session_display", return_value="wayland"), \
             mock.patch.object(self.cli, "apply_session_display"), \
             mock.patch.object(self.cli, "_prefix_procs", return_value=[]), \
             mock.patch.object(self.cli, "_wait_installer_stages", return_value=True), \
             mock.patch.object(self.cli.subprocess, "run", side_effect=fake_run):
            r = self.cli._run_installer(SimpleNamespace(json=True), self.prefix, path, "/rt/bin/wine", kind="program")
        return r, seen["cmd"]

    def test_msi_gets_a_verbose_log_next_to_the_install_log(self):
        r, cmd = self.run_installer("TopazPhoto-1.7.1.msi", 0)
        self.assertEqual(cmd[:4], ["/rt/bin/wine", "msiexec", "/i", os.path.join(self.dl, "TopazPhoto-1.7.1.msi")])
        self.assertEqual(cmd[4], "/l*v")
        self.assertTrue(r["ok"])
        self.assertEqual(r["msi_log"], r["log"][:-len(".log")] + "-msi.log")
        self.assertTrue(os.path.isfile(r["msi_log"]))

    def test_failed_msi_points_to_its_log(self):
        r, _cmd = self.run_installer("TopazPhoto-1.7.1.msi", 67)
        self.assertFalse(r["ok"])
        self.assertIn("code 67", r["reason"])
        self.assertIn(r["msi_log"], r["reason"])

    def test_no_msi_log_written_falls_back_to_the_install_log(self):
        # msiexec died before opening its log: the reason names the log that exists.
        r, _cmd = self.run_installer("TopazPhoto-1.7.1.msi", 67, writes_log=False)
        self.assertNotIn("msi_log", r)
        self.assertIn(r["log"], r["reason"])

    def test_exe_installer_unchanged(self):
        r, cmd = self.run_installer("flstudio_win64.exe", 0)
        self.assertEqual(cmd, ["/rt/bin/wine", os.path.join(self.dl, "flstudio_win64.exe")])
        self.assertNotIn("msi_log", r)


if __name__ == "__main__":
    unittest.main()
