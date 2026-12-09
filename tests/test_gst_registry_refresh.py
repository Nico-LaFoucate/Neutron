#!/usr/bin/env python3
"""Tests for the GStreamer plugin-list refresh before a launch (GitHub Neutron#67, 2026-12-09).

The reporter: "After running `neutron update` and then launching Lightroom, none of the What's New videos loaded. I
re-provisioned the prefix, relaunched Lightroom, and now all of the videos work." Lab i67b: the What's New videos never
load in a session whose first GStreamer use rebuilds the host's plugin list (~/.cache/gstreamer-1.0/registry.x86_64.bin
missing or out of date): the rebuild runs inside the Wine process and loads every host plugin into Lightroom.exe. The
next launch finds the list current and plays. `neutron launch` now brings the list up to date in a helper process with
the app's environment before the app starts (gst_registry_refresh).

The invariants tested here:
  * the helper runs with the app's environment (minus LD_PRELOAD) and reports whether it wrote the list;
  * every failure (no GStreamer, init failed, a hang, a missing interpreter) is a status, never an exception;
  * NEUTRON_GST_REGISTRY_REFRESH=0 turns it off without starting anything;
  * the list GStreamer reads is found the way GStreamer finds it (GST_REGISTRY_1_0, GST_REGISTRY, XDG_CACHE_HOME, HOME);
  * cmd_launch calls it after the app's environment is final and before wine starts.
Nothing here starts wine or loads GStreamer: a fake interpreter stands in for the helper.

Run:  python3 tests/test_gst_registry_refresh.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import inspect
import json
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

# Stands in for `python3 -I -c <code>`: does what FAKE_MODE says, and records its environment in FAKE_ENV_OUT.
FAKE = """#!/bin/sh
[ -n "$FAKE_ENV_OUT" ] && env > "$FAKE_ENV_OUT"
case "$FAKE_MODE" in
  write) mkdir -p "$(dirname "$FAKE_REG")"; echo new > "$FAKE_REG"; exit 0;;
  keep) exit 0;;
  nogst) exit 3;;
  initfail) exit 4;;
  hang) sleep 30;;
  crash) kill -SEGV $$;;
esac
"""


class GstRegistryRefresh(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.fake = os.path.join(self.d, "python3")
        with open(self.fake, "w") as f:
            f.write(FAKE)
        os.chmod(self.fake, 0o755)
        self.reg = os.path.join(self.d, "cache", "gstreamer-1.0", "registry.x86_64.bin")
        self.env = {"HOME": self.d, "XDG_CACHE_HOME": os.path.join(self.d, "cache"), "PATH": "/usr/bin:/bin",
                    "FAKE_REG": self.reg}

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def run_mode(self, mode, **kw):
        return N.gst_registry_refresh(dict(self.env, FAKE_MODE=mode), python=self.fake, **kw)

    def test_rebuilt_when_the_helper_writes_the_list(self):
        r = self.run_mode("write")
        self.assertEqual((r["status"], r["rebuilt"]), ("ok", True))
        self.assertTrue(os.path.isfile(self.reg))

    def test_current_list_is_not_rebuilt(self):
        os.makedirs(os.path.dirname(self.reg))
        with open(self.reg, "w") as f:
            f.write("old")
        r = self.run_mode("keep")
        self.assertEqual((r["status"], r["rebuilt"]), ("ok", False))

    def test_failures_are_statuses(self):
        self.assertEqual(self.run_mode("nogst")["status"], "no gstreamer")
        self.assertEqual(self.run_mode("initfail")["status"], "init failed")
        self.assertEqual(self.run_mode("crash")["status"], "failed")
        self.assertEqual(self.run_mode("hang", timeout=1)["status"], "timeout")
        r = N.gst_registry_refresh(self.env, python=os.path.join(self.d, "no-such-python"))
        self.assertEqual((r["status"], r["rebuilt"]), ("failed", False))

    def test_kill_switch_starts_nothing(self):
        out = os.path.join(self.d, "env.txt")
        r = N.gst_registry_refresh(dict(self.env, FAKE_MODE="write", FAKE_ENV_OUT=out,
                                        NEUTRON_GST_REGISTRY_REFRESH="0"), python=self.fake)
        self.assertEqual(r["status"], "off")
        self.assertFalse(os.path.exists(out))
        self.assertFalse(os.path.exists(self.reg))

    def test_helper_gets_the_apps_environment_without_ld_preload(self):
        out = os.path.join(self.d, "env.txt")
        N.gst_registry_refresh(dict(self.env, FAKE_MODE="keep", FAKE_ENV_OUT=out, LD_PRELOAD="/x/shim.so",
                                    GST_PLUGIN_PATH="/opt/gst", LD_LIBRARY_PATH="/rt/lib"), python=self.fake)
        with open(out) as f:
            got = dict(line.rstrip("\n").split("=", 1) for line in f if "=" in line)
        self.assertNotIn("LD_PRELOAD", got)
        self.assertEqual(got.get("GST_PLUGIN_PATH"), "/opt/gst")
        self.assertEqual(got.get("LD_LIBRARY_PATH"), "/rt/lib")
        self.assertEqual(got.get("XDG_CACHE_HOME"), self.env["XDG_CACHE_HOME"])

    def test_registry_file_is_found_as_gstreamer_finds_it(self):
        self.assertEqual(N._gst_registry_file({"GST_REGISTRY_1_0": "/a", "GST_REGISTRY": "/b"}), "/a")
        self.assertEqual(N._gst_registry_file({"GST_REGISTRY": "/b", "XDG_CACHE_HOME": "/c"}), "/b")
        self.assertEqual(N._gst_registry_file({"XDG_CACHE_HOME": "/c", "HOME": "/h"}),
                         "/c/gstreamer-1.0/registry.x86_64.bin")
        self.assertEqual(N._gst_registry_file({"HOME": "/h"}), "/h/.cache/gstreamer-1.0/registry.x86_64.bin")

    def test_helper_code_only_initializes_gstreamer(self):
        code = N._GST_REFRESH_CODE
        compile(code, "<gst-refresh>", "exec")
        self.assertIn("libgstreamer-1.0.so.0", code)
        self.assertIn("gst_init_check", code)


class LaunchOrder(unittest.TestCase):
    def test_launch_refreshes_after_the_env_is_final_and_before_wine_starts(self):
        src = inspect.getsource(N.cmd_launch)
        i_refresh = src.find("gst_registry_refresh(env)")
        self.assertGreater(i_refresh, 0)
        self.assertLess(i_refresh, src.find("subprocess.Popen("))
        # after the last place the launch adds to env before the spawn: the log header is written after env is final
        self.assertGreater(i_refresh, src.find("_apply_app_env(env"))


if __name__ == "__main__":
    unittest.main()
