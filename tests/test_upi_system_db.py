#!/usr/bin/env python3
"""Tests for UPI's system database (2026-11-12, Mister Horse "Adobe Unified Plugin Installer Agent failed with code
3221226505").

Adobe's plugin installer (UPIA) needs C:\\ProgramData\\Adobe\\UPI\\Configuration\\DB\\UPISys.db, which only UPI's install
hook creates: UPI64.pimx names `customhook\\UPICustomHook.exe -i` as its <install_modifier>, run by Adobe's installer
after unpacking UPI. `ensure_upi_system_db()` runs that hook (read from the .pimx) when UPI is installed and the database
is missing, and does nothing otherwise. Nothing here starts wine: run_wine_work is replaced by a recorder.

Run:  python3 tests/test_upi_system_db.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

_CLI = os.environ.get("NEUTRON_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli():
    spec = importlib.util.spec_from_loader(
        "neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()

PIMX = """<?xml version="1.0"?>
<package_installation_info version="2.0"><name>UPI64</name><packages><pimaInfo>
<modifiers>
  <install_modifier><executable_path>customhook\\UPICustomHook.exe</executable_path>
    <arguments><argument>-i</argument></arguments></install_modifier>
  <uninstall_modifier><executable_path>customhook\\UPICustomHook.exe</executable_path>
    <arguments><argument>-u</argument></arguments></uninstall_modifier>
</modifiers></pimaInfo></packages></package_installation_info>
"""


class UpiSystemDb(unittest.TestCase):
    def setUp(self):
        self.prefix = tempfile.mkdtemp(prefix="neutron-upidb-")
        self.upi = os.path.join(self.prefix, "drive_c", *N.UPI_DIR)
        self.db = os.path.join(self.prefix, "drive_c", *N.UPI_SYSTEM_DB)
        self.runs = []
        self.creates_db = True

        def fake_run(cmd, wine, prefix, env, timeout, **kw):
            self.runs.append((cmd, kw.get("cwd")))
            if self.creates_db:
                os.makedirs(os.path.dirname(self.db), exist_ok=True)
                open(self.db, "wb").close()
            return subprocess.CompletedProcess(cmd, 0)
        self.patch = mock.patch.object(N, "run_wine_work", fake_run)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.prefix)

    def install_upi(self, pimx=PIMX, hook=True):
        os.makedirs(os.path.join(self.upi, "customhook"))
        with open(os.path.join(self.upi, N.UPI_PIMX), "w") as f:
            f.write(pimx)
        if hook:
            open(os.path.join(self.upi, "customhook", "UPICustomHook.exe"), "w").close()

    def run_it(self):
        return N.ensure_upi_system_db("/rt/bin/wine", self.prefix)

    def test_no_upi_runs_nothing(self):
        self.assertIsNone(self.run_it())
        self.assertEqual(self.runs, [])

    def test_missing_db_runs_the_pimx_install_hook(self):
        self.install_upi()
        self.assertEqual(self.run_it(), "created")
        hook = os.path.join(self.upi, "customhook", "UPICustomHook.exe")
        self.assertEqual(self.runs, [(["/rt/bin/wine", hook, "-i"], os.path.dirname(hook))])

    def test_existing_db_is_kept(self):
        self.install_upi()
        os.makedirs(os.path.dirname(self.db))
        open(self.db, "wb").close()
        self.assertEqual(self.run_it(), "kept")
        self.assertEqual(self.runs, [])

    def test_second_call_keeps(self):
        self.install_upi()
        self.assertEqual(self.run_it(), "created")
        self.assertEqual(self.run_it(), "kept")
        self.assertEqual(len(self.runs), 1)

    def test_hook_that_makes_no_db_reports_failed(self):
        self.install_upi()
        self.creates_db = False
        self.assertEqual(self.run_it(), "failed")

    def test_failed_hook_is_not_rerun_until_upi_changes(self):
        # A failing hook can take up to 120 s; it must not run again before every launch.
        self.install_upi()
        self.creates_db = False
        self.assertEqual(self.run_it(), "failed")
        self.assertEqual(self.run_it(), "failed")
        self.assertEqual(len(self.runs), 1)
        # An Adobe update replaces the package: one more try.
        pimx = os.path.join(self.upi, N.UPI_PIMX)
        st = os.stat(pimx)
        os.utime(pimx, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))
        self.creates_db = True
        self.assertEqual(self.run_it(), "created")
        self.assertEqual(len(self.runs), 2)

    def test_missing_hook_exe_runs_nothing(self):
        self.install_upi(hook=False)
        self.assertIsNone(self.run_it())
        self.assertEqual(self.runs, [])

    def test_pimx_without_modifier_or_bad_xml_runs_nothing(self):
        self.install_upi(pimx="<package_installation_info><packages/></package_installation_info>")
        self.assertIsNone(self.run_it())
        with open(os.path.join(self.upi, N.UPI_PIMX), "w") as f:
            f.write("<not xml")
        self.assertIsNone(self.run_it())
        self.assertEqual(self.runs, [])

    def test_hook_path_outside_upi_is_refused(self):
        self.install_upi(pimx=PIMX.replace("customhook\\UPICustomHook.exe</executable_path>\n    <arguments><argument>-i",
                                           "..\\..\\evil.exe</executable_path>\n    <arguments><argument>-i"))
        open(os.path.join(os.path.dirname(os.path.dirname(self.upi)), "evil.exe"), "w").close()
        self.assertIsNone(self.run_it())
        self.assertEqual(self.runs, [])

    def test_hook_timeout_reports_failed(self):
        self.install_upi()
        self.patch.stop()
        with mock.patch.object(N, "run_wine_work", side_effect=subprocess.TimeoutExpired("hook", 120)):
            self.assertEqual(self.run_it(), "failed")
        self.patch.start()


if __name__ == "__main__":
    unittest.main()
