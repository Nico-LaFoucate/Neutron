#!/usr/bin/env python3
"""Tests for the Intel frame-order setting (Neutron#84): `launch` sets Mesa's vk_wsi_disable_unordered_submits
with an Intel GPU present, on no other machine, and never over a value the caller set.

Run:  python3 tests/test_intel_present.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import inspect
import os
import unittest

_CLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli():
    spec = importlib.util.spec_from_loader(
        "neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()
NV, IN, AM = ("0x10de", "nvidia"), ("0x8086", "i915"), ("0x1002", "amdgpu")
KEY = "vk_wsi_disable_unordered_submits"


class IntelPresent(unittest.TestCase):
    def apply(self, gpus, **env):
        N._apply_intel_present_env(env, gpus)
        return env

    def test_set_with_an_intel_gpu(self):
        for gpus in ([IN], [("0x8086", "xe")], [IN, NV], [IN, AM]):
            self.assertEqual(self.apply(gpus), {KEY: "true"}, gpus)

    def test_other_machines_unchanged(self):
        for gpus in ([NV], [AM], [AM, NV], []):
            self.assertEqual(self.apply(gpus), {}, gpus)

    def test_a_value_the_caller_set_is_kept(self):
        self.assertEqual(self.apply([IN], **{KEY: "false"}), {KEY: "false"})

    def test_every_launch_goes_through_it(self):
        src = inspect.getsource(N)
        self.assertEqual(src.count("    _apply_intel_present_env(env, gpus)\n"), 1)
        self.assertIn("    _apply_gl_vendor_env(env, gpus)\n    _apply_intel_present_env(env, gpus)\n", src)


if __name__ == "__main__":
    unittest.main()
