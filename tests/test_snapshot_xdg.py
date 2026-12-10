#!/usr/bin/env python3
"""scripts/neutron-snapshot.py follows the XDG base directories, like the CLI (2026-12-10).

The CLI and Collider moved every XDG-governed path to XDG_DATA_HOME / XDG_CONFIG_HOME on 2026-10-19.
The snapshot tool kept reading ~/.local/share/neutron/runtimes and ~/.config/collider/config.json, so
with a non-default XDG_DATA_HOME it printed "runtimes-installed 0" while detailing the active runtime,
and it could not find Collider's selected prefix at all.

Run:  python3 tests/test_snapshot_xdg.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

_SNAPSHOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "neutron-snapshot.py")


def _load(env):
    with mock.patch.dict(os.environ, env):
        spec = importlib.util.spec_from_loader(
            "neutron_snapshot", importlib.machinery.SourceFileLoader("neutron_snapshot", _SNAPSHOT))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod


class SnapshotXdg(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="neutron-snapshot-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.data = os.path.join(self.home, "data")
        self.config = os.path.join(self.home, "cfg")

    def make_runtime(self, base, ver="11.10-238"):
        d = os.path.join(base, "neutron-wine-" + ver)
        os.makedirs(os.path.join(d, "bin"), exist_ok=True)
        open(os.path.join(d, "bin", "wine"), "w").close()
        with open(os.path.join(d, "NEUTRON_WINE_VERSION"), "w") as f:
            f.write(ver + "\n")
        return d

    def runtime_report(self, mod, active_dir, ver="11.10-238"):
        with mock.patch.object(mod, "active_runtime", return_value=(ver, active_dir)):
            buf = io.StringIO()
            with redirect_stdout(buf):
                mod.runtime()
        return buf.getvalue()

    def test_runtime_count_follows_xdg_data_home(self):
        base = os.path.join(self.data, "neutron", "runtimes")
        d = self.make_runtime(base)
        mod = _load({"HOME": self.home, "XDG_DATA_HOME": self.data})
        text = self.runtime_report(mod, d)
        self.assertRegex(text, r"runtimes-installed\s+1 \(detailing the active one only\)")
        self.assertIn("neutron-wine-11.10-238/VERSION", text)

    def test_empty_or_relative_data_home_means_the_default(self):
        for value in ("", "relative/data"):
            base = os.path.join(self.home, ".local", "share", "neutron", "runtimes")
            d = self.make_runtime(base)
            mod = _load({"HOME": self.home, "XDG_DATA_HOME": value})
            text = self.runtime_report(mod, d)
            self.assertRegex(text, r"runtimes-installed\s+1 \(detailing the active one only\)")

    def test_collider_selected_prefix_is_read_from_xdg_config_home(self):
        os.makedirs(os.path.join(self.config, "collider"))
        prefix = os.path.join(self.home, "prefix")
        os.makedirs(os.path.join(prefix, "drive_c"))
        with open(os.path.join(self.config, "collider", "config.json"), "w") as f:
            json.dump({"selected_prefix": prefix}, f)
        env = {"HOME": self.home, "XDG_CONFIG_HOME": self.config}
        mod = _load(env)
        self.assertEqual(mod.collider_config_dir(), os.path.join(self.config, "collider"))
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(sys, "argv", ["neutron-snapshot.py"]), \
                mock.patch.object(mod, "host"), mock.patch.object(mod, "runtime"), \
                mock.patch.object(mod, "prefix_report") as report, \
                mock.patch.object(mod, "run", return_value=""), redirect_stdout(io.StringIO()):
            mod.main()
        report.assert_called_once_with(prefix)

    def test_legacy_collider_folder_is_kept_until_the_xdg_one_exists(self):
        legacy = os.path.join(self.home, ".config", "collider")
        os.makedirs(legacy)
        env = {"HOME": self.home, "XDG_CONFIG_HOME": self.config}
        mod = _load(env)
        self.assertEqual(mod.collider_config_dir(), legacy)
        os.makedirs(os.path.join(self.config, "collider"))
        mod = _load(env)
        self.assertEqual(mod.collider_config_dir(), os.path.join(self.config, "collider"))

    def test_no_hardcoded_xdg_paths(self):
        hits = []
        with open(_SNAPSHOT, encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                if re.search(r'join\(HOME, "\.(?:local/share|local", "share|config/collider|config", "collider)',
                             line) and "legacy =" not in line:
                    hits.append("%d: %s" % (n, line.strip()))
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
