#!/usr/bin/env python3
"""A shortcut whose target has no extension (2026-11-19, DaVinci Resolve 21.2).

Resolve's MSI writes its Start-menu and desktop shortcuts with Target `[INSTALLATIONDIR]Resolve` (and `[INSTALLATIONDIR]
Blackmagic Remote Monitor`): the shortcut names `...\\DaVinci Resolve\\Resolve`, with no `.exe`. Windows' shell starts
Resolve.exe from it, adding the default extensions in their order (PathFileExistsDefExt: .pif .com .exe .bat .lnk .cmd).
`programs install` read the target as a file that does not exist and skipped Resolve: its menu got Blackmagic RAW Player,
the Control Panels and Fairlight utilities, but no DaVinci Resolve.

Run:  python3 tests/test_program_shortcut_defext.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_programs import _load_cli, make_lnk  # noqa: E402

R = r"C:\Program Files\Blackmagic Design\DaVinci Resolve"


class ShortcutDefaultExtension(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="neutron-test-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.cli = _load_cli({"HOME": self.home, "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
                              "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
                              "XDG_CACHE_HOME": os.path.join(self.home, ".cache")})
        self.prefix = os.path.join(self.home, "Neutron-Prefixes", "Adobe2026")
        self.dc = os.path.join(self.prefix, "drive_c")
        os.makedirs(os.path.join(self.dc, "users", "artist"))
        self.start = os.path.join(self.dc, "ProgramData", "Microsoft", "Windows", "Start Menu", "Programs")

    def file(self, rel, data=b"MZ"):
        p = os.path.join(self.dc, *rel.split("\\"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def shortcut(self, folder, name, target, **kw):
        os.makedirs(folder, exist_ok=True)
        p = os.path.join(folder, name + ".lnk")
        with open(p, "wb") as f:
            f.write(make_lnk(target, **kw))
        return p

    def resolve(self):
        self.file(R[3:] + r"\Resolve.exe")
        self.file(R[3:] + r"\Blackmagic Remote Monitor.exe")
        user_start = os.path.join(self.dc, "users", "artist", "AppData", "Roaming", "Microsoft", "Windows",
                                  "Start Menu", "Programs", "Blackmagic Design", "DaVinci Resolve")
        kw = dict(workdir=R + "\\", description="DaVinci Resolve Installation Package")
        return [self.shortcut(user_start, "DaVinci Resolve", R + r"\Resolve", **kw),
                self.shortcut(user_start, "Blackmagic Proxy Generator Lite", R + r"\Resolve", args="-pg",
                              workdir=R + "\\"),
                self.shortcut(user_start, "Blackmagic Remote Monitor", R + r"\Blackmagic Remote Monitor",
                              workdir=R + "\\"),
                self.shortcut(os.path.join(self.dc, "users", "artist", "Desktop"), "DaVinci Resolve", R + r"\Resolve",
                              workdir=R + "\\")]

    def test_target_without_extension_is_the_exe(self):
        progs = self.cli._programs_from_shortcuts(self.prefix, self.resolve())
        self.assertEqual([(p["id"], p["exe"], p["args"]) for p in progs], [
            ("blackmagic-proxy-generator-lite", R + r"\Resolve.exe", "-pg"),
            ("blackmagic-remote-monitor", R + r"\Blackmagic Remote Monitor.exe", ""),
            ("davinci-resolve", R + r"\Resolve.exe", "")])       # the desktop shortcut is the same program

    def test_program_now_follows_the_extensionless_shortcut(self):
        p = self.cli._programs_from_shortcuts(self.prefix, self.resolve())[2]
        now = self.cli._program_now(self.prefix, p)
        self.assertEqual(now["exe"], R + r"\Resolve.exe")
        self.assertEqual(now["path"], os.path.join(self.dc, "Program Files", "Blackmagic Design", "DaVinci Resolve",
                                                   "Resolve.exe"))

    def test_order_is_windows_default_extension_order(self):
        self.file(r"Tools\x.com")
        self.file(r"Tools\x.exe")
        self.assertTrue(self.cli._shortcut_target_path(self.prefix, r"C:\Tools\x").endswith("x.com"))
        # .com is not a program entry (only .exe is), as before
        s = self.shortcut(self.start, "X", r"C:\Tools\x")
        self.assertEqual(self.cli._programs_from_shortcuts(self.prefix, [s]), [])

    def test_a_name_with_an_extension_is_not_extended(self):
        self.file(r"Tools\a.b.exe")
        self.assertIsNone(self.cli._shortcut_target_path(self.prefix, r"C:\Tools\a.b"))
        self.assertIsNone(self.cli._shortcut_target_path(self.prefix, r"C:\Tools\missing"))

    def test_an_existing_file_without_extension_wins(self):
        exact = self.file(r"Tools\y")
        self.file(r"Tools\y.exe")
        self.assertEqual(self.cli._shortcut_target_path(self.prefix, r"C:\Tools\y"), exact)


if __name__ == "__main__":
    unittest.main()
