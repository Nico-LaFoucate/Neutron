#!/usr/bin/env python3
"""`neutron display` with only Collider's manual scale set is not a failure.

Launches use Collider's manual setting when set, but `display` keyed `ok`
(and its exit code) on desktop detection alone: with a manual 125% set and no
detectable desktop scale it exited 1 saying "could not detect the display
scale; pass --scale to `neutron launch` or set it in Collider" -- telling the
user to set the thing already set, while launches worked.

Run:  python3 -m unittest test_display_collider_scale   (from tests/)
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
import unittest
from unittest import mock

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
_spec = importlib.util.spec_from_loader("neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
N = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(N)


class DisplayColliderScale(unittest.TestCase):
    def info(self, detected, setting):
        with mock.patch.object(N, "detect_scale_info", return_value=detected), \
             mock.patch.object(N, "collider_manual_scale", return_value=setting), \
             mock.patch.object(N, "_wayland_outputs", return_value=[]):
            return N.display_info()

    def test_manual_setting_alone_is_ok(self):
        out = self.info(None, 1.25)
        self.assertTrue(out["ok"])
        self.assertNotIn("reason", out)
        text = N.display_text(out)
        self.assertIn("launches use 125.0% (120 dpi)", text)
        self.assertNotIn("could not detect", text)

    def test_nothing_detected_and_no_setting_still_fails(self):
        out = self.info(None, None)
        self.assertFalse(out["ok"])
        self.assertIn("could not detect", N.display_text(out))

    def test_desktop_scale_still_reported(self):
        detected = {"scale": 1.5, "dpi": 144, "source": "test", "output": "DP-1",
                    "windows_step": True}
        out = self.info(detected, None)
        self.assertTrue(out["ok"])
        self.assertIn("scale 150.0%  (144 dpi)", N.display_text(out))


if __name__ == "__main__":
    unittest.main()
