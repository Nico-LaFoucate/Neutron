#!/usr/bin/env python3
"""A program runs on Wine's ucrtbase, the Adobe apps on Microsoft's (2026-11-15, Media Composer 24.12).

Media Composer stopped at start ("EssentialResourceNotAvailableError"): Avid's HWControl.dll builds
std::locale("en_US.UTF-8"), and the prefix's ucrtbase -- the Universal CRT redistributable 10.0.10586 that Windows 7/8
get -- refuses UTF-8 locales ("bad locale name"). Windows 10 and 11 never load that file: their UCRT is part of the
system (and is used even when a program ships an app-local copy), and it takes UTF-8 locales, as Wine's builtin
ucrtbase does. So every program, and its installer (which often starts the program), runs with ucrtbase=b. The Adobe
apps keep the validated Microsoft one (ucrtbase=n,b in their profiles). NEUTRON_PROGRAMS_UCRT=0 at install or launch, or
in neutron-env.conf: the prefix's ucrtbase again. A program's app-local ucrtbase.dll is loaded in neither case (lab,
Filmora 16 and CapCut ship one: CLI main maps the prefix's, the change maps Wine's).

The invariants checked here:
- a program's launch, its installer and its neutron-appenv.conf section carry ucrtbase=b; no Adobe app's does;
- whoever starts whom (a program from an Adobe panel, an Adobe app from a program), the started one gets its own;
- the kill switch works where the other programs switches work (launch, install, neutron-env.conf), and a switch on
  ANOTHER launcher's command line does not change what a started program gets (write_appenv_conf's contract).

Nothing here starts wine (the lab covers that: team/ucrt). Helpers come from tests/test_programs.py,
tests/test_program_appenv.py and tests/test_appenv.py.

Run:  python3 tests/test_programs_ucrt.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_programs as tp                          # noqa: E402
import test_program_appenv as pa                     # noqa: E402  (module, so its TestCase is not collected here)
from test_appenv import apply_section                # noqa: E402

PM = pa.PM
PREMIERE = pa.PREMIERE


def overrides(env):
    return [e for e in env.get("WINEDLLOVERRIDES", "").split(";") if e]


def ucrt(env):
    """The ucrtbase entries of a WINEDLLOVERRIDES, e.g. ["ucrtbase=b"]."""
    return [o for o in overrides(env) if "ucrtbase" in [n.strip().lower() for n in o.partition("=")[0].split(",")]]


class ProgramsUcrt(unittest.TestCase):
    setUp = tp.Programs.setUp
    file = tp.Programs.file
    shortcut = tp.Programs.shortcut
    install = tp.Programs.install
    launch_program = tp.Programs.launch_program
    run_installer = pa.ProgramAppEnv.run_installer
    product_manager = pa.ProgramAppEnv.product_manager
    sections = pa.ProgramAppEnv.sections

    def program_env(self, **extra):
        env = dict(extra)
        with mock.patch.object(self.cli, "drm_gpus", return_value=[("0x10de", "nvidia")]):
            self.cli._apply_app_env(env, "program-x", self.cli._program_profile(self.prefix), self.prefix,
                                    os.path.join(self.prefix, self.cli.PROGRAMS_DXVK_CONF))
        return env

    def adobe_env(self, app):
        env = {}
        with mock.patch.object(self.cli, "drm_gpus", return_value=[("0x10de", "nvidia")]):
            self.cli._apply_app_env(env, app, self.cli.APP_PROFILES[app], self.prefix,
                                    os.path.join(self.prefix, "x.conf"))
        return env

    def env_conf(self, text):
        with open(os.path.join(self.prefix, "neutron-env.conf"), "w") as f:
            f.write(text)

    def test_a_program_gets_wines_ucrtbase(self):
        self.assertEqual(ucrt(self.program_env()), ["ucrtbase=b"])
        self.install(writes=self.product_manager)
        rc, seen, _out = self.launch_program("mister-horse-product-manager")
        self.assertEqual(rc, self.cli.EX_OK)
        self.assertEqual(ucrt(seen["env"]), ["ucrtbase=b"])                 # the real `programs launch`

    def test_its_installer_too(self):
        """The installer often starts the program on its last page; that copy has no section yet (first install)."""
        self.assertEqual(ucrt(self.run_installer("program")), ["ucrtbase=b"])

    def test_adobe_apps_and_plugin_installers_keep_microsofts(self):
        self.assertEqual(self.run_installer("plugin")["WINEDLLOVERRIDES"], "winemenubuilder.exe=d")
        checked = 0
        for app, profile in self.cli.APP_PROFILES.items():
            got = ucrt(self.adobe_env(app))
            self.assertNotIn("ucrtbase=b", got, app)
            if "ucrtbase=n,b" in profile["overrides"].split(";"):
                self.assertEqual(got, ["ucrtbase=n,b"], app)
                checked += 1
        self.assertGreaterEqual(checked, 5)

    def test_whoever_starts_whom_gets_its_own(self):
        """An Adobe panel starting the program, the program starting Premiere (neutron-appenv.conf, as Wine applies it)."""
        self.file(PREMIERE)
        self.install(writes=self.product_manager)
        self.launch_program("mister-horse-product-manager")
        sections = self.sections()
        program, premiere = sections[PM.lower()], sections[("C:\\" + PREMIERE).lower()]
        from_premiere = apply_section(self.adobe_env("premiere"), program)
        self.assertEqual(ucrt(from_premiere), ["ucrtbase=b"])
        from_program = apply_section(apply_section({}, program), premiere)
        self.assertEqual(ucrt(from_program), ["ucrtbase=n,b"])

    def test_kill_switch_at_launch_at_install_and_in_env_conf(self):
        env = self.program_env(NEUTRON_PROGRAMS_UCRT="0")
        self.assertEqual(ucrt(env), [])
        self.assertIn("opencl=b", overrides(env))                            # the rest stays
        self.assertIn("atl120,msvcp120,msvcr120,vcomp120=n,b", overrides(env))
        with mock.patch.dict(os.environ, {"NEUTRON_PROGRAMS_UCRT": "0"}):
            env = self.run_installer("program")
        self.assertEqual(ucrt(env), [])
        self.assertIn("winemenubuilder.exe=d", overrides(env))
        # neutron-env.conf reaches every launch surface, the started-by-another-app one included.
        self.env_conf("NEUTRON_PROGRAMS_UCRT=0\n")
        self.assertEqual(ucrt(self.program_env()), [])
        self.file(PREMIERE)
        self.install(writes=self.product_manager)
        self.assertEqual(ucrt(apply_section({}, self.sections()[PM.lower()])), [])

    def test_another_launchers_switch_does_not_change_a_started_program(self):
        """Variables on a launcher's command line apply to the app it launched, not to apps it starts."""
        self.file(PREMIERE)
        self.install(writes=self.product_manager)
        with mock.patch.dict(os.environ, {"NEUTRON_PROGRAMS_UCRT": "0"}):
            self.cli.write_appenv_conf(self.prefix)                           # e.g. `NEUTRON_PROGRAMS_UCRT=0 neutron launch premiere`
        self.assertEqual(ucrt(apply_section({}, self.sections()[PM.lower()])), ["ucrtbase=b"])


if __name__ == "__main__":
    unittest.main()
