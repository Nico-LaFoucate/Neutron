#!/usr/bin/env python3
"""Teardown never closes an app the user did not ask to close (2026-12-23).

  * Two years of one app (or its beta) open: closing the newest one swept the whole prefix, and the other year with it.
    Asking by file name (`taskkill /im Photoshop.exe`) reaches both, so it is not done while the other one is open.
  * An app that was asked to close and is still open after the wait may be showing "Save changes?" or writing the file:
    it was killed after 25 s and the command said ok. Now it stays open and the command says so; --force ends it.
  * The last app out closes what Adobe left running, also when the app had already exited by itself: that is how
    Collider's cards call it.

  * An app opened while a teardown is at work is not what was to be closed: it is left open, and `launch` waits while the
    Wine session is being ended instead of starting its app into it.

The "processes" are `sleep` children as in test_identity.py. The fake wine answers `taskkill /im NAME` as a real app
would: it ends the processes named in <tmp>/closes and returns 0, or returns 128 for a name in <tmp>/windowless.
Nothing starts wine.

Run:  python3 tests/test_teardown_open_work.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import argparse
import contextlib
import fcntl
import io
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

from test_identity import N

ADOBE = "C:\\Program Files\\Adobe\\"
PS26 = ADOBE + "Adobe Photoshop 2026\\Photoshop.exe"
PS25 = ADOBE + "Adobe Photoshop 2025\\Photoshop.exe"
PS_BETA = ADOBE + "Adobe Photoshop (Beta)\\Photoshop.exe"
DREAMWEAVER = ADOBE + "Adobe Dreamweaver 2021\\Dreamweaver.exe"
ACROBAT = ADOBE + "Acrobat DC\\Acrobat\\Acrobat.exe"
PS26_HELPER = ADOBE + "Adobe Photoshop 2026\\Required\\CEPHtmlEngine.exe"
IPCBROKER = "C:\\Program Files (x86)\\Common Files\\Adobe\\Adobe Desktop Common\\IPCBox\\AdobeIPCBroker.exe"
CCX = ADOBE + "Adobe Creative Cloud Experience\\CCXProcess.exe"
OTHER_PROGRAM = "C:\\Program Files\\Sketchbook\\Sketchbook.exe"

# argv: taskkill /im NAME
FAKE_WINE = """#!/bin/sh
echo "$3" >> "%(tmp)s/asked"
grep -qixF "$3" "%(tmp)s/windowless" 2>/dev/null && exit 128
if grep -qixF "$3" "%(tmp)s/closes" 2>/dev/null; then
    kill $(cat "%(tmp)s/pids/$3") 2>/dev/null
fi
exit 0
"""


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.prefix = os.path.join(self.tmp, "pfx")
        os.makedirs(os.path.join(self.tmp, "pids"))
        os.makedirs(os.path.join(self.prefix, "drive_c"))
        self.wine = os.path.join(self.tmp, "wine")
        with open(self.wine, "w") as f:
            f.write(FAKE_WINE % {"tmp": self.tmp})
        os.chmod(self.wine, 0o755)
        for name, value in (("resolve_wine", lambda: (self.wine, True)), ("log", lambda *a, **k: None)):
            p = mock.patch.object(N, name, value)
            p.start()
            self.addCleanup(p.stop)

    def install(self, *win_exes):
        for e in win_exes:
            path = os.path.join(self.prefix, "drive_c", *e[3:].split("\\"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "wb").close()

    def run_exe(self, win_exe, argv0=None):
        p = subprocess.Popen([argv0 or win_exe, "60"], executable="/usr/bin/sleep",
                             env=dict(os.environ, WINEPREFIX=self.prefix))
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        with open(os.path.join(self.tmp, "pids", win_exe.rsplit("\\", 1)[-1]), "a") as f:
            f.write("%d\n" % p.pid)
        return p

    def names(self, which, *images):
        """`which`: "closes" (these programs end when asked) or "windowless"."""
        with open(os.path.join(self.tmp, which), "w") as f:
            f.write("".join(i + "\n" for i in images))

    def asked(self):
        try:
            with open(os.path.join(self.tmp, "asked")) as f:
                return f.read().split("\n")[:-1]
        except FileNotFoundError:
            return []

    def teardown(self, app=None, force=False, grace=1, **more):
        out = io.StringIO()
        rc = 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            try:
                N.cmd_teardown(argparse.Namespace(prefix=self.prefix, app=app, force=force, grace=grace, json=True,
                                                  **more))
            except SystemExit as e:
                rc = e.code
        return rc, json.loads(out.getvalue().strip().splitlines()[-1])

    def assertOpen(self, proc, msg="closed"):
        time.sleep(0.1)
        self.assertIsNone(proc.poll(), msg)

    def assertClosed(self, proc):
        proc.wait(timeout=5)


class AnotherYearOpen(Case):
    def test_the_other_year_stays_open(self):
        """The newest year has just been closed from its own window; a helper of its own is left."""
        self.install(PS26, PS25)
        helper, old = self.run_exe(PS26_HELPER), self.run_exe(PS25)
        self.names("windowless", "CEPHtmlEngine.exe")
        rc, out = self.teardown("photoshop")
        self.assertEqual(rc, 0, out)
        self.assertClosed(helper)
        self.assertOpen(old, "closing Photoshop 2026 closed Photoshop 2025")
        self.assertEqual(out["still_running"], ["photoshop"])
        self.assertFalse(out["swept_prefix"])

    def test_a_beta_beside_it_stays_open(self):
        self.install(PS26, PS_BETA)
        helper, beta = self.run_exe(PS26_HELPER), self.run_exe(PS_BETA)
        self.names("windowless", "CEPHtmlEngine.exe")
        _rc, out = self.teardown("photoshop")
        self.assertClosed(helper)
        self.assertOpen(beta, "closing Photoshop closed Photoshop (Beta)")
        self.assertEqual(out["still_running"], ["photoshop"])

    def test_an_adobe_app_without_a_profile_stays_open(self):
        self.install(PS26, DREAMWEAVER)
        helper, other = self.run_exe(PS26_HELPER), self.run_exe(DREAMWEAVER)
        self.names("windowless", "CEPHtmlEngine.exe")
        _rc, out = self.teardown("photoshop")
        self.assertClosed(helper)
        self.assertOpen(other, "closing Photoshop closed Dreamweaver")
        self.assertEqual(out["kept_for"], ["Dreamweaver.exe"])

    def test_shared_adobe_helpers_do_not_count_as_an_open_app(self):
        self.install(PS26)
        helper, ccx = self.run_exe(PS26_HELPER), self.run_exe(CCX)
        self.names("windowless", "CEPHtmlEngine.exe", "CCXProcess.exe")
        _rc, out = self.teardown("photoshop")
        self.assertClosed(helper)
        self.assertClosed(ccx)
        self.assertTrue(out["swept_prefix"])

    def test_both_open_neither_is_asked_by_name(self):
        self.install(PS26, PS25)
        new, old = self.run_exe(PS26), self.run_exe(PS25)
        self.names("closes", "Photoshop.exe")
        rc, out = self.teardown("photoshop")
        self.assertEqual(rc, N.EX_RUNNING, out)
        self.assertEqual(self.asked(), [], "taskkill /im Photoshop.exe reaches both years")
        self.assertOpen(new)
        self.assertOpen(old)
        self.assertEqual((out["ok"], out["torn_down"], out["still_alive"]), (False, False, ["Photoshop.exe"]))
        self.assertIn("its own window", out["reason"])

    def test_both_open_force_closes_only_the_newest(self):
        self.install(PS26, PS25)
        new, old = self.run_exe(PS26), self.run_exe(PS25)
        rc, out = self.teardown("photoshop", force=True)
        self.assertEqual(rc, 0, out)
        self.assertClosed(new)
        self.assertOpen(old)
        self.assertFalse(out["swept_prefix"])

    def test_only_the_older_year_open_is_said(self):
        self.install(PS26, PS25)
        old = self.run_exe(PS25)
        rc, out = self.teardown("photoshop")
        self.assertEqual(rc, 0)
        self.assertOpen(old)
        self.assertFalse(out["already_clean"], "said nothing was running beside an open Photoshop 2025")
        self.assertEqual(out["still_running"], ["photoshop"])
        self.assertIn("Adobe Photoshop 2025", out["note"])


class AskingToSave(Case):
    """The app was asked to close and has not: maybe it shows "Save changes?"."""

    def refused(self, rc, out, *names):
        self.assertEqual(rc, N.EX_RUNNING, out)
        self.assertEqual((out["ok"], out["torn_down"], out["still_alive"]), (False, False, list(names)))
        self.assertIn("--force", out["reason"])

    def test_app_teardown_leaves_it_open(self):
        self.install(PS26)
        app, helper, daemon = self.run_exe(PS26), self.run_exe(PS26_HELPER), self.run_exe(IPCBROKER)
        rc, out = self.teardown("photoshop")
        self.refused(rc, out, "Photoshop.exe")
        for p in (app, helper, daemon):
            self.assertOpen(p, "what the open app runs on was closed")

    def test_full_teardown_leaves_it_open(self):
        self.install(PS26, PS25)
        app, daemon = self.run_exe(PS25), self.run_exe(IPCBROKER)      # any installed year, not only the newest
        rc, out = self.teardown()
        self.refused(rc, out, "Photoshop.exe")
        self.assertOpen(app)
        self.assertOpen(daemon)

    def test_another_program_counts_too(self):
        program = self.run_exe(OTHER_PROGRAM)
        rc, out = self.teardown()
        self.refused(rc, out, "Sketchbook.exe")
        self.assertOpen(program)

    def test_force_ends_it(self):
        self.install(PS26)
        for app in ("photoshop", None):
            p = self.run_exe(PS26)
            rc, out = self.teardown(app, force=True)
            self.assertEqual(rc, 0, out)
            self.assertClosed(p)
        self.assertEqual(self.asked(), [])

    def test_an_app_that_closes_is_torn_down(self):
        self.install(PS26)
        for app in ("photoshop", None):
            p, daemon = self.run_exe(PS26), self.run_exe(IPCBROKER)
            self.names("closes", "Photoshop.exe")
            rc, out = self.teardown(app)
            self.assertEqual((rc, out["ok"]), (0, True), out)
            self.assertClosed(p)
            self.assertClosed(daemon)

    def test_an_app_with_several_processes(self):
        """taskkill says 128 for the name when ONE of them has no window (Acrobat's own helpers are Acrobat.exe)."""
        self.install(ACROBAT)
        self.names("windowless", "Acrobat.exe")
        for app in ("acrobat", None):
            main, child = self.run_exe(ACROBAT), self.run_exe(ACROBAT)
            rc, out = self.teardown(app)
            self.refused(rc, out, "Acrobat.exe")
            self.assertOpen(main)
            for p in (main, child):
                p.kill()
                p.wait()

    def test_no_wine_to_ask_with(self):
        self.install(PS26)
        app = self.run_exe(PS26)
        for which in ("photoshop", None):
            with mock.patch.object(N, "resolve_wine", lambda: (None, False)):
                rc, out = self.teardown(which)
            self.refused(rc, out, "Photoshop.exe")
            self.assertOpen(app)

    def test_what_provision_started_itself_is_still_stopped(self):
        service = self.run_exe("C:\\Program Files\\Licensing\\LicensingService.exe")
        with mock.patch.object(N, "wineserver_wait", lambda *a: False), \
             mock.patch.object(N, "_proc_env_var", lambda pid, name: "token"), \
             mock.patch.object(N, "cmd_teardown", lambda a, _emitted=False, f=N.cmd_teardown: f(
                 argparse.Namespace(**{**vars(a), "grace": 1}), _emitted=_emitted)):
            step = N._end_provision_session(self.wine, self.prefix, "token")
        self.assertTrue(step["ok"], step)
        self.assertClosed(service)


class LastAppAlreadyGone(Case):
    """Collider calls `teardown --app` once the app's process is gone."""

    def setUp(self):
        super().setUp()
        self.install(PS26)
        self.names("windowless", "AdobeIPCBroker.exe")
        self.daemon = self.run_exe(IPCBROKER)

    def assertKept(self, *kept_for):
        rc, out = self.teardown("photoshop")
        self.assertEqual((rc, out["ok"], out["swept_prefix"]), (0, True, False), out)
        self.assertEqual(out["kept_for"], list(kept_for))
        self.assertOpen(self.daemon, "swept under something still in use")
        return out

    def test_adobes_leftovers_are_closed(self):
        rc, out = self.teardown("photoshop")
        self.assertEqual((rc, out["ok"], out["already_clean"], out["swept_prefix"]), (0, True, True, True), out)
        self.assertClosed(self.daemon)

    def test_nothing_running_is_no_sweep(self):
        self.daemon.kill()
        self.daemon.wait()
        _rc, out = self.teardown("photoshop")
        self.assertEqual((out["already_clean"], out["swept_prefix"]), (True, False))

    def test_not_while_another_app_is_open(self):
        premiere = ADOBE + "Adobe Premiere Pro 2026\\Adobe Premiere Pro.exe"
        self.install(premiere)
        self.run_exe(premiere)
        self.assertEqual(self.assertKept()["still_running"], ["premiere"])

    def test_not_while_another_program_is_open(self):
        self.run_exe(OTHER_PROGRAM)
        self.assertKept("Sketchbook.exe")

    def test_not_while_creative_cloud_desktop_is_open(self):
        self.run_exe(ADOBE + "Adobe Creative Cloud\\ACC\\Creative Cloud.exe")
        self.assertKept("Creative Cloud.exe")

    def test_a_service_nobody_can_close_does_not_keep_it(self):
        service = self.run_exe("C:\\users\\x\\AppData\\Local\\Wondershare\\Wondershare NativePush\\WsToastNotification.exe")
        self.assertTrue(self.teardown("photoshop")[1]["swept_prefix"])
        self.assertClosed(service)

    def test_not_while_a_program_started_by_its_linux_path_is_open(self):
        self.run_exe("C:\\x\\setup.exe", argv0="/home/artist/Downloads/setup.exe")      # `wine ~/Downloads/setup.exe`
        self.assertKept("setup.exe")

    def test_not_while_mud_hut_works_in_the_prefix(self):
        os.makedirs(os.path.join(self.prefix, ".mudhut"))
        lock = open(os.path.join(self.prefix, ".mudhut", "lock"), "w")
        self.addCleanup(lock.close)
        fcntl.flock(lock, fcntl.LOCK_EX)
        rc, out = self.teardown("photoshop")                    # refused outright: test_teardown_during_setup.py
        self.assertEqual((rc, out["ok"], out["torn_down"]), (N.EX_RUNNING, False, False), out)
        self.assertOpen(self.daemon, "swept under Mud Hut")

    def test_not_while_another_neutron_command_works_in_the_prefix(self):
        """The next app is being launched (its registry settings are written first), or a plugin's installer runs."""
        script = os.path.join(self.tmp, "neutron")
        with open(script, "w") as f:
            f.write("#!/bin/bash\nexport WINEPREFIX='%s'\n(exec -a 'C:\\windows\\system32\\reg.exe' sleep 60) &\n"
                    "echo $!\nwait\n" % self.prefix)
        other = subprocess.Popen(["bash", script], stdout=subprocess.PIPE, text=True)
        self.addCleanup(other.stdout.close)
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        child = int(other.stdout.readline())
        self.addCleanup(os.kill, child, 9)
        self.assertKept("another Neutron command")


class IfExited(Case):
    """`teardown --app X --if-exited`: Collider saw the app close. What is open now was opened after that."""

    def setUp(self):
        super().setUp()
        self.install(PS26)
        self.names("windowless", "Photoshop.exe", "CEPHtmlEngine.exe", "AdobeIPCBroker.exe")

    def assertLeftAlone(self, *procs):
        rc, out = self.teardown("photoshop", if_exited=True)
        self.assertEqual((rc, out["ok"], out["killed"]), (N.EX_RUNNING, False, 0), out)
        self.assertEqual(self.asked(), [])
        for p in procs:
            self.assertOpen(p, "closed what the user had just opened")
        return out

    def test_the_app_opened_again_without_a_window_yet(self):
        app, helper = self.run_exe(PS26), self.run_exe(PS26_HELPER)
        self.assertEqual(self.assertLeftAlone(app, helper)["still_alive"], ["Photoshop.exe"])

    def test_while_a_launch_gets_it_ready(self):
        helper, daemon = self.run_exe(PS26_HELPER), self.run_exe(IPCBROKER)
        launch = N._PrefixHold(self.prefix, exclusive=False)
        self.addCleanup(launch.close)
        self.assertIn("being opened", self.assertLeftAlone(helper, daemon)["reason"])

    def test_what_it_left_running_is_closed(self):
        helper, daemon = self.run_exe(PS26_HELPER), self.run_exe(IPCBROKER)
        rc, out = self.teardown("photoshop", if_exited=True)
        self.assertEqual((rc, out["ok"], out["swept_prefix"]), (0, True, True), out)
        self.assertClosed(helper)
        self.assertClosed(daemon)
        daemon = self.run_exe(IPCBROKER)                         # nothing of the app itself is left
        rc, out = self.teardown("photoshop", if_exited=True)
        self.assertEqual((rc, out["already_clean"], out["swept_prefix"]), (0, True, True), out)
        self.assertClosed(daemon)

    def test_the_option(self):
        a = N.build_parser().parse_args(["teardown", "--app", "photoshop", "--if-exited"])
        self.assertTrue(a.if_exited)


class OpenedMeanwhile(Case):
    """The user opens an app while the last one's teardown waits for a helper that is slow to close."""

    def setUp(self):
        super().setUp()
        self.install(PS26)

    def later(self, exe, **kw):
        started = []
        t = threading.Timer(0.5, lambda: started.append(self.run_exe(exe, **kw)))
        t.start()
        self.addCleanup(t.join)
        return started

    def test_the_same_app_opened_again(self):
        helper = self.run_exe(PS26_HELPER)
        again = self.later(PS26)
        rc, out = self.teardown("photoshop", grace=2)
        self.assertOpen(again[0], "the app that was just opened was killed")
        self.assertEqual((rc, out["ok"], out["still_alive"]), (N.EX_RUNNING, False, ["Photoshop.exe"]), out)
        self.assertOpen(helper)

    def test_during_the_last_apps_sweep(self):
        self.run_exe(IPCBROKER)
        again = self.later(PS26)
        rc, out = self.teardown("photoshop", grace=2)
        self.assertOpen(again[0], "the sweep killed an app that was just opened")
        self.assertEqual((rc, out["swept_prefix"], out["kept_for"]), (0, False, ["photoshop"]), out)

    def test_during_a_full_teardown(self):
        self.run_exe(IPCBROKER)
        again = self.later(PS26)
        rc, out = self.teardown(grace=2)
        self.assertOpen(again[0])
        self.assertEqual((rc, out["ok"], out["still_alive"]), (N.EX_RUNNING, False, ["Photoshop.exe"]), out)

    def test_an_app_that_wines_loader_is_still_starting(self):
        """`wine <file>`: the command line is the loader's own until the program is mapped."""
        exe = os.path.join(self.prefix, "drive_c", *PS26[3:].split("\\"))
        loader = os.path.join(self.tmp, "wine64")                # a copy of `tail`, which stays up with `<file> -f`
        shutil.copy("/usr/bin/tail", loader)
        p = subprocess.Popen(["/opt/wine/bin/wine", exe, "-f"], executable=loader,
                             env=dict(os.environ, WINEPREFIX=self.prefix))
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.assertIn(p.pid, [pid for pid, _c in N._open_work_procs(self.prefix)])

    def test_no_sweep_while_a_launch_is_getting_ready(self):
        daemon = self.run_exe(IPCBROKER)
        launch = N._PrefixHold(self.prefix, exclusive=False)
        self.addCleanup(launch.close)
        self.names("windowless", "AdobeIPCBroker.exe")
        for force in (False, True):
            rc, out = self.teardown("photoshop", force=force)
            self.assertEqual((rc, out["swept_prefix"], out["kept_for"]), (0, False, ["another Neutron command"]), out)
            self.assertOpen(daemon)
        self.names("closes", "AdobeIPCBroker.exe")              # it has a window: it ends when it is asked
        self.assertFalse(self.teardown("photoshop")[1]["swept_prefix"])
        self.assertOpen(daemon, "Adobe's services were asked to close under an app that is being opened")
        self.assertEqual(self.teardown()[0], 0, "a stuck launch must not keep `neutron teardown` from working")
        self.assertClosed(daemon)

    def launch(self):
        with contextlib.redirect_stdout(io.StringIO()):
            N.cmd_launch(argparse.Namespace(app="photoshop", prefix=self.prefix, software=True, json=True))

    def test_launch_waits_for_the_session_to_end(self):
        link = os.path.join(self.tmp, "link")
        os.symlink(self.prefix, link)
        ending = N._PrefixHold(link, exclusive=True)
        t = threading.Timer(1, ending.close)
        t.start()
        self.addCleanup(t.join)
        begun = time.monotonic()
        self.assertRaises(SystemExit, self.launch)              # --software is refused, after the wait
        self.assertGreater(time.monotonic() - begun, 0.9)

    def test_a_launch_waits_for_the_whole_sweep(self):
        """Also while Adobe's services are only being asked to close: the new app would count on them."""
        self.run_exe(IPCBROKER)
        self.names("closes", "AdobeIPCBroker.exe")
        seen = []

        def ask(wine, env, images, real=N._post_wm_close):
            other = N._PrefixHold(self.prefix, exclusive=False)
            seen.append(other.held)
            other.close()
            return real(wine, env, images)
        with mock.patch.object(N, "_post_wm_close", ask):
            self.assertTrue(self.teardown("photoshop")[1]["swept_prefix"])
        self.assertEqual(seen, [False])

    def test_the_hold_ends_with_the_launch_and_with_the_teardown(self):
        self.assertRaises(SystemExit, self.launch)
        self.run_exe(IPCBROKER)
        self.names("windowless", "AdobeIPCBroker.exe")
        self.assertTrue(self.teardown("photoshop")[1]["swept_prefix"])
        free = N._PrefixHold(self.prefix, exclusive=True)
        self.addCleanup(free.close)
        self.assertTrue(free.held)

    def test_a_started_app_does_not_carry_the_hold(self):
        hold = N._PrefixHold(self.prefix, exclusive=False)
        self.run_exe(PS26)
        hold.close()
        other = N._PrefixHold(self.prefix, exclusive=True)
        self.addCleanup(other.close)
        self.assertTrue(other.held)


if __name__ == "__main__":
    unittest.main()
