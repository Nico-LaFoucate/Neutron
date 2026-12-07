#!/usr/bin/env python3
"""Tests for Photoshop's title bar setting (bin/neutron: ensure_photoshop_caption, runtime_dwm_caption).

"the top edge is not grabbable" (Photoshop 2027, his words 12-04): provision wrote AppDefaults\\Photoshop.exe
Version=win10 so AdobeOwl kept its Windows 10 title bar (no top resize band). A runtime whose dwmapi carries the marker
NEUTRON_DWM_CAPTION draws DWM's caption buttons, and there the value must go (and be removed from prefixes provisioned
before); an older runtime, or NEUTRON_DWM_CAPTION=0, keeps or writes "win10". Only our own "win10" is ever removed.
Checked against a KNOWN-BAD: the CLI before this change (which always wrote "win10" and never removed it) fails
test_removes_win10_on_dwm_runtime and test_fresh_prefix_stays_windows11.

Nothing here starts wine: reg_set and _wine_run are recorded; the prefix and the runtime are synthetic.

Run:  python3 tests/test_ps_caption.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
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

USER_REG_WIN10 = ('WINE REGISTRY Version 2\n\n'
                  '[Software\\\\Wine\\\\AppDefaults\\\\Photoshop.exe] 1700000000\n'
                  '"Version"="win10"\n\n'
                  '[Software\\\\Wine\\\\AppDefaults\\\\InDesign.exe] 1700000000\n'
                  '"Version"="win10"\n')
USER_REG_NONE = 'WINE REGISTRY Version 2\n\n[Software\\\\Wine\\\\Drivers] 1700000000\n"Graphics"="wayland"\n'
USER_REG_OTHER = ('WINE REGISTRY Version 2\n\n[Software\\\\Wine\\\\AppDefaults\\\\Photoshop.exe] 1700000000\n'
                  '"Version"="win81"\n')


class PhotoshopCaption(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.prefix = os.path.join(self.tmp.name, "pfx")
        os.makedirs(self.prefix)
        self.runtime = os.path.join(self.tmp.name, "rt")
        os.makedirs(os.path.join(self.runtime, "bin"))
        os.makedirs(os.path.join(self.runtime, "lib", "wine", "x86_64-windows"))
        self.wine = os.path.join(self.runtime, "bin", "wine")
        open(self.wine, "w").close()
        self.sets, self.runs = [], []
        self.patches = [
            mock.patch.object(N, "reg_set", lambda wine, prefix, key, name, vtype, data:
                              self.sets.append((key, name, data))),
            mock.patch.object(N, "_wine_run", lambda wine, prefix, argv, timeout=120, overrides=None:
                              self.runs.append(argv) or 0),
            mock.patch.dict(os.environ, {}, clear=False),
        ]
        for p in self.patches:
            p.start()
        os.environ.pop("NEUTRON_DWM_CAPTION", None)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def _user_reg(self, text):
        with open(os.path.join(self.prefix, "user.reg"), "w") as f:
            f.write(text)

    def _dwmapi(self, marked):
        with open(os.path.join(self.runtime, "lib", "wine", "x86_64-windows", "dwmapi.dll"), "wb") as f:
            f.write(b"MZ...NEUTRON_DWM_CAPTION..." if marked else b"MZ...stub dwmapi...")

    def test_marker(self):
        self._dwmapi(True)
        self.assertTrue(N.runtime_dwm_caption(self.wine))
        self._dwmapi(False)
        self.assertFalse(N.runtime_dwm_caption(self.wine))
        self.assertFalse(N.runtime_dwm_caption(None))

    def test_removes_win10_on_dwm_runtime(self):
        self._dwmapi(True)
        self._user_reg(USER_REG_WIN10)
        self.assertEqual(N.ensure_photoshop_caption(self.wine, self.prefix), "removed")
        self.assertEqual(self.runs, [["reg", "delete", r"HKCU\Software\Wine\AppDefaults\Photoshop.exe",
                                      "/v", "Version", "/f"]])
        self.assertEqual(self.sets, [])

    def test_fresh_prefix_stays_windows11(self):
        self._dwmapi(True)
        self._user_reg(USER_REG_NONE)
        self.assertEqual(N.ensure_photoshop_caption(self.wine, self.prefix), "windows11")
        self.assertEqual((self.sets, self.runs), ([], []))

    def test_old_runtime_writes_win10(self):
        self._dwmapi(False)
        self._user_reg(USER_REG_NONE)
        self.assertEqual(N.ensure_photoshop_caption(self.wine, self.prefix), "set-win10")
        self.assertEqual(self.sets, [(r"HKCU\Software\Wine\AppDefaults\Photoshop.exe", "Version", "win10")])
        self._user_reg(USER_REG_WIN10)
        self.sets.clear()
        self.assertEqual(N.ensure_photoshop_caption(self.wine, self.prefix), "kept-win10")
        self.assertEqual((self.sets, self.runs), ([], []))

    def test_x11_session_keeps_win10(self):
        # #64 (2026-12-06): "Photoshop 2027's menu bar is missing on X11 with the Windows 11 DWM caption."
        # An X11 launch/provision writes win10 even on a DWM runtime; the next Wayland launch removes it again.
        self._dwmapi(True)
        self._user_reg(USER_REG_NONE)
        self.assertEqual(N.ensure_photoshop_caption(self.wine, self.prefix, x11=True), "set-win10")
        self.assertEqual(self.sets, [(r"HKCU\Software\Wine\AppDefaults\Photoshop.exe", "Version", "win10")])
        self._user_reg(USER_REG_WIN10)
        self.sets.clear()
        self.assertEqual(N.ensure_photoshop_caption(self.wine, self.prefix, x11=True), "kept-win10")
        self.assertEqual(N.ensure_photoshop_caption(self.wine, self.prefix, x11=False), "removed")
        os.environ["NEUTRON_X11_DWM_CAPTION"] = "1"
        try:
            self.runs.clear()
            self.assertEqual(N.ensure_photoshop_caption(self.wine, self.prefix, x11=True), "removed")
        finally:
            os.environ.pop("NEUTRON_X11_DWM_CAPTION")

    def _x11libs(self, decor, sync):
        unix = os.path.join(self.runtime, "lib", "wine", "x86_64-unix")
        os.makedirs(unix, exist_ok=True)
        with open(os.path.join(unix, "win32u.so"), "wb") as f:
            f.write(b"ELF...NEUTRON_DECOR_CLIENT_FRAME..." if decor else b"ELF...win32u...")
        with open(os.path.join(unix, "winex11.so"), "wb") as f:
            f.write(b"ELF...NEUTRON_X11_DWM_SYNC..." if sync else b"ELF...winex11...")

    def test_x11_runtime_with_fix_gets_dwm_caption(self):
        # x11dwm (2026-12-06): a runtime whose win32u.so has NEUTRON_DECOR_CLIENT_FRAME (menu bar) and whose winex11.so
        # has NEUTRON_X11_DWM_SYNC (caption buttons drawn) gives Photoshop the Windows 11 title bar on X11 too.
        for v in ("NEUTRON_X11_DWM_CAPTION", "NEUTRON_X11_DWM_SYNC", "NEUTRON_DECOR_CLIENT_FRAME"):
            os.environ.pop(v, None)
        self._dwmapi(True)
        self._x11libs(True, True)
        self.assertTrue(N.x11_dwm_caption(self.wine, self.prefix))
        self._user_reg(USER_REG_WIN10)
        self.assertEqual(N.ensure_photoshop_caption(self.wine, self.prefix, x11=True), "removed")
        self._user_reg(USER_REG_NONE)
        self.assertEqual(N.ensure_photoshop_caption(self.wine, self.prefix, x11=True), "windows11")
        self.assertEqual(self.sets, [])

    def test_x11_runtime_missing_a_marker_keeps_win10(self):
        for v in ("NEUTRON_X11_DWM_CAPTION", "NEUTRON_X11_DWM_SYNC", "NEUTRON_DECOR_CLIENT_FRAME"):
            os.environ.pop(v, None)
        self._dwmapi(True)
        self._user_reg(USER_REG_NONE)
        for decor, sync in ((True, False), (False, True), (False, False)):
            self._x11libs(decor, sync)
            self.assertFalse(N.x11_dwm_caption(self.wine, self.prefix), (decor, sync))
            self.assertEqual(N.ensure_photoshop_caption(self.wine, self.prefix, x11=True), "set-win10")
            # a Wayland session on the same runtime still gets the DWM caption
            self.assertEqual(N.ensure_photoshop_caption(self.wine, self.prefix, x11=False), "windows11")

    def test_x11_kill_switches_keep_win10(self):
        for v in ("NEUTRON_X11_DWM_CAPTION", "NEUTRON_X11_DWM_SYNC", "NEUTRON_DECOR_CLIENT_FRAME"):
            os.environ.pop(v, None)
        self._dwmapi(True)
        self._x11libs(True, True)
        self._user_reg(USER_REG_NONE)
        for switch in ("NEUTRON_X11_DWM_SYNC", "NEUTRON_DECOR_CLIENT_FRAME"):
            os.environ[switch] = "0"
            self.assertEqual(N.ensure_photoshop_caption(self.wine, self.prefix, x11=True), "set-win10", switch)
            os.environ.pop(switch)
            with open(os.path.join(self.prefix, "neutron-env.conf"), "w") as f:
                f.write(switch + "=0\n")
            self.assertEqual(N.ensure_photoshop_caption(self.wine, self.prefix, x11=True), "set-win10", switch)
            os.remove(os.path.join(self.prefix, "neutron-env.conf"))
        self.assertTrue(N.x11_dwm_caption(self.wine, self.prefix))

    def test_x11_lab_override(self):
        self._dwmapi(True)
        self._user_reg(USER_REG_NONE)
        self._x11libs(True, True)
        os.environ["NEUTRON_X11_DWM_CAPTION"] = "0"
        self.assertEqual(N.ensure_photoshop_caption(self.wine, self.prefix, x11=True), "set-win10")
        self._x11libs(False, False)
        os.environ["NEUTRON_X11_DWM_CAPTION"] = "1"
        self.assertEqual(N.ensure_photoshop_caption(self.wine, self.prefix, x11=True), "windows11")
        os.environ.pop("NEUTRON_X11_DWM_CAPTION")

    def test_launch_and_provision_pass_the_session(self):
        src = open(N.__file__ if hasattr(N, "__file__") and N.__file__ else _CLI, encoding="utf-8").read()
        self.assertIn('ensure_photoshop_caption(wine, prefix, x11=display_mode == "x11")', src)
        self.assertIn('ensure_photoshop_caption(wine, prefix, x11=_gfx == "x11")', src)

    def test_kill_switch_keeps_win10(self):
        self._dwmapi(True)
        self._user_reg(USER_REG_NONE)
        os.environ["NEUTRON_DWM_CAPTION"] = "0"
        self.assertEqual(N.ensure_photoshop_caption(self.wine, self.prefix), "set-win10")
        os.environ.pop("NEUTRON_DWM_CAPTION")
        with open(os.path.join(self.prefix, "neutron-env.conf"), "w") as f:
            f.write("NEUTRON_DWM_CAPTION=0\n")
        self.assertFalse(N.dwm_caption_enabled(self.prefix))

    def test_other_version_left_alone(self):
        for marked in (True, False):
            self._dwmapi(marked)
            self._user_reg(USER_REG_OTHER)
            self.assertEqual(N.ensure_photoshop_caption(self.wine, self.prefix), "kept-other")
        self.assertEqual((self.sets, self.runs), ([], []))

    def test_unreadable_user_reg(self):
        self._dwmapi(True)
        self.assertIsNone(N.ensure_photoshop_caption(self.wine, self.prefix))

    def test_indesign_incopy_keys_untouched(self):
        # InDesign/InCopy keep their own win10 (Type > Font menu workaround): provision and launch still write them,
        # for an installed app only (C995, ensure_indesign_menu_win10).
        src = open(_CLI).read()
        self.assertIn("ensure_indesign_menu_win10(wine, prefix)", src)
        self.assertEqual([exe for _, _, exe in N.INDESIGN_MENU_APPS], ["InDesign.exe", "InCopy.exe"])
        self.assertNotIn("ps_caption_win10", src)


if __name__ == "__main__":
    unittest.main()
