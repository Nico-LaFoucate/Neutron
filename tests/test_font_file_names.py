#!/usr/bin/env python3
"""Font files whose names are not plain ASCII (2026-12-23).

1. One font with a name in an old encoding (M\\xfcller.ttf from an old Windows or Mac ZIP) made fc-list's output
   undecodable, and every font of the machine was dropped; the same name in windows/Fonts ended provision and
   `fonts repair` with a UnicodeEncodeError.
2. A font with an accent or CJK characters in its name was registered as UTF-8 bytes in a REGEDIT4 file, which Wine
   reads in the ANSI code page, so the registered name was garbled; and the check did not decode the \\xNNNN escapes
   Wine writes to system.reg, so the font stayed "not registered" after every repair.

fc-list and wine are stubbed. Run:  python3 tests/test_font_file_names.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import test_fonts

N = test_fonts.N
FONTS_KEY = r"[HKEY_LOCAL_MACHINE\Software\Microsoft\Windows NT\CurrentVersion\Fonts]"


class FontNames(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neutron-font-names-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.p = test_fonts.Prefix()
        self.addCleanup(self.p.cleanup)
        self.host = os.path.join(self.tmp, "host")
        os.makedirs(self.host)
        self.logged = []

    def host_font(self, name):
        """A font on the machine; `name` is bytes, as the file system keeps it."""
        path = os.path.join(os.fsencode(self.host), name)
        with open(path, "wb") as f:
            f.write(test_fonts.make_ttf("Some-Font"))
        return path

    def prefix_font(self, name):
        with open(os.path.join(os.fsencode(self.p.fonts), name), "wb") as f:
            f.write(test_fonts.make_ttf("Some-Font"))

    def run_with(self, func, *args, fc_list=()):
        """func(*args) with fc-list printing `fc_list` (as it does: "<path>: ") and wine doing nothing."""
        def run(cmd, **kw):
            out = b"".join(p + b": \n" for p in fc_list) if cmd[0] == "fc-list" else b""
            if kw.get("text"):
                out = out.decode()          # strict, as subprocess decodes it
            return subprocess.CompletedProcess(cmd, 0, out, None)
        with mock.patch.object(N.subprocess, "run", side_effect=run), \
                mock.patch.object(N, "log", side_effect=self.logged.append):
            return func(*args)

    def test_a_failed_reg_import_registers_nothing(self):
        # register_prefix_fonts used to return the entry count whatever
        # `reg import` did, so repair recorded success for unregistered fonts.
        self.prefix_font(b"plain.ttf")
        def run(cmd, **kw):
            if cmd[0] == "fc-list":
                return subprocess.CompletedProcess(cmd, 0, b"", None)
            return subprocess.CompletedProcess(cmd, 7, b"", None)
        with mock.patch.object(N.subprocess, "run", side_effect=run), \
                mock.patch.object(N, "log", side_effect=self.logged.append):
            self.assertIsNone(N.register_prefix_fonts("/x/wine", self.p.root))
        self.assertIn("reg import exited 7", "\n".join(self.logged))
        # The step repair/provision record must say so, not "0 fonts, ok".
        self.assertEqual(N._font_register_step(None),
                         {"step": "font_register", "ok": False, "count": 0})

    def test_no_fonts_to_register_is_not_a_failure(self):
        self.assertEqual(self.run_with(N.register_prefix_fonts, "/x/wine", self.p.root), 0)
        self.assertEqual(N._font_register_step(0),
                         {"step": "font_register", "ok": True, "count": 0})

    def reg_file(self):
        with open(os.path.join(self.p.root, "drive_c", "windows", "temp", "neutron-fonts.reg"), "rb") as f:
            return f.read()

    def reg_text(self):
        raw = self.reg_file()
        return raw.decode("utf-16" if raw[:2] == b"\xff\xfe" else "utf-8")

    # --- names that are not UTF-8
    def test_one_undecodable_name_keeps_the_other_host_fonts(self):
        good, bad = self.host_font(b"good.ttf"), self.host_font(b"M\xfcller.ttf")
        got = self.run_with(N._host_font_files, fc_list=[bad, good])
        self.assertEqual([os.fsencode(p) for p in got], [bad, good])      # both can still be opened (a repair source)

    def test_registering_skips_only_the_name_it_cannot_write(self):
        good, bad = self.host_font(b"good.ttf"), self.host_font(b"M\xfcller.ttf")
        self.prefix_font(b"plain.ttf")
        self.prefix_font(b"caf\xe9.ttf")
        self.prefix_font(b"two\nlines.ttf")
        n = self.run_with(N.register_prefix_fonts, "/x/wine", self.p.root, fc_list=[bad, good])
        self.assertEqual(n, 2)
        text = self.reg_text()
        self.assertIn('"plain (TrueType)"="plain.ttf"', text)
        self.assertIn('"good (TrueType)"="Z:', text)
        self.assertNotIn("ller", text)
        self.assertNotIn("lines", text)
        said = "\n".join(self.logged)
        for name in ("M\\xfcller.ttf", "caf\\xe9.ttf", "two\\x0alines.ttf"):
            self.assertIn(name, said)
        self.assertNotIn("fc-list unavailable", said)

    def test_the_check_says_to_rename_it_and_stays_printable(self):
        self.p.healthy()
        self.prefix_font(b"caf\xe9.ttf")
        v = N.fonts_verdict(self.p.root)
        reg = test_fonts.by_name(v)["registered"]
        self.assertEqual(reg["status"], "warn")
        self.assertIn("caf\\xe9.ttf", reg["detail"])
        self.assertIn("Rename", reg["detail"])
        self.assertIn("rename", v["summary"])
        self.assertFalse([r for r in v["repair"] if "register" in r])      # Repair cannot help, so it is not offered
        json.dumps(v, ensure_ascii=False).encode("utf-8")                  # no lone surrogate reaches Collider

    def test_the_check_still_offers_repair_for_the_others(self):
        self.p.healthy()
        self.p.font("Loose.ttf", "Loose", register=False)
        self.prefix_font(b"caf\xe9.ttf")
        v = N.fonts_verdict(self.p.root)
        reg = test_fonts.by_name(v)["registered"]
        self.assertEqual(reg["files"], ["Loose.ttf"])
        self.assertIn("Repair registers", reg["detail"])
        self.assertIn("caf\\xe9.ttf", reg["detail"])
        self.assertIn("register 1 font file with Wine", v["repair"])

    # --- names with accents or CJK characters
    def test_names_are_registered_exactly(self):
        self.prefix_font("Café.ttf".encode())
        self.prefix_font("日本.ttf".encode())
        self.assertEqual(self.run_with(N.register_prefix_fonts, "/x/wine", self.p.root), 2)
        raw = self.reg_file()
        self.assertEqual(raw[:2], b"\xff\xfe")          # what Wine's reg.exe reads as Unicode
        lines = raw.decode("utf-16").split("\r\n")
        self.assertEqual(lines[0], "Windows Registry Editor Version 5.00")
        self.assertIn(FONTS_KEY, lines)
        self.assertIn('"Café (TrueType)"="Café.ttf"', lines)
        self.assertIn('"日本 (TrueType)"="日本.ttf"', lines)

    def test_registered_names_are_recognized(self):
        """system.reg as wineserver writes it: \\x and the hex digits (server/unicode.c dump_strW)."""
        for name in ("Café.ttf", "日本.ttf", "éa.ttf"):
            self.prefix_font(name.encode())
        self.p.registered = ["Caf\\xe9.ttf", "\\x65e5\\x672c.ttf"]
        self.p.write_reg()
        self.assertEqual(N._unregistered_prefix_fonts(self.p.root), ["éa.ttf"])
        self.p.registered.append("\\x00e9a.ttf")
        self.p.write_reg()
        self.assertEqual(N._unregistered_prefix_fonts(self.p.root), [])


if __name__ == "__main__":
    unittest.main()
