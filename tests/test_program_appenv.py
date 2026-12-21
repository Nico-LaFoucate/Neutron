#!/usr/bin/env python3
"""A program runs with its own settings however it starts (2026-11-12, Mister Horse Product Manager 3.7.7).

His words: "the product manager starts empty when launching from the installer. launching with your command worked
after I closed the first attempt." The MSI's last page starts the program ("Launch Product Manager"), and that copy ran
with the installer's environment: no programs DXVK config, so CreateSwapChainForComposition failed and JUCE 8 drew
nothing. A plugin starting it from inside an Adobe app (Mister Horse's panels) gave it that app's settings instead.

Two parts, both checked here:
- neutron-appenv.conf gets a section for every recorded program (as for every installed Adobe app, tests/test_appenv.py):
  applied the way Neutron's Wine applies it, it turns ANY starting process's environment into the program's own
  `programs launch` environment, for every variable the file manages.
- the installer runs with the settings every program shares, so a program it starts on a FIRST install (no record yet,
  so no section) still gets the programs DXVK config.

Nothing here starts wine (the lab covers that: team/pmi1). Helpers come from tests/test_programs.py.

Run:  python3 tests/test_program_appenv.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_programs as tp          # noqa: E402  (module, so its TestCase is not collected here)
from test_appenv import parse_conf, apply_section   # noqa: E402

PM = r"C:\Program Files\Mister Horse Product Manager\ProductManager.exe"
PREMIERE = r"Program Files\Adobe\Adobe Premiere Pro 2026\Adobe Premiere Pro.exe"


class ProgramAppEnv(unittest.TestCase):
    setUp = tp.Programs.setUp
    file = tp.Programs.file
    shortcut = tp.Programs.shortcut
    install = tp.Programs.install
    launch_program = tp.Programs.launch_program

    def product_manager(self):
        """What the Product Manager 3.7.7 MSI leaves behind (lab, 2026-11-06), reduced to the parts that matter."""
        self.file(PM[3:])
        self.shortcut(self.start, "Mister Horse Product Manager", PM, workdir=os.path.dirname(PM) + "\\")

    def sections(self):
        return parse_conf(os.path.join(self.prefix, self.cli.APPENV_CONF))

    def managed(self, sections):
        return {k for sec in sections.values() for k, _v in sec}

    def test_started_by_anything_it_runs_as_programs_launch_runs_it(self):
        self.file(PREMIERE)
        self.install(writes=self.product_manager)
        rc, seen, _out = self.launch_program("mister-horse-product-manager")
        self.assertEqual(rc, self.cli.EX_OK)
        own = seen["env"]                                   # what `programs launch` gave it
        sections = self.sections()                          # as that launch rewrote it
        section = sections[PM.lower()]
        premiere = {}
        self.cli._apply_app_env(premiere, "premiere", self.cli.APP_PROFILES["premiere"], self.prefix,
                                self.cli._dxvk_conf_for_exe(self.prefix, self.cli.APP_PROFILES["premiere"],
                                                            os.path.join(self.dc, PREMIERE)))
        parents = {"a plain shell": {"PATH": "/usr/bin"},
                   "its installer": {"WINEDLLOVERRIDES": self.cli.PROGRAMS_DLL_OVERRIDES,
                                     "NEUTRON_APP": self.cli.PROGRAMS_INSTALLER_APP},
                   "a Premiere panel": premiere}
        for who, parent in parents.items():
            got = apply_section(parent, section)
            for k in self.managed(sections):
                self.assertEqual(got.get(k), own.get(k), "%s, started by %s" % (k, who))
        self.assertEqual(own["NEUTRON_APP"], "program-mister-horse-product-manager")
        self.assertEqual(own["DXVK_CONFIG_FILE"], os.path.join(self.prefix, self.cli.PROGRAMS_DXVK_CONF))
        self.assertIn("NEUTRON_APP=program-mister-horse-product-manager", [k + "=" + str(v) for k, v in section])

    def test_premiere_started_by_the_program_is_premiere_again(self):
        self.file(PREMIERE)
        self.install(writes=self.product_manager)
        self.launch_program("mister-horse-product-manager")
        sections = self.sections()
        pm = apply_section({}, sections[PM.lower()])
        pr = apply_section(pm, sections[("C:\\" + PREMIERE).lower()])
        self.assertEqual(pr["NEUTRON_APP"], "premiere")
        self.assertNotEqual(pr["DXVK_CONFIG_FILE"], pm["DXVK_CONFIG_FILE"])

    def test_install_writes_the_section_and_the_conf_it_names(self):
        self.install(writes=self.product_manager)           # no `programs launch` yet
        sec = dict(self.sections()[PM.lower()])
        conf = os.path.join(self.prefix, self.cli.PROGRAMS_DXVK_CONF)
        self.assertEqual(sec["DXVK_CONFIG_FILE"], conf)
        with open(conf) as f:
            self.assertIn(self.cli.PROGRAMS_DXVK_COMPOSITION, f.read())

    def test_a_reinstall_has_the_section_while_the_installer_runs(self):
        self.install(writes=self.product_manager)
        seen = {}

        def again():
            seen.update(self.sections())
            self.product_manager()
        self.install(writes=again)
        self.assertIn(PM.lower(), seen)

    def test_entries_sharing_an_exe_one_section_and_a_direct_launch_is_left_alone(self):
        def two_entries():
            self.product_manager()
            self.shortcut(self.start, "Product Manager (safe mode)", PM, args="--safe")
        _rc, out = self.install(writes=two_entries)
        ids = sorted(p["id"] for p in out["programs"])
        self.assertEqual(len(ids), 2)
        first = self.cli._load_programs(self.prefix)[0]["id"]
        second = next(i for i in ids if i != first)
        sec = dict(self.sections()[PM.lower()])
        self.assertEqual(sec["NEUTRON_APP"], "program-" + first)
        _rc, seen, _out = self.launch_program(second)
        # Wine leaves a direct launch alone when NEUTRON_APP matches the section; its own window identity stays.
        self.assertEqual(seen["env"]["NEUTRON_APP"], "program-" + first)
        self.assertIn(second, seen["env"]["NEUTRON_WAYLAND_APP_ID"])

    def run_installer(self, kind):
        seen = {}

        def run(cmd, **kw):
            seen.update(kw)
            return mock.Mock(returncode=0)
        with mock.patch.object(self.cli, "session_display", return_value="wayland"), \
             mock.patch.object(self.cli, "apply_session_display"), \
             mock.patch.object(self.cli, "NEUTRON_LOGS_DIR", os.path.join(self.home, "logs")), \
             mock.patch.object(self.cli, "_prefix_procs", return_value=[]), \
             mock.patch.object(self.cli, "_wait_installer_stages", return_value=True), \
             mock.patch.object(self.cli, "drm_gpus", return_value=[("0x10de", "nvidia")]), \
             mock.patch.object(self.cli, "apply_launch_dpi", return_value=(1.75, "test", 168)), \
             mock.patch.object(self.cli.subprocess, "run", side_effect=run):
            self.cli._run_installer(mock.Mock(json=True), self.prefix, self.installer, "/rt/bin/wine", kind=kind)
        return seen["env"]

    def test_a_programs_installer_runs_with_the_settings_every_program_shares(self):
        """The first-install case: the program it starts has no record, so no section, and inherits this."""
        env = self.run_installer("program")
        conf = os.path.join(self.prefix, self.cli.PROGRAMS_DXVK_CONF)
        self.assertEqual(env["DXVK_CONFIG_FILE"], conf)
        with open(conf) as f:
            self.assertIn(self.cli.PROGRAMS_DXVK_COMPOSITION, f.read())
        self.assertEqual(env["WINEDLLOVERRIDES"], self.cli.PROGRAMS_DLL_OVERRIDES)
        self.assertEqual(env["DXVK_ENABLE_NVAPI"], "1")
        self.assertEqual(env["NEUTRON_APP"], self.cli.PROGRAMS_INSTALLER_APP)
        self.assertNotIn("NEUTRON_WAYLAND_APP_ID", env)     # the installer's windows keep their own ids

    def test_a_plugin_installer_gets_only_the_dxvk_config(self):
        # The programs DXVK config, for the program a vendor launcher starts (2026-12-20, Boris FX Hub: WebView2 needs
        # its composition swap chains; tests/test_plugin_installer_dxvk.py). Nothing else of a program's settings.
        env = self.run_installer("plugin")
        self.assertEqual(env["WINEDLLOVERRIDES"], "winemenubuilder.exe=d")
        self.assertEqual(env["DXVK_CONFIG_FILE"], os.path.join(self.prefix, self.cli.PROGRAMS_DXVK_CONF))
        self.assertNotIn("NEUTRON_APP", env)


if __name__ == "__main__":
    unittest.main()
