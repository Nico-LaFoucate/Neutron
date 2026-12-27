#!/usr/bin/env python3
"""Tests for the user's active Adobe Fonts being registered before the app starts (2026-12-26, ensure_cloud_fonts).

Core Sync adds them seconds into the app's life under Wine; Adobe's text engine then swaps a font it already draws with
(InCopy 2027: no page, then a freeze). Nothing here starts wine: reg_import is replaced by one that edits system.reg.

Run:  python3 tests/test_cloud_fonts.py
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
KEY = "HKEY_LOCAL_MACHINE\\Software\\Microsoft\\Windows NT\\CurrentVersion\\Fonts"
OTHER = {"Arial (TrueType)": "arial.ttf", "Adobe Fonts Notes (TrueType)": "notes.ttf"}   # the second is not ours


class CloudFonts(unittest.TestCase):
    def setUp(self):
        self.prefix = tempfile.mkdtemp(prefix="neutron-cloudfonts-")
        self.addCleanup(shutil.rmtree, self.prefix)
        self.live = os.path.join(self.prefix, "drive_c", "users", "artist", "AppData", "Roaming", "Adobe", "CoreSync",
                                 "plugins", "livetype")
        os.makedirs(os.path.join(self.live, "r"))
        os.makedirs(os.path.join(self.live, "c"))
        sync = os.path.join(self.prefix, "drive_c", "Program Files (x86)", "Adobe", "Adobe Sync", "CoreSync")
        os.makedirs(sync)
        self.coresync = os.path.join(sync, "CoreSync.exe")
        open(self.coresync, "w").close()
        self.values, self.writes = dict(OTHER), []
        self.save()
        p = mock.patch.object(N, "reg_import", self.reg_import)
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("NEUTRON_CLOUD_FONTS_EARLY", None)

    def save(self):
        esc = lambda s: s.replace("\\", "\\\\")
        with open(os.path.join(self.prefix, "system.reg"), "w") as f:
            f.write("WINE REGISTRY Version 2\n\n[%s] 1\n" % esc(N.CLOUD_FONTS_KEY)
                    + "".join('"%s"="%s"\n' % (n, esc(v)) for n, v in self.values.items()))

    def reg_import(self, wine, prefix, sections, tag="neutron"):
        self.writes.append(sections)
        for n, v in sections[KEY].items():
            if v is None:
                del self.values[n]
            else:
                self.values[n] = v
        self.save()
        return True

    def fonts(self, *fonts, files=None):
        """(id, installState, expiredAt) each; `files`: the ids present in r/ (default: all)."""
        for f in os.listdir(os.path.join(self.live, "r")):
            os.unlink(os.path.join(self.live, "r", f))
        for i in files if files is not None else [f[0] for f in fonts]:
            open(os.path.join(self.live, "r", i), "w").close()
        with open(os.path.join(self.live, "c", "entitlements.xml"), "w") as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n<typekitSyncState><fonts type="array">' + "".join(
                "<font><id>%s</id><properties><installState>%s</installState><expiredAt>%s</expiredAt></properties></font>"
                % x for x in fonts) + "</fonts></typekitSyncState>")

    def ours(self):
        return {n: v for n, v in self.values.items() if n not in OTHER}

    def run_it(self):
        return N.ensure_cloud_fonts("wine", self.prefix)

    def test_active_fonts_are_added_once(self):
        self.fonts(("6851", "OS", ""), ("44428", "OS", ""))
        self.assertEqual(self.run_it(), (2, 0))
        self.assertEqual(self.ours()["Adobe Fonts 6851 (TrueType)"],
                         r"C:\users\artist\AppData\Roaming\Adobe\CoreSync\plugins\livetype\r\6851")
        self.assertEqual(self.run_it(), (0, 0))
        self.assertEqual(len(self.writes), 1)          # an ordinary launch writes nothing

    def test_a_deactivated_font_does_not_come_back(self):
        self.fonts(("6851", "OS", ""), ("44428", "OS", ""))
        self.run_it()
        self.fonts(("44428", "OS", ""))
        self.assertEqual(self.run_it(), (0, 1))
        self.assertEqual(list(self.ours()), ["Adobe Fonts 44428 (TrueType)"])
        self.assertEqual({n: self.values[n] for n in OTHER}, OTHER)

    def test_only_active_fonts_with_their_file(self):
        self.fonts(("1", "OS", ""), ("2", "", ""), ("3", "OS", "2026-12-01T00:00:00Z"), ("4", "OS", ""), ("../5", "OS", ""),
                   files=["1", "2", "3"])
        self.assertEqual(self.run_it(), (1, 0))
        self.assertEqual(list(self.ours()), ["Adobe Fonts 1 (TrueType)"])

    def test_no_core_sync_no_fonts(self):
        self.fonts(("6851", "OS", ""))
        self.run_it()
        os.unlink(self.coresync)
        self.assertEqual(self.run_it(), (0, 1))

    def test_an_unreadable_list_changes_nothing(self):
        self.fonts(("6851", "OS", ""))
        self.run_it()
        with open(os.path.join(self.live, "c", "entitlements.xml"), "w") as f:
            f.write("<typekitSyncState><fonts>")
        self.assertIsNone(self.run_it())
        self.assertEqual(len(self.ours()), 1)

    def test_a_user_folder_beyond_ascii_goes_through_reg_set(self):
        os.rename(os.path.join(self.prefix, "drive_c", "users", "artist"), os.path.join(self.prefix, "drive_c", "users", "Jürgen"))
        self.live = self.live.replace("artist", "Jürgen")
        self.fonts(("6851", "OS", ""))
        with mock.patch.object(N, "reg_set") as reg_set:
            self.assertEqual(self.run_it(), (1, 0))
        self.assertEqual(reg_set.call_args.args[2:], (
            "HKLM\\" + N.CLOUD_FONTS_KEY, "Adobe Fonts 6851 (TrueType)", "REG_SZ",
            "C:\\users\\Jürgen\\AppData\\Roaming\\Adobe\\CoreSync\\plugins\\livetype\\r\\6851"))
        self.assertEqual(self.writes, [])

    def test_kill_switch_takes_them_out(self):
        self.fonts(("6851", "OS", ""))
        self.run_it()
        with mock.patch.dict(os.environ, {"NEUTRON_CLOUD_FONTS_EARLY": "0"}):
            self.assertEqual(self.run_it(), (0, 1))
        self.assertEqual(self.ours(), {})


if __name__ == "__main__":
    unittest.main()
