#!/usr/bin/env python3
"""A launch without NEUTRON_WINE_VERSION uses the runtime the prefix's menu entries use (2026-12-23).

Collider's Launch button and `neutron launch` in a terminal took the newest installed runtime. A prefix kept on another
one (moved back to Latest with a pre-release still installed) was refused, "Run `neutron update`" changed nothing, and
the other command named moved the prefix onto the pre-release. With equal stamps the app ran on the wrong runtime.

Runtimes and prefix are folders with the files the CLI reads; no wine runs.
Run:  python3 tests/test_launch_prefix_runtime.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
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


if __name__ == "__main__":
    unittest.main()
