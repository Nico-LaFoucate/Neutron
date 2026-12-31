#!/usr/bin/env python3
"""`plugins install --app X` says when --app has no effect.

--app only scopes scripts; for an .aex it was silently ignored and the
plugin went to the shared MediaCore folder as if Illustrator-scoped.

Run:  python3 -m unittest test_plugins_install_app_note   (from tests/)
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import tempfile
import unittest

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
_spec = importlib.util.spec_from_loader("neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
N = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(N)


class PluginsInstallAppNote(unittest.TestCase):
    def test_app_flag_no_effect_is_said(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefix = os.path.join(tmp, "prefix")
            os.makedirs(os.path.join(prefix, "drive_c"))
            effect = os.path.join(tmp, "effect.aex")
            open(effect, "w").close()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = N.main(["--json", "plugins", "install", "--prefix", prefix,
                             "--app", "illustrator", effect])
            self.assertEqual(rc, 0, out.getvalue())
            result = json.loads(out.getvalue())["installed"][0]
            self.assertTrue(result["ok"])
            self.assertIn("--app illustrator has no effect", result["note"])


if __name__ == "__main__":
    unittest.main()
