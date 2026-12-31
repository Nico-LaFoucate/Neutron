#!/usr/bin/env python3
"""prefix create --dry-run refuses a path under a file.

Run:  python3 -m unittest test_prefix_create_ancestor   (from tests/)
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


class PrefixCreateAncestor(unittest.TestCase):
    def test_dry_run_under_a_file_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            blocker = os.path.join(tmp, "file")
            open(blocker, "w").close()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                try:
                    rc = N.main(["--json", "prefix", "create", "--dry-run",
                                 os.path.join(blocker, "prefix")])
                except SystemExit as e:
                    rc = e.code
            self.assertNotEqual(rc, 0)
            self.assertIn("is a file", out.getvalue())


if __name__ == "__main__":
    unittest.main()
