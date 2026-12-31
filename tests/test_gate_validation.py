#!/usr/bin/env python3
"""--with/--without gates are validated before anything else in a launch.

A contradictory --with X --without X silently resolved to ON (all
--without entries apply before all --with), and an unknown gate was only
reported after prefix/exe/Wine checks, so a typo surfaced as
"Photoshop exe not found" instead.

Run:  python3 -m unittest test_gate_validation   (from tests/)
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


class GateValidation(unittest.TestCase):
    def launch(self, prefix, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                rc = N.main(["--json", "launch", "photoshop", "--prefix", prefix, *argv])
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue()

    def test_contradictory_and_unknown_gates_refused_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefix = os.path.join(tmp, "prefix")
            os.makedirs(os.path.join(prefix, "drive_c"))
            rc, out = self.launch(prefix, "--with", "dock-owned", "--without", "dock-owned")
            self.assertNotEqual(rc, 0)
            self.assertIn("both --with and --without", out)
            rc, out = self.launch(prefix, "--without", "no-such-gate")
            self.assertNotEqual(rc, 0)
            self.assertIn("unknown gate", out)
            self.assertNotIn("exe not found", out)


if __name__ == "__main__":
    unittest.main()
