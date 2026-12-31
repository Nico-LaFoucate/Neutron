#!/usr/bin/env python3
"""Doctor checks carry their scope; report does not slice by count.

The machine-check count can differ when a prefix is given (the AMD
OpenCL check reads the prefix's neutron-env.conf), so report's
checks[len(machine):] could drop the first prefix check or duplicate
the last machine check under the prefix heading.

Run:  python3 -m unittest test_doctor_scope   (from tests/)
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
import tempfile
import unittest

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
_spec = importlib.util.spec_from_loader("neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
N = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(N)


class DoctorScope(unittest.TestCase):
    def test_prefix_checks_are_tagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefix = os.path.join(tmp, "prefix")
            os.makedirs(os.path.join(prefix, "drive_c"))
            checks = N.doctor_checks(prefix)
            scopes = [c["scope"] for c in checks]
            self.assertIn("machine", scopes)
            self.assertIn("prefix", scopes)
            # All machine checks come first, then all prefix checks.
            self.assertEqual(scopes, sorted(scopes, key=lambda s: s != "machine"))
            prefix_names = [c["name"] for c in checks if c["scope"] == "prefix"]
            self.assertEqual(prefix_names[0], "prefix")
            machine_only = N.doctor_checks(None)
            self.assertTrue(all(c["scope"] == "machine" for c in machine_only))


if __name__ == "__main__":
    unittest.main()
