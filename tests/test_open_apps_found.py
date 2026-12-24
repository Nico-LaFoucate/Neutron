#!/usr/bin/env python3
"""Which processes count as open in a prefix (2026-12-23).

  * A prefix reached through a symlink (the prefixes folder moved to a bigger drive and linked back, a symlinked
    /home): an app started through one spelling of the path is open under every spelling. `update` re-provisioned and
    `prefix remove` moved such a prefix under a running app.

Nothing here starts wine: the "processes" are `sleep` children with a chosen WINEPREFIX and argv[0], as in
test_identity.py.

Run:  python3 tests/test_open_apps_found.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import argparse
import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from test_identity import N, _spawn

ADOBE = "C:\\Program Files\\Adobe\\"
PHOTOSHOP = ADOBE + "Adobe Photoshop 2026\\Photoshop.exe"


def _install(prefix, win_exe):
    """An empty file where the prefix has `win_exe` (C:\\...); returns its Linux path."""
    path = os.path.join(prefix, "drive_c", *win_exe[3:].split("\\"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "wb").close()
    return path


def _json(func, **kw):
    """(exit code, the JSON object printed) of a command function."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        try:
            rc = func(argparse.Namespace(json=True, **kw))
        except SystemExit as e:
            rc = e.code
    return rc, json.loads(out.getvalue().strip().splitlines()[-1])


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)

    def pids(self, prefix):
        return {p for p, _c, _a in N._prefix_procs(prefix)}


class ThroughASymlink(Case):
    def setUp(self):
        super().setUp()
        self.real = os.path.join(self.tmp, "real", "pfx")
        _install(self.real, PHOTOSHOP)
        os.symlink(os.path.join(self.tmp, "real"), os.path.join(self.tmp, "link"))
        self.link = os.path.join(self.tmp, "link", "pfx")

    def test_found_under_every_spelling(self):
        for started in (self.link, self.real, self.link + "/"):
            pid = _spawn(self, started, PHOTOSHOP)
            for asked in (self.real, self.link, self.real + "/"):
                self.assertIn(pid, self.pids(asked), "started as %s, asked as %s" % (started, asked))
        self.assertEqual(N._running_app_ids(self.real), ["photoshop"])

    def test_another_prefix_is_still_another(self):
        other = os.path.join(self.tmp, "real", "pfx2")
        os.makedirs(other)
        pid = _spawn(self, self.link, PHOTOSHOP)
        self.assertNotIn(pid, self.pids(other))

    def test_update_leaves_the_prefix_alone(self):
        _spawn(self, self.link, PHOTOSHOP)
        with mock.patch.object(N, "neutron_prefixes", lambda: [self.real]), \
             mock.patch.object(N, "stamp_mismatch", lambda *_a, **_k: {"prefix_runtimes": []}), \
             mock.patch.object(N, "_provision_quietly", side_effect=AssertionError("provisioned under an open app")):
            step = N._reprovision_prefixes("11.10-999", True)
        self.assertEqual(step["skipped"], [{"prefix": self.real, "running": ["photoshop"]}])

    def test_prefix_remove_refuses(self):
        _spawn(self, self.link, PHOTOSHOP)
        with mock.patch.object(N, "neutron_prefixes", lambda: [self.real]), \
             mock.patch.object(N, "trash_path", side_effect=AssertionError("moved under an open app")):
            rc, out = _json(N.cmd_prefix_remove, path=self.link, yes=True)
        self.assertEqual(rc, N.EX_RUNNING, out)
        self.assertEqual(out["running"], ["Photoshop.exe"])


if __name__ == "__main__":
    unittest.main()
