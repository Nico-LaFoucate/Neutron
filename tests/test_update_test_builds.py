#!/usr/bin/env python3
"""Two beta.44 fixes (2026-11-28, cli44c; DECISIONS C703/C704/C726):

  * `neutron runtime install --manifest <file>` in a home with no runtime installed refused ("no runtime version:
    none installed and NEUTRON_WINE_VERSION unset") BEFORE reading the manifest, although the manifest names its
    version. A manifest now supplies it; the refusal stays for no --version, no manifest and nothing installed.
  * Plain `neutron update` moved every prefix whose stamp differed to Latest, which silently undid a tester's test
    build (C704: his prefixes on lab builds 225 and 230 went to Latest 231). It now leaves a prefix alone when the
    runtime its stamp names is NEWER than the release update installed, or a test build that was never published,
    and names it with the command that moves it. The normal path is unchanged: a prefix on an older release, or on
    an older published pre-release (the 227/231 notes promise update takes testers back), moves.

Nothing here starts wine: runtimes are folders with a bin/wine and a share/wine/wine.inf whose mtime is the stamp.

Run:  python3 tests/test_update_test_builds.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import contextlib
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import types
import unittest
from unittest import mock

_CLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli():
    spec = importlib.util.spec_from_loader(
        "neutron_cli_testbuilds", importlib.machinery.SourceFileLoader("neutron_cli_testbuilds", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()


def _fake_dist(d, version):
    """A neutron-wine tarball + manifest (file:// url) in `d`; returns the manifest path."""
    root = f"neutron-wine-{version}"
    src = os.path.join(d, "src", root)
    os.makedirs(os.path.join(src, "bin"))
    os.makedirs(os.path.join(src, "share", "wine"))
    with open(os.path.join(src, "bin", "wine"), "w") as f:
        f.write("#!/bin/sh\n")
    open(os.path.join(src, "share", "wine", "wine.inf"), "w").close()
    tarball = os.path.join(d, root + ".tar.xz")
    with tarfile.open(tarball, "w:xz") as t:
        t.add(src, arcname=root)
    with open(tarball, "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    man = {"name": "neutron-wine", "version": version, "artifact": root + ".tar.xz",
           "sha256": sha,
           "url": "file://" + tarball, "unpack_root": root}
    mp = os.path.join(d, root + ".manifest.json")
    with open(mp, "w") as f:
        json.dump(man, f)
    return mp


class RuntimeInstallManifestInEmptyHome(unittest.TestCase):
    def _run(self, home, *args, env_extra=None):
        env = dict(os.environ, HOME=home, XDG_DATA_HOME=os.path.join(home, "share"),
                   XDG_CONFIG_HOME=os.path.join(home, "config"), XDG_CACHE_HOME=os.path.join(home, "cache"))
        env.pop("NEUTRON_WINE_VERSION", None)
        env.update(env_extra or {})
        r = subprocess.run([sys.executable, _CLI, "--json", "runtime", "install", *args],
                           capture_output=True, text=True, env=env, timeout=120)
        return r, json.loads(r.stdout.strip().splitlines()[-1])

    def test_a_manifest_supplies_the_version_when_nothing_is_installed(self):
        with tempfile.TemporaryDirectory() as t:
            mp = _fake_dist(os.path.join(t, "dist"), "11.10-233")
            r, out = self._run(os.path.join(t, "home"), "--manifest", mp)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual((out["status"], out["version"]), ("installed", "11.10-233"))
            rt = os.path.join(t, "home", "share", "neutron", "runtimes", "neutron-wine-11.10-233")
            self.assertTrue(os.path.isfile(os.path.join(rt, "bin", "wine")))
            # a manifest's own download (file://, not a GitHub release) is a test build
            with open(os.path.join(rt, N.RUNTIME_ORIGIN_FILE)) as f:
                self.assertEqual(json.load(f)["origin"], "local")
            r, out = self._run(os.path.join(t, "home"), "--manifest", mp)
            self.assertEqual((r.returncode, out["status"]), (0, "already-installed"))

    def test_still_refuses_with_no_version_no_manifest_and_nothing_installed(self):
        with tempfile.TemporaryDirectory() as t:
            r, out = self._run(os.path.join(t, "home"))
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("pass --version", out["reason"])

    def test_refuses_a_manifest_that_names_no_version_when_nothing_is_installed(self):
        with tempfile.TemporaryDirectory() as t:
            mp = _fake_dist(os.path.join(t, "dist"), "11.10-233")
            with open(mp) as f:
                man = json.load(f)
            del man["version"]
            with open(mp, "w") as f:
                json.dump(man, f)
            r, out = self._run(os.path.join(t, "home"), "--manifest", mp)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("the manifest names none", out["reason"])

    def test_the_release_channel_marks_its_runtime_published(self):
        with tempfile.TemporaryDirectory() as t:
            dist = os.path.join(t, "dist")
            _fake_dist(dist, "11.10-232")
            rtdir = os.path.join(t, "runtimes")
            with mock.patch.object(N, "NEUTRON_RUNTIMES_DIR", rtdir), \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                ver, status = N._install_runtime(types.SimpleNamespace(json=True), dist)
            self.assertEqual((ver, status), ("11.10-232", "installed"))
            with open(os.path.join(rtdir, "neutron-wine-11.10-232", N.RUNTIME_ORIGIN_FILE)) as f:
                self.assertEqual(json.load(f)["origin"], "published")


class RuntimesOnDisk(unittest.TestCase):
    """Runtimes as folders (STAMPS: version -> wine.inf mtime, ORIGIN: install records) and prefixes stamped for
    them; _update runs _reprovision_prefixes + _prefixes_behind with a fake `prefix provision`. No tests here."""

    STAMPS = {}
    ORIGIN = {}

    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.rt = os.path.join(self.t, "runtimes")
        for v, stamp in self.STAMPS.items():
            d = os.path.join(self.rt, f"neutron-wine-{v}")
            os.makedirs(os.path.join(d, "bin"))
            os.makedirs(os.path.join(d, "share", "wine"))
            open(os.path.join(d, "bin", "wine"), "w").close()
            inf = os.path.join(d, "share", "wine", "wine.inf")
            open(inf, "w").close()
            os.utime(inf, (stamp, stamp))
            if v in self.ORIGIN:
                with open(os.path.join(d, N.RUNTIME_ORIGIN_FILE), "w") as f:
                    json.dump({"version": v, "origin": self.ORIGIN[v]}, f)
        self.prefixes = {}

    def tearDown(self):
        import shutil
        shutil.rmtree(self.t, ignore_errors=True)

    def _prefix(self, on):
        p = os.path.join(self.t, "pfx-" + on)
        os.makedirs(os.path.join(p, "drive_c"), exist_ok=True)
        with open(os.path.join(p, ".update-timestamp"), "w") as f:
            f.write("%d\r\n" % self.STAMPS[on])
        self.prefixes[on] = p
        return p

    def _update(self, *on, keep_test_builds=True, online=False, published=None, latest="11.10-232", pins=None):
        for v in on:
            self._prefix(v)
        apps = os.path.join(self.t, "apps")
        os.makedirs(apps, exist_ok=True)
        for v, pin in (pins or {}).items():       # a menu entry for the prefix on `v` that pins `pin`
            with open(os.path.join(apps, "neutron-photoshop-%s.desktop" % v), "w") as f:
                f.write("[Desktop Entry]\nExec=env NEUTRON_WINE_VERSION=%s neutron launch photoshop --prefix %s\n"
                        % (pin, self.prefixes[v]))
        calls = []

        def run(cmd, env=None, **_k):        # `prefix provision` re-stamps the prefix onto the runtime it was given
            calls.append((cmd[-1], env.get("NEUTRON_WINE_VERSION")))
            with open(os.path.join(cmd[-1], ".update-timestamp"), "w") as f:
                f.write("%d\r\n" % self.STAMPS[env["NEUTRON_WINE_VERSION"]])
            for e in os.listdir(apps):        # ... and re-pins its menu entries
                path = os.path.join(apps, e)
                with open(path) as f:
                    text = f.read()
                if cmd[-1] in text:
                    with open(path, "w") as f:
                        f.write(re.sub(r"NEUTRON_WINE_VERSION=\S+", "NEUTRON_WINE_VERSION=" + env["NEUTRON_WINE_VERSION"],
                                       text))
            return subprocess.CompletedProcess(cmd, 0)
        with mock.patch.object(N, "NEUTRON_RUNTIMES_DIR", self.rt), mock.patch.object(N, "APPS_DIR", apps), \
                mock.patch.object(N, "neutron_prefixes", lambda: list(self.prefixes.values())), \
                mock.patch.object(N, "_running_app_ids", lambda _p: []), \
                mock.patch.object(N, "_running_program_ids", lambda _p: []), \
                mock.patch.object(N, "_third_party_names", lambda _p: []), \
                mock.patch.object(N, "mudhut_busy", lambda _p: None), \
                mock.patch.object(N, "_gh_runtime_release_exists", lambda v: (published or {}).get(v)), \
                mock.patch.object(N.subprocess, "run", run):
            step = N._reprovision_prefixes(latest, True, keep_test_builds=keep_test_builds, online=online)
            behind = N._prefixes_behind(latest, [x["prefix"] for x in step["left"]])
        return step, calls, behind



class UpdateLeavesTestBuilds(RuntimesOnDisk):
    """_reprovision_prefixes with runtimes on disk: Latest 11.10-232 (what update just installed)."""

    STAMPS = {"11.10-231": 1001, "11.10-231.2": 1001, "11.10-232": 1002, "11.10-232.2": 1002,
              "11.10-233": 1003, "11.10-233b": 1004, "11.10-230": 1005, "11.10-227.1": 1006,
              "11.10-229": 1007}
    ORIGIN = {"11.10-231": "published", "11.10-232": "published", "11.10-233": "local",
              "11.10-230": "local", "11.10-227.1": "published"}     # 233b, 231.2, 232.2, 229: no record

    def test_the_normal_path_moves_prefixes_on_an_older_release(self):
        # 231 shares its stamp with 231.2 (no record): GitHub says 231.2 is a release, so either way it moves.
        # Offline (`update --from`) nothing could tell which, and the prefix is left (GitHubCannotTell).
        step, calls, _ = self._update("11.10-231", online=True, published={"11.10-231.2": True})
        self.assertEqual(step["moved"], [self.prefixes["11.10-231"]])
        self.assertEqual(calls, [(self.prefixes["11.10-231"], "11.10-232")])
        self.assertEqual(step["left"], [])

    def test_an_older_published_pre_release_still_moves(self):
        # the 227 / 231 release notes: "If you tried one of the test builds, `neutron update` moves the prefixes"
        step, _, _ = self._update("11.10-227.1")
        self.assertEqual(step["moved"], [self.prefixes["11.10-227.1"]])

    def test_a_test_build_newer_than_latest_is_left_alone_and_named(self):
        step, calls, behind = self._update("11.10-231", "11.10-233", "11.10-233b", online=True,
                                           published={"11.10-231.2": True})
        self.assertEqual(calls, [(self.prefixes["11.10-231"], "11.10-232")])
        left = {x["runtime"]: x for x in step["left"]}
        self.assertEqual(set(left), {"11.10-233", "11.10-233b"})
        self.assertIn("newer than 11.10-232", left["11.10-233"]["why"])
        # the newest installed runtime is 233, so a plain provision would pick it: the command pins Latest
        self.assertEqual(left["11.10-233"]["command"],
                         "NEUTRON_WINE_VERSION=11.10-232 neutron prefix provision " + self.prefixes["11.10-233"])
        self.assertIn("left on a test build", step["detail"])
        self.assertTrue(step["ok"])
        self.assertEqual(behind, [], "a left prefix is not listed again as on an older runtime")

    def test_an_unpublished_lab_build_older_than_latest_is_left_alone(self):
        # C704: his prefixes on lab builds 225 and 230 were moved to Latest 231
        step, calls, _ = self._update("11.10-230")
        self.assertEqual(calls, [])
        self.assertEqual(step["left"][0]["runtime"], "11.10-230")
        self.assertIn("not a published release", step["left"][0]["why"])

    def test_a_same_stamp_pre_release_stays_as_before(self):
        step, calls, _ = self._update("11.10-232.2")
        self.assertEqual((calls, step["moved"], step["left"]), ([], [], []))

    def _forget_origin(self, v):
        """The record GitHub's clear answer leaves (_runtime_published), so the next case asks again."""
        try:
            os.remove(os.path.join(self.rt, f"neutron-wine-{v}", N.RUNTIME_ORIGIN_FILE))
        except FileNotFoundError:
            pass
        self.prefixes.clear()

    def test_an_unrecorded_release_github_decides_and_cannot_tell_leaves_it(self):
        # installed before the record existed (or copied in by hand, like his 225)
        step, _, _ = self._update("11.10-229", online=True, published={"11.10-229": False})
        self.assertEqual([x["runtime"] for x in step["left"]], ["11.10-229"])
        self._forget_origin("11.10-229")
        step, _, _ = self._update("11.10-229", online=True, published={"11.10-229": True})
        self.assertEqual(step["moved"], [self.prefixes["11.10-229"]])
        self._forget_origin("11.10-229")
        # 12-09 (C1112): GitHub could not tell, or `update --from` (offline) did not ask: left, never moved
        for online in (True, False):
            step, calls, behind = self._update("11.10-229", online=online, published={})
            self.assertEqual((calls, step["moved"], behind), ([], [], []))
            self.assertEqual([x["runtime"] for x in step["left"]], ["11.10-229"])
            self.assertIn("maybe a test build", step["left"][0]["why"])
            self.assertEqual(step["left"][0]["command"],       # 233 is installed and newer: Latest is pinned
                             "NEUTRON_WINE_VERSION=11.10-232 neutron prefix provision " + self.prefixes["11.10-229"])
            self._forget_origin("11.10-229")

    def test_runtime_version_moves_every_prefix(self):
        step, calls, _ = self._update("11.10-233", "11.10-230", keep_test_builds=False)
        self.assertEqual(sorted(c[0] for c in calls), sorted(self.prefixes.values()))
        self.assertEqual(step["left"], [])

    def test_a_menu_pin_names_the_runtime_when_runtimes_share_a_stamp(self):
        # 231 (published) and 231.2 share a stamp; with Latest 11.10-231.1 the pin decides newer-or-not
        p = self._prefix("11.10-231")
        apps = os.path.join(self.t, "apps")
        os.makedirs(apps)
        with open(os.path.join(apps, "neutron-photoshop-x.desktop"), "w") as f:
            f.write("[Desktop Entry]\nExec=env NEUTRON_WINE_VERSION=11.10-231 neutron launch photoshop --prefix %s\n" % p)
        with mock.patch.object(N, "NEUTRON_RUNTIMES_DIR", self.rt), mock.patch.object(N, "APPS_DIR", apps):
            self.assertIsNone(N._left_on_test_build(p, "11.10-231.1"))
            os.remove(os.path.join(apps, "neutron-photoshop-x.desktop"))
            self.assertEqual(N._left_on_test_build(p, "11.10-231.1")["runtime"], "11.10-231.2")


class CutOffBetweenStampAndMenuEntries(RuntimesOnDisk):
    """2026-12-30 (cli65): a provision stopped between Wine's stamp and the menu entries leaves entries that start the
    runtime from before, and `launch` refuses them. An update finishes it: on Latest as any prefix that is behind, and
    now also in a prefix it leaves on another runtime (a test build; or the newest release while GitHub cannot be
    reached, when update knows only the runtime recorded before), which it used to pass over with its dead entries."""

    STAMPS = {"11.10-276": 3001, "11.10-278": 3002, "11.10-279": 3003, "11.10-279x": 3003}
    ORIGIN = {"11.10-276": "published", "11.10-278": "published", "11.10-279": "published", "11.10-279x": "local"}

    def _cut_off(self, on, pin, marker=True):
        p = self._prefix(on)
        if marker:
            N._mark_provision_incomplete(p, True, on)
        return p, {on: pin}

    def test_on_latest_the_next_update_finishes_it(self):
        for marker in (True, False):
            p, pins = self._cut_off("11.10-278", "11.10-276", marker)
            step, calls, behind = self._update(latest="11.10-278", pins=pins)
            self.assertEqual((calls, step["moved"], behind), ([(p, "11.10-278")], [p], []))
            self.assertEqual(self._pins(p), ["11.10-278"])

    def test_on_a_runtime_update_leaves_it_is_finished_there(self):
        for marker in (True, False):                 # False: cut off by a CLI from before the marker
            p, pins = self._cut_off("11.10-279", "11.10-276", marker)
            os.rename(os.path.join(self.rt, "neutron-wine-11.10-279x"), os.path.join(self.t, "away"))
            try:
                step, calls, behind = self._update(latest="11.10-278", pins=pins)
            finally:
                os.rename(os.path.join(self.t, "away"), os.path.join(self.rt, "neutron-wine-11.10-279x"))
            self.assertEqual(calls, [(p, "11.10-279")])
            self.assertEqual((step["ok"], step["finished"], step["moved"], behind), (True, [p], [], []))
            self.assertEqual([x["runtime"] for x in step["left"]], ["11.10-279"])
            self.assertIn("finished what was cut off", step["detail"])
            self.assertEqual(self._pins(p), ["11.10-279"])

    def test_the_runtime_it_was_being_moved_to_is_the_one_it_gets(self):
        # 279 and the test build 279x share a stamp: the note in the prefix tells them apart, both ways
        p, pins = self._cut_off("11.10-279", "11.10-276")
        step, calls, _ = self._update(latest="11.10-279", pins=pins)
        self.assertEqual((calls, step["left"]), ([(p, "11.10-279")], []))
        N._mark_provision_incomplete(p, True, "11.10-279x")
        step, calls, _ = self._update(latest="11.10-278", pins=pins)
        self.assertEqual(calls, [(p, "11.10-279x")])
        self.assertEqual([x["runtime"] for x in step["left"]], ["11.10-279x"])

    def test_one_that_is_open_waits_and_says_so(self):
        p, pins = self._cut_off("11.10-279", "11.10-276")
        with mock.patch.object(N, "_busy_for_provision", lambda _p: ["photoshop"]):
            step, calls, _ = self._update(latest="11.10-278", pins=pins)
        self.assertEqual((calls, [x["prefix"] for x in step["skipped"]]), ([], [p]))

    def test_a_whole_prefix_on_a_test_build_is_not_touched(self):
        self._prefix("11.10-279")
        step, calls, _ = self._update(latest="11.10-278", pins={"11.10-279": "11.10-279"})
        self.assertEqual((calls, step["finished"], len(step["left"])), ([], [], 1))

    def _pins(self, p):
        with mock.patch.object(N, "APPS_DIR", os.path.join(self.t, "apps")):
            return N._menu_pins(p)


class PointReleases(RuntimesOnDisk):
    """2026-12-03 (DECISIONS C908/C909): with the hotfix 11.10-238.1 as Latest, CLI beta.44 installed it and moved
    no prefix: the version regex had no point, so 238.1 was never installed/newest/default, and 238.1 kept 238's
    wine.inf mtime, so no prefix showed a stamp mismatch and the menu entries stayed pinned to 238. `runtime list`
    called it, and the published pre-releases 231.1/231.2/217.2, "not a released build", so prune kept them."""

    STAMPS = {"11.10-238": 2001, "11.10-238.1": 2001, "11.10-239": 2002, "11.10-238ic": 2001, "11.10-239sd": 2002,
              "11.10-gpufix": 2003}
    ORIGIN = {"11.10-238": "published", "11.10-238.1": "published", "11.10-239": "published"}

    def _installed(self):
        with mock.patch.object(N, "NEUTRON_RUNTIMES_DIR", self.rt):
            return N._installed_runtime_versions()

    def test_point_releases_order_between_numbers_and_lab_builds_never_count(self):
        self.assertEqual(self._installed(), ["11.10-239", "11.10-238.1", "11.10-238"])
        import shutil
        shutil.rmtree(os.path.join(self.rt, "neutron-wine-11.10-239"))
        self.assertEqual(self._installed()[0], "11.10-238.1")
        with mock.patch.object(N, "NEUTRON_RUNTIMES_DIR", self.rt), mock.patch.dict(os.environ):
            os.environ.pop("NEUTRON_WINE_VERSION", None)
            self.assertEqual(N._default_wine_version(), "11.10-238.1")

    def test_version_tuples(self):
        self.assertEqual(N._runtime_release_tuple("11.10-238.1"), (11, 10, 238, 1))
        self.assertTrue((11, 10, 238) < N._runtime_release_tuple("11.10-238.1") < (11, 10, 239))
        for lab in ("11.10-238ic", "11.10-239sd", "11.10-gpufix", "11.10-perf-test", "11.10-238.1b", "", None):
            self.assertIsNone(N._runtime_release_tuple(lab), lab)
        self.assertGreaterEqual(N._runtime_release_tuple("11.10-238.1"), N.LRC_LAYERS_MIN_RUNTIME)

    def test_the_12_03_case_a_same_stamp_point_release_moves_and_repins(self):
        step, calls, behind = self._update("11.10-238", latest="11.10-238.1", pins={"11.10-238": "11.10-238"})
        self.assertEqual(calls, [(self.prefixes["11.10-238"], "11.10-238.1")])
        self.assertEqual((step["moved"], step["left"], behind), ([self.prefixes["11.10-238"]], [], []))

    def test_same_stamp_and_already_pinned_is_left_as_is(self):
        step, calls, behind = self._update("11.10-238", latest="11.10-238.1", pins={"11.10-238": "11.10-238.1"})
        self.assertEqual((calls, step["moved"], behind), ([], [], []))

    def test_a_same_stamp_lab_build_pin_is_left_on_its_test_build(self):
        step, calls, behind = self._update("11.10-239", latest="11.10-239", pins={"11.10-239": "11.10-239sd"})
        self.assertEqual(calls, [])
        self.assertEqual([x["runtime"] for x in step["left"]], ["11.10-239sd"])
        self.assertEqual(behind, [])

    def test_runtime_version_back_to_the_base_repins_too(self):
        step, calls, _ = self._update("11.10-238", latest="11.10-238", keep_test_builds=False,
                                      pins={"11.10-238": "11.10-238.1"})
        self.assertEqual(calls, [(self.prefixes["11.10-238"], "11.10-238")])

    def test_from_dir_picks_the_newest_manifest_by_version(self):
        with tempfile.TemporaryDirectory() as t:
            dist = os.path.join(t, "dist")
            for v in ("11.10-238", "11.10-238.1", "11.10-238ic"):
                _fake_dist(dist, v)
            rtdir = os.path.join(t, "runtimes")
            with mock.patch.object(N, "NEUTRON_RUNTIMES_DIR", rtdir), \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                ver, status = N._install_runtime(types.SimpleNamespace(json=True), dist)
            self.assertEqual((ver, status), ("11.10-238.1", "installed"))


class GitHubCannotTell(RuntimesOnDisk):
    """12-09 (DECISIONS C1112): plain `neutron update` moved his ~/.premiere2025 from the lab build 225 (no install
    record, no GitHub release) to 246, although every earlier update had left it (C706, C1010, C1038, C1072). The
    release check is one GitHub request; anything but a 404 (a rate limit, a 5xx, no network) read "cannot tell",
    and "cannot tell" moved the prefix as before. Now it is left, the line says why and names the command that moves
    it. A clear answer is recorded in the runtime folder, so later updates do not ask again.
    Here the REAL _gh_runtime_release_exists runs against a fake urlopen."""

    STAMPS = {"11.10-225": 3001, "11.10-246": 3002}
    ORIGIN = {"11.10-246": "published"}             # 225: copied in by hand, no record (as on his machine)

    def setUp(self):
        super().setUp()
        N._gh_runtime_release_exists.cache_clear()
        getattr(N, "_gh_run_reset", lambda: None)()
        getattr(N, "_GH_RELEASE_CHECK_FAILED", {}).clear()     # (getattr: the same test runs on older CLIs)
        self.asked = []

    def _github(self, answer):
        """A fake urlopen: `answer` is an HTTP code (200 = the release exists) or an exception to raise."""
        import urllib.error

        def urlopen(req, timeout=None):
            self.asked.append(req.full_url)
            if isinstance(answer, Exception):
                raise answer
            if answer != 200:
                hdrs = {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "0"} if answer in (403, 429) else {}
                raise urllib.error.HTTPError(req.full_url, answer, "x", hdrs, None)
            return mock.MagicMock()
        return mock.patch("urllib.request.urlopen", urlopen)

    def _update_real(self, answer, online=True):
        """_update with the REAL release check answering through a fake GitHub (_update otherwise replaces the
        check with a lookup in `published`)."""
        real = N._gh_runtime_release_exists

        class GitHub(dict):                         # `published or {}` in _update: never empty
            def __bool__(self_):
                return True

            def get(self_, v, default=None):
                return real(v)
        with self._github(answer):
            return self._update("11.10-225", online=online, latest="11.10-246", published=GitHub())

    def _origin(self):
        try:
            with open(os.path.join(self.rt, "neutron-wine-11.10-225", N.RUNTIME_ORIGIN_FILE)) as f:
                return json.load(f)["origin"]
        except FileNotFoundError:
            return None

    def test_rate_limit_leaves_the_prefix_and_says_why(self):
        step, calls, behind = self._update_real(403)
        # The API, then (#76: it refused) the release's manifest on github.com, which its limit does not count;
        # here that answers 403 too.
        self.assertEqual(len(self.asked), 2)
        self.assertTrue(self.asked[0].endswith("/releases/tags/v11.10-225"))
        self.assertEqual(self.asked[1], "https://github.com/%s/releases/download/v11.10-225/"
                                        "neutron-wine-11.10-225.manifest.json" % N.NEUTRON_WINE_REPO)
        self.assertEqual((calls, step["moved"], behind), ([], [], []), "C1112: the prefix must not move")
        left = step["left"][0]
        self.assertEqual((left["prefix"], left["runtime"], left["latest"]),
                         (self.prefixes["11.10-225"], "11.10-225", "11.10-246"))
        self.assertIn("maybe a test build", left["why"])
        self.assertIn("limit on requests", left["why"])
        self.assertEqual(left["command"], "neutron prefix provision " + self.prefixes["11.10-225"])
        self.assertIsNone(self._origin(), "no answer, nothing recorded")

    def test_server_error_and_no_network_leave_it_too(self):
        import urllib.error
        for answer, words in ((502, "GitHub answered 502"),
                              (urllib.error.URLError("timed out"), "could not reach GitHub (timed out)")):
            N._gh_runtime_release_exists.cache_clear()
            getattr(N, "_gh_run_reset", lambda: None)()
            self.prefixes.clear()
            step, calls, _ = self._update_real(answer)
            self.assertEqual((calls, step["moved"]), ([], []), words)
            self.assertIn(words, step["left"][0]["why"])

    def test_update_from_a_folder_does_not_ask_and_leaves_it(self):
        step, calls, _ = self._update_real(200, online=False)
        self.assertEqual((self.asked, calls), ([], []))
        self.assertIn("--from", step["left"][0]["why"])

    def test_404_leaves_it_and_records_a_test_build(self):
        step, calls, _ = self._update_real(404)
        self.assertEqual(calls, [])
        self.assertIn("not a published release", step["left"][0]["why"])
        self.assertEqual(self._origin(), "local")
        # the next update does not depend on GitHub: it cannot answer at all now, and the prefix is still left
        N._gh_runtime_release_exists.cache_clear()
        getattr(N, "_gh_run_reset", lambda: None)()
        self.prefixes.clear()
        self.asked.clear()
        step, calls, _ = self._update_real(403)
        self.assertEqual((self.asked, calls), ([], []))
        self.assertIn("not a published release", step["left"][0]["why"])

    def test_a_published_release_moves_and_is_recorded(self):
        step, calls, _ = self._update_real(200)
        self.assertEqual(calls, [(self.prefixes["11.10-225"], "11.10-246")])
        self.assertEqual((step["moved"], step["left"]), ([self.prefixes["11.10-225"]], []))
        self.assertEqual(self._origin(), "published")

    def test_the_summary_line_names_the_command(self):
        step, _, _ = self._update_real(403)
        args = types.SimpleNamespace(json=False, install_prereqs=False, yes=False, from_dir=None, no_ntsync=True,
                                     no_mudhut=True, no_collider=True, runtime_version=None, progress=False)
        out = _run_update(args, cli_latest=N.CLI_VERSION, prefixes_step=step)
        p = self.prefixes["11.10-225"]
        self.assertIn(f"{p} left on 11.10-225, maybe a test build (whether it is a published release is unknown: "
                      "GitHub's limit on requests from this network is used up for now): run "
                      f"neutron prefix provision {p} to move it to 11.10-246", out)


def _run_update(args, cli_latest, prefixes_step=None, fetched=None, repo=None):
    """cmd_setup(updating=True) with every piece that downloads or boots wine replaced. Returns stdout."""
    from contextlib import redirect_stdout
    out = io.StringIO()
    fetched = [] if fetched is None else fetched
    step = prefixes_step or {"step": "prefixes", "ok": True, "moved": [], "left": []}
    with tempfile.TemporaryDirectory() as t, \
            mock.patch.dict(os.environ, {"NEUTRON_POST_UPDATE": "0"}), \
            mock.patch.object(N, "NEUTRON_REPO", repo or t), \
            mock.patch.multiple(N, _setup_checks=mock.Mock(return_value=([], [])),   # one block: Python before 3.15 allows 20
                                prereq_plan=mock.Mock(return_value={}),
                                _plan_with_ntsync=mock.Mock(return_value={}),
                                _kwin_home_rule_remove=mock.Mock(return_value=False)), \
            mock.patch.object(N, "_installed", return_value={"neutron_wine": "11.10-246", "cli": N.CLI_VERSION}), \
            mock.patch.object(N, "_save_installed"), \
            mock.patch.object(N, "_gh_latest", return_value={"version": cli_latest, "assets": {}}), \
            mock.patch.object(N, "_fetch_piece", side_effect=lambda piece, dest, *a, **k: fetched.append(piece)), \
            mock.patch.object(N, "_install_cli", return_value=("/x/bin/neutron", N.CLI_VERSION)), \
            mock.patch.object(N, "_link_on_path", return_value="linked"), \
            mock.patch.object(N, "_install_runtime", return_value=("11.10-246", "already-installed")), \
            mock.patch.object(N, "ms_fetch", return_value={"ok": True, "fetched": [], "present": []}), \
            mock.patch.object(N, "_record_start_menu_programs_everywhere", return_value={}), \
            mock.patch.object(N, "_reprovision_prefixes", return_value=step), \
            mock.patch.object(N, "_restore_kept_prefixes", return_value=None), \
            mock.patch.object(N, "neutron_prefixes", return_value=[]), \
            mock.patch.object(N, "event"), \
            redirect_stdout(out):
        rc = N.cmd_setup(args, updating=True)
    assert rc == N.EX_OK, out.getvalue()
    return out.getvalue()


class RequestedRuntimeNotInstalled(unittest.TestCase):
    """Tool review N34: `neutron update --runtime-version 11.10-999` with a typo, no network or a CLI too old for it
    failed to install that runtime and then moved every prefix, test builds included, to the one recorded before."""

    def _update(self, version, result):
        calls, out = [], io.StringIO()
        saved = {}
        args = types.SimpleNamespace(json=True, install_prereqs=False, yes=False, from_dir=None, no_ntsync=True,
                                     no_mudhut=True, no_collider=True, runtime_version=version, progress=False)

        def reprovision(v, *_a, **k):
            calls.append((v, k))
            self.on_record = dict(saved)              # what an update cut off here leaves behind
            return {"step": "prefixes", "ok": True, "moved": [], "left": []}
        with tempfile.TemporaryDirectory() as t, contextlib.redirect_stdout(out), \
                mock.patch.dict(os.environ, {"NEUTRON_POST_UPDATE": "0"}), \
                mock.patch.object(N, "NEUTRON_REPO", t), mock.patch.object(N, "NEUTRON_DATA_DIR", t), \
                mock.patch.multiple(N, _setup_checks=mock.Mock(return_value=([], [])),   # one block: Python before 3.15 allows 20
                                    prereq_plan=mock.Mock(return_value={}),
                                    _plan_with_ntsync=mock.Mock(return_value={}),
                                    _kwin_home_rule_remove=mock.Mock(return_value=False)), \
                mock.patch.object(N, "_installed", return_value={"neutron_wine": "11.10-256", "installed_at": "x"}), \
                mock.patch.object(N, "_installed_runtime_versions", return_value=["11.10-256"]), \
                mock.patch.object(N, "_save_installed", side_effect=saved.update), \
                mock.patch.object(N, "_gh_latest", return_value={"version": N.CLI_VERSION, "assets": {}}), \
                mock.patch.object(N, "_install_cli", return_value=("/x/bin/neutron", N.CLI_VERSION)), \
                mock.patch.object(N, "_link_on_path", return_value="linked"), \
                mock.patch.object(N, "_install_runtime", side_effect=result), \
                mock.patch.object(N, "ms_fetch", return_value={"ok": True, "fetched": [], "present": []}), \
                mock.patch.object(N, "_record_start_menu_programs_everywhere", return_value={}), \
                mock.patch.object(N, "_reprovision_prefixes", side_effect=reprovision), \
                mock.patch.object(N, "_prefixes_behind", return_value=[{"prefix": "/p"}]):
            N.cmd_setup(args, updating=True)
        return json.loads(out.getvalue().strip().splitlines()[-1]), calls, saved

    def test_no_prefix_moves_when_the_requested_runtime_is_not_there(self):
        newer = N.RuntimeNeedsNewerCli({"ok": False, "min_cli": "9.9.9", "reason": "needs a newer CLI", "hint": "update"})
        for failure in (RuntimeError("cannot fetch/parse manifest"), newer):
            with self.subTest(failure=type(failure).__name__):
                out, calls, saved = self._update("11.10-999", failure)
                self.assertEqual(calls, [])
                step = next(s for s in out["steps"] if s["step"] == "prefixes")
                self.assertEqual(step["moved"], [])
                self.assertIn("11.10-999", step["detail"])
                self.assertEqual(out["prefixes_on_older_runtimes"], [], "it would tell to move them back by hand")
                self.assertEqual(saved["neutron_wine"], "11.10-256")

    def test_the_new_runtime_is_on_record_before_a_prefix_is_touched(self):
        # 2026-12-30, real Wine: an update killed while it moved a prefix to 11.10-279 left "11.10-278" on record. The
        # next one had no network, took 279 for "a test build newer than 11.10-278" and named the command to go back.
        self._update(None, lambda *_a: ("11.10-258", "installed"))
        self.assertEqual(self.on_record, {"neutron_wine": "11.10-258", "cli": N.CLI_VERSION, "installed_at": "x"})

    def test_the_requested_runtime_and_a_plain_update_still_move_them(self):
        _out, calls, _ = self._update("11.10-258", lambda *_a: ("11.10-258", "installed"))
        self.assertEqual([(v, k["keep_test_builds"]) for v, k in calls], [("11.10-258", False)])
        _out, calls, _ = self._update(None, RuntimeError("no network"))
        self.assertEqual([(v, k["keep_test_builds"]) for v, k in calls], [("11.10-256", True)])


class CliNeverDowngrades(unittest.TestCase):
    """12-09 (r246rel clean room N): a tester on the published PRE-release 1.0.0-beta.49 ran `neutron update` and was
    taken BACK to beta.48, the release GitHub marks Latest (pre-releases never are): update installed Latest
    whenever it differed from the running version. A newer running CLI is kept now, and the step says so."""

    ARGS = types.SimpleNamespace(json=True, install_prereqs=False, yes=False, from_dir=None, no_ntsync=True,
                                 no_mudhut=True, no_collider=True, runtime_version=None, progress=False)

    def _cli_step(self, running, latest):
        fetched = []
        with mock.patch.object(N, "CLI_VERSION", running):
            out = _run_update(self.ARGS, cli_latest=latest, fetched=fetched)
        return next(s for s in json.loads(out)["steps"] if s["step"] == "cli"), fetched

    def test_a_pre_release_newer_than_latest_is_kept(self):
        step, fetched = self._cli_step("1.0.0-beta.49", "1.0.0-beta.48")
        self.assertEqual(fetched, [], "beta.49 must not be replaced by beta.48")
        self.assertEqual(step["version"], "1.0.0-beta.49")
        self.assertIn("kept: newer than the latest release (1.0.0-beta.48)", step["note"])

    def test_an_older_cli_is_updated(self):
        step, fetched = self._cli_step("1.0.0-beta.48", "1.0.0-beta.49")
        self.assertEqual(fetched, ["cli"])
        self.assertEqual(step["version"], "1.0.0-beta.49")
        self.assertIn("updated", step["note"])

    def test_the_same_version_is_left_as_is(self):
        step, fetched = self._cli_step("1.0.0-beta.48", "1.0.0-beta.48")
        self.assertEqual(fetched, [])
        self.assertNotIn("note", step)

    def test_version_order(self):
        k = N._release_version_key
        order = ["0.9.9", "1.0.0-beta.2", "1.0.0-beta.9", "1.0.0-beta.10", "1.0.0-beta.48", "1.0.0-beta.49",
                 "1.0.0-rc.1", "1.0.0", "v1.0.1", "1.1.0", "10.0.0"]
        self.assertEqual(sorted(order, key=k), order)
        self.assertEqual(k("v1.0.0-beta.49"), k("1.0.0-beta.49"))


if __name__ == "__main__":
    unittest.main()
