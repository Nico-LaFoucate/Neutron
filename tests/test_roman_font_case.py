#!/usr/bin/env python3
"""The Roman-default font check resolves filenames case-insensitively.

A prefix copied from Windows can carry ARIAL.TTF; Windows/Wine resolve it,
but _roman_default_status looked for arial.ttf exactly and reported it
missing (doctor then declares AE will not start and repair copies a
second file alongside).

Run:  python3 -m unittest test_roman_font_case   (from tests/)
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import os
import tempfile
import unittest

import test_fonts

N = test_fonts.N


class RomanFontCase(unittest.TestCase):
    def test_uppercase_filename_is_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            fonts = os.path.join(tmp, "drive_c", "windows", "Fonts")
            os.makedirs(fonts)
            with open(os.path.join(fonts, "ARIAL.TTF"), "wb") as f:
                f.write(test_fonts.make_ttf(N._ROMAN_DEFAULTS["arial.ttf"]))
            rows = {fn: state for fn, state, _detail in N._roman_default_status(tmp)}
            self.assertEqual(rows["arial.ttf"], "real")


if __name__ == "__main__":
    unittest.main()
