#!/usr/bin/env python3
"""A prefix's two locks beside each other (2026-12-23).

A provision locks the prefix's folder for minutes, and what meets it is refused (_lock_folder). A launch that is getting
an app ready and the end of a teardown lock its drive_c for seconds, and wait for each other (_PrefixHold). On one and
the same folder a launch waited a minute before it said that the prefix was being set up, a provision took a launch for
another provision, and an install was told that a prefix was being set up when its last app had just been closed.

Nothing here starts Wine (see test_provision_guards.py).
Run:  python3 tests/test_prefix_locks_together.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import argparse
import io
import json
import os
import threading
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

import test_provision_guards as base


class Together(base.Base):
    held_elsewhere = base.Locks.held_elsewhere

    def hold(self, exclusive, seconds=None):
        """A launch (shared) or the end of a teardown (exclusive) in this prefix, for `seconds` or the whole test."""
        h = self.cli._PrefixHold(self.p, exclusive=exclusive)
        self.assertTrue(h.held)
        self.addCleanup(h.close)
        if seconds:
            t = threading.Timer(seconds, h.close)
            t.start()
            self.addCleanup(t.join)

    def refused(self, *argv):
        """The JSON of a command that has to refuse at once, without waiting for the other lock."""
        buf, begun = io.StringIO(), time.monotonic()
        with mock.patch.dict(os.environ, self.env), redirect_stdout(buf), self.assertRaises(SystemExit) as e:
            self.cli.main(["--json", *argv])
        self.assertEqual(e.exception.code, self.cli.EX_RUNNING, buf.getvalue())
        self.assertLess(time.monotonic() - begun, 20)
        return json.loads(buf.getvalue())

    def test_a_launch_during_a_provision_is_refused_at_once(self):
        self.held_elsewhere(self.p)
        self.assertIn("being set up", self.refused("launch", "photoshop", "--prefix", self.p)["reason"])

    def test_mud_huts_job_is_named_before_the_provision_it_runs(self):
        self.held_elsewhere(self.p)
        with mock.patch.object(self.cli, "mudhut_busy", return_value={"command": "update", "apps": ["photoshop"]}):
            out = self.refused("launch", "photoshop", "--prefix", self.p)
        self.assertEqual(out["update_in_progress"]["command"], "update")

    def test_a_launch_that_waited_looks_for_a_provision_again(self):
        self.hold(exclusive=True, seconds=0.5)
        with mock.patch.object(self.cli, "_locked_elsewhere", side_effect=[False, True]):
            self.assertIn("being set up", self.refused("launch", "photoshop", "--prefix", self.p)["reason"])

    def test_a_provision_does_not_start_under_an_app_that_is_being_opened(self):
        self.hold(exclusive=False)
        with mock.patch.object(self.cli, "PREFIX_HOLD_WAIT", 0.3):
            rc, out = self.provision()
        self.assertEqual((rc, out["ok"]), (self.cli.EX_RUNNING, False), out)
        self.assertIn("being opened", out["reason"])
        self.assertFalse(self.ran())

    def test_a_provision_waits_for_the_session_to_end(self):
        self.hold(exclusive=True, seconds=1)
        begun = time.monotonic()
        rc, out = self.provision()
        self.assertEqual((rc, out["ok"]), (0, True), out)
        self.assertGreater(time.monotonic() - begun, 0.9)

    def test_an_install_waits_for_the_session_to_end(self):
        self.hold(exclusive=True, seconds=1)
        begun = time.monotonic()
        self.cli._refuse_while_set_up(self.p, True)             # no SystemExit
        self.assertGreater(time.monotonic() - begun, 0.9)

    def test_the_last_apps_teardown_does_not_end_a_provisions_session(self):
        self.held_elsewhere(self.p)
        args = argparse.Namespace(prefix=self.p, app="photoshop", json=True, force=False, grace=0)
        with mock.patch.object(self.cli, "_prefix_procs", return_value=[(999999999, "services.exe", False)]), \
                mock.patch.object(self.cli, "cmd_teardown") as teardown:
            self.assertEqual(self.cli._sweep_if_last(args, self.p, "photoshop", []), (False, ["another Neutron command"]))
            teardown.assert_not_called()

    def test_a_provisions_own_teardown_is_not_stopped_by_its_lock(self):
        self.assertTrue(self.cli._lock_folder(self.p))
        self.assertFalse(self.cli._locked_elsewhere(self.p))
        own = self.cli._PrefixHold(self.p, exclusive=True)
        self.addCleanup(own.close)
        self.assertTrue(own.held)


if __name__ == "__main__":
    unittest.main()
