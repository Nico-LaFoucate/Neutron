#!/usr/bin/env python3
"""Provision waits for Neutron's own work, not for a program's background helpers that never exit (2026-11-06).

A prefix with Filmora installed took 4-9 min to provision instead of ~30 s (lab: runtime 182 5 of 5 runs, 183rc 4 of
5). Wondershare's NativePushService is an auto-start service: at every session start it starts WsToastNotification as
the user, which never exits, and Microsoft Edge Update's delayed service leaves `MicrosoftEdgeUpdate.exe /c` running.
Every `wineserver -w` (wineserver_wait) waited for EVERY process in the prefix, so each one sat out its 240 s.

What replaces it, and what these tests hold it to:
  * run_wine_work waits for the command and everything IT started (Wine starts each process with its creator's Unix
    environment, so a NEUTRON_WINE_ROLE tag on the command is carried by exactly those), and not for what the session
    started by itself: the session is started first from Neutron's own holder process, tagged "session".
  * wineserver_wait still lets a session that is ending end (that is when the server writes the registry), but stops
    once the server is still up SESSION_END_GRACE after the work (a session nobody keeps up has ended by then), instead
    of sitting out the timeout -- and, while the same programs still run, does not give it that grace again.
  * registry_to_disk, for steps that read system.reg/user.reg: the server's exit, or -- with the session kept up -- a
    periodic save after the work (a .reg file newer than the work, or a whole save period gone by).

The "wine" is a shell script: as the holder (`cmd.exe /c echo.>READY& set /p _=`) it starts a long-lived "helper" the
way a service would, writes READY and waits for its stdin to close; as the work it leaves a 2 s "later stage" behind.
The "wineserver" is a script whose `-w` returns after a set time (the server's exit) or never. Processes are `sleep`s
carrying WINEPREFIX=<tmp prefix>, as in test_identity.py. Nothing starts wine.
Validated against the known-bad: on the pre-fix bin/neutron the held-session tests wait their whole timeout and fail,
and run_wine_work / registry_to_disk do not exist.

Run:  python3 tests/test_provision_waits.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import os
import signal
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

from test_identity import N, _spawn

HELPER_ARGV0 = r"C:\Program Files\Wondershare\NativePush\WsToastNotification.exe"
SERVICES_ARGV0 = r"C:\windows\system32\services.exe"

FAKE_WINE = r'''#!/bin/bash
# fake wine. The holder: "cmd.exe /c echo.>C:\windows\temp\NAME& set /p _=".
if [ "$1" = cmd.exe ]; then
  name=${3#*temp\\}; name=${name%%&*}
  # what the session starts by itself (an auto-start service's user-side helper): inherits this process's environment
  setsid bash -c 'exec -a "C:\\Program Files\\Wondershare\\NativePush\\WsToastNotification.exe" sleep 60' \
    </dev/null >/dev/null 2>&1 &
  echo $! > "$WINEPREFIX/helper.pid"
  : > "$WINEPREFIX/drive_c/windows/temp/$name"
  cat > /dev/null        # until Neutron closes our stdin
  exit 0
fi
# The work: hands its last part to a later stage that outlives it by 2 s (an installer's second stage).
setsid bash -c 'exec -a "C:\\windows\\temp\\stage2.exe" sleep 2' </dev/null >/dev/null 2>&1 &
echo $! > "$WINEPREFIX/stage.pid"
# until it carries its Windows name: before that it is a bash, and no process of the prefix
for _ in {1..200}; do grep -qa stage2 "/proc/$!/cmdline" && break; sleep 0.01; done
exit 0
'''


def _script(root, name, body):
    path = os.path.join(root, "bin", name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(body)
    os.chmod(path, 0o755)
    return path


def _fake_server(root, exit_after=None):
    """bin/wineserver whose `-w` returns after `exit_after` seconds (the server exits), or never (None). Named
    "wineserver" like the real client; its `sleep` carries no WINEPREFIX, so it is not one of the prefix's processes."""
    return _script(root, "wineserver", "#!/bin/bash\ntrap 'kill $! 2>/dev/null; exit 0' TERM\n"
                                       "WINEPREFIX= sleep %s &\nwait $!\n" % (exit_after if exit_after is not None else 600))


def _spawn_named(test, wineprefix, comm, argv0):
    """Like test_identity._spawn, with the process NAME (comm) Wine gives its own system processes: a copy of `sleep`
    called `comm`."""
    exe = os.path.join(os.path.dirname(wineprefix), comm)
    if not os.path.exists(exe):
        with open("/usr/bin/sleep", "rb") as src, open(exe, "wb") as dst:
            dst.write(src.read())
        os.chmod(exe, 0o755)
    p = subprocess.Popen([argv0, "60"], executable=exe, env=dict(os.environ, WINEPREFIX=wineprefix),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _reap():
        p.kill()
        p.wait()
    test.addCleanup(_reap)
    time.sleep(0.1)
    return p.pid


def _alive(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def _kill_pidfile(path):
    try:
        with open(path) as f:
            os.kill(int(f.read().strip()), signal.SIGKILL)
    except (OSError, ValueError):
        pass


class RunWineWork(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.prefix = os.path.join(self.tmp.name, "pfx")
        os.makedirs(os.path.join(self.prefix, "drive_c", "windows", "temp"))
        self.wine = _script(self.tmp.name, "wine", FAKE_WINE)
        self.addCleanup(_kill_pidfile, os.path.join(self.prefix, "helper.pid"))
        self.addCleanup(_kill_pidfile, os.path.join(self.prefix, "stage.pid"))
        self.env = dict(os.environ, WINEPREFIX=self.prefix)
        self.quiet = mock.patch.object(N, "log")
        self.quiet.start()
        self.addCleanup(self.quiet.stop)

    def test_waits_for_what_the_work_started_not_for_what_the_session_started(self):
        t0 = time.time()
        r = N.run_wine_work([self.wine, "wineboot", "-u", "-r"], self.wine, self.prefix, self.env, timeout=30,
                            wait_timeout=30)
        took = time.time() - t0
        self.assertEqual(r.returncode, 0)
        with open(os.path.join(self.prefix, "stage.pid")) as f:
            stage = int(f.read())
        with open(os.path.join(self.prefix, "helper.pid")) as f:
            helper = int(f.read())
        self.assertFalse(_alive(stage), "the work's later stage must have been waited for")
        self.assertGreaterEqual(took, 1.5, "returned before the work's later stage had finished")
        self.assertLess(took, 15, "waited for the helper the session started (%.1f s)" % took)
        self.assertTrue(_alive(helper), "Neutron must never close a program's helper to finish its wait")

    def test_the_tags_say_who_started_what(self):
        N.run_wine_work([self.wine, "wineboot"], self.wine, self.prefix, self.env, timeout=30, wait_timeout=30)
        with open(os.path.join(self.prefix, "helper.pid")) as f:
            helper = int(f.read())
        self.assertEqual(N._proc_env_var(helper, N.WINE_ROLE_VAR), N.WINE_SESSION_ROLE)
        self.assertEqual(N._role_procs(self.prefix, N.WINE_SESSION_ROLE)[0][0], helper)

    def test_the_holder_ends_by_itself_and_leaves_no_file(self):
        N.run_wine_work([self.wine, "reg", "add"], self.wine, self.prefix, self.env, timeout=30, wait_timeout=30)
        temp = os.path.join(self.prefix, "drive_c", "windows", "temp")
        self.assertEqual([n for n in os.listdir(temp) if n.startswith("neutron-session-")], [])
        self.assertFalse([p for p, c, _a in N._prefix_procs(self.prefix) if c in ("wine", "cat")],
                         "the holder (`cat` until its stdin closed) is still running")

    def test_a_holder_that_cannot_start_does_not_block_the_work(self):
        # A Wine that cannot start (GitHub Neutron#29): the holder exits at once, the work still runs (and fails,
        # leaving Wine's last words in the work's log).
        broken = _script(self.tmp.name, "wine-broken", "#!/bin/sh\n[ \"$1\" = cmd.exe ] && exit 1\nexit 5\n")
        t0 = time.time()
        r = N.run_wine_work([broken, "wineboot"], broken, self.prefix, self.env, timeout=30, wait_timeout=30)
        self.assertEqual(r.returncode, 5)
        self.assertLess(time.time() - t0, 5)


class SessionWait(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.prefix = os.path.join(self.tmp.name, "pfx")
        os.makedirs(self.prefix)
        self.wine = os.path.join(self.tmp.name, "bin", "wine")
        getattr(N, "_SESSION_KEPT_BY", {}).clear()   # (absent before the fix: the known-bad run)
        self.quiet = mock.patch.object(N, "log")
        self.quiet.start()
        self.addCleanup(self.quiet.stop)

    def wait(self):
        t0 = time.time()
        r = N.wineserver_wait(self.wine, self.prefix, timeout=30)
        return r, time.time() - t0

    def test_a_helper_holding_the_session_is_not_waited_for(self):
        _fake_server(self.tmp.name, None)              # the server never exits: a helper keeps the session up
        _spawn(self, self.prefix, HELPER_ARGV0)
        r, took = self.wait()
        self.assertFalse(r)
        self.assertGreaterEqual(took, N.SESSION_END_GRACE - 0.5, "did not give the session its time to end")
        self.assertLess(took, N.SESSION_END_GRACE + 3, "sat out the timeout behind the helper (%.1f s)" % took)

    def test_a_session_that_is_ending_is_waited_for(self):
        # Nothing keeps it up: the server exits after its persistence, and that exit writes the registry.
        _fake_server(self.tmp.name, 4)
        _spawn_named(self, self.prefix, "services.exe", SERVICES_ARGV0)
        r, took = self.wait()
        self.assertTrue(r)
        self.assertGreaterEqual(took, 3.5)

    def test_a_session_ending_slowly_is_still_waited_for(self):
        # Past the grace with only Wine's own system processes left: ending slowly (a loaded machine), not kept up.
        _fake_server(self.tmp.name, N.SESSION_END_GRACE + 2)
        _spawn_named(self, self.prefix, "services.exe", SERVICES_ARGV0)
        r, took = self.wait()
        self.assertTrue(r)
        self.assertGreaterEqual(took, N.SESSION_END_GRACE + 1.5)

    def test_a_kept_up_session_gets_its_grace_once(self):
        _fake_server(self.tmp.name, None)
        _spawn(self, self.prefix, HELPER_ARGV0)
        self.assertFalse(self.wait()[0])
        r, took = self.wait()                           # the same programs still keep it up
        self.assertFalse(r)
        self.assertLess(took, 1.5, "waited out the grace again for the same programs (%.1f s)" % took)

    def test_one_of_them_gone_means_the_grace_again(self):
        _fake_server(self.tmp.name, None)
        helper = _spawn(self, self.prefix, HELPER_ARGV0)
        _spawn(self, self.prefix, SERVICES_ARGV0)
        self.assertFalse(self.wait()[0])
        os.kill(helper, signal.SIGKILL)
        time.sleep(0.2)
        r, took = self.wait()
        self.assertFalse(r)
        self.assertGreaterEqual(took, N.SESSION_END_GRACE - 0.5)

    def test_no_server_returns_at_once(self):
        _fake_server(self.tmp.name, 0)
        r, took = self.wait()
        self.assertTrue(r)
        self.assertLess(took, 2)


class RegistryToDisk(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.prefix = os.path.join(self.tmp.name, "pfx")
        os.makedirs(self.prefix)
        self.wine = os.path.join(self.tmp.name, "bin", "wine")
        for n in ("system.reg", "user.reg"):
            with open(os.path.join(self.prefix, n), "w") as f:
                f.write("WINE REGISTRY Version 2\n")
            os.utime(os.path.join(self.prefix, n), (time.time() - 100, time.time() - 100))
        getattr(N, "_SESSION_KEPT_BY", {}).clear()   # (absent before the fix: the known-bad run)
        self.quiet = mock.patch.object(N, "log")
        self.quiet.start()
        self.addCleanup(self.quiet.stop)

    def test_the_servers_exit_is_enough(self):
        _fake_server(self.tmp.name, 1)
        self.assertEqual(N.registry_to_disk(self.wine, self.prefix, timeout=30), "exited")

    def test_a_kept_up_session_waits_for_the_next_periodic_save(self):
        _fake_server(self.tmp.name, None)
        _spawn(self, self.prefix, HELPER_ARGV0)
        since = time.time()
        save_at = N.SESSION_END_GRACE + 2

        def periodic_save():
            time.sleep(save_at)
            os.utime(os.path.join(self.prefix, "user.reg"))   # the server rewrites a changed branch
        threading.Thread(target=periodic_save, daemon=True).start()
        self.assertEqual(N.registry_to_disk(self.wine, self.prefix, since=since, timeout=60), "saved")
        took = time.time() - since
        self.assertGreaterEqual(took, save_at - 0.5, "returned before the registry was saved")
        self.assertLess(took, save_at + 3)

    def test_a_save_before_the_work_ended_does_not_count(self):
        _fake_server(self.tmp.name, None)
        _spawn(self, self.prefix, HELPER_ARGV0)
        os.utime(os.path.join(self.prefix, "system.reg"), (time.time() - 1, time.time() - 1))
        since = time.time()
        with mock.patch.object(N, "REGISTRY_SAVE_PERIOD", N.SESSION_END_GRACE + 3):
            self.assertEqual(N.registry_to_disk(self.wine, self.prefix, since=since, timeout=60), "saved")
        # No newer file: it waited out a whole save period (+3 s), after which a periodic save has run in any case.
        self.assertGreaterEqual(time.time() - since, N.SESSION_END_GRACE + 3 + 3 - 0.5)

    def test_a_server_that_never_saves_times_out(self):
        _fake_server(self.tmp.name, None)            # nothing left but the server, and it never exits
        self.assertIsNone(N.registry_to_disk(self.wine, self.prefix, timeout=3))


class CallSites(unittest.TestCase):
    """The steps that judge their result from system.reg read it only after registry_to_disk."""

    def test_mshtml_is_judged_after_the_registry_reached_disk(self):
        order = []
        with mock.patch.object(N, "_mshtml_protocols_registered",
                               side_effect=lambda p: order.append("read") or len(order) > 1), \
             mock.patch.object(N, "run_wine_work", side_effect=lambda *a, **k: order.append("work")), \
             mock.patch.object(N, "registry_to_disk", side_effect=lambda *a, **k: order.append("disk")), \
             mock.patch.object(N, "wineserver_wait", side_effect=AssertionError("wineserver -w")):
            r = N.register_mshtml("/w/bin/wine", "/p")
        self.assertEqual(order, ["read", "work", "disk", "read"])
        self.assertEqual(r["status"], "registered")

    def test_nothing_runs_wineserver_dash_w_but_the_server_exit_probe(self):
        with open(N.__loader__.path) as f:
            src = f.read()
        self.assertEqual(src.count('"-w"]'), 1, "a bare `wineserver -w` waits for every process in the prefix")
        self.assertIn('[srv, "-w"], env=env, stdin=subprocess.DEVNULL', src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
