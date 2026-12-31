#!/usr/bin/env python3
"""`plugins folder --app <invalid>` must not silently return every folder.

Premiere Pro and Media Encoder (`premiere`, `mediaencoder` in APP_PROFILES)
load their plugins from the shared MediaCore folder, so they show that
folder instead of an error.

Run:  python3 -m unittest test_plugins_folder_app   (from tests/)
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import tempfile
import unittest

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
_spec = importlib.util.spec_from_loader("neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
N = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(N)


class PluginsFolderApp(unittest.TestCase):
    def run_folder(self, prefix, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                rc = N.main(["--json", "plugins", "folder", "--prefix", prefix, *argv])
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue()

    def test_unknown_app_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefix = os.path.join(tmp, "prefix")
            os.makedirs(os.path.join(prefix, "drive_c"))
            for app in ("bogus", "Photoshop"):
                rc, out = self.run_folder(prefix, "--app", app)
                self.assertNotEqual(rc, 0, app)
                self.assertIn("unknown app", out, app)
            for app in ("premiere", "mediaencoder"):
                rc, out = self.run_folder(prefix, "--app", app)
                self.assertEqual(rc, 0, (app, out))
                self.assertIn('"shared"', out, app)
                self.assertIn("MediaCore", out, app)
            rc, out = self.run_folder(prefix, "--app", "photoshop")
            self.assertNotEqual(rc, 0)
            self.assertIn("not installed", out)
            rc, out = self.run_folder(prefix)
            self.assertEqual(rc, 0, out)


if __name__ == "__main__":
    unittest.main()
