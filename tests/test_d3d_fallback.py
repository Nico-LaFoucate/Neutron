#!/usr/bin/env python3
"""Direct3D programs on a machine without Vulkan (2026-12-26, Construct Classic).

A tester's words: "When a new project is created / or an existing .cap project file is opened, and thus a layout is
automatically shown -- the editor straight up crashes." The machine: a Radeon R2 on the old radeon kernel driver, which
no Vulkan driver supports, and no 32-bit libvulkan.so.1. DXVK, the prefix's Direct3D, draws only through Vulkan.

A program gets NEUTRON_D3D_FALLBACK=1: Neutron's Wine asks Vulkan itself when the program loads Direct3D and, without a
device, loads Wine's own DLLs, which draw through OpenGL. The Adobe apps never get it. Doctor and the launch log say so.

Nothing here starts wine. The fake machine comes from tests/test_gpu_doctor.py.

Run:  python3 tests/test_d3d_fallback.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_gpu_doctor as gd                        # noqa: E402
import test_program_appenv as pa                    # noqa: E402
import test_programs as tp                          # noqa: E402

N = gd.N
MULLINS = ("0x1002", "0x9852", None)
VMWARE = ("0x15ad", "0x0405", None)


def pe(machine):
    return b"MZ" + b"\0" * 0x3a + (0x80).to_bytes(4, "little") + b"\0" * 0x40 + b"PE\0\0" + machine + b"\0" * 64


class Environment(unittest.TestCase):
    setUp = tp.Programs.setUp
    run_installer = pa.ProgramAppEnv.run_installer

    def env_of(self, app, profile, **extra):
        env = dict(extra)
        self.cli._apply_app_env(env, app, profile, self.prefix, os.path.join(self.prefix, "x.conf"),
                                protected=set(extra), gpus=[("0x1002", "radeon")])
        return env

    def test_a_program_gets_it_an_adobe_app_never(self):
        self.assertEqual(self.env_of("program-x", self.cli._program_profile(self.prefix))["NEUTRON_D3D_FALLBACK"], "1")
        for app, profile in self.cli.APP_PROFILES.items():
            self.assertNotIn("NEUTRON_D3D_FALLBACK", self.env_of(app, profile), app)

    def test_its_installer_too(self):
        self.assertEqual(self.run_installer("program").get("NEUTRON_D3D_FALLBACK"), "1")

    def test_turned_off_by_the_caller_and_by_the_prefix(self):
        prof = self.cli._program_profile(self.prefix)
        self.assertEqual(self.env_of("program-x", prof, NEUTRON_D3D_FALLBACK="0")["NEUTRON_D3D_FALLBACK"], "0")
        with open(os.path.join(self.prefix, "neutron-env.conf"), "w") as f:
            f.write("NEUTRON_D3D_FALLBACK=0\n")
        self.assertEqual(self.env_of("program-x", prof)["NEUTRON_D3D_FALLBACK"], "0")

    def test_the_gate_name(self):
        self.assertEqual(self.cli.gate_env("d3d-fallback", False), ("NEUTRON_D3D_FALLBACK", "0"))


class Machine(unittest.TestCase):
    def setUp(self):
        self.r = gd.FakeRoot()
        self.addCleanup(self.r.cleanup)

    def state(self):
        return N.vulkan_state(N.host_gpus(self.r.root), self.r.root, {})

    def check(self, fallback=True):
        return N.programs_direct3d_check(N.host_gpus(self.r.root), self.r.root, {}, fallback)

    def gl(self):
        for n in ("libGL.so.1", "libEGL.so.1"):
            self.r.lib("usr/lib/x86_64-linux-gnu/" + n).lib("usr/lib/i386-linux-gnu/" + n, gd.ELF32)

    def lib32(self, name):
        return self.r.lib("usr/lib32/" + name, gd.ELF32)

    def test_the_testers_machine(self):
        """Mint: 64-bit Mesa with its software Vulkan is there, nothing 32-bit is, and the GPU has no driver."""
        self.r.gpu(MULLINS, "radeon").radv().vk_loader().vulkan("lvp_icd.json", "libvulkan_lvp.so", "usr/lib/libvulkan_lvp.so")
        self.assertEqual(self.state(), {64: "software", 32: "no-loader"})
        c = self.check()
        self.assertIn("32-bit Windows programs find no Vulkan (32-bit libvulkan.so.1 is missing), so they draw with Wine's "
                      "own Direct3D through OpenGL", c["detail"])
        self.assertIn("64-bit Windows programs find only Mesa's software Vulkan", c["detail"])

    def test_no_vulkan_at_all_warns_about_the_adobe_apps(self):
        self.r.gpu(MULLINS, "radeon")
        self.assertEqual(self.state(), {64: "no-loader", 32: "no-loader"})
        c = self.check()
        self.assertTrue(c["ok"] and c["warning"])
        self.assertIn("64-bit and 32-bit Windows programs find no Vulkan", c["detail"])
        self.assertIn("The Adobe apps draw only through Vulkan", c["detail"])

    def test_a_loader_without_a_driver(self):
        self.r.gpu(MULLINS, "radeon").radv().vk_loader()
        self.lib32("libvulkan.so.1")
        self.assertEqual(self.state(), {64: "no-driver", 32: "no-driver"})

    def test_a_complete_machine_says_nothing(self):
        self.r.gpu(gd.RX6750, "amdgpu").radv().vk_loader()
        self.lib32("libvulkan.so.1")
        self.r.vulkan("radeon_icd.i686.json", "/usr/lib32/libvulkan_radeon.so")
        self.lib32("libvulkan_radeon.so")
        self.assertEqual(self.state(), {64: "ok", 32: "ok"})
        self.assertIsNone(self.check())

    def test_only_the_32_bit_half_is_missing(self):
        self.r.gpu(gd.RX6750, "amdgpu").radv().vk_loader()
        self.gl()
        c = self.check()
        self.assertNotIn("warning", c)
        self.assertIn("mesa-vulkan-drivers:i386", c["detail"])
        self.assertNotIn("Adobe", c["detail"])

    def test_one_file_name_for_both_halves(self):
        """Ubuntu's radeon_icd.json names a bare libvulkan_radeon.so; each half finds its own."""
        self.r.gpu(gd.RX6750, "amdgpu").vulkan("radeon_icd.json", "libvulkan_radeon.so",
                                               "usr/lib/x86_64-linux-gnu/libvulkan_radeon.so")
        self.r.lib("usr/lib/x86_64-linux-gnu/libvulkan.so.1").lib("usr/lib/i386-linux-gnu/libvulkan.so.1", gd.ELF32)
        self.assertEqual(self.state(), {64: "ok", 32: "no-driver"})
        self.r.lib("usr/lib/i386-linux-gnu/libvulkan_radeon.so", gd.ELF32)
        self.assertEqual(self.state(), {64: "ok", 32: "ok"})

    def test_an_unknown_gpu_is_not_judged(self):
        self.r.gpu(VMWARE, "vmwgfx").vk_loader()
        self.lib32("libvulkan.so.1")
        self.assertEqual(self.state(), {64: None, 32: None})
        self.assertIsNone(self.check())

    def test_an_older_runtime_is_not_praised(self):
        self.r.gpu(MULLINS, "radeon")
        self.assertIn("a newer Neutron runtime draws them through OpenGL", self.check(fallback=False)["detail"])

    def test_missing_opengl_is_named(self):
        self.r.gpu(MULLINS, "radeon")
        c = self.check()
        self.assertTrue(c["warning"])
        self.assertIn("64-bit and 32-bit OpenGL is missing too", c["detail"])
        self.assertIn("libgl1:i386", c["detail"])
        self.gl()
        self.assertNotIn("OpenGL is missing", self.check()["detail"])

    def test_composite_is_a_library_setup_installs(self):
        self.assertIn("libxcomposite1:i386", N._lib32_packages("debian", self.r.root))

    def test_the_runtime_is_asked(self):
        wine = self.r.write("rt/bin/wine", "")
        self.assertFalse(N.runtime_has_d3d_fallback(wine))
        N._d3d_fallback_cache.clear()
        self.r.write("rt/lib/wine/x86_64-unix/ntdll.so", b"..NEUTRON_D3D_FALLBACK..")
        self.assertTrue(N.runtime_has_d3d_fallback(wine))
        self.assertFalse(N.runtime_has_d3d_fallback(None))

    def notice(self, program, machine=b"\x4c\x01", env=None):
        exe = self.r.write("app.exe", pe(machine))
        env = {"NEUTRON_D3D_FALLBACK": "1"} if env is None else env
        return N.no_vulkan_notice(program, exe, env, N.host_gpus(self.r.root), self.r.root)

    def test_launch_says_it(self):
        self.r.gpu(gd.RX6750, "amdgpu").radv().vk_loader()          # 64-bit complete, 32-bit nothing
        text, result = self.notice({"name": "x"})
        self.assertIn("no Vulkan and no OpenGL for this 32-bit program", text)
        self.assertEqual(text, result)
        self.gl()
        text, result = self.notice({"name": "x"})
        self.assertIn("no Vulkan for this 32-bit program", text)
        self.assertIsNone(result)
        self.assertEqual(self.notice({"name": "x"}, b"\x64\x86"), ("", None))
        self.assertEqual(self.notice({"name": "x"}, env={}), ("", None))
        self.assertEqual(self.notice(None), ("", None))

    def test_an_adobe_app_without_vulkan_is_told(self):
        self.r.gpu(MULLINS, "radeon")
        text, result = self.notice(None)
        self.assertEqual(text, result)
        self.assertIn("the Adobe apps draw only through Vulkan", result)

    def test_a_surprise_never_stops_a_launch(self):
        with mock.patch.object(N, "vulkan_state", side_effect=RuntimeError):
            self.assertEqual(self.notice(None), ("", None))


if __name__ == "__main__":
    unittest.main()
