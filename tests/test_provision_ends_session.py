#!/usr/bin/env python3
"""`prefix provision` ends the wine session it leaves running, unless the user's own apps keep it up (2026-11-27).

AutoCAD 2027 registers its licensing services as auto-start (ADPClientService, AdskAccessService, AdskLicensingService,
FNPLicensingService ...). Every provision of its prefix started them with the session, and they kept it up after the
last step: 19 processes left running (lab acadlic, 3/3), and in the lab a leftover AdskLicensingService held the port
the next copy of the prefix needed. Provision now ends what it started the way a prefix is closed (cmd_teardown) and
leaves a session alone when anything in it was started by something else (an app or program the user launched).

Run:  python3 tests/test_provision_ends_session.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
import unittest
from unittest import mock

_CLI = os.environ.get("NEUTRON_CLI_UNDER_TEST") or \
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
_spec = importlib.util.spec_from_loader("neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
N = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(N)

TOKEN = "4242-1"
# pid -> (comm, is_app, NEUTRON_PROVISION_SESSION in its environment)
ACAD = {
    11: ("services.exe", False, TOKEN),
    12: ("winedevice.exe", False, TOKEN),
    21: ("AdskLicensingSe", True, TOKEN),
    22: ("FNPLicensingSer", True, TOKEN),
    23: ("AdskIdentityMan", True, TOKEN),    # started by a service, not one itself: it carries the value too
}


class EndProvisionSession(unittest.TestCase):
    def run_end(self, procs):
        live = dict(procs)
        torn = []

        def teardown(args, _emitted=False):
            torn.append(args.prefix)
            live.clear()

        def env_var(pid, name):
            self.assertEqual(name, N.PROVISION_SESSION_VAR)
            return live[pid][2] if pid in live else None
        with mock.patch.object(N, "wineserver_wait", return_value=False), \
             mock.patch.object(N, "_prefix_procs", side_effect=lambda prefix: [
                 N._PrefixProc((pid, c, a)) for pid, (c, a, _t) in live.items()]), \
             mock.patch.object(N, "_proc_env_var", side_effect=env_var), \
             mock.patch.object(N, "cmd_teardown", side_effect=teardown):
            st = N._end_provision_session("/rt/bin/wine", "/p/AutoCAD", TOKEN)
        return st, torn

    def test_services_this_provision_started_are_stopped(self):
        st, torn = self.run_end(ACAD)
        self.assertEqual(torn, ["/p/AutoCAD"])
        self.assertEqual(st["step"], "session_end")
        self.assertTrue(st["ok"])
        self.assertEqual(st["stopped"], ["AdskIdentityMan", "AdskLicensingSe", "FNPLicensingSer"])

    def test_an_app_the_user_started_keeps_the_session(self):
        procs = {**ACAD, 31: ("acad.exe", True, None)}
        st, torn = self.run_end(procs)
        self.assertEqual(torn, [])
        self.assertEqual(st["left_running"], ["acad.exe"])

    def test_services_from_another_session_are_left(self):
        """Services the user's earlier launch started (another value, or none) are that session's, not provision's."""
        procs = {11: ("services.exe", False, None), 21: ("AdskLicensingSe", True, "999-1")}
        st, torn = self.run_end(procs)
        self.assertEqual(torn, [])
        self.assertEqual(st["left_running"], ["AdskLicensingSe"])

    def test_a_session_that_ended_needs_nothing(self):
        st, torn = self.run_end({})
        self.assertIsNone(st)
        self.assertEqual(torn, [])

    def test_only_wines_own_processes_left_are_closed_too(self):
        st, torn = self.run_end({11: ("services.exe", False, TOKEN), 12: ("winedevice.exe", False, TOKEN)})
        self.assertEqual(torn, ["/p/AutoCAD"])
        self.assertEqual(st["stopped"], [])

    def test_provision_marks_its_processes_and_ends_its_session_on_both_exits(self):
        with open(_CLI, encoding="utf-8") as f:
            src = f.read()
        body = src[src.index("def cmd_prefix_provision(args):"):src.index("\ndef ", src.index("def cmd_prefix_provision(args):") + 10)]
        mark = body.index("os.environ[PROVISION_SESSION_VAR] = session_token")
        self.assertLess(mark, body.index('[wine, "wineboot", "-u", "-r"]'), "set before the first Wine process")
        self.assertEqual(body.count("_end_provision_session(wine, prefix, session_token)"), 2)   # --microsoft-only too


if __name__ == "__main__":
    unittest.main()
