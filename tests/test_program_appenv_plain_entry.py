#!/usr/bin/env python3
"""Entries sharing an exe: the one without arguments names the exe's neutron-appenv.conf section (2026-11-19).

DaVinci Resolve 21.2 records "Blackmagic Proxy Generator Lite" (`Resolve.exe -pg`) and "DaVinci Resolve" (`Resolve.exe`).
The section went to the first recorded entry, the Proxy Generator (it sorts first), so Resolve started by anything other
than its own menu entry ran as the Proxy Generator. The entry without arguments is the program itself.

Run:  python3 tests/test_program_appenv_plain_entry.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_program_appenv import ProgramAppEnv  # noqa: E402

R = r"C:\Program Files\Blackmagic Design\DaVinci Resolve\Resolve.exe"


class PlainEntryNamesTheSection(unittest.TestCase):
    setUp = ProgramAppEnv.setUp
    file = ProgramAppEnv.file
    shortcut = ProgramAppEnv.shortcut
    install = ProgramAppEnv.install
    launch_program = ProgramAppEnv.launch_program
    sections = ProgramAppEnv.sections

    def test_the_entry_without_arguments_names_the_section(self):
        def resolve():
            self.file(R[3:])
            folder = os.path.join(self.start, "Blackmagic Design", "DaVinci Resolve")
            self.shortcut(folder, "Blackmagic Proxy Generator Lite", R, args="-pg")
            self.shortcut(folder, "DaVinci Resolve", R)
        _rc, out = self.install(writes=resolve)
        self.assertEqual(sorted(p["id"] for p in out["programs"]), ["blackmagic-proxy-generator-lite", "davinci-resolve"])
        self.assertEqual(self.cli._load_programs(self.prefix)[0]["id"], "blackmagic-proxy-generator-lite")
        sec = dict(self.sections()[R.lower()])
        self.assertEqual(sec["NEUTRON_APP"], "program-davinci-resolve")
        self.assertIn("davinci-resolve", sec["NEUTRON_WAYLAND_APP_ID"])
        # Neutron#81 (lab i81, 2026-12-19): a direct launch must carry the SAME name, or Wine applies the section over
        # the launch's own environment (a command-line NEUTRON_NVCUDA_AUTO_OFF=0 or WINEDLLOVERRIDES never reached
        # Resolve; the launch log's gates line read NEUTRON_APP=program-blackmagic-proxy-generator-lite).
        exe = os.path.join(self.prefix, "drive_c", *R[3:].split("\\"))
        self.assertEqual(self.cli._program_appenv_app(self.prefix, exe), "program-davinci-resolve")


if __name__ == "__main__":
    unittest.main()
