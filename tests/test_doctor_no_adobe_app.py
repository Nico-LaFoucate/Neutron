#!/usr/bin/env python3
"""doctor on a prefix with no Adobe app in it yet (2026-11-29).

Fedora 45 and Ubuntu 26.04 VMs, the no-terminal install test: a fresh prefix holding one program (no Adobe app yet)
read "2 problems": adobe-app ("no known Adobe app found") and font-replacements (the map points at Adobe Clean, which
is not in the prefix), the second one telling the user to run `neutron fonts repair`, which cannot help: only an
Adobe app brings Adobe Clean. Nothing in such a prefix is broken, so both read pending (ok stays True), and doctor
says healthy. With an Adobe app installed, a missing Adobe Clean is still a problem, and so is a damaged map in a
prefix with no app (repair restores the map).

Known-bad: NEUTRON_CLI_UNDER_TEST=<pre-fix copy> fails.

Run:  python3 tests/test_doctor_no_adobe_app.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
import shutil
import tempfile
import unittest
from unittest import mock

_CLI = os.environ.get("NEUTRON_CLI_UNDER_TEST") or \
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli():
    spec = importlib.util.spec_from_loader(
        "neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()

ABSENT = {"name": "replacements", "status": "bad", "missing": [], "absent_targets": ["Adobe Clean"], "differ": {},
          "detail": "all 16 font replacements are present, but they point at Adobe Clean, which is not present "
                    "and registered in this prefix -- the same Photoshop deadlock with an extra step. "}
MISSING = {"name": "replacements", "status": "bad", "missing": ["Adobe Clean UX"], "absent_targets": ["Adobe Clean"],
           "differ": {}, "detail": "1 of the 16 font replacements are missing (Adobe Clean UX)."}


class DoctorNoAdobeApp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neutron-doctor-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.prefix = os.path.join(self.tmp, "Adobe")
        for d in ("system32", "syswow64"):
            os.makedirs(os.path.join(self.prefix, "drive_c", "windows", d))
        for reg in ("system.reg", "user.reg"):
            with open(os.path.join(self.prefix, reg), "w") as f:
                f.write("WINE REGISTRY Version 2\n")

    def checks(self, rep, app=False):
        if app:
            exe = N._resolve_app_exe(self.prefix, N.APP_PROFILES["photoshop"]["exe"])
            os.makedirs(os.path.dirname(exe), exist_ok=True)
            open(exe, "w").close()
        with mock.patch.object(N, "fonts_verdict", return_value={"checks": [rep]}), \
                mock.patch.object(N, "lib32_problem", return_value=None):
            checks = N.doctor_checks(self.prefix)
        return {c["name"]: c for c in checks}

    def test_no_app_reads_pending_not_problem(self):
        by = self.checks(ABSENT)
        for name in ("adobe-app", "font-replacements"):
            self.assertTrue(by[name]["ok"], by[name])
            self.assertTrue(by[name].get("pending"), by[name])
        self.assertNotIn("fonts repair", by["font-replacements"]["detail"])
        text = N.doctor_text(list(by.values()))
        self.assertNotIn("PROBLEM  adobe-app", text)
        self.assertNotIn("PROBLEM  font-replacements", text)
        self.assertRegex(text, r"pending +adobe-app")
        self.assertRegex(text, r"pending +font-replacements")

    def test_with_an_app_a_missing_adobe_clean_is_still_a_problem(self):
        by = self.checks(ABSENT, app=True)
        self.assertTrue(by["adobe-app"]["ok"])
        self.assertFalse(by["adobe-app"].get("pending"))
        self.assertFalse(by["font-replacements"]["ok"])
        self.assertIn("fonts repair", by["font-replacements"]["detail"])

    def test_no_app_with_a_damaged_map_is_still_a_problem(self):
        by = self.checks(MISSING)
        self.assertFalse(by["font-replacements"]["ok"])
        self.assertIn("fonts repair", by["font-replacements"]["detail"])


if __name__ == "__main__":
    unittest.main()
