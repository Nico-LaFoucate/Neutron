#!/usr/bin/env python3
"""A UXP plugin is listed once when the prefix has no user folder yet.

plugin_dir("uxp") falls back to the all-users External folder when there is
no drive_c/users/<user>, and plugins_inventory globbed that folder and the
all-users folder -- the same directory twice. Every UXP plugin appeared
twice, and `plugins remove` refused it as ambiguous, with the suggested
remedy (say which one by its id) being exactly what was given.

Run:  python3 -m unittest test_uxp_plugin_dedupe   (from tests/)
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import json
import os
import tempfile
import unittest

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
_spec = importlib.util.spec_from_loader("neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
N = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(N)


class UxpDedupe(unittest.TestCase):
    def test_listed_once_without_a_user_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefix = os.path.join(tmp, "prefix")
            plugin = os.path.join(prefix, "drive_c", *N.PLUGIN_UXP_DIR, "com.example.demo_1.0")
            os.makedirs(plugin)
            with open(os.path.join(plugin, "manifest.json"), "w") as f:
                json.dump({"id": "com.example.demo", "name": "Demo", "version": "1.0"}, f)
            inv = N.plugins_inventory(prefix)
            self.assertEqual([p["id"] for p in inv["uxp"]], ["com.example.demo"])


if __name__ == "__main__":
    unittest.main()
