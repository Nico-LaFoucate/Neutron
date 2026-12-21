#!/usr/bin/env python3
"""A plugin's installer runs with the programs DXVK config (2026-12-20, Neutron#82, Boris FX Hub 2.0.22).

`neutron plugins install "Boris FX Hub Launcher_Sapphire-win.exe"`: the launcher installs the Boris FX Hub and starts it
as its child. The Hub is a Qt + WebView2 program; WebView2's GPU process needs composition swap chains (the
[msedgewebview2.exe] section of the programs config). The plugins path gave its installer no DXVK config at all, so the
GPU process exited 8 times and the Hub showed "Failed to load the Boris FX Hub Interface"; with the config the Hub's
window loads (lab sap82, cli57). A plugin installer now gets the same <prefix>/neutron-programs-dxvk.conf a program's
installer gets. A DXVK_CONFIG_FILE the user set wins; NEUTRON_PLUGINS_INSTALLER_DXVK=0 gives no config, as before.
The installer itself runs in Wine (lab); here `subprocess.run` is a stand-in that records the environment.

Run (from tests/):  python3 test_plugin_installer_dxvk.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import os
import shutil
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import test_programs as tp


class PluginInstallerDxvk(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="neutron-test-")
        self.addCleanup(shutil.rmtree, self.home, True)
        env = {"HOME": self.home, "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
               "XDG_CONFIG_HOME": os.path.join(self.home, ".config"), "XDG_CACHE_HOME": os.path.join(self.home, ".cache")}
        self.cli = tp._load_cli(env)
        self.prefix = os.path.join(self.home, "Neutron-Prefixes", "Adobe2026")
        os.makedirs(os.path.join(self.prefix, "drive_c"))
        self.exe = os.path.join(self.home, "Downloads", "Boris FX Hub Launcher_Sapphire-win.exe")
        os.makedirs(os.path.dirname(self.exe))
        open(self.exe, "w").close()
        self.conf = os.path.join(self.prefix, self.cli.PROGRAMS_DXVK_CONF)

    def run_installer(self, kind="plugin", environ=None):
        seen = {}

        def fake_run(cmd, env=None, **kw):
            seen["env"] = env
            return subprocess.CompletedProcess(cmd, 0)

        clean = {k: v for k, v in os.environ.items()
                 if k not in ("DXVK_CONFIG_FILE", "NEUTRON_PLUGINS_INSTALLER_DXVK")}
        clean.update(environ or {})
        with mock.patch.dict(os.environ, clean, clear=True), \
             mock.patch.object(self.cli, "session_display", return_value="wayland"), \
             mock.patch.object(self.cli, "apply_session_display"), \
             mock.patch.object(self.cli, "apply_launch_dpi", return_value=(1.0, "test", 96)), \
             mock.patch.object(self.cli, "_prefix_procs", return_value=[]), \
             mock.patch.object(self.cli, "_wait_installer_stages", return_value=True), \
             mock.patch.object(self.cli.subprocess, "run", side_effect=fake_run):
            r = self.cli._run_installer(SimpleNamespace(json=True), self.prefix, self.exe, "/rt/bin/wine", kind=kind)
        self.assertTrue(r["ok"])
        return seen["env"]

    def test_plugin_installer_gets_the_programs_config(self):
        env = self.run_installer()
        self.assertEqual(env["DXVK_CONFIG_FILE"], self.conf)
        with open(self.conf) as f:
            body = f.read()
        self.assertEqual(body, self.cli.PROGRAMS_DXVK_CONF_BODY)
        self.assertIn("[msedgewebview2.exe]\ndxgi.enableDummyCompositionSwapchain = True", body)
        # Still a plugin installer: Wine's menu builder off, no program overrides.
        self.assertEqual(env["WINEDLLOVERRIDES"], "winemenubuilder.exe=d")

    def test_an_older_programs_config_is_brought_up_to_date(self):
        with open(self.conf, "w") as f:
            f.write(self.cli.DXVK_GPL_LINE + "\n")
        self.run_installer()
        with open(self.conf) as f:
            self.assertIn("[msedgewebview2.exe]", f.read())

    def test_the_users_own_config_wins(self):
        env = self.run_installer(environ={"DXVK_CONFIG_FILE": "/home/me/my-dxvk.conf"})
        self.assertEqual(env["DXVK_CONFIG_FILE"], "/home/me/my-dxvk.conf")
        self.assertFalse(os.path.exists(self.conf))

    def test_kill_switch_gives_no_config(self):
        env = self.run_installer(environ={"NEUTRON_PLUGINS_INSTALLER_DXVK": "0"})
        self.assertNotIn("DXVK_CONFIG_FILE", env)
        self.assertFalse(os.path.exists(self.conf))

    def test_program_installer_unchanged(self):
        with mock.patch.object(self.cli, "_apply_launch_process_env"):
            env = self.run_installer(kind="program")
        self.assertEqual(env["DXVK_CONFIG_FILE"], self.conf)


if __name__ == "__main__":
    unittest.main()
