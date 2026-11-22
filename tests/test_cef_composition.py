#!/usr/bin/env python3
"""CEF/CEP panels get DirectComposition swap chains when the runtime's dcomp binds them (2026-11-12).

Mister Horse's Animation Composer / Premiere Composer previews stayed at "Loading preview" (outside PR neutron-wine#4):
the [CEPHtmlEngine.exe] = False sections in the DXVK confs made Chromium's first composition swap chain fail, its GPU
context was lost, and Chromium blocked WebGL for 10 s. The runtime's dcomp now binds a chain that presents before its
commit to the committed window (kill switch NEUTRON_DCOMP_COMMIT_REHOME), so `launch` turns the chains back on for CEF
through DXVK_CONFIG (read after the file) -- only on a runtime whose dcomp.dll carries that fix, since an older one
draws such panels blank. The conf files keep their sections: they are what NEUTRON_CEF_COMPOSITION=0 falls back to.

Invariants: on by default with a fixed runtime; never on an older runtime; off with the gate; composes with the
programs kill switch; the gates are listed; a real runtime (NEUTRON_TEST_RUNTIME) reads both dcomp kill switches.
Nothing here starts wine.

Run:  python3 tests/test_cef_composition.py   (NEUTRON_TEST_CLI=<cli>, NEUTRON_TEST_RUNTIME=<runtime dir> optional)
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
import stat
import tempfile
import unittest

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli():
    spec = importlib.util.spec_from_loader(
        "neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()


def _fake_runtime(root, fixed):
    """A runtime dir with bin/wine and a dcomp.dll that does (fixed) or does not carry the commit-rehome fix."""
    os.makedirs(os.path.join(root, "bin"))
    os.makedirs(os.path.join(root, "lib", "wine", "x86_64-windows"))
    wine = os.path.join(root, "bin", "wine")
    with open(wine, "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(wine, os.stat(wine).st_mode | stat.S_IXUSR)
    with open(os.path.join(root, "lib", "wine", "x86_64-windows", "dcomp.dll"), "wb") as f:
        f.write(b"MZ\0\0" + (b"NEUTRON_DCOMP_COMMIT_REHOME\0" if fixed else b"NEUTRON_DCOMP_DIRECT\0"))
    return wine


class CefComposition(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.prefix = os.path.join(self.tmp.name, "prefix")
        os.makedirs(os.path.join(self.prefix, "drive_c"))
        self._cands = N.NEUTRON_WINE_CANDIDATES
        N._cef_composition_cache.clear()

    def tearDown(self):
        N.NEUTRON_WINE_CANDIDATES = self._cands
        N._cef_composition_cache.clear()
        self.tmp.cleanup()

    def _env(self, app, fixed=True, **extra):
        N.NEUTRON_WINE_CANDIDATES = [_fake_runtime(os.path.join(self.tmp.name, "rt-%s-%d" % (app, fixed)), fixed)]
        profile = N.APP_PROFILES[app]
        env = dict(extra)
        conf = os.path.join(self.prefix, profile.get("dxvk_conf") or "neutron-apps-dxvk.conf")
        N._apply_app_env(env, app, profile, self.prefix, conf, protected=set(extra), gpus=[])
        return env, conf

    def test_on_with_a_fixed_runtime(self):
        for app in ("aftereffects", "premiere", "animate", "photoshop"):
            env, conf = self._env(app)
            self.assertEqual(env["DXVK_CONFIG_FILE"], conf, app)
            self.assertTrue(env.get("DXVK_CONFIG", "").endswith(N.CEF_DXVK_COMPOSITION_ON), app)

    def test_off_on_an_older_runtime(self):
        env, _ = self._env("aftereffects", fixed=False)
        self.assertNotIn("CEPHtmlEngine", env.get("DXVK_CONFIG", ""))

    def test_kill_switch(self):
        env, _ = self._env("premiere", NEUTRON_CEF_COMPOSITION="0")
        self.assertNotIn("CEPHtmlEngine", env.get("DXVK_CONFIG", ""))

    def test_section_overrides_only_cef(self):
        # DXVK_CONFIG's section line scopes the key to CEPHtmlEngine.exe: the host apps keep their own conf value.
        on = N.CEF_DXVK_COMPOSITION_ON.split(";")
        self.assertEqual(on[0], "[CEPHtmlEngine.exe]")
        self.assertEqual(on[1].replace(" ", ""), "dxgi.enableDummyCompositionSwapchain=True")

    def test_composes_with_programs_kill_switch(self):
        # a recorded program's profile (_program_launch_profile) with NEUTRON_PROGRAMS_COMPOSITION=0
        N.NEUTRON_WINE_CANDIDATES = [_fake_runtime(os.path.join(self.tmp.name, "rt-prog"), True)]
        profile = {"name": "Program", "exe": "C:\\p.exe", "dxvk_conf": N.PROGRAMS_DXVK_CONF,
                   "overrides": N.PROGRAMS_DLL_OVERRIDES, "env": {}, "nvapi": True}
        env = {"NEUTRON_PROGRAMS_COMPOSITION": "0"}
        N._apply_app_env(env, "program-x", profile, self.prefix, os.path.join(self.prefix, N.PROGRAMS_DXVK_CONF),
                         protected=set(env), gpus=[])
        parts = env["DXVK_CONFIG"].split(";")
        self.assertIn("[msedgewebview2.exe]", parts)
        self.assertEqual(";".join(parts[-2:]), N.CEF_DXVK_COMPOSITION_ON)

    def test_gates_listed_on_by_default(self):
        for name, var in (("cef-composition", "NEUTRON_CEF_COMPOSITION"),
                          ("dcomp-commit-rehome", "NEUTRON_DCOMP_COMMIT_REHOME"),
                          ("dcomp-uniform-frames", "NEUTRON_DCOMP_UNIFORM_FRAMES")):
            self.assertEqual(N.NEUTRON_GATES[name]["env"], var)
            self.assertTrue(N.NEUTRON_GATES[name]["default"])
            self.assertEqual(N.gate_env(name, False), (var, "0"))

    def test_runtime_reads_the_variables(self):
        rt = os.environ.get("NEUTRON_TEST_RUNTIME")
        if not rt:
            self.skipTest("NEUTRON_TEST_RUNTIME not set")
        for arch in ("x86_64-windows", "i386-windows"):
            with open(os.path.join(rt, "lib", "wine", arch, "dcomp.dll"), "rb") as f:
                data = f.read()
            for var in (b"NEUTRON_DCOMP_COMMIT_REHOME", b"NEUTRON_DCOMP_UNIFORM_FRAMES"):
                self.assertIn(var, data, arch)


if __name__ == "__main__":
    unittest.main(verbosity=2)
