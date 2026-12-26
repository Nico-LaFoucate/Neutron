#!/usr/bin/env python3
"""`neutron teardown` leaves a prefix alone while it is being set up or updated (2026-12-26).

Typed by hand during a provision or a Mud Hut job, it ended that job's Wine session, and the setup failed halfway. Now it
closes nothing and says what is running; --force ends it anyway. A job that died does not count, and Mud Hut's own
teardown, part of its job, goes through.

The "processes" are those of test_teardown_open_work.py. Nothing starts Wine.
Run:  python3 tests/test_teardown_during_setup.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import json
import os
import subprocess
import sys
import unittest

from test_identity import N
from test_teardown_open_work import Case, PS26

# Holds the lock of argv[1] (a folder or a file) and then runs argv[3:], or waits.
HOLDER = ("import fcntl, os, subprocess, sys, time\n"
          "fcntl.flock(os.open(sys.argv[1], os.O_RDONLY), fcntl.LOCK_EX)\n"
          "if sys.argv[3:]: sys.exit(subprocess.run(sys.argv[3:]).returncode)\n"
          "os.write(int(sys.argv[2]), b'x')\ntime.sleep(60)")


class DuringSetup(Case):
    def setUp(self):
        super().setUp()
        self.install(PS26)
        self.names("closes", "Photoshop.exe")

    def mudhut_lock(self, **job):
        d = os.path.join(self.prefix, ".mudhut")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "state.json"), "w") as f:
            json.dump({"in_progress": {"command": "update", "apps": ["photoshop"], **job}}, f)
        path = os.path.join(d, "lock")
        open(path, "a").close()
        return path

    def held(self, path):
        r, w = os.pipe()
        child = subprocess.Popen([sys.executable, "-c", HOLDER, path, str(w)], pass_fds=(w,))
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        os.close(w)
        self.assertEqual(os.read(r, 1), b"x")
        os.close(r)
        return child

    def assertRefused(self, app, *words):
        ps = self.run_exe(PS26)
        rc, out = self.teardown(app)
        self.assertEqual((rc, out["ok"], out["torn_down"], out["killed"]), (N.EX_RUNNING, False, False, 0), out)
        for w in (*words, "Nothing was closed", "--force"):
            self.assertIn(w, out["reason"])
        self.assertOpen(ps)
        self.assertEqual(self.asked(), [], "nothing may be asked to close")

    def test_refused_while_a_provision_runs(self):
        self.held(self.prefix)
        for app in (None, "photoshop"):
            with self.subTest(app=app):
                self.assertRefused(app, "setting up or updating this prefix")

    def test_refused_while_mud_hut_changes_the_prefix(self):
        self.held(self.mudhut_lock())
        for app in (None, "photoshop"):
            with self.subTest(app=app):
                self.assertRefused(app, "being updated (Photoshop)")

    def test_colliders_cleanup_after_a_closed_app_is_refused_too(self):
        self.held(self.prefix)
        rc, out = self.teardown("photoshop", if_exited=True)
        self.assertEqual((rc, out["torn_down"]), (N.EX_RUNNING, False), out)

    def test_force_ends_it_anyway(self):
        self.held(self.prefix)
        for app in (None, "photoshop"):
            with self.subTest(app=app):
                ps = self.run_exe(PS26)
                rc, out = self.teardown(app, force=True)
                self.assertEqual((rc, out["ok"], out["torn_down"]), (0, True, True), out)
                self.assertClosed(ps)

    def test_a_job_that_died_does_not_block(self):
        for path in (self.prefix, self.mudhut_lock()):          # the lock file and state.json stay behind
            with self.subTest(path=path):
                child = self.held(path)
                child.kill()
                child.wait()
                ps = self.run_exe(PS26)
                rc, out = self.teardown()
                self.assertEqual((rc, out["torn_down"]), (0, True), out)
                self.assertClosed(ps)

    def test_nothing_changes_without_a_setup(self):
        self.mudhut_lock()                                      # left by a finished job, held by nobody
        for app in (None, "photoshop"):
            with self.subTest(app=app):
                ps = self.run_exe(PS26)
                rc, out = self.teardown(app)
                self.assertEqual((rc, out["ok"], out["torn_down"]), (0, True, True), out)
                self.assertClosed(ps)

    def test_mud_huts_own_teardown_goes_through(self):
        # `mudhut` holds its lock and runs `neutron --json teardown --prefix P` to close Adobe's helpers.
        r = subprocess.run([sys.executable, "-c", HOLDER, self.mudhut_lock(), "-1", sys.executable, N.__file__, "--json",
                            "teardown", "--prefix", self.prefix], capture_output=True, text=True, timeout=60)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual((r.returncode, out["ok"], out.get("already_clean")), (0, True, True), r.stdout + r.stderr)

    def test_a_provisions_own_teardown_goes_through(self):
        self.assertTrue(N._lock_folder(self.prefix))
        self.addCleanup(lambda: os.close(N._HELD_LOCKS.pop(os.path.realpath(self.prefix))))
        ps = self.run_exe(PS26)
        rc, out = self.teardown()
        self.assertEqual((rc, out["torn_down"]), (0, True), out)
        self.assertClosed(ps)


if __name__ == "__main__":
    unittest.main()
