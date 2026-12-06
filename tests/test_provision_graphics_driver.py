#!/usr/bin/env python3
"""`prefix provision` writes the SESSION's graphics driver (#64, 2026-12-06).

His report (LunoLux, Linux Mint 22.3 Cinnamon on X11): "neutron prefix provision always writes Graphics=wayland, even in an
X11 session." On a fresh prefix the VC++ 2015-2022 installers then exited 130 ("Failed to create window",
nodrv_CreateWindow) and Mud Hut reported the missing mfc140*.dll error; Graphics=x11 by hand and a re-run fixed it.
Provision now writes what `launch` uses (session_display): x11 only in a session that is X11 by every sign, wayland for
everything else (the August rule: an uncertain environment never writes x11). Kill switch NEUTRON_PROVISION_X11=0.

Known-bad: NEUTRON_CLI_UNDER_TEST=<beta.45 bin/neutron> fails every test here (no provision_graphics_driver, and its
provision writes the literal "wayland").

Run:  python3 tests/test_provision_graphics_driver.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
import re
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


class ProvisionGraphicsDriver(unittest.TestCase):
    def setUp(self):
        self.rt = tempfile.mkdtemp(prefix="neutron-rt-")

    def tearDown(self):
        for n in os.listdir(self.rt):
            os.remove(os.path.join(self.rt, n))
        os.rmdir(self.rt)

    def driver(self, **env):
        base = {"XDG_RUNTIME_DIR": self.rt, "PATH": os.environ.get("PATH", "")}
        base.update(env)
        with mock.patch.dict(os.environ, base, clear=True):
            return N.provision_graphics_driver()

    def test_an_x11_session_gets_x11(self):                      # the report: Mint Cinnamon on X11
        self.assertEqual(self.driver(XDG_SESSION_TYPE="x11", DISPLAY=":0"), "x11")

    def test_a_wayland_session_gets_wayland(self):
        open(os.path.join(self.rt, "wayland-0"), "w").close()
        self.assertEqual(self.driver(WAYLAND_DISPLAY="wayland-0", XDG_SESSION_TYPE="wayland"), "wayland")

    def test_x11_variables_on_a_wayland_desktop_stay_wayland(self):
        open(os.path.join(self.rt, "wayland-1"), "w").close()
        self.assertEqual(self.driver(XDG_SESSION_TYPE="x11", DISPLAY=":0"), "wayland")

    def test_no_session_stays_wayland(self):                     # SSH, cron: never a guessed x11
        self.assertEqual(self.driver(), "wayland")
        self.assertEqual(self.driver(DISPLAY=":0"), "wayland")

    def test_kill_switch(self):
        self.assertEqual(self.driver(XDG_SESSION_TYPE="x11", DISPLAY=":0", NEUTRON_PROVISION_X11="0"), "wayland")

    def test_provision_writes_it_before_microsofts_installers(self):
        src = open(_CLI, encoding="utf-8").read()
        prov = src[src.index("def cmd_prefix_provision("):]
        prov = prov[:prov.index("\ndef ", 1)]
        writes = [m.start() for m in re.finditer(r'"Graphics", "REG_SZ", ([^)]*)\)', prov)]
        self.assertEqual(len(writes), 1, "provision writes Graphics once")
        self.assertIn('"Graphics", "REG_SZ", _gfx)', prov)
        self.assertLess(prov.index("_gfx = provision_graphics_driver()"), writes[0])
        self.assertLess(writes[0], prov.index("install_microsoft(wine, prefix"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
