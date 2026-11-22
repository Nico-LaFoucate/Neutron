#!/usr/bin/env python3
"""Blit-to-window off for Bridge (2026-11-15, lab btw; follow-up to Neutron#54). Camera Raw opened from Bridge
(Ctrl+R) runs inside Bridge.exe and presents its preview through a Direct3D 12 swap chain; vkd3d-proton's
blit-to-window read every presented frame back and repainted it through GDI before the next present, so panning
the 100% preview and dragging a slider ran at 5-8 frames/s, ~60 with it off. The Bridge profile now sets
NEUTRON_DISABLE_BTW=1 as Photoshop (whose Camera Raw already ran without it), Lightroom, After Effects and
Illustrator do; a caller's NEUTRON_DISABLE_BTW=0 still wins (A/B), and apps that start Bridge (Photoshop's
File > Browse in Bridge, Creative Cloud) hand it the same setting through neutron-appenv.conf.

InDesign and Audition stay as they are: neither creates a Direct3D 12 swap chain (InDesign draws through
Direct3D 11, Audition through GDI), so blit-to-window never runs in them and the switch would change nothing.

The prefixes are synthetic; nothing here starts wine.
Run:  python3 tests/test_bridge_btw.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
import shutil
import tempfile
import unittest

_CLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli():
    spec = importlib.util.spec_from_loader(
        "neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()


class BridgeBlitToWindowOff(unittest.TestCase):
    def setUp(self):
        self.prefix = tempfile.mkdtemp(prefix="neutron-test-br-btw-")
        self.exe = os.path.join(self.prefix, "drive_c", "Program Files", "Adobe", "Adobe Bridge 2026",
                                "Adobe Bridge.exe")
        os.makedirs(os.path.dirname(self.exe))
        open(self.exe, "wb").close()

    def tearDown(self):
        shutil.rmtree(self.prefix, ignore_errors=True)

    def _env(self, env=None, **kw):
        env = {} if env is None else env
        N._apply_app_env(env, "bridge", N.APP_PROFILES["bridge"], self.prefix, "x", exe=self.exe, **kw)
        return env

    def test_launch_turns_blit_to_window_off(self):
        self.assertEqual(self._env().get("NEUTRON_DISABLE_BTW"), "1")

    def test_callers_ab_still_wins(self):
        env = self._env({"NEUTRON_DISABLE_BTW": "0"}, protected={"NEUTRON_DISABLE_BTW"})
        self.assertEqual(env["NEUTRON_DISABLE_BTW"], "0")

    def test_bridge_has_no_other_app_env(self):
        # Only the blit-to-window switch: Bridge is not a DVA app, so none of the D2D/GPU-UI set.
        self.assertEqual(N.APP_PROFILES["bridge"]["env"], {"NEUTRON_DISABLE_BTW": "1"})

    def test_photoshop_camera_raw_host_unchanged(self):
        self.assertEqual(N.APP_PROFILES["photoshop"]["env"].get("NEUTRON_DISABLE_BTW"), "1")

    def test_indesign_audition_animate_left_alone(self):
        # InDesign/Audition: no Direct3D 12 swap chain, so nothing to switch off (lab btw, 96 + 168 dpi).
        # Animate measured WORSE with it off (2026-08) -- never by association.
        for app in ("indesign", "audition", "animate"):
            if app in N.APP_PROFILES:
                self.assertNotIn("NEUTRON_DISABLE_BTW", N.APP_PROFILES[app].get("env", {}), app)


if __name__ == "__main__":
    unittest.main()
