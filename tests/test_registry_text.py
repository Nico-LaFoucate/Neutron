#!/usr/bin/env python3
"""Accents, symbols and non-Latin text in the prefix's registry files (2026-12-23).

Wine writes system.reg and user.reg in ASCII: a character above 127 is \\x and its hex digits (four of them only when a
hex digit follows), a control character is \\n or octal (server/unicode.c dump_strW). The CLI read only \\" and \\\\, so
a program in C:\\Program Files\\Caf\\xe9 matched neither its files nor its uninstaller nor its browser sign-in, and a
product name with a trademark sign was printed as "Prod\\x2122".

wine_text() below writes text as dump_strW does. Nothing here runs wine.
Run:  python3 tests/test_registry_text.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import os
import shutil
import struct
import tempfile
import unittest

import test_fonts

N = test_fonts.N


def wine_text(s, escape='""'):
    """`s` as Wine's dump_strW writes it."""
    units = struct.unpack("<%dH" % (len(s.encode("utf-16-le")) // 2), s.encode("utf-16-le"))
    names = {7: "a", 8: "b", 9: "t", 10: "n", 11: "v", 12: "f", 13: "r", 27: "e"}
    out = []
    for i, c in enumerate(units):
        nxt = chr(units[i + 1]) if i + 1 < len(units) and units[i + 1] < 128 else ""
        if c > 127:
            out.append(("\\x%04x" if nxt and nxt in "0123456789abcdefABCDEF" else "\\x%x") % c)
        elif c < 32:
            out.append("\\" + names[c] if c in names else ("\\%03o" if nxt and nxt in "01234567" else "\\%o") % c)
        else:
            out.append(("\\" if chr(c) in "\\" + escape else "") + chr(c))
    return "".join(out)


def section(key, values):
    lines = ["[%s] 1789168449" % wine_text(key, "[]")]
    for n, v in values.items():
        lines.append('%s="%s"' % ('"%s"' % wine_text(n) if n else "@", wine_text(v)))
    return "\n".join(lines) + "\n"


class Unescape(unittest.TestCase):
    def test_every_escape_wine_writes(self):
        for s in ("Café", "éa", "é9", "文字", "Prod™ A", "®", r"C:\Program Files\Café\x.exe", r"C:\xe9\new\table",
                  'say "é"', "a\nb\tc\x01" + "7", "😀.ttf", "plain"):
            self.assertEqual(N._reg_unescape(wine_text(s)), s)

    def test_known_spellings(self):
        for raw, s in ((r"Caf\xe9", "Café"), (r"\x00e9a", "éa"), (r"\x6587", "文"), (r"C:\\xe9", r"C:\xe9"),
                       (r"C:\\\xe9", "C:\\é"), (r"\"", '"'), (r"\\\"", '\\"')):
            self.assertEqual(N._reg_unescape(raw), s, raw)

    def test_a_string_ends_at_its_first_nul_as_programs_read_it(self):
        self.assertEqual(N._reg_unescape(r"C:\\a.exe\0"), r"C:\a.exe")

    def test_multi_strings(self):
        self.assertEqual(N._reg_unescape_multi(wine_text("é.ttf,Café\0éa\0文\0")), ("é.ttf,Café", "éa", "文"))
        self.assertEqual(N._reg_unescape_multi(r"A\0B\0"), ("A", "B"))
        self.assertEqual(N._reg_unescape_multi(""), ())


class Programs(unittest.TestCase):
    DIR = "C:\\Program Files\\Café 文字\\"

    def setUp(self):
        self.prefix = tempfile.mkdtemp(prefix="neutron-reg-text-")
        self.addCleanup(shutil.rmtree, self.prefix, True)
        d = os.path.join(self.prefix, "drive_c", "Program Files", "Café 文字")
        os.makedirs(d)
        for f in ("Café.exe", "unins000.exe"):
            open(os.path.join(d, f), "wb").close()
        with open(os.path.join(self.prefix, "system.reg"), "w", encoding="ascii") as f:
            f.write("WINE REGISTRY Version 2\n\n" + section(
                r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Café_is1",
                {"DisplayName": "Café® Studio™", "Publisher": "Société É", "InstallLocation": self.DIR,
                 "UninstallString": '"%sunins000.exe"' % self.DIR}))
        with open(os.path.join(self.prefix, "user.reg"), "w", encoding="ascii") as f:
            f.write("WINE REGISTRY Version 2\n\n"
                    + section(r"Software\Classes\cafe", {"": "URL:Café", "URL Protocol": ""}) + "\n"
                    + section(r"Software\Classes\cafe\shell\open\command", {"": '"%sCafé.exe" "%%1"' % self.DIR}) + "\n"
                    + section(r"Software\Classes\Café.Projet", {"": "Projet Café"}))
        self.prog = {"id": "cafe", "exe": "C:/Program Files/Café 文字/Café.exe"}

    def test_the_uninstaller_is_found(self):
        entry, how = N._program_uninstall_entry(self.prefix, self.prog)
        self.assertEqual(how, "install-location")
        self.assertEqual((entry["key"], entry["values"]["DisplayName"]), ("Café_is1", "Café® Studio™"))
        cmd, path, why = N._uninstall_command(self.prefix, entry)
        self.assertIsNone(why)
        self.assertTrue(os.path.isfile(path), path)
        self.assertEqual(N._uninstall_entries(self.prefix)[0]["Publisher"], "Société É")

    def test_the_browser_sign_in_is_the_programs(self):
        classes = N._reg_classes(self.prefix)
        self.assertEqual(N._program_url_schemes(classes, self.prog), ["cafe"])
        self.assertEqual(classes["café.projet"][""], "Projet Café")


if __name__ == "__main__":
    unittest.main()
