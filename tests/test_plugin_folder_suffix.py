#!/usr/bin/env python3
"""A folder of Photoshop plugins is classified by every Photoshop suffix.

_plugin_kind's folder scan only looked for .aex/.prm/.8bf/.8li/.aip, so a
folder holding only effect.8ba was refused as "not a plugin type Neutron
knows" while the error listed .8ba as supported.

Run:  python3 -m unittest test_plugin_folder_suffix   (from tests/)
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


class PluginFolderSuffix(unittest.TestCase):
    def test_folder_holding_only_8ba_is_photoshop(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, "plugfolder")
            os.makedirs(folder)
            open(os.path.join(folder, "effect.8ba"), "w").close()
            self.assertEqual(N._plugin_kind(folder), (".8ba", "Photoshop plugin", "photoshop"))


if __name__ == "__main__":
    unittest.main()
