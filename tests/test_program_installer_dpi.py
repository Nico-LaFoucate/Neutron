#!/usr/bin/env python3
"""A program's installer, and the program it starts at its end, run at the dpi and with the settings of a launch
(2026-12-04, beta.45).

Lab p2fna (12-03): right after `programs install` the prefix was still at Wine's 96 dpi, so Native Access, started by
its installer's last page, drew its title bar at 96 dpi on a 175% screen; started with `programs launch` (LogPixels
168) it was right. Only `neutron launch` wrote LogPixels, and a prefix no launch had run in yet never had it. Now
_run_installer runs the launch's dpi step (apply_launch_dpi) before the installer starts, on Wayland as a launch does,
and a program's installer also gets the process settings every launch adds (_apply_launch_process_env), which the
program it starts inherits. Kill switch NEUTRON_INSTALLER_AS_LAUNCH=0. Nothing here starts wine (the lab covers that).

Run:  python3 tests/test_program_installer_dpi.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import io
import os
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_programs as tp          # noqa: E402


class InstallerDpi(unittest.TestCase):
    setUp = tp.Programs.setUp

    def run_installer(self, kind="program", mode="wayland", env=None, args=None):
        """_run_installer with wine replaced; returns [(what, detail)] in the order they happened, and the env."""
        events, seen = [], {}

        def reg_set(wine, prefix, key, name, vtype, data):
            events.append(("reg", (key, name, data)))

        def run(cmd, **kw):
            events.append(("run", cmd))
            seen.update(kw)
            return mock.Mock(returncode=0)
        with mock.patch.dict(os.environ, env or {}), \
             mock.patch.object(self.cli, "session_display", return_value=mode), \
             mock.patch.object(self.cli, "apply_session_display"), \
             mock.patch.object(self.cli, "resolve_launch_scale", return_value=(1.75, "kde")) as scale, \
             mock.patch.object(self.cli, "reg_set", side_effect=reg_set), \
             mock.patch.object(self.cli, "NEUTRON_LOGS_DIR", os.path.join(self.home, "logs")), \
             mock.patch.object(self.cli, "_prefix_procs", return_value=[]), \
             mock.patch.object(self.cli, "_wait_installer_stages", return_value=True), \
             mock.patch.object(self.cli, "drm_gpus", return_value=[]), \
             mock.patch.object(self.cli.subprocess, "run", side_effect=run):
            self.cli._run_installer(args or mock.Mock(json=True, scale=None), self.prefix, self.installer,
                                    "/rt/bin/wine", kind=kind)
        self.scale_args = [c.args for c in scale.call_args_list]
        return events, seen.get("env", {})

    def test_the_dpi_is_set_before_the_installer_starts(self):
        events, _env = self.run_installer()
        dpi = ("reg", (r"HKCU\Control Panel\Desktop", "LogPixels", "168"))
        self.assertIn(dpi, events)
        self.assertEqual(events[-1][0], "run")                      # the installer comes last
        self.assertLess(events.index(dpi), len(events) - 1)

    def test_plugin_installers_too(self):
        events, env = self.run_installer(kind="plugin", args=mock.Mock(spec=["json"], json=True))
        self.assertIn(("reg", (r"HKCU\Control Panel\Desktop", "LogPixels", "168")), events)
        self.assertEqual(self.scale_args, [(None,)])                # `plugins install` has no --scale
        self.assertNotIn("NODE_OPTIONS", env)                       # its environment is unchanged

    def test_scale_flag_is_passed_on(self):
        self.run_installer(args=mock.Mock(json=True, scale=2.0))
        self.assertEqual(self.scale_args, [(2.0,)])

    def test_a_programs_installer_gets_the_launch_process_settings(self):
        _events, env = self.run_installer()
        self.assertIn("--dns-result-order=ipv4first", env.get("NODE_OPTIONS", ""))
        self.assertIn("incompatible-pointer-types", env.get("AMD_OCL_BUILD_OPTIONS_APPEND", ""))

    def test_x11_writes_no_dpi_as_a_launch_does_not(self):
        events, _env = self.run_installer(mode="x11")
        self.assertFalse([e for e in events if e[0] == "reg"])

    def test_kill_switch(self):
        events, env = self.run_installer(env={"NEUTRON_INSTALLER_AS_LAUNCH": "0"})
        self.assertFalse([e for e in events if e[0] == "reg"])
        self.assertNotIn("dns-result-order", env.get("NODE_OPTIONS", ""))

    def test_programs_install_takes_scale(self):
        got = {}

        def fake(args, prefix, path, wine, kind="plugin"):
            got["scale"] = args.scale
            return {"ok": True, "exit_code": 0, "log": "/x.log"}
        out = io.StringIO()
        with mock.patch.object(self.cli, "resolve_wine", return_value=("/rt/neutron-wine-11.10-240/bin/wine", True)), \
             mock.patch.object(self.cli, "stamp_mismatch", return_value=None), \
             mock.patch.object(self.cli, "_run_installer", side_effect=fake), \
             mock.patch.object(self.cli, "_prefix_procs", return_value=[]), \
             mock.patch.object(self.cli, "refresh_desktop_caches", return_value={}), \
             redirect_stdout(out):
            self.cli.main(["--json", "programs", "install", "--scale", "1.75", "--prefix", self.prefix,
                           self.installer])
        self.assertEqual(got["scale"], 1.75)

    def test_launch_uses_the_same_dpi_step(self):
        import inspect
        self.assertIn("apply_launch_dpi(wine, prefix", inspect.getsource(self.cli.cmd_launch))
        self.assertNotIn('"LogPixels"', inspect.getsource(self.cli.cmd_launch))


if __name__ == "__main__":
    unittest.main()
