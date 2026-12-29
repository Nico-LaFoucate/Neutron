#!/usr/bin/env python3
"""A shortcut whose strings are in the prefix's ANSI code page (Neutron#93, Filmora's Chinese edition).

An installer can write a shortcut without Unicode strings. They are then in the code page of the system's language, which
Wine records in the prefix's registry (Nls\\Codepage, ACP). Read as cp1252, a Chinese folder or exe name was not found on
disk, and the program got no menu entry.

Run:  python3 tests/test_program_shortcut_codepage.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import os
import shutil
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_programs import _load_cli  # noqa: E402


def ansi_lnk(target, codec, workdir=""):
    """A shortcut with only ANSI strings, in `codec`."""
    base = target.encode(codec) + b"\0"
    volume = struct.pack("<IIII", 0x11, 3, 0x1234, 0x10) + b"\0"
    off = 0x1C + len(volume)
    tail = volume + base + b"\0"
    d = struct.pack("<I16sIIQQQIiIHHII", 0x4C, b"\x01\x14\x02\0\0\0\0\0\xc0\0\0\0\0\0\0F",
                    0x2 | (0x10 if workdir else 0), 0x20, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0)
    d += struct.pack("<IIIIIII", 0x1C + len(tail), 0x1C, 1, 0x1C, off, 0, off + len(base)) + tail
    if workdir:
        w = workdir.encode(codec)
        d += struct.pack("<H", len(w)) + w
    return d + struct.pack("<I", 0)


class ShortcutCodePage(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="neutron-test-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.cli = _load_cli({"HOME": self.home, "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
                              "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
                              "XDG_CACHE_HOME": os.path.join(self.home, ".cache")})

    def program(self, acp, codec, folder, exe):
        prefix = os.path.join(self.home, "p" + str(acp))
        dc = os.path.join(prefix, "drive_c")
        start = os.path.join(dc, "ProgramData", "Microsoft", "Windows", "Start Menu", "Programs")
        os.makedirs(start)
        os.makedirs(os.path.join(dc, folder))
        with open(os.path.join(dc, folder, exe), "wb") as f:
            f.write(b"MZ")
        if acp:
            with open(os.path.join(prefix, "system.reg"), "w") as f:
                f.write('WINE REGISTRY Version 2\n\n[System\\\\ControlSet001\\\\Control\\\\Nls\\\\Codepage] 1796656062\n'
                        '#time=1dd865cb53e3c36\n"10000"="c_10000.nls"\n"ACP"="%s"\n"OEMCP"="437"\n' % acp)
        sc = os.path.join(start, "Program.lnk")
        win = "C:\\%s\\%s" % (folder, exe)
        with open(sc, "wb") as f:
            f.write(ansi_lnk(win, codec, "C:\\" + folder))
        return win, self.cli._read_lnk(sc), self.cli._programs_from_shortcuts(prefix, [sc])

    def check(self, *args):
        win, lnk, found = self.program(*args)
        self.assertEqual(lnk["target"], win)
        self.assertEqual(lnk["workdir"], win.rsplit("\\", 1)[0])
        self.assertEqual([p["exe"] for p in found], [win])

    def test_chinese(self):
        self.check(936, "gbk", "万兴喵影", "万兴喵影.exe")

    def test_japanese(self):
        self.check(932, "cp932", "編集ソフト", "表示.exe")         # 表 ends in 0x5C, a backslash, in cp932

    def test_utf8(self):
        self.check(65001, "utf-8", "万兴喵影", "Café.exe")

    def test_western(self):
        self.check(1252, "cp1252", "Café", "Éditeur.exe")

    def test_no_registry_or_unknown_page_is_cp1252(self):
        self.check(None, "cp1252", "Café", "Éditeur.exe")
        self.check(99999, "cp1252", "Café", "Éditeur.exe")


if __name__ == "__main__":
    unittest.main()
