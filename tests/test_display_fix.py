#!/usr/bin/env python3
"""Tests for the display fix on the way into `neutron launch` (bin/neutron: _display_fix_before_launch).

Until 2026-10-09 only Collider applied DS.DisableDirectXDisplay before a launch, so anyone who
launched from the app menu, the dock, a file association or a terminal never got it. `launch` now
applies it the same way: best-effort, never on a running app, never blocking the launch, and never
writing to stdout (which carries `launch --json` for Collider).

Each test starts from a prefix where the fix is NOT applied (the known-bad state) and checks the
files afterwards. The prefixes are synthetic; nothing here starts wine.

Run:  python3 tests/test_display_fix.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import contextlib
import importlib.machinery
import importlib.util
import io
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

USER = "tester"
# Adobe's own line endings are CR CR LF.
PREMIERE_PREFS = ("BE.Prefs.Version\t1\t1\r\r\n"
                  "DS.DisableDirectXDisplay\tfalse\tfalse\r\r\n"
                  "MZ.Some.Other.Key\t42\t0\r\r\n")
FIX_LINE = "DS.DisableDirectXDisplay\ttrue\tfalse\r\n"


def _settings(text):
    """The key/current/default rows of a Debug Database, ignoring line endings and blank lines."""
    return [ln.split("\t") for ln in text.replace("\r", "\n").split("\n") if ln.strip()]


class DisplayFixBeforeLaunch(unittest.TestCase):
    def setUp(self):
        self.prefix = tempfile.mkdtemp(prefix="neutron-dfix-")
        drive = os.path.join(self.prefix, "drive_c")
        adobe = os.path.join(drive, "Program Files", "Adobe")
        roaming = os.path.join(drive, "users", USER, "AppData", "Roaming", "Adobe")
        # Premiere: installed and run before, its prefs carry the fix switched OFF.
        os.makedirs(os.path.join(adobe, "Adobe Premiere Pro 2025"))
        os.makedirs(os.path.join(roaming, "Premiere Pro", "25.0"))
        self.prem = os.path.join(roaming, "Premiere Pro", "25.0", "Debug Database.txt")
        with open(self.prem, "w", newline="") as f:
            f.write(PREMIERE_PREFS)
        # After Effects: installed, never run, so it has no prefs file yet.
        os.makedirs(os.path.join(adobe, "Adobe After Effects 2025"))
        self.ae = os.path.join(roaming, "After Effects", "25.0", "Debug Database.txt")
        # Media Encoder: not installed.
        self._running = N._running_app_ids
        self._user = os.environ.get("USER")
        os.environ["USER"] = USER

    def tearDown(self):
        N._running_app_ids = self._running
        if self._user is None:
            os.environ.pop("USER", None)
        else:
            os.environ["USER"] = self._user
        shutil.rmtree(self.prefix, ignore_errors=True)

    def _run(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            N._display_fix_before_launch(self.prefix)
        return out.getvalue(), err.getvalue()

    def _read(self, path):
        with open(path, newline="") as f:
            return f.read()

    def test_applies_to_every_installed_dva_app(self):
        N._running_app_ids = lambda prefix: []
        out, err = self._run()
        self.assertEqual(out, "", "nothing may reach stdout: it carries `launch --json`")
        # Every setting survives and the fix is on exactly once. (The existing writer leaves an
        # empty line after the line it rewrites in a CR CR LF file; Adobe rewrites the whole file
        # in its own style on exit, and that writer is long proven, so blank lines are ignored.)
        self.assertEqual(_settings(self._read(self.prem)), [
            ["BE.Prefs.Version", "1", "1"],
            ["DS.DisableDirectXDisplay", "true", "false"],
            ["MZ.Some.Other.Key", "42", "0"]])
        self.assertEqual(self._read(self.ae), FIX_LINE)
        self.assertIn("display fix changed", err)
        self.assertIn("display fix created", err)

    def test_idempotent(self):
        N._running_app_ids = lambda prefix: []
        self._run()
        before = (self._read(self.prem), self._read(self.ae))
        out, err = self._run()
        self.assertEqual((self._read(self.prem), self._read(self.ae)), before)
        self.assertEqual((out, err), ("", ""))

    def test_running_app_is_left_alone(self):
        N._running_app_ids = lambda prefix: ["premiere"]
        self._run()
        self.assertEqual(self._read(self.prem), PREMIERE_PREFS)   # untouched while it runs
        self.assertEqual(self._read(self.ae), FIX_LINE)           # the others still get it

    def test_never_raises(self):
        def boom(prefix):
            raise RuntimeError("simulated failure")
        N._running_app_ids = boom
        out, err = self._run()                                    # must not raise
        self.assertEqual(out, "")
        self.assertIn("display fix skipped", err)
        self.assertEqual(self._read(self.prem), PREMIERE_PREFS)

    def test_launch_calls_it(self):
        src = open(_CLI).read()
        launch = src[src.index("def cmd_launch(args):"):]
        launch = launch[:launch.index("\ndef ")]
        self.assertIn("_display_fix_before_launch(prefix)", launch)
        self.assertLess(launch.index("_display_fix_before_launch(prefix)"),
                        launch.index("subprocess.Popen("), "the fix must run before the app starts")


class _DirectXDisplayPrefix(unittest.TestCase):
    """A prefix with a user profile and a DXVK dxgi.dll, for the apps that keep Adobe's DirectX display."""

    def setUp(self):
        self.prefix = tempfile.mkdtemp(prefix="neutron-dfix26-")
        drive = os.path.join(self.prefix, "drive_c")
        self.adobe = os.path.join(drive, "Program Files", "Adobe")
        self.roaming = os.path.join(drive, "users", USER, "AppData", "Roaming", "Adobe")
        os.makedirs(self.roaming)   # a real user profile; without it no user is found and nothing runs
        self.sys32 = os.path.join(drive, "windows", "system32")
        os.makedirs(self.sys32)
        self._dxgi(fixed=True)      # runtime 11.10-121+ provisioned this prefix
        self._running = N._running_app_ids
        N._running_app_ids = lambda prefix: []
        self._host_gpus = N.drm_gpus
        N.drm_gpus = lambda *a, **k: [("0x10de", "nvidia")]    # CUDA; never the machine the tests run on
        self._user = os.environ.get("USER")
        os.environ["USER"] = USER

    def tearDown(self):
        N.drm_gpus = self._host_gpus
        N._running_app_ids = self._running
        if self._user is None:
            os.environ.pop("USER", None)
        else:
            os.environ["USER"] = self._user
        shutil.rmtree(self.prefix, ignore_errors=True)

    def _dxgi(self, fixed):
        """The prefix's DXVK dxgi.dll: 11.10-121+ has no BackgroundColor strings; older ones have the stubs'."""
        with open(os.path.join(self.sys32, "dxgi.dll"), "wb") as f:
            f.write(b"MZ...DxgiSwapChain::Present..." if fixed else
                    b"MZ...DxgiSwapChain::GetBackgroundColor: Not implemented...")

    def _run(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            N._display_fix_before_launch(self.prefix)
        return out.getvalue(), err.getvalue()

    def _read(self, path):
        with open(path, newline="") as f:
            return f.read()


class PremiereDirectXDisplay(_DirectXDisplayPrefix):
    """Neutron#21 (2026-10-14): Premiere 2026+ draws its Transform/Crop handles with a GPU overlay renderer
    that Adobe's OpenGL display drops, so Premiere 2026+ keeps Adobe's default DirectX display (`false`) --
    including undoing the `true` older CLIs wrote -- and launches with blit-to-window off. Premiere 2025
    keeps `true`. Each test starts from the state an older CLI left behind (the known-bad state)."""

    def _premiere(self, year, prefs=None):
        os.makedirs(os.path.join(self.adobe, "Adobe Premiere Pro %d" % year), exist_ok=True)
        with open(os.path.join(self.adobe, "Adobe Premiere Pro %d" % year, "Adobe Premiere Pro.exe"), "w"):
            pass
        if prefs is None:
            return None
        d = os.path.join(self.roaming, "Premiere Pro", "%d.0" % (year - 2000))
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "Debug Database.txt")
        with open(path, "w", newline="") as f:
            f.write(prefs)
        return path

    def test_2026_reverts_old_fix_and_2025_keeps_it(self):
        old_cli = PREMIERE_PREFS.replace("DisableDirectXDisplay\tfalse", "DisableDirectXDisplay\ttrue")
        p25 = self._premiere(2025, PREMIERE_PREFS)    # fix off: must become true
        p26 = self._premiere(2026, old_cli)           # an older CLI forced true: must go back to false
        out, err = self._run()
        self.assertEqual(out, "")
        self.assertEqual(_settings(self._read(p25))[1], ["DS.DisableDirectXDisplay", "true", "false"])
        self.assertEqual(_settings(self._read(p26)), [
            ["BE.Prefs.Version", "1", "1"],
            ["DS.DisableDirectXDisplay", "false", "false"],
            ["MZ.Some.Other.Key", "42", "0"]])
        before = (self._read(p25), self._read(p26))
        self.assertEqual(self._run(), ("", ""))       # idempotent
        self.assertEqual((self._read(p25), self._read(p26)), before)

    def test_2026_without_the_key_is_left_alone(self):
        prefs = "BE.Prefs.Version\t1\t1\r\r\n"
        p26 = self._premiere(2026, prefs)
        self.assertEqual(self._run(), ("", ""))
        self.assertEqual(self._read(p26), prefs)      # absent key = Adobe's default = what we want

    def test_never_run_2026_gets_no_file(self):
        self._premiere(2026)
        self.assertEqual(self._run(), ("", ""))
        self.assertFalse(os.path.exists(os.path.join(self.roaming, "Premiere Pro")))

    def test_status_reports_2026_default_as_applied(self):
        p26 = self._premiere(2026, PREMIERE_PREFS)
        self.assertTrue(N._display_fix_matches(self._read(p26), N._display_fix_wanted("premiere", p26, self.prefix)))
        p25 = os.path.join(self.roaming, "Premiere Pro", "25.0", "Debug Database.txt")
        self.assertFalse(N._display_fix_matches(PREMIERE_PREFS, N._display_fix_wanted("premiere", p25, self.prefix)))

    def test_display_fix_needed_only_where_there_is_one(self):
        """Collider's "Display fix pending" pill on every Premiere 2026 card: 2026 runs on Adobe's default display, so
        there is no fix, run or never run. 2025, and 2026 on a pinned pre-121 runtime, still need it."""
        self._premiere(2026)                          # never run: no Debug Database
        self.assertFalse(N._premiere_display_fix_needed(self.prefix, USER))
        p26 = self._premiere(2026, PREMIERE_PREFS)    # has run
        self.assertFalse(N._premiere_display_fix_needed(self.prefix, USER, p26))
        self._dxgi(fixed=False)                       # pre-121 dxgi: 2026 stays on the OpenGL display + the fix
        self.assertTrue(N._premiere_display_fix_needed(self.prefix, USER, p26))
        self._dxgi(fixed=True)
        shutil.rmtree(os.path.join(self.roaming, "Premiere Pro"))
        shutil.rmtree(os.path.join(self.adobe, "Adobe Premiere Pro 2026"))
        self._premiere(2025)
        self.assertTrue(N._premiere_display_fix_needed(self.prefix, USER))

    def test_launch_env_blit_to_window_off_for_2026_only(self):
        prof = N.APP_PROFILES["premiere"]
        for year, want in ((2025, None), (2026, "1")):
            exe = os.path.join(self.adobe, "Adobe Premiere Pro %d" % year, "Adobe Premiere Pro.exe")
            env = {}
            N._apply_app_env(env, "premiere", prof, self.prefix, os.path.join(os.path.dirname(exe), "dxvk.conf"),
                             exe=exe)
            self.assertEqual(env.get("NEUTRON_DISABLE_BTW"), want, year)
        self._premiere(2026)
        env = {"NEUTRON_DISABLE_BTW": "0"}           # a caller's A/B still wins
        N._apply_app_env(env, "premiere", prof, self.prefix, "x", protected={"NEUTRON_DISABLE_BTW"},
                         exe=os.path.join(self.adobe, "Adobe Premiere Pro 2026", "Adobe Premiere Pro.exe"))
        self.assertEqual(env["NEUTRON_DISABLE_BTW"], "0")

    def test_older_runtime_keeps_2026_on_the_opengl_display(self):
        """A launcher pinned to a runtime before 11.10-121: its dxgi still fails SetBackgroundColor, so the
        DirectX display would be black. Premiere 2026 must stay exactly as before: true + blit-to-window on."""
        self._dxgi(fixed=False)
        p26 = self._premiere(2026, PREMIERE_PREFS)
        self._run()
        self.assertEqual(_settings(self._read(p26))[1], ["DS.DisableDirectXDisplay", "true", "false"])
        exe = os.path.join(self.adobe, "Adobe Premiere Pro 2026", "Adobe Premiere Pro.exe")
        env = {}
        N._apply_app_env(env, "premiere", N.APP_PROFILES["premiere"], self.prefix,
                         os.path.join(os.path.dirname(exe), "dxvk.conf"), exe=exe)
        self.assertNotIn("NEUTRON_DISABLE_BTW", env)

    def _launch_btw(self, year):
        exe = os.path.join(self.adobe, "Adobe Premiere Pro %d" % year, "Adobe Premiere Pro.exe")
        env = {}
        N._apply_app_env(env, "premiere", N.APP_PROFILES["premiere"], self.prefix,
                         os.path.join(os.path.dirname(exe), "dxvk.conf"), exe=exe)
        return env.get("NEUTRON_DISABLE_BTW")

    def test_without_cuda_every_premiere_gets_the_directx_display(self):
        """Neutron#83 (2026-12-24): Intel graphics, both monitors black with the `true` an older CLI wrote. Premiere 2020
        keeps its prefs in 14.0. The value and blit-to-window must switch together, on every non-CUDA machine."""
        old_cli = PREMIERE_PREFS.replace("DisableDirectXDisplay\tfalse", "DisableDirectXDisplay\ttrue")
        for gpus in ([("0x8086", "i915")], [("0x1002", "amdgpu")], [("0x10de", "nouveau")], []):
            N.drm_gpus = lambda *a, gpus=gpus, **k: gpus
            p25 = self._premiere(2025, old_cli)
            self._premiere(2020)
            d20 = os.path.join(self.roaming, "Premiere Pro", "14.0")
            os.makedirs(d20, exist_ok=True)
            p20 = os.path.join(d20, "Debug Database.txt")
            with open(p20, "w", newline="") as f:
                f.write(old_cli)
            self._run()
            for p in (p25, p20):
                self.assertEqual(_settings(self._read(p))[1], ["DS.DisableDirectXDisplay", "false", "false"], gpus)
            self.assertEqual([self._launch_btw(y) for y in (2020, 2025, 2026)], ["1", "1", "1"], gpus)

    def test_nvidia_beside_another_gpu_keeps_2025_on_the_opengl_display(self):
        N.drm_gpus = lambda *a, **k: [("0x8086", "i915"), ("0x10de", "nvidia")]
        p25 = self._premiere(2025, PREMIERE_PREFS)
        self._run()
        self.assertEqual(_settings(self._read(p25))[1], ["DS.DisableDirectXDisplay", "true", "false"])
        self.assertIsNone(self._launch_btw(2025))

    def test_without_cuda_an_older_runtime_keeps_the_opengl_display(self):
        N.drm_gpus = lambda *a, **k: [("0x8086", "i915")]
        self._dxgi(fixed=False)
        p25 = self._premiere(2025, PREMIERE_PREFS)
        self._run()
        self.assertEqual(_settings(self._read(p25))[1], ["DS.DisableDirectXDisplay", "true", "false"])
        self.assertIsNone(self._launch_btw(2025))


AE_PREFS = ("AEDebugDatabaseVersion\t2\t0\r\r\n"
            "DS.DisableDirectXDisplay\ttrue\tfalse\r\r\n"
            "GF.OpenCL.UseKernelCache\ttrue\ttrue\r\r\n")


class AfterEffects2026DirectXDisplay(_DirectXDisplayPrefix):
    """Neutron#45 (2026-11-05): After Effects 2026 on an AMD card (OpenCL, no CUDA) showed an entirely black viewer
    on every launch after the first, because each launch wrote `true` (Adobe's OpenGL display) into the Debug
    Database it had saved. After Effects 2026+ without CUDA keeps Adobe's default (`false`) on runtime 11.10-121+,
    undoing an older CLI's `true`; with a GPU on NVIDIA's own driver, and on After Effects 2025, it keeps `true`;
    a never-run After Effects 2026 gets no one-line file."""

    def setUp(self):
        super().setUp()
        self._gpus = N.drm_gpus
        N.drm_gpus = lambda *a, **k: [("0x1002", "amdgpu")]    # the reporter's machine: AMD, no CUDA

    def tearDown(self):
        N.drm_gpus = self._gpus
        super().tearDown()

    def _ae(self, year, prefs=None, version=None):
        os.makedirs(os.path.join(self.adobe, "Adobe After Effects %d" % year, "Support Files"), exist_ok=True)
        with open(os.path.join(self.adobe, "Adobe After Effects %d" % year, "Support Files", "AfterFX.exe"), "w"):
            pass
        if prefs is None:
            return None
        d = os.path.join(self.roaming, "After Effects", version or "%d.0" % (year - 2000))
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "Debug Database.txt")
        with open(path, "w", newline="") as f:
            f.write(prefs)
        return path

    def test_ae_2026_goes_back_to_adobes_default(self):
        ae = self._ae(2026, AE_PREFS)                 # what every launch since the first left behind
        out, err = self._run()
        self.assertEqual(out, "")
        self.assertEqual(_settings(self._read(ae)), [
            ["AEDebugDatabaseVersion", "2", "0"],
            ["DS.DisableDirectXDisplay", "false", "false"],
            ["GF.OpenCL.UseKernelCache", "true", "true"]])
        before = self._read(ae)
        self.assertEqual(self._run(), ("", ""))       # idempotent
        self.assertEqual(self._read(ae), before)

    def test_ae_2026_stub_dir_does_not_win(self):
        """After Effects 2026 keeps its real database at 26.0 next to a 3-line stub at 26.x: the real one is set."""
        ae = self._ae(2026, AE_PREFS)
        stub = self._ae(2026, "DS.DisableDirectXDisplay\ttrue\tfalse\r\n", version="26.5")
        self._run()
        self.assertEqual(_settings(self._read(ae))[1], ["DS.DisableDirectXDisplay", "false", "false"])
        self.assertEqual(self._read(stub), "DS.DisableDirectXDisplay\ttrue\tfalse\r\n")   # never read by AE

    def test_ae_2025_keeps_the_opengl_display(self):
        ae = self._ae(2025, AE_PREFS.replace("DisableDirectXDisplay\ttrue", "DisableDirectXDisplay\tfalse"))
        self._run()
        self.assertEqual(_settings(self._read(ae))[1], ["DS.DisableDirectXDisplay", "true", "false"])

    def test_never_run_ae_2026_gets_no_file(self):
        self._ae(2026)
        self.assertEqual(self._run(), ("", ""))
        self.assertFalse(os.path.exists(os.path.join(self.roaming, "After Effects")))

    def test_nvidia_keeps_ae_2026_on_the_opengl_display(self):
        """A GPU on NVIDIA's own driver, alone or next to an Intel/AMD iGPU (a hybrid laptop): CUDA renders and the
        OpenGL display shows it, so nothing changes until the DirectX display is tested on CUDA."""
        for gpus in ([("0x10de", "nvidia")], [("0x8086", "i915"), ("0x10de", "nvidia")]):
            N.drm_gpus = lambda *a, gpus=gpus, **k: gpus
            ae = self._ae(2026, AE_PREFS.replace("DisableDirectXDisplay\ttrue", "DisableDirectXDisplay\tfalse"))
            self._run()
            self.assertEqual(_settings(self._read(ae))[1], ["DS.DisableDirectXDisplay", "true", "false"], gpus)
        N.drm_gpus = lambda *a, **k: [("0x10de", "nouveau")]   # nouveau: no CUDA, the OpenCL path
        self._run()
        self.assertEqual(_settings(self._read(ae))[1], ["DS.DisableDirectXDisplay", "false", "false"])

    def test_older_runtime_keeps_ae_2026_on_the_opengl_display(self):
        self._dxgi(fixed=False)
        ae = self._ae(2026, AE_PREFS.replace("DisableDirectXDisplay\ttrue", "DisableDirectXDisplay\tfalse"))
        self._run()
        self.assertEqual(_settings(self._read(ae))[1], ["DS.DisableDirectXDisplay", "true", "false"])


if __name__ == "__main__":
    unittest.main()
