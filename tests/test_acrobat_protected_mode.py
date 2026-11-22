#!/usr/bin/env python3
"""Tests for Acrobat's Protected Mode switch (2026-11-09, his decision C218).

Acrobat's sandbox cannot run under Wine: AppContainer mode stops at its "AppContainer Incompatibility" dialog, and with
it declined Acrobat 26.002 exits. `ensure_acrobat_protected_mode_off()` sets bProtectedMode and
bEnableProtectedModeAppContainer to 0 under HKCU\\Software\\Adobe\\Adobe Acrobat\\DC\\Privileged for a prefix with
Acrobat, at provision and before each Acrobat launch, and writes nothing when both are already 0. Nothing here starts
wine: reg_set is replaced by a recorder.

Run:  python3 tests/test_acrobat_protected_mode.py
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

USER_REG = "WINE REGISTRY Version 2\n;; All keys relative to \\\\User\\\\S-1-5-21-0-0-0-1000\n\n#arch=win64\n\n"
PRIVILEGED = "[Software\\\\Adobe\\\\Adobe Acrobat\\\\DC\\\\Privileged] 1793900000\n"
KEY = "HKCU\\Software\\Adobe\\Adobe Acrobat\\DC\\Privileged"


class AcrobatProtectedMode(unittest.TestCase):
    def setUp(self):
        self.prefix = tempfile.mkdtemp(prefix="neutron-acropm-")
        self.writes = []
        self.patch = mock.patch.object(N, "reg_set", lambda wine, prefix, key, name, vtype, data:
                                       self.writes.append((key, name, vtype, data)))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.prefix)

    def install_acrobat(self):
        d = os.path.join(self.prefix, "drive_c", "Program Files", "Adobe", "Acrobat DC", "Acrobat")
        os.makedirs(d)
        open(os.path.join(d, "Acrobat.exe"), "w").close()

    def user_reg(self, text):
        with open(os.path.join(self.prefix, "user.reg"), "w") as f:
            f.write(USER_REG + text)

    def run_it(self):
        return N.ensure_acrobat_protected_mode_off("/rt/bin/wine", self.prefix)

    def test_no_acrobat_writes_nothing(self):
        self.user_reg("")
        self.assertIsNone(self.run_it())
        self.assertEqual(self.writes, [])

    def test_unreadable_user_reg_writes_nothing(self):
        self.install_acrobat()
        self.assertIsNone(self.run_it())
        self.assertEqual(self.writes, [])

    def test_fresh_prefix_sets_both(self):
        self.install_acrobat()
        self.user_reg("")
        self.assertEqual(self.run_it(), "set")
        self.assertEqual(self.writes, [(KEY, "bProtectedMode", "REG_DWORD", "0"),
                                       (KEY, "bEnableProtectedModeAppContainer", "REG_DWORD", "0")])

    def test_acrobat_default_on_is_switched_off(self):
        self.install_acrobat()
        self.user_reg(PRIVILEGED + '"bEnableProtectedModeAppContainer"=dword:00000000\n"bProtectedMode"=dword:00000001\n')
        self.assertEqual(self.run_it(), "set")
        self.assertEqual(self.writes, [(KEY, "bProtectedMode", "REG_DWORD", "0")])

    def test_both_off_is_kept(self):
        self.install_acrobat()
        self.user_reg(PRIVILEGED + '"bEnableProtectedModeAppContainer"=dword:00000000\n"bProtectedMode"=dword:00000000\n'
                      '"bUpdater"=dword:00000001\n')
        self.assertEqual(self.run_it(), "kept")
        self.assertEqual(self.writes, [])

    def test_other_keys_values_are_not_read(self):
        self.install_acrobat()
        self.user_reg('[Software\\\\Adobe\\\\Adobe Acrobat\\\\DC\\\\AVGeneral] 1793900000\n"bProtectedMode"=dword:00000000\n'
                      + PRIVILEGED + '"bProtectedMode"=dword:00000001\n')
        self.assertEqual(self.run_it(), "set")
        self.assertEqual([w[1] for w in self.writes], ["bProtectedMode", "bEnableProtectedModeAppContainer"])


if __name__ == "__main__":
    unittest.main()
