#!/usr/bin/env python3
"""Tests for the suite's own isolation (2026-11-21, fix222): no test may reach the developer's real home folders.

A full suite run left 165 empty folders in the dev box's ~/.cache/neutron/vkd3d-proton, five test_fonts tests passed or
failed by the runtime installed in ~/.local/share/neutron/runtimes, and `neutron report` tests ran ~/.local/bin/mudhut
and queried the live desktop. tests/isolated_home.py now points HOME, the XDG folders and the session variables at one
throwaway folder per run; every test file imports it first. The invariants tested here:
  * every tests/test_*.py imports isolated_home before anything but the standard library (so before the CLI is loaded
    and before a helper test module is imported);
  * the CLI, loaded the way the tests load it, has HOME, its data, config and cache homes and expanduser("~") inside
    that folder, and none of them inside the real home;
  * PATH, XDG_DATA_DIRS and XDG_CONFIG_DIRS hold no folder inside the real home; the session variables are unset and
    the runtime folder is the run's own;
  * `wineserver` on PATH is the run's own stub (never the system's, which writes /tmp/.wine-<uid>);
  * a subprocess a test starts sees the same.
Nothing here starts wine.

Run:  python3 tests/test_home_isolation.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import ast
import glob
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_CLI = os.path.join(_HERE, "..", "bin", "neutron")


def _load_cli():
    spec = importlib.util.spec_from_loader(
        "neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _is_isolation_import(node):
    return isinstance(node, ast.Import) and [a.name for a in node.names] == ["isolated_home"]


def _stdlib_import(node):
    if isinstance(node, ast.Import):
        return all(a.name.split(".")[0] in sys.stdlib_module_names for a in node.names)
    if isinstance(node, ast.ImportFrom):
        return not node.level and (node.module or "").split(".")[0] in sys.stdlib_module_names
    return False


class HomeIsolation(unittest.TestCase):
    def test_every_test_file_imports_it_first(self):
        files = sorted(glob.glob(os.path.join(_HERE, "test_*.py")))
        self.assertGreater(len(files), 50)
        late = []
        for path in files:
            with open(path, encoding="utf-8") as f:
                body = ast.parse(f.read(), path).body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                body = body[1:]                                  # the module docstring
            before = []
            for node in body:
                if _is_isolation_import(node):
                    break
                before.append(node)
            else:
                late.append("%s: never imports isolated_home" % os.path.basename(path))
                continue
            if not all(_stdlib_import(n) for n in before):
                late.append("%s: line %d runs before isolated_home is imported"
                            % (os.path.basename(path), next(n for n in before if not _stdlib_import(n)).lineno))
        self.assertEqual(late, [])

    def test_the_cli_folders_are_inside_the_run_folder(self):
        cli = _load_cli()
        for name in ("HOME", "DATA_HOME", "CONFIG_HOME", "CACHE_HOME"):
            path = getattr(cli, name)
            self.assertTrue(isolated_home.inside_root(path), "%s = %s" % (name, path))
            self.assertFalse(isolated_home.inside_real_home(path), "%s = %s" % (name, path))
        self.assertTrue(isolated_home.inside_root(os.path.expanduser("~")))
        self.assertTrue(isolated_home.inside_root(cli.collider_config_dir()))

    def test_no_search_path_reaches_the_real_home(self):
        for var in ("PATH", "XDG_DATA_DIRS", "XDG_CONFIG_DIRS"):
            for d in (os.environ.get(var) or "").split(":"):
                self.assertFalse(d and isolated_home.inside_real_home(d), "%s has %s" % (var, d))

    def test_the_session_is_not_reachable(self):
        for var in ("WAYLAND_DISPLAY", "DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "WINEPREFIX"):
            self.assertNotIn(var, os.environ)
        self.assertEqual(os.environ["XDG_RUNTIME_DIR"], isolated_home.DIRS["XDG_RUNTIME_DIR"])
        self.assertTrue(isolated_home.inside_root(os.environ["XDG_RUNTIME_DIR"]))

    def test_wineserver_on_path_is_the_stub(self):
        import shutil
        self.assertEqual(shutil.which("wineserver"), isolated_home.WINESERVER)
        self.assertEqual(subprocess.run([isolated_home.WINESERVER, "-w"], timeout=10).returncode, 0)

    def test_a_subprocess_sees_the_same(self):
        names = ["HOME", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR"]
        out = subprocess.run([sys.executable, "-c", "import json, os, sys; print(json.dumps("
                              "[os.environ.get(n) for n in sys.argv[1:]] + [os.path.expanduser('~')]))"] + names,
                             capture_output=True, text=True, check=True).stdout
        for value in json.loads(out):
            self.assertTrue(value and isolated_home.inside_root(value), value)

    def test_the_real_home_is_known(self):
        # The checks above compare against it; an empty list would make them pass vacuously.
        self.assertTrue(isolated_home.REAL_HOMES)
        self.assertFalse(any(isolated_home.inside_root(h) for h in isolated_home.REAL_HOMES))


if __name__ == "__main__":
    unittest.main()
