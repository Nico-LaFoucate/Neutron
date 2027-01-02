#!/usr/bin/env python3
"""Tests for an NVIDIA GPU with no DRM node next to another vendor's display GPU (GitHub Neutron#76, 2026-12-14).

The reporter's words: "Photoshop 2027 crashes shortly after launch on hybrid AMD iGPU + NVIDIA dGPU (nvidia_drm not
loaded)". Their laptop: Ryzen 5800H Vega iGPU (amdgpu, boot_vga=1, drives the GNOME Wayland desktop) + GTX 1650 on
NVIDIA's driver without nvidia-drm, so /sys/class/drm lists only the AMD card and /proc/driver/nvidia/gpus the GTX.
`launch` forced NVIDIA's EGL/GLX vendor there; NVIDIA's EGL found no configs for the AMD desktop, wined3d got no GL
context, and Photoshop's GPU sniffer and Photoshop threw and exited. Their tested fix: Mesa's EGL/GLX vendor and
DXVK/vkd3d-proton pinned to "AMD".

The invariants tested here:
  * that machine (and its Intel twin): Mesa's EGL/GLX vendor, no NVIDIA vendor, no PRIME offload, DXVK and
    vkd3d-proton filtered to the display GPU for every app and program; NVAPI and nvcuda as on any NVIDIA machine;
  * NVIDIA-only, and NVIDIA next to an iGPU WITH nvidia-drm (hybrid): exactly what the rule before Neutron#76 gave;
  * a value the caller or neutron-env.conf set wins;
  * the launch log header says what was chosen and why;
  * `doctor` warns on that machine (advice: nvidia-drm), and not on NVIDIA-only or hybrid machines.
Nothing here starts wine or reads this machine's GPUs.

Run:  python3 tests/test_nvidia_without_drm_node.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
import shutil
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
_NOWHERE = os.path.join(tempfile.gettempdir(), "neutron-test-no-such-dir")
# this machine's own NVIDIA driver, /dev nodes and PCI bus must not answer for the fake GPU lists
N.NVIDIA_DEV_NODES = os.path.join(_NOWHERE, "nvidia[0-9]*")
N.PCI_DEVICES = os.path.join(_NOWHERE, "pci")

NV, IN, AM = "0x10de", "0x8086", "0x1002"
GL_KEYS = ("__EGL_VENDOR_LIBRARY_FILENAMES", "__GLX_VENDOR_LIBRARY_NAME", "__NV_PRIME_RENDER_OFFLOAD")
FILTERS = N.HYBRID_ADOBE_GPU_FILTER_VARS
# name -> (drm_gpus(), boot vendor, filter for the display GPU); NVIDIA's driver lists a GPU in /proc for each
NO_DRM_NODE = {
    "amd apu + nvidia, no nvidia-drm (the reporter)": ([(AM, "amdgpu")], AM, "AMD"),
    "intel + nvidia, no nvidia-drm": ([(IN, "i915")], IN, "Intel"),
    "intel xe + nvidia, no nvidia-drm, no boot_vga": ([(IN, "xe")], None, "Intel"),
}
# NVIDIA has a DRM node: these keep the rule as it was before Neutron#76
WITH_DRM_NODE = {
    "nvidia only": ([(NV, "nvidia")], NV),
    "amd apu + nvidia laptop (nvidia-drm)": ([(AM, "amdgpu"), (NV, "nvidia")], AM),
    "intel + nvidia laptop (nvidia-drm)": ([(IN, "i915"), (NV, "nvidia")], IN),
    "intel + nvidia desktop, boots on nvidia": ([(IN, "i915"), (NV, "nvidia")], NV),
    "hybrid, no boot_vga": ([(AM, "amdgpu"), (NV, "nvidia")], None),
}


def gl_rule_before_76(env, gpus, boot, icd):
    """_apply_gl_vendor_env as it was in CLI 1.0.0-beta.51, for comparison."""
    if os.path.isfile(icd) and N.nvidia_gpu_expected(gpus):
        env.setdefault("__EGL_VENDOR_LIBRARY_FILENAMES", icd)
        env.setdefault("__GLX_VENDOR_LIBRARY_NAME", "nvidia")
        if N.nvidia_render_offload(gpus, boot):
            env.setdefault("__NV_PRIME_RENDER_OFFLOAD", "1")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neutron-nodrm-")
        self.saved = (N.NVIDIA_EGL_ICD, N.MESA_EGL_ICD, N.NVIDIA_PROC_GPUS, N.boot_gpu_vendor)
        self.icd = os.path.join(self.tmp, "10_nvidia.json")
        self.mesa = os.path.join(self.tmp, "50_mesa.json")
        for p in (self.icd, self.mesa):
            open(p, "w").close()
        N.NVIDIA_EGL_ICD, N.MESA_EGL_ICD = self.icd, self.mesa
        self.nvproc = os.path.join(self.tmp, "nvproc")
        os.makedirs(os.path.join(self.nvproc, "0000:01:00.0"))
        N.NVIDIA_PROC_GPUS = self.nvproc
        self.prefix = os.path.join(self.tmp, "Adobe")
        os.makedirs(os.path.join(self.prefix, "drive_c"))

    def tearDown(self):
        N.NVIDIA_EGL_ICD, N.MESA_EGL_ICD, N.NVIDIA_PROC_GPUS, N.boot_gpu_vendor = self.saved
        shutil.rmtree(self.tmp)

    def boot(self, vendor):
        N.boot_gpu_vendor = lambda *a, **k: vendor

    def gl(self, gpus, boot, start=None):
        self.boot(boot)
        env = dict(start or {})
        forced = N._apply_gl_vendor_env(env, gpus)
        return env, forced

    def app_env(self, app, gpus, boot, start=None, protected=(), profile=None):
        self.boot(boot)
        env = dict(start or {})
        N._apply_app_env(env, app, profile or N.APP_PROFILES[app], self.prefix, "x.conf", protected=protected,
                         gpus=gpus)
        return env


class Predicate(Base):
    def test_the_reporters_machine(self):
        self.assertTrue(N.nvidia_without_drm_node([(AM, "amdgpu")]))
        self.assertEqual(N.display_gpu_vendor([(AM, "amdgpu")], AM), AM)

    def test_nvidia_with_a_drm_node_or_no_nvidia_gpu_is_not(self):
        for name, (gpus, _) in WITH_DRM_NODE.items():
            self.assertFalse(N.nvidia_without_drm_node(gpus), name)
        self.assertFalse(N.nvidia_without_drm_node([]))      # GPUs not readable: nothing says where the display is
        N.NVIDIA_PROC_GPUS = os.path.join(self.tmp, "no-such-dir")
        self.assertFalse(N.nvidia_without_drm_node([(AM, "amdgpu")]))
        shutil.rmtree(self.nvproc)
        os.makedirs(self.nvproc)
        N.NVIDIA_PROC_GPUS = self.nvproc                    # NVIDIA's driver loaded, no GPU bound
        self.assertFalse(N.nvidia_without_drm_node([(AM, "amdgpu")]))

    def test_display_gpu(self):
        self.assertEqual(N.display_gpu_vendor([(IN, "i915"), (AM, "amdgpu")], AM), AM)
        self.assertEqual(N.display_gpu_vendor([(IN, "xe")], None), IN)
        self.assertIsNone(N.display_gpu_vendor([(IN, "i915"), (AM, "amdgpu")], None))

    def test_filters_name_only_the_display_gpu(self):
        self.assertIn(N.DISPLAY_GPU_FILTER[AM], "AMD Radeon Graphics (RADV RENOIR)")       # the reporter's iGPU
        self.assertNotIn(N.DISPLAY_GPU_FILTER[AM], "NVIDIA GeForce GTX 1650")
        self.assertIn(N.DISPLAY_GPU_FILTER[IN], "Intel(R) UHD Graphics 770 (ADL-S GT1)")
        self.assertNotIn(N.DISPLAY_GPU_FILTER[IN], "NVIDIA GeForce GTX 1650")


class GlVendor(Base):
    def test_the_reporters_machine_gets_mesa(self):
        for name, (gpus, boot, _) in NO_DRM_NODE.items():
            env, forced = self.gl(gpus, boot)
            self.assertFalse(forced, name)
            self.assertEqual(env, {"__EGL_VENDOR_LIBRARY_FILENAMES": self.mesa,
                                   "__GLX_VENDOR_LIBRARY_NAME": "mesa"}, name)

    def test_the_old_rule_forced_nvidia_there(self):
        # Otherwise the test above would pass without testing anything.
        want = {}
        gl_rule_before_76(want, [(AM, "amdgpu")], AM, self.icd)
        self.assertEqual(want.get("__EGL_VENDOR_LIBRARY_FILENAMES"), self.icd)

    def test_without_mesas_vendor_file_nothing_is_named(self):
        os.remove(self.mesa)
        env, forced = self.gl([(AM, "amdgpu")], AM)
        self.assertEqual((env, forced), ({}, False))

    def test_without_nvidias_vendor_file_nothing_changes(self):
        os.remove(self.icd)                              # nothing was forced before; Mesa is the default already
        env, forced = self.gl([(AM, "amdgpu")], AM)
        self.assertEqual((env, forced), ({}, False))

    def test_nvidia_with_a_drm_node_is_unchanged(self):
        for name, (gpus, boot) in WITH_DRM_NODE.items():
            env, forced = self.gl(gpus, boot)
            want = {}
            gl_rule_before_76(want, gpus, boot, self.icd)
            self.assertEqual(env, want, name)
            self.assertTrue(forced, name)
            self.assertEqual(env["__EGL_VENDOR_LIBRARY_FILENAMES"], self.icd, name)
        env, _ = self.gl(*WITH_DRM_NODE["amd apu + nvidia laptop (nvidia-drm)"])
        self.assertEqual(env.get("__NV_PRIME_RENDER_OFFLOAD"), "1")

    def test_gpus_not_readable_are_unchanged(self):
        env, forced = self.gl([], None)
        want = {}
        gl_rule_before_76(want, [], None, self.icd)
        self.assertEqual((env, forced), (want, True))

    def test_a_value_the_caller_set_wins(self):
        env, _ = self.gl([(AM, "amdgpu")], AM, start={"__EGL_VENDOR_LIBRARY_FILENAMES": self.icd,
                                                       "__NV_PRIME_RENDER_OFFLOAD": "1"})
        self.assertEqual(env, {"__EGL_VENDOR_LIBRARY_FILENAMES": self.icd, "__NV_PRIME_RENDER_OFFLOAD": "1",
                               "__GLX_VENDOR_LIBRARY_NAME": "mesa"})


class AppEnv(Base):
    def test_every_app_and_program_sees_only_the_display_gpu(self):
        for name, (gpus, boot, want) in NO_DRM_NODE.items():
            for app in N.APP_PROFILES:
                e = self.app_env(app, gpus, boot)
                for var in FILTERS:
                    self.assertEqual(e.get(var), want, (name, app, var))
            e = self.app_env("program-capcut", gpus, boot, profile=dict(N.APP_PROFILES["premiere"]))
            for var in FILTERS:
                self.assertEqual(e.get(var), want, (name, "program", var))

    def test_nvapi_and_nvcuda_stay_as_on_an_nvidia_machine(self):
        for app, profile in N.APP_PROFILES.items():
            e = self.app_env(app, [(AM, "amdgpu")], AM)
            ref = self.app_env(app, [(AM, "amdgpu"), (NV, "nvidia")], AM)
            self.assertEqual(e.get("DXVK_ENABLE_NVAPI"), ref.get("DXVK_ENABLE_NVAPI"), app)
            self.assertEqual(e.get("WINEDLLOVERRIDES"), ref.get("WINEDLLOVERRIDES"), app)
            self.assertNotIn("nvcuda=d", e.get("WINEDLLOVERRIDES", ""), app)
            if profile.get("nvapi"):
                self.assertEqual(e.get("DXVK_ENABLE_NVAPI"), "1", app)
        self.assertEqual(N.nvcuda_auto_off_state({}, [(AM, "amdgpu")]), ("on", "NVIDIA GPU found"))

    def test_another_display_vendor_gets_no_filter(self):
        e = self.app_env("photoshop", [(IN, "i915"), (AM, "amdgpu")], None)   # two candidates, no boot_vga
        for var in FILTERS:
            self.assertNotIn(var, e, var)
        e = self.app_env("photoshop", [("0x1234", "somedrv")], "0x1234")
        for var in FILTERS:
            self.assertNotIn(var, e, var)

    def test_a_value_the_caller_or_neutron_env_conf_set_wins(self):
        e = self.app_env("photoshop", [(AM, "amdgpu")], AM, start={"DXVK_FILTER_DEVICE_NAME": "GTX"},
                         protected={"DXVK_FILTER_DEVICE_NAME"})
        self.assertEqual((e["DXVK_FILTER_DEVICE_NAME"], e["VKD3D_FILTER_DEVICE_NAME"]), ("GTX", "AMD"))
        with open(os.path.join(self.prefix, "neutron-env.conf"), "w") as f:
            f.write("VKD3D_FILTER_DEVICE_NAME=Radeon\n")
        e = self.app_env("photoshop", [(AM, "amdgpu")], AM)
        self.assertEqual((e["DXVK_FILTER_DEVICE_NAME"], e["VKD3D_FILTER_DEVICE_NAME"]), ("AMD", "Radeon"))

    def test_nvidia_with_a_drm_node_gets_what_it_got(self):
        # NVIDIA-only: no filter at all; hybrid with nvidia-drm: the Neutron#49 NVIDIA filter for Adobe apps only.
        for app in N.APP_PROFILES:
            e = self.app_env(app, *WITH_DRM_NODE["nvidia only"])
            for var in FILTERS:
                self.assertNotIn(var, e, (app, var))
            for name in ("amd apu + nvidia laptop (nvidia-drm)", "intel + nvidia laptop (nvidia-drm)"):
                e = self.app_env(app, *WITH_DRM_NODE[name])
                for var in FILTERS:
                    self.assertEqual(e.get(var), N.HYBRID_ADOBE_GPU_FILTER, (name, app, var))
        e = self.app_env("program-capcut", *WITH_DRM_NODE["amd apu + nvidia laptop (nvidia-drm)"],
                         profile=dict(N.APP_PROFILES["premiere"]))
        for var in FILTERS:
            self.assertNotIn(var, e, var)


class LaunchLogHeader(Base):
    def test_the_reporters_machine_says_what_and_why(self):
        gpus = [(AM, "amdgpu")]
        self.boot(AM)
        env = {}
        N._apply_gl_vendor_env(env, gpus)
        N._apply_app_env(env, "photoshop", N.APP_PROFILES["photoshop"], self.prefix, "x.conf", gpus=gpus)
        self.assertEqual(N.launch_log_gpus(gpus, env, AM),
                         "0x1002 amdgpu  (NVIDIA GPU without a DRM node, nvidia-drm not loaded: OpenGL and DirectX "
                         "on the display GPU)  (device filter: AMD)")
        self.assertEqual(env["__EGL_VENDOR_LIBRARY_FILENAMES"], self.mesa)    # the header's egl line

    def test_other_machines_read_as_before(self):
        self.assertEqual(N.launch_log_gpus([(NV, "nvidia")], {}, NV), "0x10de nvidia")
        self.assertEqual(
            N.launch_log_gpus([(NV, "nvidia"), (AM, "amdgpu")],
                              {"__NV_PRIME_RENDER_OFFLOAD": "1", "DXVK_FILTER_DEVICE_NAME": "NVIDIA"}, AM),
            "0x10de nvidia, 0x1002 amdgpu  (boot 0x1002)  (hybrid: __NV_PRIME_RENDER_OFFLOAD=1)"
            "  (device filter: NVIDIA)")
        self.assertEqual(N.launch_log_gpus([], {}, None), "(none found)")

    def test_launch_uses_it(self):
        import inspect
        self.assertIn("launch_log_gpus(gpus, env, boot_gpu_vendor(), desktop_gpu_vendor()", inspect.getsource(N.cmd_launch))


class Doctor(unittest.TestCase):
    """`doctor`'s gpu check, on a fake filesystem root (test_gpu_doctor.py's layout)."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="neutron-nodrm-root-")
        self.cards = 0

    def tearDown(self):
        shutil.rmtree(self.root)

    def write(self, rel, data=""):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(data)

    def card(self, vendor, device, driver, boot_vga):
        pci = "0000:%02x:00.0" % (3 + self.cards * 9)
        dev = os.path.join(self.root, "sys/devices/pci0000:00", pci)
        self.write(dev + "/vendor", vendor + "\n")
        self.write(dev + "/device", device + "\n")
        self.write(dev + "/boot_vga", "%d\n" % boot_vga)
        drv = os.path.join(self.root, "sys/bus/pci/drivers", driver)
        os.makedirs(drv, exist_ok=True)
        os.symlink(drv, dev + "/driver")
        card = os.path.join(self.root, "sys/class/drm/card%d" % self.cards)
        os.makedirs(card)
        os.symlink(dev, card + "/device")
        self.cards += 1
        return self

    def nvidia_proc(self):
        os.makedirs(os.path.join(self.root, "proc/driver/nvidia/gpus/0000:01:00.0"))
        return self

    def gpu_check(self):
        gpus = N.host_gpus(self.root)
        return next(c for c in N.gpu_checks(gpus, self.root, env={}) if c["name"] == "gpu"), gpus

    def test_the_reporters_machine_warns(self):
        self.card(AM, "0x1638", "amdgpu", 1).nvidia_proc()
        c, gpus = self.gpu_check()
        self.assertEqual([(g["vendor"], g["drm"], g["boot_vga"]) for g in gpus],
                         [("AMD", True, True), ("NVIDIA", False, False)])
        self.assertTrue(c["ok"])
        self.assertTrue(c.get("warning"))
        for needle in ("NVIDIA GPU has no DRM node", "nvidia-drm kernel module is not loaded",
                       "OpenGL and DirectX on the AMD GPU that runs the display", "CUDA still uses the NVIDIA GPU",
                       "Optional", "nvidia-drm.modeset=1"):
            self.assertIn(needle, c["detail"])

    def test_intel_display_names_intel(self):
        self.card(IN, "0xa780", "i915", 1).nvidia_proc()
        c, _ = self.gpu_check()
        self.assertIn("on the Intel GPU that runs the display", c["detail"])

    def test_nvidia_with_a_drm_node_does_not_warn_about_it(self):
        self.card(AM, "0x1638", "amdgpu", 1).card(NV, "0x1f99", "nvidia", 0).nvidia_proc()
        c, _ = self.gpu_check()
        self.assertNotIn("DRM node", c["detail"])
        shutil.rmtree(self.root)
        os.makedirs(self.root)
        self.cards = 0
        self.card(NV, "0x1f99", "nvidia", 1).nvidia_proc()
        c, _ = self.gpu_check()
        self.assertNotIn("DRM node", c["detail"])


if __name__ == "__main__":
    unittest.main()
