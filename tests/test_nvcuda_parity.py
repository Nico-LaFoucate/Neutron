#!/usr/bin/env python3
"""No nvcuda.dll on a machine without an NVIDIA GPU CUDA could use (GitHub Neutron Discussion #73, 2026-12-11).

Reporter's words: "FilmImpact GPU effects (Impact-Glitch.prm) fail with 'Error setting up GPU device 90021/100' and
render magenta" (AMD Strix Halo APU, NVIDIA's libcuda.so.1 installed, no NVIDIA GPU). The plugin takes its CUDA path
whenever nvcuda.dll loads; ours loads wherever libcuda.so.1 exists. Windows has nvcuda.dll only where NVIDIA's driver is
installed, so `_apply_app_env` adds nvcuda=d where cuda_gpu_expected() is False.

The invariant that matters most: a machine that HAS an NVIDIA GPU CUDA could use never loses nvcuda -- desktop
NVIDIA, PRIME/hybrid laptops (also with the dGPU runtime-suspended, also without nvidia-drm), eGPUs, containers where
/sys/class/drm cannot be read, a NixOS FHS environment without lspci. Each case runs against a fake /proc, /dev and
/sys/bus/pci tree. The detection never opens a GPU's config space or a /dev/nvidia node (either would wake a suspended
dGPU) and never runs a program. Also: the caller's or neutron-env.conf's nvcuda entry wins, and
NEUTRON_NVCUDA_AUTO_OFF=0 turns the step off.

Known-bad: NEUTRON_CLI_UNDER_TEST=<the nix-flake branch's bin/neutron> fails (no nvcuda=d, no PCI/dev signals).
Neutron#81 (2026-12-19, "Crashes at launch", DaVinci Resolve 21.2.2): only System32's copy is left out, by path, so a
program's own nvcuda.dll (Resolve ships NVIDIA's loader beside Resolve.exe and imports it statically) still loads.
Known-bad for that part: NEUTRON_CLI_UNDER_TEST=<v1.0.0-beta.55's bin/neutron> (bare nvcuda=d).

Run:  python3 tests/test_nvcuda_parity.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import builtins
import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

_CLI = os.environ.get("NEUTRON_CLI_UNDER_TEST") or \
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli():
    spec = importlib.util.spec_from_loader(
        "neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()

NV = "0x10de"
AMD = "0x1002"
INTEL = "0x8086"


class FakeMachine:
    """A fake /proc/driver/nvidia/gpus, /dev and /sys/bus/pci/devices, pointed at by the CLI's constants."""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="neutron-nvcuda-")
        self.proc = os.path.join(self.root, "proc", "driver", "nvidia", "gpus")
        self.dev = os.path.join(self.root, "dev")
        self.pci = os.path.join(self.root, "sys", "bus", "pci", "devices")
        self.drivers = os.path.join(self.root, "sys", "bus", "pci", "drivers")
        os.makedirs(self.dev)
        os.makedirs(self.pci)
        self.saved = (N.NVIDIA_PROC_GPUS, N.NVIDIA_DEV_NODES, N.PCI_DEVICES)
        N.NVIDIA_PROC_GPUS = self.proc
        N.NVIDIA_DEV_NODES = os.path.join(self.dev, "nvidia[0-9]*")
        N.PCI_DEVICES = self.pci

    def close(self):
        N.NVIDIA_PROC_GPUS, N.NVIDIA_DEV_NODES, N.PCI_DEVICES = self.saved
        shutil.rmtree(self.root, True)

    def nvidia_proc(self, bdf="0000:01:00.0"):
        os.makedirs(os.path.join(self.proc, bdf))

    def nvidia_proc_unreadable(self):
        os.makedirs(os.path.dirname(self.proc), exist_ok=True)
        os.makedirs(self.proc)
        os.chmod(self.proc, 0)

    def dev_node(self, name):
        open(os.path.join(self.dev, name), "w").close()

    def pci_dev(self, bdf, vendor, cls, driver=None, runtime_status=None):
        d = os.path.join(self.pci, bdf)
        os.makedirs(os.path.join(d, "power"))
        for name, value in (("vendor", vendor), ("class", cls)):
            with open(os.path.join(d, name), "w") as f:
                f.write(value + "\n")
        with open(os.path.join(d, "config"), "wb") as f:      # reading this would wake a suspended GPU
            f.write(b"\0" * 64)
        if runtime_status:
            with open(os.path.join(d, "power", "runtime_status"), "w") as f:
                f.write(runtime_status + "\n")
        if driver:
            os.makedirs(os.path.join(self.drivers, driver), exist_ok=True)
            os.symlink(os.path.join(self.drivers, driver), os.path.join(d, "driver"))


# case -> (gpus as drm_gpus() lists them, how the fake machine is set up, CUDA expected?)
def _desktop(m):
    m.nvidia_proc(); m.dev_node("nvidia0"); m.dev_node("nvidiactl")
    m.pci_dev("0000:01:00.0", NV, "0x030000", "nvidia"); m.pci_dev("0000:01:00.1", NV, "0x040300", "snd_hda_intel")


def _prime_intel(m):
    m.nvidia_proc(); m.dev_node("nvidia0")
    m.pci_dev("0000:00:02.0", INTEL, "0x030000", "i915"); m.pci_dev("0000:01:00.0", NV, "0x030200", "nvidia")


def _prime_suspended(m):
    # D3cold: the DRM card and the driver are still there; nothing may be read that would wake it.
    m.nvidia_proc(); m.dev_node("nvidia0")
    m.pci_dev("0000:65:00.0", AMD, "0x030000", "amdgpu")
    m.pci_dev("0000:01:00.0", NV, "0x030200", "nvidia", runtime_status="suspended")


def _prime_no_drm(m):
    # nvidia-drm not loaded: no /sys/class/drm card for the dGPU, NVIDIA's driver still has it.
    m.nvidia_proc(); m.dev_node("nvidia0")
    m.pci_dev("0000:00:02.0", INTEL, "0x030000", "i915")
    m.pci_dev("0000:01:00.0", NV, "0x030200", "nvidia", runtime_status="suspended")


def _proc_masked_dev_present(m):
    # A container that hides /proc/driver/nvidia but passes the GPU through as /dev/nvidia0.
    m.nvidia_proc_unreadable(); m.dev_node("nvidia0"); m.dev_node("nvidiactl")


def _pci_only_nvidia(m):
    # Only the PCI bus tells (no proc entry, no /dev node yet): NVIDIA's driver bound, nodes not made yet.
    m.pci_dev("0000:00:02.0", INTEL, "0x030000", "i915"); m.pci_dev("0000:01:00.0", NV, "0x030200", "nvidia")


def _pci_unbound(m):
    # NVIDIA GPU with no driver bound yet: libcuda's nvidia-modprobe can still load NVIDIA's module.
    m.pci_dev("0000:00:02.0", INTEL, "0x030000", "i915"); m.pci_dev("0000:01:00.0", NV, "0x030000")


def _egpu(m):
    m.nvidia_proc("0000:3c:00.0"); m.dev_node("nvidia0")
    m.pci_dev("0000:00:02.0", INTEL, "0x030000", "i915"); m.pci_dev("0000:3c:00.0", NV, "0x030000", "nvidia")


def _nouveau(m):
    m.pci_dev("0000:01:00.0", NV, "0x030000", "nouveau"); m.pci_dev("0000:01:00.1", NV, "0x040300", "snd_hda_intel")


def _laptop_nouveau(m):
    m.pci_dev("0000:00:02.0", INTEL, "0x030000", "i915"); m.pci_dev("0000:01:00.0", NV, "0x030200", "nouveau")


def _vfio(m):
    # NVIDIA GPU handed to a VM (vfio-pci): the host has no CUDA on it.
    m.pci_dev("0000:0c:00.0", AMD, "0x030000", "amdgpu"); m.pci_dev("0000:01:00.0", NV, "0x030000", "vfio-pci")
    m.pci_dev("0000:01:00.1", NV, "0x040300", "vfio-pci")


def _amd_apu(m):
    # The #73 reporter: AMD Strix Halo APU, NVIDIA's libcuda.so.1 installed (not visible here), no NVIDIA GPU.
    m.pci_dev("0000:c3:00.0", AMD, "0x030000", "amdgpu")


def _intel(m):
    m.pci_dev("0000:00:02.0", INTEL, "0x030000", "i915")


def _amd_nv_audio_only(m):
    # An NVIDIA PCI function that is not a display controller (a USB-C controller) does not count.
    m.pci_dev("0000:03:00.0", AMD, "0x030000", "amdgpu"); m.pci_dev("0000:01:00.2", NV, "0x0c0330", "xhci_hcd")


def _nothing(m):
    pass


CASES = [
    ("desktop NVIDIA", [(NV, "nvidia")], _desktop, True),
    ("PRIME laptop Intel + NVIDIA", [(INTEL, "i915"), (NV, "nvidia")], _prime_intel, True),
    ("PRIME laptop AMD + NVIDIA, dGPU suspended", [(AMD, "amdgpu"), (NV, "nvidia")], _prime_suspended, True),
    ("PRIME laptop, nvidia-drm not loaded", [(INTEL, "i915")], _prime_no_drm, True),
    ("container: /proc/driver/nvidia masked, /dev/nvidia0", [(INTEL, "i915")], _proc_masked_dev_present, True),
    ("NVIDIA bound, only the PCI bus shows it", [(INTEL, "i915")], _pci_only_nvidia, True),
    ("NVIDIA with no driver bound yet", [(INTEL, "i915")], _pci_unbound, True),
    ("eGPU NVIDIA plugged in", [(INTEL, "i915"), (NV, "nvidia")], _egpu, True),
    ("container/FHS: /sys/class/drm unreadable", [], _nothing, True),
    ("NVIDIA on nouveau", [(NV, "nouveau")], _nouveau, False),
    ("laptop Intel + NVIDIA on nouveau", [(INTEL, "i915"), (NV, "nouveau")], _laptop_nouveau, False),
    ("AMD host, NVIDIA on vfio-pci (VM)", [(AMD, "amdgpu")], _vfio, False),
    ("AMD APU only (Discussion #73)", [(AMD, "amdgpu")], _amd_apu, False),
    ("Intel only", [(INTEL, "i915")], _intel, False),
    ("AMD + an NVIDIA USB-C function", [(AMD, "amdgpu")], _amd_nv_audio_only, False),
    ("eGPU unplugged, Intel only", [(INTEL, "i915")], _intel, False),
]


class Base(unittest.TestCase):
    def machine(self, setup):
        m = FakeMachine()
        self.addCleanup(m.close)
        setup(m)
        return m


class Detection(Base):
    def test_every_case(self):
        for name, gpus, setup, want in CASES:
            with self.subTest(name):
                m = self.machine(setup)
                self.assertIs(N.cuda_gpu_expected(gpus), want, name)
                m.close()

    def test_nothing_is_opened_that_wakes_a_gpu_and_nothing_is_run(self):
        # Opening config space (lspci) or a /dev/nvidia node resumes a runtime-suspended dGPU.
        real_open = builtins.open
        opened = []

        def spy(path, *a, **k):
            opened.append(str(path))
            return real_open(path, *a, **k)

        def no_run(*a, **k):
            raise AssertionError("cuda_gpu_expected ran a program: %r" % (a,))

        for name, gpus, setup, want in CASES:
            with self.subTest(name):
                m = self.machine(setup)
                opened.clear()
                with mock.patch("builtins.open", spy), mock.patch.object(subprocess, "run", no_run), \
                        mock.patch.object(subprocess, "Popen", no_run), \
                        mock.patch.object(subprocess, "check_output", no_run):
                    N.cuda_gpu_expected(gpus)
                    N._apply_nvcuda_parity({}, gpus)
                for p in opened:
                    self.assertFalse(p.endswith("/config"), "%s: opened %s" % (name, p))
                    self.assertNotIn("/dev/", p, "%s: opened %s" % (name, p))
                    self.assertNotIn("runtime_status", p, name)
                m.close()

    def test_without_lspci_on_path(self):
        # NixOS buildFHSEnv: no lspci; the answer does not depend on it.
        m = self.machine(_prime_no_drm)
        with mock.patch.dict(os.environ, {"PATH": m.root}):
            self.assertTrue(N.cuda_gpu_expected([(INTEL, "i915")]))


class LaunchEnv(Base):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neutron-nvcuda-pfx-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.prefix = os.path.join(self.tmp, "Adobe")
        os.makedirs(os.path.join(self.prefix, "drive_c"))

    def env(self, app, gpus, start=None, conf=None):
        if conf is not None:
            with open(os.path.join(self.prefix, "neutron-env.conf"), "w") as f:
                f.write(conf)
        e = dict(start or {})
        N._apply_app_env(e, app, N.APP_PROFILES[app], self.prefix, "x.conf", protected=set(start or ()), gpus=gpus)
        return e

    @staticmethod
    def has_off(e):
        return N.NVCUDA_SYSTEM32_OFF in e.get("WINEDLLOVERRIDES", "").split(";")

    def test_every_case_every_app(self):
        for name, gpus, setup, want in CASES:
            m = self.machine(setup)
            for app in N.APP_PROFILES:
                with self.subTest(case=name, app=app):
                    self.assertEqual(self.has_off(self.env(app, gpus)), not want)
            m.close()

    def test_amd_adds_only_nvcuda(self):
        # On a machine without CUDA the only WINEDLLOVERRIDES change is the nvcuda entry, appended last.
        self.machine(_amd_apu)
        for app, profile in N.APP_PROFILES.items():
            got = self.env(app, [(AMD, "amdgpu")])["WINEDLLOVERRIDES"]
            base = N._drop_dll_overrides(profile["overrides"], N.NVIDIA_ONLY_DLL_OVERRIDES)
            off = N.NVCUDA_SYSTEM32_OFF
            self.assertEqual(got, (base + ";" + off) if base else off, app)

    def test_a_caller_entry_for_nvcuda_wins(self):
        self.machine(_amd_apu)
        amd = [(AMD, "amdgpu")]
        for ovr in ("nvcuda=n", "nvcuda=n,b", "nvcuda.dll=b", "foo=d;nvcuda=n", "nvcuda,nvapi64=n", "nvapi64,nvcuda=b",
                    "NVCUDA=n"):
            with self.subTest(ovr):
                e = self.env("premiere", amd, start={"WINEDLLOVERRIDES": ovr})
                self.assertFalse(self.has_off(e), ovr)
                self.assertTrue(e["WINEDLLOVERRIDES"].startswith(ovr), ovr)

    def test_other_caller_entries_are_kept(self):
        self.machine(_amd_apu)
        for ovr in ("foo=d", "nvcudart=n", "cudart64_12=n"):
            with self.subTest(ovr):
                e = self.env("premiere", [(AMD, "amdgpu")], start={"WINEDLLOVERRIDES": ovr})
                self.assertTrue(e["WINEDLLOVERRIDES"].startswith(ovr + ";"), e["WINEDLLOVERRIDES"])
                self.assertTrue(e["WINEDLLOVERRIDES"].endswith(";" + N.NVCUDA_SYSTEM32_OFF), e["WINEDLLOVERRIDES"])

    def test_neutron_env_conf_entry_wins(self):
        self.machine(_amd_apu)
        e = self.env("premiere", [(AMD, "amdgpu")], conf="WINEDLLOVERRIDES=nvcuda=n\n")
        self.assertFalse(self.has_off(e))
        self.assertTrue(e["WINEDLLOVERRIDES"].startswith("nvcuda=n"))

    def test_kill_switch(self):
        self.machine(_amd_apu)
        amd = [(AMD, "amdgpu")]
        self.assertTrue(self.has_off(self.env("premiere", amd)))
        self.assertFalse(self.has_off(self.env("premiere", amd, start={"NEUTRON_NVCUDA_AUTO_OFF": "0"})))
        self.assertFalse(self.has_off(self.env("premiere", amd, conf="NEUTRON_NVCUDA_AUTO_OFF=0\n")))
        g = N.NEUTRON_GATES["nvcuda-auto-off"]
        self.assertEqual(g["env"], "NEUTRON_NVCUDA_AUTO_OFF")
        self.assertTrue(g["default"])
        self.assertEqual(N.gate_env("nvcuda-auto-off", False), ("NEUTRON_NVCUDA_AUTO_OFF", "0"))

    def test_appenv_sections_get_it_too(self):
        # write_appenv_conf builds each section from an empty environment: an app another app starts gets the same.
        self.machine(_amd_apu)
        self.assertEqual(self.env("aftereffects", [(AMD, "amdgpu")], start={})["WINEDLLOVERRIDES"].split(";")[-1],
                         N.NVCUDA_SYSTEM32_OFF)

    def test_only_system32s_copy_is_left_out(self):
        # Neutron#81: Resolve 21.2 imports nvcuda.dll statically (ggml-cuda.dll) and ships NVIDIA's loader beside
        # Resolve.exe. The entry names System32's (and SysWOW64's) file by path, never the base name, so a program's
        # own nvcuda.dll still loads; no space inside (Wine's override parser splits names at spaces), not `*nvcuda`.
        self.machine(_amd_apu)
        e = self.env("premiere", [(AMD, "amdgpu")])
        entries = e["WINEDLLOVERRIDES"].split(";")
        self.assertNotIn("nvcuda=d", entries)
        self.assertEqual(entries[-1], "c:\\windows\\system32\\nvcuda,c:\\windows\\syswow64\\nvcuda=d")
        self.assertNotIn(" ", entries[-1])
        self.assertNotRegex(e["WINEDLLOVERRIDES"], r"(?i)(^|[;,])\s*\*?nvcuda\s*[,=]")

    def test_system32_only_kill_switch(self):
        self.machine(_amd_apu)
        amd = [(AMD, "amdgpu")]
        for start, conf in (({"NEUTRON_NVCUDA_SYSTEM32_ONLY": "0"}, None), ({}, "NEUTRON_NVCUDA_SYSTEM32_ONLY=0\n")):
            e = self.env("premiere", amd, start=start, conf=conf)
            self.assertEqual(e["WINEDLLOVERRIDES"].split(";")[-1], "nvcuda=d")
            self.assertFalse(self.has_off(e))
        g = N.NEUTRON_GATES["nvcuda-system32-only"]
        self.assertEqual(g["env"], "NEUTRON_NVCUDA_SYSTEM32_ONLY")
        self.assertTrue(g["default"])
        # NVIDIA machine: neither form.
        self.machine(_desktop)
        e = self.env("premiere", [(NV, "nvidia")])
        self.assertNotRegex(e.get("WINEDLLOVERRIDES", ""), r"(?i)nvcuda")

    def test_no_profile_names_nvcuda(self):
        # Otherwise a profile entry would silently switch the step off (_NVCUDA_OVERRIDE_RE).
        for app, profile in N.APP_PROFILES.items():
            self.assertNotRegex(profile["overrides"] or "", r"(?i)nvcuda", app)


class LogLine(Base):
    def test_states(self):
        self.machine(_amd_apu)
        amd = [(AMD, "amdgpu")]
        self.assertEqual(N.nvcuda_auto_off_state({}, amd), ("off", "no NVIDIA GPU found"))
        self.assertEqual(N.nvcuda_auto_off_state({"WINEDLLOVERRIDES": "nvcuda=n"}, amd)[0], "on")
        self.assertEqual(N.nvcuda_auto_off_state({"NEUTRON_NVCUDA_AUTO_OFF": "0"}, amd),
                         ("on", "NEUTRON_NVCUDA_AUTO_OFF=0"))
        self.assertEqual(N.nvcuda_auto_off_state({}, [(NV, "nvidia")]), ("on", "NVIDIA GPU found"))
        self.assertEqual(N.nvcuda_auto_off_state({}, [])[0], "on")

    def test_the_launch_log_has_the_lines(self):
        with open(_CLI, encoding="utf-8") as f:
            src = f.read()
        self.assertIn('"    nvcuda  : %s (%s)\\n"', src)
        self.assertIn('"    nofile  : %s\\n"', src)


if __name__ == "__main__":
    unittest.main()
