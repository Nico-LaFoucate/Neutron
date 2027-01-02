#!/usr/bin/env python3
"""Tests for hybrid-GPU detection (NVIDIA next to an Intel/AMD iGPU).

GitHub Neutron#12 (2026-10-13): on an Intel + RTX 4050 laptop, Wine's EGL got no configs ("Failed to get
any configs from eglChooseConfig") because the launcher forces NVIDIA's EGL vendor but never asked for
PRIME render offload; Premiere's CUDA renderer then never delivered a frame. `launch` sets
__NV_PRIME_RENDER_OFFLOAD=1 only when `nvidia_render_offload(drm_gpus(), boot_gpu_vendor())` is true: a
hybrid machine whose desktop runs on the other GPU (the boot GPU, or the one with every monitor: Neutron#123).
NVIDIA-only machines, and desktops that boot on NVIDIA with an iGPU also enabled, keep the environment they were tested with.

Run:  python3 tests/test_hybrid_gpu.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
import shutil
import socket
import struct
import tempfile
import threading
import unittest

_CLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli():
    spec = importlib.util.spec_from_loader(
        "neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()


class DrmTree:
    """A fake /sys/class/drm: cardN -> device/{vendor,driver}."""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="neutron-drm-")
        self.drivers = os.path.join(self.root, "_drivers")
        os.makedirs(self.drivers)

    def monitor(self, connector, status="connected"):
        """A connector of a card: cardN-DP-1/status."""
        os.makedirs(os.path.join(self.root, connector))
        with open(os.path.join(self.root, connector, "status"), "w") as f:
            f.write(status + "\n")
        return self

    def card(self, name, vendor=None, driver=None, boot_vga=None):
        dev = os.path.join(self.root, "_devices", name)
        os.makedirs(dev)
        if vendor:
            with open(os.path.join(dev, "vendor"), "w") as f:
                f.write(vendor + "\n")
        if boot_vga is not None:
            with open(os.path.join(dev, "boot_vga"), "w") as f:
                f.write("%d\n" % boot_vga)
        if driver:
            os.makedirs(os.path.join(self.drivers, driver), exist_ok=True)
            os.symlink(os.path.join(self.drivers, driver), os.path.join(dev, "driver"))
        os.makedirs(os.path.join(self.root, name))
        os.symlink(dev, os.path.join(self.root, name, "device"))
        return self

    def cleanup(self):
        shutil.rmtree(self.root)


class HybridGpu(unittest.TestCase):
    def setUp(self):
        self.t = DrmTree()

    def tearDown(self):
        self.t.cleanup()

    def test_intel_plus_nvidia_laptop_is_hybrid(self):
        self.t.card("card0", "0x8086", "i915").card("card1", "0x10de", "nvidia")
        self.t.card("card1-HDMI-A-1")  # a connector, not a GPU
        gpus = N.drm_gpus(self.t.root)
        self.assertEqual(gpus, [("0x8086", "i915"), ("0x10de", "nvidia")])
        self.assertTrue(N.nvidia_hybrid(gpus))

    def test_amd_plus_nvidia_is_hybrid(self):
        self.t.card("card0", "0x1002", "amdgpu").card("card1", "0x10de", "nvidia")
        self.assertTrue(N.nvidia_hybrid(N.drm_gpus(self.t.root)))

    def test_nvidia_only_desktop_is_not_hybrid(self):
        self.t.card("card1", "0x10de", "nvidia").card("card1-DP-1")
        self.t.card("card0")  # simpledrm: no PCI vendor
        gpus = N.drm_gpus(self.t.root)
        self.assertEqual(gpus, [("0x10de", "nvidia")])
        self.assertFalse(N.nvidia_hybrid(gpus))

    def test_two_nvidia_gpus_are_not_hybrid(self):
        self.t.card("card0", "0x10de", "nvidia").card("card1", "0x10de", "nvidia")
        self.assertFalse(N.nvidia_hybrid(N.drm_gpus(self.t.root)))

    def test_amd_only_is_not_hybrid(self):
        self.t.card("card0", "0x1002", "amdgpu")
        self.assertFalse(N.nvidia_hybrid(N.drm_gpus(self.t.root)))

    def test_no_drm_at_all(self):
        self.assertEqual(N.drm_gpus(os.path.join(self.t.root, "missing")), [])
        self.assertFalse(N.nvidia_hybrid([]))
        self.assertIsNone(N.boot_gpu_vendor(os.path.join(self.t.root, "missing")))


class RenderOffload(unittest.TestCase):
    """PRIME render offload only when the desktop runs on the OTHER GPU (the boot GPU, which KWin and
    Mutter render on by default)."""

    def setUp(self):
        self.t = DrmTree()

    def tearDown(self):
        self.t.cleanup()

    def offload(self):
        return N.nvidia_render_offload(N.drm_gpus(self.t.root), N.boot_gpu_vendor(self.t.root),
                                       N.monitor_gpu_vendors(self.t.root))

    def test_booting_on_nvidia_with_every_monitor_on_the_other_gpu_offloads(self):
        # Neutron#123: RTX 5070 boots, the RX 6400 has all the monitors
        self.t.card("card0", "0x10de", "nvidia", boot_vga=1).card("card1", "0x1002", "amdgpu", boot_vga=0)
        self.t.monitor("card0-DP-1", "disconnected").monitor("card1-DP-4").monitor("card1-HDMI-A-2")
        self.assertEqual(N.monitor_gpu_vendors(self.t.root), {"0x1002"})
        self.assertTrue(self.offload())

    def test_a_monitor_on_the_nvidia_boot_gpu_does_not(self):
        self.t.card("card0", "0x10de", "nvidia", boot_vga=1).card("card1", "0x1002", "amdgpu", boot_vga=0)
        self.t.monitor("card0-DP-1").monitor("card1-DP-4")
        self.assertEqual(N.monitor_gpu_vendors(self.t.root), {"0x10de", "0x1002"})
        self.assertFalse(self.offload())

    def test_a_laptop_with_only_nvidias_monitor_connected_still_offloads(self):
        self.t.card("card0", "0x8086", "i915", boot_vga=1).card("card1", "0x10de", "nvidia", boot_vga=0)
        self.t.monitor("card0-eDP-1", "disconnected").monitor("card1-HDMI-A-1")
        self.assertTrue(self.offload())

    def test_card1_is_not_card10(self):
        self.t.card("card1", "0x10de", "nvidia", boot_vga=1).card("card10", "0x1002", "amdgpu", boot_vga=0)
        self.t.monitor("card10-DP-1")
        self.assertEqual(N.monitor_gpu_vendors(self.t.root), {"0x1002"})

    def test_monitors_that_cannot_be_read_change_nothing(self):
        self.t.card("card0", "0x10de", "nvidia", boot_vga=1).card("card1", "0x8086", "i915", boot_vga=0)
        self.t.monitor("card0-DP-1", "unknown").card("card0-DP-2")
        self.assertEqual(N.monitor_gpu_vendors(self.t.root), set())
        self.assertFalse(self.offload())

    def test_laptop_booting_on_the_igpu_offloads(self):
        self.t.card("card0", "0x8086", "i915", boot_vga=1).card("card1", "0x10de", "nvidia", boot_vga=0)
        self.assertEqual(N.boot_gpu_vendor(self.t.root), "0x8086")
        self.assertTrue(self.offload())

    def test_amd_apu_laptop_offloads(self):
        self.t.card("card0", "0x10de", "nvidia", boot_vga=0).card("card1", "0x1002", "amdgpu", boot_vga=1)
        self.assertTrue(self.offload())

    def test_desktop_booting_on_nvidia_with_igpu_enabled_does_not(self):
        self.t.card("card0", "0x8086", "i915", boot_vga=0).card("card1", "0x10de", "nvidia", boot_vga=1)
        self.assertTrue(N.nvidia_hybrid(N.drm_gpus(self.t.root)))
        self.assertFalse(self.offload())

    def test_hybrid_without_boot_vga_is_treated_as_a_laptop(self):
        self.t.card("card0", "0x8086", "i915").card("card1", "0x10de", "nvidia")
        self.assertIsNone(N.boot_gpu_vendor(self.t.root))
        self.assertTrue(self.offload())

    def test_nvidia_only_never_offloads(self):
        self.t.card("card1", "0x10de", "nvidia", boot_vga=1).card("card1-DP-1")
        self.assertFalse(self.offload())

    def test_amd_only_never_offloads(self):
        self.t.card("card0", "0x1002", "amdgpu", boot_vga=1)
        self.assertFalse(self.offload())

    def test_this_machine_matches_its_own_sysfs(self):
        # whatever this box is, the decision must equal the rule applied to the real sysfs
        gpus, boot, mon = N.drm_gpus(), N.boot_gpu_vendor(), N.monitor_gpu_vendors()
        self.assertEqual(N.nvidia_render_offload(gpus, boot, mon), N.nvidia_hybrid(gpus) and
                         (boot != N.NVIDIA_PCI_VENDOR or bool(mon) and N.NVIDIA_PCI_VENDOR not in mon))

    def test_the_desktop_drawing_on_the_other_gpu_offloads_with_a_monitor_on_each(self):
        # Neutron#123 as it really was: NVIDIA boots and has HDMI-A-1, the RX 6400 has DP-4 and HDMI-A-2
        self.t.card("card0", "0x1002", "amdgpu", boot_vga=0).card("card1", "0x10de", "nvidia", boot_vga=1)
        self.t.monitor("card0-DP-4").monitor("card0-HDMI-A-2").monitor("card1-HDMI-A-1")
        args = N.drm_gpus(self.t.root), N.boot_gpu_vendor(self.t.root), N.monitor_gpu_vendors(self.t.root)
        self.assertFalse(N.nvidia_render_offload(*args))
        self.assertTrue(N.nvidia_render_offload(*args, desktop="0x1002"))
        self.assertFalse(N.nvidia_render_offload(*args, desktop="0x10de"))

    def test_a_desktop_on_nvidia_does_not_switch_a_laptops_offload_off(self):
        self.t.card("card0", "0x8086", "i915", boot_vga=1).card("card1", "0x10de", "nvidia", boot_vga=0)
        self.assertTrue(N.nvidia_render_offload(N.drm_gpus(self.t.root), "0x8086", desktop="0x10de"))

    def test_nvidia_only_never_offloads_whatever_the_desktop_says(self):
        self.assertFalse(N.nvidia_render_offload([("0x10de", "nvidia")], "0x10de", desktop="0x1002"))


class DesktopGpu(unittest.TestCase):
    """desktop_gpu_vendor against a small Wayland server of our own."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="neutron-wl-")
        dev = os.path.join(self.dir, "char", "226:129", "device")
        os.makedirs(dev)
        with open(os.path.join(dev, "vendor"), "w") as f:
            f.write("0x1002\n")
        self.old = {k: os.environ.get(k) for k in ("WAYLAND_DISPLAY", "XDG_RUNTIME_DIR")}
        os.environ.update(WAYLAND_DISPLAY="wl-test", XDG_RUNTIME_DIR=self.dir)

    def tearDown(self):
        for k, v in self.old.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        shutil.rmtree(self.dir)

    def ask(self, version=4, answer=True, dev=os.makedev(226, 129), chunk=65536, timeout=1.0):
        def msg(obj, event, body=b""):
            return struct.pack("=II", obj, (8 + len(body)) << 16 | event) + body

        def glob(number, name, ver):
            raw = name + b"\0"
            return msg(2, 0, struct.pack("=II", number, len(raw)) + raw + b"\0" * (-len(raw) % 4) + struct.pack("=I", ver))

        def serve():
            c, _ = server.accept()
            with c:
                self.asked = c.recv(4096)
                out = glob(1, b"wl_compositor", 6) + (glob(7, b"zwp_linux_dmabuf_v1", version) if version else b"") + \
                    glob(9, b"wl_shm", 1) + msg(3, 0, struct.pack("=I", 1))
                for i in range(0, len(out), chunk):
                    c.sendall(out[i:i + chunk])
                if version >= 4:
                    self.bound = c.recv(4096)
                    if answer:
                        with open(os.devnull) as table:
                            socket.send_fds(c, [msg(5, 1, struct.pack("=I", 16))], [table.fileno()])
                        c.sendall(msg(5, 2, struct.pack("=IQ", 8, dev)) + msg(5, 0))
                c.recv(1)                                       # until the client hangs up

        with socket.socket(socket.AF_UNIX) as server:
            server.bind(os.path.join(self.dir, "wl-test"))
            server.listen(1)
            t = threading.Thread(target=serve, daemon=True)
            t.start()
            before = len(os.listdir("/proc/self/fd"))
            got = N.desktop_gpu_vendor(timeout=timeout, dev_char=os.path.join(self.dir, "char"))
            t.join(5)
            self.assertLessEqual(len(os.listdir("/proc/self/fd")), before)      # the table's fd is closed again
        os.unlink(os.path.join(self.dir, "wl-test"))
        return got

    def test_the_announced_card(self):
        self.assertEqual(self.ask(), "0x1002")
        self.assertEqual(self.bound, struct.pack("=IIII", 2, 44 << 16, 7, 20) + b"zwp_linux_dmabuf_v1\0" +
                         struct.pack("=II", 4, 4) + struct.pack("=III", 4, 12 << 16 | 2, 5))

    def test_an_answer_in_small_pieces(self):
        self.assertEqual(self.ask(chunk=5), "0x1002")

    def test_no_answer(self):
        self.assertIsNone(self.ask(version=3))                  # too old to say
        self.assertIsNone(self.ask(version=0))                  # not offered
        self.assertIsNone(self.ask(answer=False, timeout=0.2))  # silent: given up in time
        self.assertIsNone(self.ask(dev=os.makedev(1, 1)))       # a card /sys does not know

    def test_no_desktop(self):
        self.assertIsNone(N.desktop_gpu_vendor())
        del os.environ["WAYLAND_DISPLAY"]
        self.assertIsNone(N.desktop_gpu_vendor())


if __name__ == "__main__":
    unittest.main()
