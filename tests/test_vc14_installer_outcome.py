#!/usr/bin/env python3
"""Tests for checking what Microsoft's VC++ 2015-2022 installer left in a prefix (2026-11-19, GitHub Mud-Hut#3).

The reporter's Lightroom Classic stopped at once with "process exited immediately (code 53)": mfc140u.dll was not found
(c0000135). MFC comes only from Microsoft's VC++ 2015-2022 installer, a 32-bit program that needs a window even with /q.
Without the 32-bit window libraries it stopped with exit 130 ("Failed to create window") in every provision, the nine
pinned DLLs were copied anyway, provision said ok, and doctor said "VC++ runtimes ... in place". Now provision checks
what the installer left (MFC in system32 and syswow64, and its registration), reports a failed step with the reason
and the repair, and doctor checks the same. A newer v14 build that Adobe's installer put over ours counts as
installed, so it no longer makes every provision run both installers again.

Everything runs on a fake prefix in a temp directory; no wine is started (the installers, the download step, font
registration and reg_import are replaced).

Run:  python3 tests/test_vc14_installer_outcome.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
import shutil
import tempfile
import unittest
from unittest import mock

_CLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli():
    spec = importlib.util.spec_from_loader(
        "neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()

OURS = ('"DisplayName"="Microsoft Visual C++ 2015-2022 Redistributable (x64) - 14.44.35211"\n'
        '"DisplayName"="Microsoft Visual C++ 2015-2022 Redistributable (x86) - 14.44.35211"\n')
ADOBES = ('"DisplayName"="Microsoft Visual C++ v14 Redistributable (x64) - 14.51.36247"\n'
          '"DisplayName"="Microsoft Visual C++ v14 Redistributable (x86) - 14.51.36247"\n')
LIB32 = ("the 32-bit libraries for windows are missing (libwayland-egl.so.1), so 32-bit programs, like Adobe's "
         "installers and helpers, cannot open windows or show text. Install them: `sudo apt install libwayland-egl1:i386`")


class Vc14Outcome(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neutron-vc14-")
        self.prefix = os.path.join(self.tmp, "Adobe")
        self.win = os.path.join(self.prefix, "drive_c", "windows")
        for d in ("system32", "syswow64", "temp"):
            os.makedirs(os.path.join(self.win, d))
        self.reg("")
        self.cache = os.path.join(self.tmp, "cached")
        with open(self.cache, "wb") as f:
            f.write(b"MZ")
        self.installers = []

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def reg(self, text):
        with open(os.path.join(self.prefix, "system.reg"), "w") as f:
            f.write("WINE REGISTRY Version 2\n" + text)

    def mfc(self):
        for d in ("system32", "syswow64"):
            for n in N.VC14_INSTALLER_FILES:
                with open(os.path.join(self.win, d, n), "wb") as f:
                    f.write(b"MZ")

    def install(self, installer_works):
        """install_microsoft with Microsoft's installers replaced: they register VC++ and put MFC in place, or (like
        the reporter's, without the 32-bit window libraries) leave nothing and exit 130."""
        def run(wine, prefix, key, args=("/q",)):
            self.installers.append(key)
            if not installer_works:
                return 130
            if key == "vc2022-x64.exe":
                self.reg(OURS)
                self.mfc()
            return 0
        with mock.patch.object(N, "ms_fetch", return_value={"ok": True, "fetched": []}), \
             mock.patch.object(N, "_ms_cached", return_value=self.cache), \
             mock.patch.object(N, "_run_ms_installer", side_effect=run), \
             mock.patch.object(N, "register_prefix_fonts"), \
             mock.patch.object(N, "reg_import"), \
             mock.patch.object(N, "lib32_problem", return_value=self.lib32):
            return N.install_microsoft(os.path.join(self.tmp, "rt", "bin", "wine"), self.prefix)

    lib32 = None

    def test_empty_prefix_misses_registration_and_mfc(self):
        miss = N.vc14_missing(self.prefix)
        self.assertEqual(miss[:2], ["x64 registration", "x86 registration"])
        self.assertIn("system32/mfc140u.dll", miss)
        self.assertIn("syswow64/mfc140u.dll", miss)
        self.assertEqual(len(miss), 2 + 2 * len(N.VC14_INSTALLER_FILES))

    def test_our_build_installed(self):
        self.reg(OURS)
        self.mfc()
        self.assertEqual(N.vc14_missing(self.prefix), [])

    def test_adobes_newer_v14_build_counts(self):
        self.reg(ADOBES)
        self.mfc()
        self.assertEqual(N.vc14_missing(self.prefix), [])

    def test_an_older_v14_build_does_not(self):
        self.reg(OURS.replace("14.44.35211", "14.40.33810"))
        self.mfc()
        self.assertEqual(N.vc14_missing(self.prefix), ["x64 registration", "x86 registration"])

    def test_registration_without_mfc_is_not_installed(self):
        self.reg(OURS)
        os.makedirs(os.path.join(self.win, "system32"), exist_ok=True)
        self.assertEqual(N.vc14_missing(self.prefix),
                         [f"{d}/{n}" for d in ("system32", "syswow64") for n in N.VC14_INSTALLER_FILES])

    def test_failed_installer_fails_the_step_with_the_reason(self):
        self.lib32 = LIB32
        st = self.install(installer_works=False)
        self.assertEqual(self.installers, ["vc2022-x86.exe", "vc2022-x64.exe"])
        self.assertFalse(st["ok"])
        self.assertEqual(st["installers"], {"vc2022-x86.exe": 130, "vc2022-x64.exe": 130})
        self.assertIn("system32/mfc140u.dll", st["vc14_missing"])
        self.assertIn("Microsoft's VC++ 2015-2022 installer did not finish in this prefix", st["detail"])
        self.assertIn("Lightroom Classic, cannot start", st["detail"])
        self.assertIn("The installer is a 32-bit program, and the 32-bit libraries for windows are missing", st["detail"])
        self.assertIn("`sudo apt install libwayland-egl1:i386`", st["detail"])
        self.assertTrue(st["detail"].endswith("Then run `neutron prefix provision %s`." % self.prefix))

    def test_failed_installer_without_a_lib32_problem(self):
        st = self.install(installer_works=False)
        self.assertFalse(st["ok"])
        self.assertTrue(st["detail"].endswith("Run `neutron prefix provision %s`." % self.prefix))
        self.assertNotIn("32-bit program", st["detail"])

    def test_installer_that_works(self):
        st = self.install(installer_works=True)
        self.assertTrue(st["ok"])
        self.assertNotIn("vc14_missing", st)

    def test_installed_prefix_runs_no_installer(self):
        self.reg(ADOBES)
        self.mfc()
        st = self.install(installer_works=True)
        self.assertTrue(st["ok"])
        self.assertEqual(self.installers, [])

    def test_doctor_reports_missing_mfc(self):
        """The pinned files all pass, MFC is missing: doctor's microsoft-components is a problem, with the repair."""
        self.lib32 = LIB32
        good = {sha: sha for (_dl, _m, sha, d, _n) in N.MS_FILES.values() if d}

        def sha_of(path):
            for (_dl, _m, sha, d, n) in N.MS_FILES.values():
                if d and path == os.path.join(self.win, d, n):
                    return good[sha]
            return None
        with mock.patch.object(N, "_sha256_file", side_effect=sha_of), \
             mock.patch.object(N, "lib32_problem", return_value=LIB32):
            checks = N.doctor_checks(self.prefix)
        ms = [c for c in checks if c["name"] == "microsoft-components"]
        self.assertEqual(len(ms), 1, [c["name"] for c in checks])
        self.assertFalse(ms[0]["ok"])
        self.assertIn("mfc140u.dll", ms[0]["detail"])
        self.assertIn("`neutron prefix provision %s`" % self.prefix, ms[0]["detail"])
        self.assertFalse(N.doctor_healthy(checks))

    def test_doctor_passes_when_installed(self):
        self.reg(OURS)
        self.mfc()
        good = {(d, n): sha for (_dl, _m, sha, d, n) in N.MS_FILES.values() if d}

        def sha_of(path):
            for (d, n), sha in good.items():
                if path == os.path.join(self.win, d, n):
                    return sha
            return None
        with mock.patch.object(N, "_sha256_file", side_effect=sha_of), \
             mock.patch.object(N, "lib32_problem", return_value=None):
            checks = N.doctor_checks(self.prefix)
        ms = [c for c in checks if c["name"] == "microsoft-components"]
        self.assertEqual(ms, [{"name": "microsoft-components", "ok": True,
                               "detail": "VC++ runtimes, UCRT, d3dcompiler_47, GDI+ and core fonts in place",
                               "scope": "prefix"}])


if __name__ == "__main__":
    unittest.main()
