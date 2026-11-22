#!/usr/bin/env python3
"""A program's own OpenCL loader gives way to Wine's OpenCL (2026-11-13, Filmora 16).

His words: "it recognizes the gpu but claims the driver is mismatched?" Filmora 16's first start showed "Graphics Card
Detection Results -- GPU acceleration disabled ... NVIDIA GeForce RTX 5070 -- Graphics card mismatches with driver",
and Close turned GPU acceleration off for good. Its GPU check found no OpenCL platform: the OpenCL.dll next to
Filmora.exe is the Khronos ICD loader, which on Windows reaches the GPU driver's OpenCL through the display adapter's
OpenCLDriverName (or HKLM\\SOFTWARE\\Khronos\\OpenCL\\Vendors). Wine registers no such driver; its opencl.dll is the
platform itself. So every program, and its installer (which often starts the program), runs with opencl=b: Wine's
opencl.dll takes the app-local loader's place. NEUTRON_PROGRAMS_OPENCL=0 at install or launch: the program's own
loader again. The Adobe apps are untouched (none ships its own loader; they keep their validated overrides).

Lab (team/fgpu2, runtime 11.10-194fv = 194 + the opencl.dll NULL-size fix): installer-started Filmora no box, check
result 0, GPU on, 2/2; kill switch: box, GPU off, 2/2.

Nothing here starts wine. Helpers come from tests/test_programs.py and tests/test_program_appenv.py.

Run:  python3 tests/test_programs_opencl.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_programs as tp                          # noqa: E402
import test_program_appenv as pa                     # noqa: E402  (module, so its TestCase is not collected here)


def overrides(env):
    return [e for e in env.get("WINEDLLOVERRIDES", "").split(";") if e]


class ProgramsOpenCL(unittest.TestCase):
    setUp = tp.Programs.setUp
    run_installer = pa.ProgramAppEnv.run_installer

    def program_env(self, **extra):
        env = dict(extra)
        with mock.patch.object(self.cli, "drm_gpus", return_value=[("0x10de", "nvidia")]):
            self.cli._apply_app_env(env, "program-x", self.cli._program_profile(self.prefix), self.prefix,
                                    os.path.join(self.prefix, self.cli.PROGRAMS_DXVK_CONF))
        return env

    def test_every_program_gets_wines_opencl(self):
        self.assertIn("opencl=b", self.cli.PROGRAMS_DLL_OVERRIDES.split(";"))
        self.assertIn("opencl=b", overrides(self.program_env()))

    def test_its_installer_too(self):
        """The installer-started copy is the one that showed the box."""
        self.assertIn("opencl=b", overrides(self.run_installer("program")))

    def test_kill_switch_at_launch_and_at_install(self):
        env = self.program_env(NEUTRON_PROGRAMS_OPENCL="0")
        self.assertNotIn("opencl=b", overrides(env))
        self.assertIn("atl120,msvcp120,msvcr120,vcomp120=n,b", overrides(env))     # the rest stays
        with mock.patch.dict(os.environ, {"NEUTRON_PROGRAMS_OPENCL": "0"}):
            env = self.run_installer("program")
        self.assertNotIn("opencl=b", overrides(env))
        self.assertIn("winemenubuilder.exe=d", overrides(env))

    def test_plugin_installers_and_adobe_apps_are_unchanged(self):
        self.assertEqual(self.run_installer("plugin")["WINEDLLOVERRIDES"], "winemenubuilder.exe=d")
        for app in ("premiere", "photoshop", "lightroom"):
            if app not in self.cli.APP_PROFILES:
                continue
            env = {}
            with mock.patch.object(self.cli, "drm_gpus", return_value=[("0x10de", "nvidia")]):
                self.cli._apply_app_env(env, app, self.cli.APP_PROFILES[app], self.prefix,
                                        os.path.join(self.prefix, "x.conf"))
            self.assertFalse([o for o in overrides(env) if o.lower().startswith("opencl")], app)


if __name__ == "__main__":
    unittest.main()
