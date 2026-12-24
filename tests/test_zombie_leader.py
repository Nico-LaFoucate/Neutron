#!/usr/bin/env python3
"""A process whose MAIN thread has exited while its other threads run is still the prefix's process (2026-11-12).

Lab, 2026-11-12: "4 of my lab processes survived td.py 'CLEAN'. They were zombie leaders with 24-38 live threads (a
Premiere, plus three CEF processes)." Their windows stayed on screen. The kernel keeps such a thread-group leader as a
zombie (/proc/<pid>/stat state Z) until the last thread ends and drops its address space: opening /proc/<pid>/environ
fails with ESRCH (an empty read is handled the same), /proc/<pid>/cmdline reads empty, /proc/<pid>/exe is gone. Everything
that identified a prefix's processes by the leader's environ -- teardown, teardown --app, the running-app and
running-program answers, provision's leftover check, the update/uninstall gates -- saw nothing there. Every live
thread still has the process's environ, cmdline and exe under /proc/<pid>/task/<tid>/, and kill(pid) ends the group.
On Windows a process whose main thread called ExitThread keeps running until its last thread ends.

The "process" is a python3 started with WINEPREFIX=<tmp prefix> and Premiere's Windows path as argv[0] (what wine
leaves in cmdline[0]); its main thread ends with the raw exit syscall while three threads sleep. Nothing starts wine.
Known-bad: NEUTRON_CLI_UNDER_TEST=<pre-fix copy> fails all six tests in FoundAndKilled (and OrdinaryProcessesUnchanged
errors there: the copy has no _proc_zombie_leader).

Run:  python3 tests/test_zombie_leader.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import argparse
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest

_CLI = os.environ.get("NEUTRON_CLI_UNDER_TEST") or \
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli():
    spec = importlib.util.spec_from_loader("neutron_zl", importlib.machinery.SourceFileLoader("neutron_zl", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()

PREMIERE_ARGV0 = r"C:\Program Files\Adobe\Adobe Premiere Pro 2025\Adobe Premiere Pro.exe"
SYS_EXIT = {"x86_64": 60, "aarch64": 93}.get(os.uname().machine)

# The main thread ends ONLY itself (SYS_exit, not exit_group) while three threads keep sleeping.
CHILD = r"""
import ctypes, sys, threading, time
def sleeper():
    while True:
        time.sleep(1)
for _ in range(3):
    threading.Thread(target=sleeper, daemon=True).start()
sys.stdout.write("ready\n"); sys.stdout.flush()
ctypes.CDLL(None).syscall(int(sys.argv[1]), 0)
"""


def _state(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[0]
    except (OSError, IndexError):
        return None


def _live_threads(pid):
    try:
        return [t for t in os.listdir("/proc/%d/task" % pid) if t != str(pid)]
    except OSError:
        return []


def _spawn_zombie_leader(test, wineprefix, argv0=PREMIERE_ARGV0):
    """A process carrying WINEPREFIX=<wineprefix> whose leader has exited and three threads run. Killed at cleanup."""
    env = dict(os.environ, WINEPREFIX=wineprefix)
    p = subprocess.Popen([argv0, "-c", CHILD, str(SYS_EXIT)], executable=sys.executable, env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def _reap():
        try:
            os.kill(p.pid, signal.SIGKILL)
        except OSError:
            pass
        p.wait(timeout=10)
        p.stdout.close()
    test.addCleanup(_reap)
    test.assertEqual(p.stdout.readline().strip(), b"ready")
    for _ in range(200):
        if _state(p.pid) == "Z" and len(_live_threads(p.pid)) == 3:
            return p.pid
        time.sleep(0.01)
    test.fail("the helper's main thread did not exit (state %s)" % _state(p.pid))


def _gone(pid, secs=5):
    """The whole group ended: reaped, or a plain zombie (our own child, not yet waited for) with no live thread."""
    for _ in range(secs * 20):
        if _state(pid) in (None, "Z") and not _live_threads(pid):
            return True
        time.sleep(0.05)
    return False


def _fake_wine(root, rc):
    path = os.path.join(root, "bin", "wine")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("#!/bin/sh\nexit %d\n" % rc)
    os.chmod(path, 0o755)
    return path


def _fake_premiere_prefix(root, name):
    prefix = os.path.join(root, name)
    exe = os.path.join(prefix, N.PREMIERE_SUBPATH)
    os.makedirs(os.path.dirname(exe))
    open(exe, "wb").close()
    return prefix


def _teardown(test, prefix, wine, app=None):
    """`neutron teardown` in-process with a fake wine (no wineserver beside it); returns its stdout."""
    orig = N.resolve_wine
    N.resolve_wine = lambda: (wine, True)
    test.addCleanup(setattr, N, "resolve_wine", orig)
    args = argparse.Namespace(prefix=prefix, path=None, force=False, grace=2, json=True, app=app)
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        try:
            N.cmd_teardown(args)
        except SystemExit:
            pass
    return out.getvalue()


@unittest.skipUnless(SYS_EXIT, "needs the exit syscall number for this architecture")
class WhatProcShows(unittest.TestCase):
    """The kernel facts the fix rests on, measured on the helper (independent of the CLI)."""

    def test_leader_has_no_environ_but_a_live_thread_does(self):
        with tempfile.TemporaryDirectory() as tmp:
            pid = _spawn_zombie_leader(self, tmp)
            try:
                with open("/proc/%d/environ" % pid, "rb") as f:
                    leader = f.read()
            except ProcessLookupError:
                leader = b""
            self.assertNotIn(("WINEPREFIX=" + tmp).encode(), leader.split(b"\0"))
            with open("/proc/%d/cmdline" % pid, "rb") as f:
                self.assertEqual(f.read(), b"")
            tid = _live_threads(pid)[0]
            with open("/proc/%d/task/%s/environ" % (pid, tid), "rb") as f:
                self.assertIn(("WINEPREFIX=" + tmp).encode(), f.read().split(b"\0"))
            with open("/proc/%d/task/%s/cmdline" % (pid, tid), "rb") as f:
                self.assertEqual(f.read().split(b"\0")[0].decode(), PREMIERE_ARGV0)

    def test_kill_of_the_leader_pid_ends_every_thread(self):
        with tempfile.TemporaryDirectory() as tmp:
            pid = _spawn_zombie_leader(self, tmp)
            os.kill(pid, signal.SIGKILL)
            self.assertTrue(_gone(pid))


@unittest.skipUnless(SYS_EXIT, "needs the exit syscall number for this architecture")
class FoundAndKilled(unittest.TestCase):
    def test_prefix_procs_lists_it_flagged_with_its_comm(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefix = os.path.join(tmp, "pfx")
            pid = _spawn_zombie_leader(self, prefix)
            procs = {x[0]: x for x in N._prefix_procs(prefix)}
            self.assertIn(pid, procs, "a process whose main thread exited is still the prefix's process")
            self.assertTrue(getattr(procs[pid], "zombie_leader", False))
            with open("/proc/%d/comm" % pid) as f:
                self.assertEqual(procs[pid][1], f.read().strip())
            self.assertTrue(procs[pid][2], "not a wine system process")

    def test_sibling_prefix_with_common_stem_still_does_not_see_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            pid = _spawn_zombie_leader(self, os.path.join(tmp, "mudhut-accc2"))
            self.assertIn(pid, {x[0] for x in N._prefix_procs(os.path.join(tmp, "mudhut-accc2"))})
            self.assertNotIn(pid, {x[0] for x in N._prefix_procs(os.path.join(tmp, "mudhut-accc"))})

    def test_its_windows_exe_and_app_are_known(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefix = _fake_premiere_prefix(tmp, "premiere2025")
            pid = _spawn_zombie_leader(self, prefix)
            self.assertEqual(N._proc_win_exe(pid), PREMIERE_ARGV0.replace("\\", "/"))
            self.assertIn(pid, {p for p, _c in N._app_procs(prefix, "premiere")})
            self.assertIn("premiere", N._running_app_ids(prefix))
            self.assertTrue(N.premiere_is_running(prefix))

    def test_full_teardown_kills_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefix = os.path.join(tmp, "pfx")
            os.makedirs(os.path.join(prefix, "drive_c"))
            pid = _spawn_zombie_leader(self, prefix)
            out = _teardown(self, prefix, _fake_wine(tmp, 128))
            self.assertTrue(_gone(pid), "teardown left a process whose main thread had exited")
            self.assertIn('"killed": 1', out)
            self.assertIn('"torn_down": true', out)

    def test_app_teardown_kills_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefix = _fake_premiere_prefix(tmp, "premiere2025")
            pid = _spawn_zombie_leader(self, prefix)
            _teardown(self, prefix, _fake_wine(tmp, 128), app="premiere")
            self.assertTrue(_gone(pid), "teardown --app premiere left Premiere running")

    def test_runtime_in_use_while_only_its_threads_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            pid = _spawn_zombie_leader(self, tmp)
            root = os.path.dirname(os.path.realpath(sys.executable))
            self.assertIn(pid, N._processes_under(root))
            self.assertIsNotNone(N._proc_start(pid), "a zombie leader with live threads is still running")


@unittest.skipUnless(SYS_EXIT, "needs the exit syscall number for this architecture")
class OrdinaryProcessesUnchanged(unittest.TestCase):
    def test_a_normal_process_is_not_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, WINEPREFIX=tmp)
            p = subprocess.Popen([PREMIERE_ARGV0, "60"], executable="/usr/bin/sleep", env=env)
            self.addCleanup(p.wait)
            self.addCleanup(p.kill)
            for _ in range(100):
                procs = {x[0]: x for x in N._prefix_procs(tmp)}
                if p.pid in procs:
                    break
                time.sleep(0.01)
            self.assertIn(p.pid, procs)
            self.assertFalse(procs[p.pid].zombie_leader)
            self.assertFalse(N._proc_zombie_leader(p.pid))

    def test_a_plain_exited_child_is_not_a_process_of_the_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.Popen(["true"], env=dict(os.environ, WINEPREFIX=tmp))
            self.addCleanup(p.wait)
            for _ in range(200):
                if _state(p.pid) == "Z":
                    break
                time.sleep(0.01)
            self.assertEqual(_state(p.pid), "Z")
            self.assertNotIn(p.pid, {x[0] for x in N._prefix_procs(tmp)})
            self.assertFalse(N._proc_zombie_leader(p.pid))


if __name__ == "__main__":
    unittest.main()
