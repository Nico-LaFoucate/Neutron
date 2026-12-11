#!/usr/bin/env python3
"""Tests for vkd3d-proton's shader cache folder (2026-11-20, acadfile).

vkd3d-proton writes vkd3d-proton.cache(.write) into the process's current folder unless VKD3D_SHADER_CACHE_PATH names
one. AutoCAD 2027 makes the user's Documents its current folder, so both files appeared in the user's own Documents;
Adobe apps left them beside their exe in Program Files. `_apply_app_env` now names one folder per prefix under the
user's cache home. The invariants tested here:
  * every app profile and a program get VKD3D_SHADER_CACHE_PATH = <cache home>/neutron/vkd3d-proton/<name>-<hash>,
    and the folder exists;
  * two prefixes with the same folder name get different folders; one prefix always gets the same one;
  * a value the caller set (or protected) is left alone;
  * NEUTRON_VKD3D_CACHE_DIR=0, from the environment or the prefix's neutron-env.conf, leaves it unset (the old behavior);
  * neutron-appenv.conf carries the folder in each app's section, so an app started by another app uses it too.
Nothing here starts wine.

Run:  python3 tests/test_vkd3d_cache_dir.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
import tempfile
import unittest

_CLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli():
    spec = importlib.util.spec_from_loader(
        "neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()
N.NVIDIA_PROC_GPUS = os.path.join(tempfile.gettempdir(), "neutron-test-no-such-dir", "gpus")
# ... nor its /dev/nvidiaN nodes or its PCI bus (cuda_gpu_expected, Discussion #73).
N.NVIDIA_DEV_NODES = os.path.join(tempfile.gettempdir(), "neutron-test-no-such-dir", "nvidia[0-9]*")
N.PCI_DEVICES = os.path.join(tempfile.gettempdir(), "neutron-test-no-such-dir", "pci")
VAR = "VKD3D_SHADER_CACHE_PATH"


class Vkd3dCacheDir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache_home = os.path.join(self.tmp.name, "cache")
        self._saved = N.CACHE_HOME
        N.CACHE_HOME = self.cache_home
        self.prefix = self.make_prefix("one", "Adobe")

    def tearDown(self):
        N.CACHE_HOME = self._saved
        self.tmp.cleanup()

    def make_prefix(self, parent, name):
        p = os.path.join(self.tmp.name, parent, name)
        os.makedirs(os.path.join(p, "drive_c"), exist_ok=True)
        return p

    def env(self, app, prefix=None, start=None, protected=(), profile=None):
        e = dict(start or {})
        N._apply_app_env(e, app, profile or N.APP_PROFILES[app], prefix or self.prefix, "x.conf",
                         protected=protected, gpus=[("0x10de", "nvidia")])
        return e

    def test_every_app_gets_a_cache_folder_under_the_cache_home(self):
        for app in N.APP_PROFILES:
            d = self.env(app).get(VAR)
            self.assertTrue(d, app)
            self.assertEqual(os.path.dirname(d), os.path.join(self.cache_home, "neutron", "vkd3d-proton"), app)
            self.assertTrue(os.path.basename(d).startswith("adobe-"), d)
            self.assertTrue(os.path.isdir(d), d)

    def test_a_program_gets_it_too(self):
        e = self.env("program-autocad-2027-english", profile=dict(N.APP_PROFILES["premiere"]))
        self.assertTrue(os.path.isdir(e[VAR]))

    def test_it_is_never_inside_the_prefix(self):
        d = self.env("photoshop")[VAR]
        self.assertFalse(os.path.realpath(d).startswith(os.path.realpath(self.prefix) + os.sep), d)

    def test_one_folder_per_prefix(self):
        other = self.make_prefix("two", "Adobe")            # same folder name, different prefix
        a, b = self.env("photoshop")[VAR], self.env("photoshop", prefix=other)[VAR]
        self.assertNotEqual(a, b)
        self.assertEqual(a, self.env("premiere")[VAR])     # every app of one prefix: the same folder
        self.assertEqual(a, self.env("photoshop")[VAR])    # stable across launches

    def test_a_value_the_caller_set_wins(self):
        e = self.env("photoshop", start={VAR: "/elsewhere"}, protected={VAR})
        self.assertEqual(e[VAR], "/elsewhere")
        e = self.env("photoshop", start={VAR: "/elsewhere"})
        self.assertEqual(e[VAR], "/elsewhere")

    def test_kill_switch_from_the_environment(self):
        e = self.env("photoshop", start={"NEUTRON_VKD3D_CACHE_DIR": "0"})
        self.assertNotIn(VAR, e)

    def test_kill_switch_from_neutron_env_conf(self):
        with open(os.path.join(self.prefix, "neutron-env.conf"), "w") as f:
            f.write("NEUTRON_VKD3D_CACHE_DIR=0\n")
        self.assertNotIn(VAR, self.env("photoshop"))

    def test_appenv_sections_carry_it(self):
        exe = os.path.join(self.prefix, "drive_c", "Program Files", "Adobe", "Adobe Photoshop 2026", "Photoshop.exe")
        os.makedirs(os.path.dirname(exe), exist_ok=True)
        open(exe, "w").close()
        N.write_appenv_conf(self.prefix)
        with open(os.path.join(self.prefix, N.APPENV_CONF)) as f:
            text = f.read()
        self.assertIn("%s=%s" % (VAR, self.env("photoshop")[VAR]), text)


if __name__ == "__main__":
    unittest.main()
