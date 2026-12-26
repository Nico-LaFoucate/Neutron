#!/usr/bin/env python3
"""Tests for the system colors of the web browser inside programs (2026-12-26).

A prefix's dark palette made the text of unstyled web form fields light gray on white. `ensure_browser_system_colors()`
sets SystemColors=default under HKCU\\Software\\Wine\\AppDefaults\\msedgewebview2.exe once, keeps any value that is there,
and leaves Adobe's panel browser (CEPHtmlEngine.exe) alone. Nothing here starts wine: reg_set is replaced by a recorder.

Run:  python3 tests/test_browser_system_colors.py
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
SECTION = "[Software\\\\Wine\\\\AppDefaults\\\\msedgewebview2.exe] 1793900000\n"
KEY = "HKCU\\Software\\Wine\\AppDefaults\\msedgewebview2.exe"


class BrowserSystemColors(unittest.TestCase):
    def setUp(self):
        self.prefix = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.prefix, True)
        self.writes = []
        p = mock.patch.object(N, "reg_set", lambda wine, prefix, *a: self.writes.append(a))
        p.start()
        self.addCleanup(p.stop)

    def run_with(self, text):
        if text is not None:
            with open(os.path.join(self.prefix, "user.reg"), "w") as f:
                f.write(text)
        return list(N.ensure_browser_system_colors("wine", self.prefix))

    def test_added_once(self):
        self.assertEqual(self.run_with(USER_REG), [("msedgewebview2.exe", "added")])
        self.assertEqual(self.writes, [(KEY, "SystemColors", "REG_SZ", "default")])

    def test_kept(self):
        for value in ("default", "palette"):
            self.assertEqual(self.run_with(USER_REG + SECTION + '"SystemColors"="%s"\n\n' % value),
                             [("msedgewebview2.exe", "kept")])
        self.assertEqual(self.writes, [])

    def test_other_value_of_the_key(self):
        self.assertEqual(self.run_with(USER_REG + SECTION + '"Version"="win10"\n\n'), [("msedgewebview2.exe", "added")])

    def test_unreadable(self):
        self.assertEqual(self.run_with(None), [("msedgewebview2.exe", "unreadable")])
        self.assertEqual(self.writes, [])

    def test_not_the_panels(self):
        self.assertNotIn("cephtmlengine.exe", [e.lower() for e in N.BROWSER_COLOR_EXES])


if __name__ == "__main__":
    unittest.main()
