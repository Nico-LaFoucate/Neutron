#!/usr/bin/env python3
"""A launch without NEUTRON_WINE_VERSION uses the runtime the prefix's menu entries use (2026-12-23).

Collider's Launch button and `neutron launch` in a terminal took the newest installed runtime. A prefix kept on another
one (moved back to Latest with a pre-release still installed) was refused, "Run `neutron update`" changed nothing, and
the other command named moved the prefix onto the pre-release. With equal stamps the app ran on the wrong runtime.

Runtimes and prefix are folders with the files the CLI reads; no wine runs.
Run:  python3 tests/test_launch_prefix_runtime.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import argparse
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

_CLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
STAMPS = {"11.10-255": 1700000255, "11.10-256": 1700000256, "11.10-257": 1700000257}


class Stop(Exception):
    """Raised by the first step after the runtime is chosen."""


class LaunchRuntime(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="neutron-launch-rt-")
        self.addCleanup(shutil.rmtree, self.home, True)
        env = mock.patch.dict(os.environ, {
            "HOME": self.home, "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
            "XDG_CONFIG_HOME": os.path.join(self.home, ".config"), "XDG_CACHE_HOME": os.path.join(self.home, ".cache")})
        env.start()
        self.addCleanup(env.stop)
        for v in ("NEUTRON_WINE", "NEUTRON_WINE_VERSION"):
            os.environ.pop(v, None)
        self.runtimes = os.path.join(self.home, ".local", "share", "neutron", "runtimes")
        for v, stamp in STAMPS.items():
            self.runtime(v, stamp)
        self.prefix = os.path.join(self.home, "Adobe 2026")

    def runtime(self, version, stamp):
        root = os.path.join(self.runtimes, "neutron-wine-" + version)
        for rel in ("bin/wine", "bin/wineserver", "share/wine/wine.inf"):
            os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
            with open(os.path.join(root, rel), "w") as f:
                f.write("#!/bin/sh\nexit 0\n")
            os.chmod(os.path.join(root, rel), 0o755)
        os.utime(os.path.join(root, "share", "wine", "wine.inf"), (stamp, stamp))

    def load(self):
        spec = importlib.util.spec_from_loader("neutron_cli_rt", importlib.machinery.SourceFileLoader("neutron_cli_rt", _CLI))
        self.cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.cli)
        return self.cli

    def set_up_prefix(self, stamp, pins=()):
        cli = self.cli
        exe = os.path.join(self.prefix, cli.APP_PROFILES["premiere"]["exe"])
        os.makedirs(os.path.dirname(exe), exist_ok=True)
        open(exe, "wb").close()
        if stamp is not None:
            with open(os.path.join(self.prefix, ".update-timestamp"), "w") as f:
                f.write("%d\r\n" % stamp)
        os.makedirs(cli.APPS_DIR, exist_ok=True)
        for i, pin in enumerate(pins):
            with open(os.path.join(cli.APPS_DIR, "neutron-app%d.desktop" % i), "w") as f:
                f.write("[Desktop Entry]\nType=Application\nName=x\nExec=env %s neutron launch premiere --prefix %s\n"
                        % (cli.desktop_exec_arg("NEUTRON_WINE_VERSION=" + pin), cli.desktop_exec_arg(self.prefix)))

    def launch(self, *extra):
        """What cmd_launch runs with: the runtime version, or its refusal (the JSON it prints)."""
        cli, out = self.cli, io.StringIO()
        args = cli.build_parser().parse_args(["--json", "launch", "premiere", "--prefix", self.prefix, *extra])
        with mock.patch.object(cli, "_resolve_app_dxvk_conf", side_effect=Stop), mock.patch.object(cli, "log"), \
                contextlib.redirect_stdout(out):
            try:
                args.func(args)
            except Stop:
                wine, _ = cli.resolve_wine()       # what the rest of the launch asks for
                return wine.split("neutron-wine-")[1].split("/")[0]
            except SystemExit:
                return json.loads(out.getvalue())
        self.fail("cmd_launch neither went on nor refused")

    def test_the_menu_entrys_runtime_is_used(self):
        self.load()
        self.set_up_prefix(STAMPS["11.10-256"], ["11.10-256"])
        self.assertEqual(self.launch(), "11.10-256")
        self.assertEqual(os.environ.get("NEUTRON_WINE_VERSION"), "11.10-256")   # as the menu entry sets it for the app

    def test_with_equal_stamps_too(self):
        self.runtime("11.10-256.1", STAMPS["11.10-256"])
        shutil.rmtree(os.path.join(self.runtimes, "neutron-wine-11.10-257"))
        self.load()
        self.set_up_prefix(STAMPS["11.10-256"], ["11.10-256"])
        self.assertEqual(self.launch(), "11.10-256")

    def test_a_runtime_asked_for_wins(self):
        os.environ["NEUTRON_WINE_VERSION"] = "11.10-257"
        self.load()
        self.set_up_prefix(STAMPS["11.10-257"], ["11.10-256"])
        self.assertEqual(self.launch(), "11.10-257")

    def test_a_pin_that_is_gone_or_would_restamp_is_not_used(self):
        self.load()
        self.set_up_prefix(STAMPS["11.10-257"], ["11.10-256", "11.10-200"])
        self.assertEqual(self.launch(), "11.10-257")

    def test_the_newest_of_two_usable_pins(self):
        self.runtime("11.10-256.1", STAMPS["11.10-256"])
        self.load()
        self.set_up_prefix(STAMPS["11.10-256"], ["11.10-256.1", "11.10-256"])
        self.assertEqual(self.launch(), "11.10-256.1")

    def test_without_menu_entries_the_refusal_names_commands_that_work(self):
        self.load()
        self.set_up_prefix(STAMPS["11.10-256"])
        out = self.launch()
        self.assertFalse(out["launched"])
        self.assertIn("NEUTRON_WINE_VERSION=11.10-256 neutron launch premiere --prefix '%s'" % self.prefix, out["fix"])
        self.assertIn("NEUTRON_WINE_VERSION=11.10-256 neutron prefix provision '%s'" % self.prefix, out["fix"])
        self.assertIn("To move the prefix to 11.10-257: `neutron prefix provision '%s'`" % self.prefix, out["fix"])
        self.assertNotIn("neutron update", out["fix"])            # it leaves such a prefix where it is
        self.assertIn("11.10-256", out["reason"])                 # Collider shows the reason only
        self.assertIn("11.10-257", out["reason"])
        os.environ["NEUTRON_WINE_VERSION"] = "11.10-256"          # the first command, followed
        self.load()
        self.assertEqual(self.launch(), "11.10-256")

    def test_a_prefix_whose_runtime_is_gone_is_sent_to_update(self):
        self.load()
        self.set_up_prefix(1600000000)
        out = self.launch()
        self.assertIn("`neutron update`", out["fix"])
        self.assertNotIn("neutron launch", out["fix"])

    def test_closing_the_app_uses_the_same_runtime(self):
        cli = self.load()
        self.set_up_prefix(STAMPS["11.10-256"], ["11.10-256"])
        args = cli.build_parser().parse_args(["--json", "teardown", "--app", "premiere", "--prefix", self.prefix])
        with mock.patch.object(cli, "_teardown_app") as t:
            args.func(args)
        self.assertIn("neutron-wine-11.10-256/", t.call_args[0][2])

    def test_closing_the_session_inside_a_provision_keeps_the_provisions_runtime(self):
        """`neutron prefix provision` moves a prefix to the newest runtime. It closes Adobe's leftover helpers with
        cmd_teardown first; when that switched to the old pin, the menu entries it wrote next named the old runtime
        and every launch of the moved prefix was refused."""
        cli = self.load()
        self.set_up_prefix(STAMPS["11.10-256"], ["11.10-256"])
        args = argparse.Namespace(prefix=self.prefix, json=True, force=False, grace=1, app=None)
        with mock.patch.object(cli, "_prefix_procs", return_value=[]):
            cli.cmd_teardown(args, _emitted=True)
        self.assertEqual(cli._menu_runtime_version(), "11.10-257")
        self.assertNotIn("NEUTRON_WINE_VERSION", os.environ)

    def test_uninstall_closes_each_prefix_with_its_own_runtime(self):
        """It closes the helpers left in every prefix, also in those that stay: another runtime would re-stamp one."""
        cli = self.load()
        self.set_up_prefix(STAMPS["11.10-256"], ["11.10-256"])
        used = []
        args = argparse.Namespace(prefix=self.prefix, json=True, force=False, grace=0, app=None, own_runtime=True)
        helper = cli._PrefixProc((999999999, "AdobeIPCBroker", True))
        helper.zombie_leader = False
        with mock.patch.object(cli, "_prefix_procs", side_effect=[[helper]] + [[]] * 20), \
                mock.patch.object(cli, "_open_work_procs", return_value=[]), \
                mock.patch.object(cli, "_proc_image", return_value="AdobeIPCBroker.exe"), \
                mock.patch.object(cli, "_post_wm_close", side_effect=lambda wine, *_a: used.append(wine) or set()):
            cli.cmd_teardown(args, _emitted=True)
        self.assertIn("neutron-wine-11.10-256/", used[0])
        self.assertEqual(cli._menu_runtime_version(), "11.10-257")      # and the next prefix gets its own

    def stamp_check(self):
        with mock.patch.object(self.cli, "lib32_problem", return_value=None):
            return next(c for c in self.cli.doctor_checks(self.prefix) if c["name"] == "runtime-prefix-stamp")

    def test_doctor_says_what_a_launch_does(self):
        cli = self.load()
        self.set_up_prefix(STAMPS["11.10-256"], ["11.10-256"])
        c = self.stamp_check()
        self.assertTrue(c["ok"], c["detail"])
        self.assertIn("11.10-256", c["detail"])
        self.assertEqual(cli._menu_runtime_version(), "11.10-257")     # `report` goes on to the next prefix
        shutil.rmtree(cli.APPS_DIR)
        c = self.stamp_check()
        self.assertFalse(c["ok"])                                        # no entry names a runtime: launch refuses
        self.assertIn("neutron prefix provision", c["detail"])

    # --- An update stopped between Wine's stamp and the menu entries (lab, 2026-12-28): the entries name the old runtime ---
    def cut_off(self, marker=True):
        """On 257 by its stamp, its menu entry still on 256, which is what starts it."""
        os.environ["NEUTRON_WINE_VERSION"] = "11.10-256"
        cli = self.load()
        self.set_up_prefix(STAMPS["11.10-257"], ["11.10-256"])
        if marker:
            cli._mark_provision_incomplete(self.prefix, True, "11.10-257")
        return cli

    def test_a_cut_off_update_is_named_at_launch(self):
        for marker in (True, False):                # False: a CLI from before the marker
            self.cut_off(marker)
            out = self.launch()
            self.assertTrue(out["setup_incomplete"])
            self.assertIn("stopped before it was finished", out["reason"])
            self.assertIn("`neutron update`", out["fix"])
            self.assertNotIn("RE-STAMP", out["reason"])
            shutil.rmtree(self.prefix)

    def test_a_setup_running_right_now_is_not_called_cut_off(self):
        cli = self.cut_off()
        with mock.patch.object(cli, "_locked_elsewhere", return_value=True):
            self.assertIn("is updating this prefix", self.launch()["reason"])
            with mock.patch.object(cli, "lib32_problem", return_value=None):
                self.assertNotIn("setup-finished", [c["name"] for c in cli.doctor_checks(self.prefix)])

    def test_doctor_names_a_cut_off_update_once(self):
        self.cut_off()
        for pin in ("11.10-256", "11.10-257"):       # the entries not written yet, and written
            os.environ["NEUTRON_WINE_VERSION"] = pin
            cli = self.load()
            with mock.patch.object(cli, "lib32_problem", return_value=None):
                checks = {c["name"]: c for c in cli.doctor_checks(self.prefix)}
            self.assertFalse(checks["setup-finished"]["ok"])
            self.assertIn("neutron update", checks["setup-finished"]["detail"])
            self.assertTrue(checks.get("runtime-prefix-stamp", {"ok": True})["ok"])
        cli._mark_provision_incomplete(self.prefix, False)          # finished, on 257
        with mock.patch.object(cli, "lib32_problem", return_value=None):
            self.assertNotIn("setup-finished", [c["name"] for c in cli.doctor_checks(self.prefix)])

    def ctrl_c(self, *argv, half=True):
        """What `neutron ARGV` says when Ctrl+C ends it: (exit code, stdout, the log's text)."""
        cli, out, said = self.cli, io.StringIO(), []

        def stopped(*_a, **_k):
            raise KeyboardInterrupt
        with mock.patch.object(cli, "cmd_setup", stopped), mock.patch.object(cli, "_lock_folder", stopped), \
                mock.patch.object(cli, "cmd_version", stopped), mock.patch.object(cli, "log", said.append), \
                mock.patch.object(cli, "neutron_prefixes", lambda: [self.prefix] if half else []), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = cli.main(list(argv))
        return rc, out.getvalue(), " ".join(said)

    def test_ctrl_c_says_what_is_half_done_and_how_to_finish(self):
        cli = self.cut_off()
        os.environ.pop("NEUTRON_WINE_VERSION")
        rc, out, said = self.ctrl_c("update")
        self.assertEqual((rc, out), (cli.EX_FAIL, ""))
        self.assertIn("Half done: %s." % self.prefix, said)
        self.assertIn("Run `neutron update` again", said)
        self.assertIn("`neutron update --runtime-version 11.10-257`",
                      self.ctrl_c("update", "--runtime-version", "11.10-257")[2])
        self.assertIn("Run `neutron update`", self.ctrl_c("prefix", "provision", self.prefix)[2])
        rc, out, said = self.ctrl_c("--json", "update")
        self.assertEqual((said, json.loads(out)["interrupted"], json.loads(out)["ok"]), ("", True, False))
        cli._mark_provision_incomplete(self.prefix, False)
        said = self.ctrl_c("update")[2]
        self.assertNotIn("Half done", said)
        self.assertIn("Run `neutron update` again", said)

    def test_ctrl_c_in_any_other_command_says_nothing(self):
        cli = self.cut_off()

        def stopped(_args):
            raise KeyboardInterrupt
        with mock.patch.object(cli, "cmd_doctor", stopped), mock.patch.object(cli, "log") as log:
            self.assertEqual(cli.main(["doctor"]), cli.EX_FAIL)
        log.assert_not_called()

    # --- `neutron --version`: a Collider put there by hand (2026-12-30: it said 0.1.21 for 0.1.27) ------------------------
    def test_version_names_the_collider_that_is_there(self):
        cli = self.load()
        os.makedirs(os.path.dirname(cli.NEUTRON_INSTALLED_JSON), exist_ok=True)
        with open(cli.NEUTRON_INSTALLED_JSON, "w") as f:
            json.dump({"collider": "0.1.21"}, f)
        self.assertEqual(cli.version_info()["collider"], "0.1.21")      # none there, or one that does not answer
        os.makedirs(cli.NEUTRON_COLLIDER_DIR, exist_ok=True)
        app = os.path.join(cli.NEUTRON_COLLIDER_DIR, "Collider.AppImage")
        for text, want in (("Collider 0.1.28", "0.1.28"), ("dlopen(): error loading libfuse.so.2", "0.1.21")):
            with open(app, "w") as f:
                f.write("#!/bin/sh\necho '%s'\n" % text)
            os.chmod(app, 0o755)
            self.assertEqual(cli.version_info()["collider"], want)

    def test_a_wine_tools_refusal_names_the_command_that_opens_it(self):
        cli = self.load()
        self.set_up_prefix(STAMPS["11.10-256"])
        tool = os.path.join(self.prefix, "drive_c", "windows", "system32", "winecfg.exe")
        os.makedirs(os.path.dirname(tool))
        open(tool, "wb").close()
        out = io.StringIO()
        args = cli.build_parser().parse_args(["--json", "prefix", "winecfg", self.prefix])
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            args.func(args)
        self.assertIn("NEUTRON_WINE_VERSION=11.10-256 neutron prefix winecfg '%s'" % self.prefix,
                      json.loads(out.getvalue())["fix"])


if __name__ == "__main__":
    unittest.main()
