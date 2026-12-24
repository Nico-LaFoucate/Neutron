#!/usr/bin/env python3
"""Which processes count as open in a prefix (2026-12-23).

  * A prefix reached through a symlink (the prefixes folder moved to a bigger drive and linked back, a symlinked
    /home): an app started through one spelling of the path is open under every spelling. `update` re-provisioned and
    `prefix remove` moved such a prefix under a running app.
  * Only Wine's processes: a browser, viewer or editor an app opened inherits the app's WINEPREFIX, and the full
    teardown killed it.
  * `apps` tells two apps with one file name apart: Lightroom and Lightroom Classic are both Lightroom.exe, and so are
    two years of Photoshop. Collider's Force quit on one card closed the other app.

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
import shutil
import subprocess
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


IPCBROKER = "C:\\Program Files (x86)\\Common Files\\Adobe\\Adobe Desktop Common\\IPCBox\\AdobeIPCBroker.exe"


class NativePrograms(Case):
    def setUp(self):
        super().setUp()
        self.prefix = os.path.join(self.tmp, "pfx")
        os.makedirs(os.path.join(self.prefix, "drive_c"))

    def run_as(self, exe_name, argv):
        """A copy of `sleep` called `exe_name`, started with `argv`: what /proc/<pid>/exe and comm say is its name."""
        exe = os.path.join(self.tmp, exe_name)
        shutil.copy("/usr/bin/sleep", exe)
        p = subprocess.Popen(argv, executable=exe, env=dict(os.environ, WINEPREFIX=self.prefix))
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p.pid

    def test_only_wine_processes_are_listed(self):
        browser = _spawn(self, self.prefix, "/usr/lib/firefox/firefox")
        viewer = _spawn(self, self.prefix, "okular")
        self.assertEqual(self.pids(self.prefix) & {browser, viewer}, set())
        wine = {_spawn(self, self.prefix, PHOTOSHOP), _spawn(self, self.prefix, "HarmonyPremium.exe"),
                # `wine <file>` keeps the path it was given; a name without .exe is known by the loader it runs from.
                _spawn(self, self.prefix, self.prefix + "/drive_c/Tool/tool.exe"),
                self.run_as("wine-preloader", ["winecfg", "60"]), self.run_as("wine64", ["wine64", "60"]),
                self.run_as("wineserver", ["/opt/wine/bin/wineserver", "60"])}
        self.assertEqual(self.pids(self.prefix), wine)

    def test_a_loader_whose_runtime_was_removed(self):
        pid = self.run_as("wine-preloader", ["winecfg", "60"])
        os.remove(os.path.join(self.tmp, "wine-preloader"))
        self.assertEqual(self.pids(self.prefix), {pid})

    def test_full_teardown_leaves_a_browser_alone(self):
        browser = subprocess.Popen(["sleep", "60"], env=dict(os.environ, WINEPREFIX=self.prefix))
        self.addCleanup(browser.wait)
        self.addCleanup(browser.kill)
        helper = subprocess.Popen([IPCBROKER, "60"], executable="/usr/bin/sleep",
                                  env=dict(os.environ, WINEPREFIX=self.prefix))
        self.addCleanup(helper.kill)
        with mock.patch.object(N, "resolve_wine", lambda: (None, False)):
            _rc, out = _json(N.cmd_teardown, prefix=self.prefix, app=None, force=False, grace=1)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["killed"], 1)
        self.assertEqual(helper.wait(timeout=5), -9)
        self.assertIsNone(browser.poll(), "teardown killed a Linux program that only inherited WINEPREFIX")


CLASSIC = ADOBE + "Adobe Lightroom Classic\\Lightroom.exe"
LIGHTROOM = ADOBE + "Adobe Lightroom CC\\lightroom.exe"


class AppsRunning(Case):
    """`neutron apps` (what Collider's cards show and act on) names the process of exactly that installed copy."""

    def setUp(self):
        super().setUp()
        self.prefix = os.path.join(self.tmp, "pfx")

    def running(self, prefix=None):
        _rc, out = _json(N.cmd_apps, prefix=prefix or self.prefix)
        return {a["id"]: a["pid"] for a in out["apps"] if a["running"] or a["pid"]}

    def test_lightroom_and_lightroom_classic(self):
        _install(self.prefix, CLASSIC)
        _install(self.prefix, LIGHTROOM)
        classic = _spawn(self, self.prefix, CLASSIC)
        self.assertEqual(self.running(), {"lightroom": classic})
        lightroom = _spawn(self, self.prefix, LIGHTROOM)
        self.assertEqual(self.running(), {"lightroom": classic, "lightroomcc": lightroom})

    def test_the_other_lightroom_alone(self):
        _install(self.prefix, CLASSIC)
        _install(self.prefix, LIGHTROOM)
        lightroom = _spawn(self, self.prefix, LIGHTROOM)
        self.assertEqual(self.running(), {"lightroomcc": lightroom})

    def test_an_older_year_is_not_the_newest_one(self):
        old = PHOTOSHOP.replace("2026", "2025")
        _install(self.prefix, PHOTOSHOP)
        _install(self.prefix, old)
        _spawn(self, self.prefix, old)
        self.assertEqual(self.running(), {})
        new = _spawn(self, self.prefix, PHOTOSHOP)
        self.assertEqual(self.running(), {"photoshop": new})

    def test_however_the_program_was_named(self):
        linux_path = _install(self.prefix, PHOTOSHOP)
        for argv0 in (linux_path, PHOTOSHOP.upper(), PHOTOSHOP.replace("\\", "/"), "\\\\?\\" + PHOTOSHOP):
            with self.subTest(argv0):
                p = subprocess.Popen([argv0, "60"], executable="/usr/bin/sleep",
                                     env=dict(os.environ, WINEPREFIX=self.prefix))
                try:
                    self.assertEqual(self.running(), {"photoshop": p.pid})
                finally:
                    p.kill()
                    p.wait()

    def test_a_helper_given_the_apps_path_is_not_the_app(self):
        _install(self.prefix, PHOTOSHOP)
        p = subprocess.Popen([ADOBE + "Adobe Photoshop 2026\\Crash Processor.exe", "-c", "sleep 60; true", PHOTOSHOP],
                             executable="/bin/sh", env=dict(os.environ, WINEPREFIX=self.prefix), start_new_session=True)
        self.addCleanup(p.wait)
        self.addCleanup(os.killpg, p.pid, 9)
        self.assertEqual(self.running(), {})


if __name__ == "__main__":
    unittest.main()
