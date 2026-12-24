#!/usr/bin/env python3
"""`neutron doctor` never tells anyone to delete a folder that holds an app's settings (2026-12-23).

For a stale CoolType font cache the advice named the cache's folder: "Fix: delete <folder> (Adobe rebuilds it)".
Illustrator keeps its cache in "Adobe Illustrator NN Settings/en_US/x64", next to "Adobe Illustrator Prefs", so
following the advice deleted its preferences. `neutron fonts repair` deletes the cache files only.

Run:  python3 tests/test_doctor_cooltype_advice.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import os
import shlex
import unittest
from unittest import mock

import test_fonts

N = test_fonts.N


class CoolTypeAdvice(unittest.TestCase):
    def setUp(self):
        self.p = test_fonts.Prefix()
        self.addCleanup(self.p.cleanup)
        self.p.healthy()
        self.settings = os.path.join(self.p.root, "drive_c", "users", "tester", "AppData", "Roaming", "Adobe",
                                     "Adobe Illustrator 30 Settings", "en_US", "x64")
        os.makedirs(self.settings)
        self.prefs = os.path.join(self.settings, "Adobe Illustrator Prefs")
        with open(self.prefs, "w") as f:
            f.write("settings")
        self.cache = os.path.join(self.settings, "AdobeFnt_OSFonts.lst")
        with open(self.cache, "w") as f:
            f.write("%!Adobe-FontList 1.25\n" + "".join(
                test_fonts.cache_record(ps, fam, "Regular") for ps, fam in (
                    ("WineTimesNewRoman", "Times New Roman"), ("WineArial", "Arial"), ("WineCourierNew", "Courier New"))))

    def test_the_advice_is_the_repair_command_not_a_folder_to_delete(self):
        with mock.patch.object(N, "lib32_problem", return_value=None):
            checks = N.doctor_checks(self.p.root)
        c = next(c for c in checks if c["name"] == "cooltype-roman-default")
        self.assertFalse(c["ok"])
        self.assertIn("WineArial", c["detail"])
        self.assertNotIn("delete", c["detail"].lower())
        self.assertNotIn(self.settings, c["detail"])
        self.assertIn("`neutron fonts repair --prefix %s`" % shlex.quote(self.p.root), c["detail"])

    def test_the_repair_step_takes_the_cache_and_leaves_the_settings(self):
        self.assertEqual(N.invalidate_cooltype_caches(self.p.root), 1)
        self.assertFalse(os.path.exists(self.cache))
        self.assertTrue(os.path.isfile(self.prefs))


if __name__ == "__main__":
    unittest.main()
