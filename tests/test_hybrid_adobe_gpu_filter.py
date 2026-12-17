#!/usr/bin/env python3
"""Tests for the Adobe GPU filter on NVIDIA + other-vendor machines (2026-11-10, GitHub Neutron#49).

On a laptop whose NVIDIA GPU runs NVIDIA's own driver next to another vendor's GPU, `_apply_app_env` gives every Adobe
app DXVK_FILTER_DEVICE_NAME and VKD3D_FILTER_DEVICE_NAME = HYBRID_ADOBE_GPU_FILTER, so DXVK and vkd3d-proton show it only
the NVIDIA GPU. The invariants tested here:
  * AMD or Intel iGPU + NVIDIA on nvidia: every Adobe app gets both variables;
  * NVIDIA alone, AMD alone, Intel alone, NVIDIA on nouveau next to an iGPU, GPUs not readable: neither variable;
  * a value the caller set (or protected) is left alone;
  * a program (not an Adobe app profile) gets neither.
Nothing here starts wine.

Run:  python3 tests/test_hybrid_adobe_gpu_filter.py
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
N.NVIDIA_PROC_GPUS = os.path.join(tempfile.gettempdir(), "neutron-test-no-such-dir", "gpus")
# ... nor its /dev/nvidiaN nodes or its PCI bus (cuda_gpu_expected, Discussion #73).
N.NVIDIA_DEV_NODES = os.path.join(tempfile.gettempdir(), "neutron-test-no-such-dir", "nvidia[0-9]*")
N.PCI_DEVICES = os.path.join(tempfile.gettempdir(), "neutron-test-no-such-dir", "pci")

VARS = N.HYBRID_ADOBE_GPU_FILTER_VARS
HYBRID = {
    "amd+nvidia laptop": [("0x1002", "amdgpu"), ("0x10de", "nvidia")],
    "intel+nvidia laptop": [("0x8086", "i915"), ("0x10de", "nvidia")],
    "intel xe+nvidia laptop": [("0x8086", "xe"), ("0x10de", "nvidia")],
}
NOT_HYBRID = {
    "nvidia": [("0x10de", "nvidia")],
    "amd": [("0x1002", "amdgpu")],
    "intel": [("0x8086", "i915")],
    "intel+nvidia on nouveau": [("0x8086", "i915"), ("0x10de", "nouveau")],
    "gpus not readable": [],
}


class AdobeGpuFilter(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.prefix = os.path.join(self.tmp.name, "Adobe")
        os.makedirs(os.path.join(self.prefix, "drive_c"))

    def tearDown(self):
        self.tmp.cleanup()

    def env(self, app, gpus, start=None, protected=(), profile=None):
        e = dict(start or {})
        N._apply_app_env(e, app, profile or N.APP_PROFILES[app], self.prefix, "x.conf", protected=protected, gpus=gpus)
        return e

    def test_every_adobe_app_on_a_hybrid_sees_only_nvidia(self):
        for name, gpus in HYBRID.items():
            for app in N.APP_PROFILES:
                e = self.env(app, gpus)
                for var in VARS:
                    self.assertEqual(e.get(var), N.HYBRID_ADOBE_GPU_FILTER, (name, app, var))

    def test_other_machines_get_no_filter(self):
        for name, gpus in NOT_HYBRID.items():
            for app in N.APP_PROFILES:
                e = self.env(app, gpus)
                for var in VARS:
                    self.assertNotIn(var, e, (name, app, var))

    def test_a_value_the_caller_set_wins(self):
        e = self.env("premiere", HYBRID["amd+nvidia laptop"], start={"DXVK_FILTER_DEVICE_NAME": "RTX"},
                     protected={"DXVK_FILTER_DEVICE_NAME"})
        self.assertEqual(e["DXVK_FILTER_DEVICE_NAME"], "RTX")
        self.assertEqual(e["VKD3D_FILTER_DEVICE_NAME"], N.HYBRID_ADOBE_GPU_FILTER)

    def test_a_program_gets_no_filter(self):
        e = self.env("program-capcut", HYBRID["amd+nvidia laptop"], profile=dict(N.APP_PROFILES["premiere"]))
        for var in VARS:
            self.assertNotIn(var, e, var)

    def _proc(self, *models):
        """A fake /proc/driver/nvidia/gpus with one entry per model, in bus order."""
        base = os.path.join(self.tmp.name, "proc-gpus")
        for i, model in enumerate(models):
            d = os.path.join(base, "0000:%02x:00.0" % (i + 1))
            os.makedirs(d)
            with open(os.path.join(d, "information"), "w") as f:
                f.write("Model: \t\t %s\nIRQ:   \t\t 150\nGPU UUID: \t GPU-00000000-0000-0000-0000-00000000000%d\n"
                        "Bus Location: \t 0000:%02x:00.0\n" % (model, i, i + 1))
        return base

    def test_the_filter_is_the_gpus_own_name(self):
        # Neutron#78: the Quadro's Vulkan name has no "NVIDIA" in it; the filter must still select it.
        old = N.NVIDIA_PROC_GPUS
        try:
            for model in ("Quadro RTX 3000", "NVIDIA GeForce RTX 5050 Laptop GPU", "NVIDIA RTX A2000 Laptop GPU"):
                N.NVIDIA_PROC_GPUS = self._proc(model)
                for name, gpus in HYBRID.items():
                    e = self.env("premiere", gpus)
                    for var in VARS:
                        self.assertEqual(e.get(var), model, (model, name, var))
                shutil.rmtree(N.NVIDIA_PROC_GPUS)
            # ...and the iGPU's name never matches it
            self.assertNotIn("Quadro RTX 3000", "Intel(R) UHD Graphics 630 (CFL GT2)")
        finally:
            N.NVIDIA_PROC_GPUS = old

    def test_several_nvidia_gpus(self):
        self.assertEqual(N.hybrid_nvidia_filter(self._proc("NVIDIA GeForce RTX 4090", "NVIDIA GeForce RTX 4080")), "NVIDIA")
        shutil.rmtree(os.path.join(self.tmp.name, "proc-gpus"))
        self.assertEqual(N.hybrid_nvidia_filter(self._proc("Quadro RTX 3000", "Quadro RTX 3000")), "Quadro RTX 3000")
        shutil.rmtree(os.path.join(self.tmp.name, "proc-gpus"))
        self.assertEqual(N.hybrid_nvidia_filter(self._proc("Quadro RTX 5000", "NVIDIA GeForce RTX 4080")), "Quadro RTX 5000")

    def test_unreadable_driver_list_keeps_nvidia(self):
        self.assertEqual(N.hybrid_nvidia_filter(), N.HYBRID_ADOBE_GPU_FILTER)
        os.makedirs(os.path.join(self.tmp.name, "empty"))
        self.assertEqual(N.hybrid_nvidia_filter(os.path.join(self.tmp.name, "empty")), N.HYBRID_ADOBE_GPU_FILTER)

    def test_the_reporters_information_file(self):
        # Neutron#78: the reporter's file, one GPU directory, "Model:" then two tabs and a space before the name.
        base = os.path.join(self.tmp.name, "proc-reporter")
        os.makedirs(os.path.join(base, "0000:01:00.0"))
        with open(os.path.join(base, "0000:01:00.0", "information"), "w") as f:
            f.write("Model: \t\t Quadro RTX 3000\n"
                    "IRQ:   \t\t 156\n"
                    "GPU UUID: \t GPU-00000000-0000-0000-0000-000000000000\n"
                    "Video BIOS: \t 90.04.4b.00.0d\n"
                    "Bus Type: \t PCIe\n"
                    "DMA Size: \t 47 bits\n"
                    "DMA Mask: \t 0x7fffffffffff\n"
                    "Bus Location: \t 0000:01:00.0\n"
                    "Device Minor: \t 0\n"
                    "GPU Excluded:\t No\n")
        self.assertEqual(N.nvidia_driver_gpu_names(base), ["Quadro RTX 3000"])
        self.assertEqual(N.hybrid_nvidia_filter(base), "Quadro RTX 3000")
        old = N.NVIDIA_PROC_GPUS
        try:
            N.NVIDIA_PROC_GPUS = base
            e = self.env("premiere", HYBRID["intel+nvidia laptop"])
            for var in VARS:
                self.assertEqual(e[var], "Quadro RTX 3000", var)
        finally:
            N.NVIDIA_PROC_GPUS = old

    def test_a_gpu_entry_without_a_name_is_skipped(self):
        base = os.path.join(self.tmp.name, "proc-partial")
        os.makedirs(os.path.join(base, "0000:01:00.0"))                         # no information file
        os.makedirs(os.path.join(base, "0000:02:00.0", "information"))          # not a file
        os.makedirs(os.path.join(base, "0000:03:00.0"))
        with open(os.path.join(base, "0000:03:00.0", "information"), "w") as f:
            f.write("IRQ:   \t\t 156\nModel: \t\t \n")                          # no name after Model
        self.assertEqual(N.nvidia_driver_gpu_names(base), [])
        self.assertEqual(N.hybrid_nvidia_filter(base), N.HYBRID_ADOBE_GPU_FILTER)
        os.makedirs(os.path.join(base, "0000:04:00.0"))
        with open(os.path.join(base, "0000:04:00.0", "information"), "w") as f:
            f.write("Model:Quadro RTX 3000\n")                                  # no spaces at all
        self.assertEqual(N.hybrid_nvidia_filter(base), "Quadro RTX 3000")

    def test_the_filter_names_only_the_nvidia_device(self):
        self.assertIn(N.HYBRID_ADOBE_GPU_FILTER, "NVIDIA GeForce RTX 5050 Laptop GPU")
        self.assertNotIn(N.HYBRID_ADOBE_GPU_FILTER, "AMD Radeon 760M Graphics (RADV PHOENIX)")
        self.assertNotIn(N.HYBRID_ADOBE_GPU_FILTER, "Intel(R) Graphics (ADL GT2)")


if __name__ == "__main__":
    unittest.main()
