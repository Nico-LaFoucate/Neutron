#!/usr/bin/env python3
"""Contradictory launch arguments are refused; project paths are absolute.

--project silently dropped the positional file and --no-log beat --log.
_project_arg passed relative/tilde paths through unchanged, so the app
(starting in its own folder) opened nothing or the wrong file.

Run:  python3 -m unittest test_launch_argument_contradictions   (from tests/)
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


class LaunchArguments(unittest.TestCase):
    def launch(self, prefix, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                rc = N.main(["--json", "launch", "photoshop", *argv, "--prefix", prefix])
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue()

    def test_contradictions_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefix = os.path.join(tmp, "prefix")
            os.makedirs(os.path.join(prefix, "drive_c"))
            rc, out = self.launch(prefix, "/tmp/b.psd", "--project", r"C:\a.psd")
            self.assertNotEqual(rc, 0)
            self.assertIn("not both", out)
            rc, out = self.launch(prefix, "--log", "--no-log")
            self.assertNotEqual(rc, 0)
            self.assertIn("contradict", out)

    def test_project_arg_absolutises(self):
        self.assertEqual(N._project_arg("missing.psd"),
                         "Z:" + os.path.join(os.getcwd(), "missing.psd").replace("/", "\\"))
        self.assertTrue(N._project_arg("~/missing.psd").startswith("Z:\\"))
        self.assertNotIn("~", N._project_arg("~/missing.psd"))
        self.assertEqual(N._project_arg(r"C:\work\a.psd"), r"C:\work\a.psd")
        # A UNC network path is a Windows path too: unchanged, not made
        # absolute against the current folder.
        self.assertEqual(N._project_arg(r"\\server\share\file.psd"),
                         r"\\server\share\file.psd")
        self.assertEqual(N._project_arg("cavalry://auth/callback?code=x"),
                         "cavalry://auth/callback?code=x")


if __name__ == "__main__":
    unittest.main()
