#!/usr/bin/env python3
"""What `prefix provision` answers when a step failed, and when it must not start at all (tool review, 2026-12-23).

N5: the full provision always ended {"ok": true}, exit 0. A wineboot that failed or ran past its limit, Microsoft files
that could not be downloaded and a damaged runtime DLL were only visible in one step of a long report, so `update`,
Collider and Mud Hut said the prefix was ready.
N7: two provisions of one prefix, or two setups/updates, ran at once: the second closed the first one's Wine session in
the middle of wineboot or a Microsoft installer, and both reported success.
N6: provision went ahead with an Adobe app open, or while Mud Hut installed one, and replaced the DLLs under it. `update`
printed that very command for the prefixes it had skipped because an app was open. Mud Hut's own calls pass: it calls
`neutron prefix provision` while it holds its lock on the prefix.

Nothing here starts Wine: every step of the recipe that would is replaced, and `wine` is a shell script.
Run:  python3 tests/test_provision_guards.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import contextlib
import fcntl
import importlib.machinery
import importlib.util
import inspect
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest import mock

_CLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
VER = "11.10-256"


def _load_cli(env):
    with mock.patch.dict(os.environ, env):
        os.environ.pop("NEUTRON_WINE_VERSION", None)
        os.environ.pop("NEUTRON_WINE", None)
        spec = importlib.util.spec_from_loader("neutron_cli_pg", importlib.machinery.SourceFileLoader("neutron_cli_pg", _CLI))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod


class Base(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="neutron-provguard-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.env = {"HOME": self.home, "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
                    "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
                    "XDG_CACHE_HOME": os.path.join(self.home, ".cache")}
        self.cli = _load_cli(self.env)
        self.rt = os.path.join(self.cli.NEUTRON_RUNTIMES_DIR, "neutron-wine-" + VER)
        os.makedirs(os.path.join(self.rt, "bin"))
        os.makedirs(os.path.join(self.rt, "share", "wine"))
        self.wine = os.path.join(self.rt, "bin", "wine")
        self.wine_exits(0)
        inf = os.path.join(self.rt, "share", "wine", "wine.inf")
        open(inf, "w").close()
        os.utime(inf, (5000, 5000))
        self.p = self.prefix("Adobe")

    def wine_exits(self, code):
        """A wine that does nothing but leave a mark in the prefix when it ran."""
        with open(self.wine, "w") as f:
            f.write('#!/bin/sh\necho "$@" >> "$WINEPREFIX/wine-ran"\nexit %d\n' % code)
        os.chmod(self.wine, 0o755)

    def prefix(self, name, stamp=5000):
        p = os.path.join(self.home, "Neutron-Prefixes", name)
        os.makedirs(os.path.join(p, "drive_c", "windows"))
        for f in ("system.reg", "user.reg"):
            open(os.path.join(p, f), "w").close()
        with open(os.path.join(p, ".update-timestamp"), "w") as f:
            f.write("%d\r\n" % stamp)
        return p

    # Every step of the recipe that runs Wine or reads the machine, with an answer that says it worked.
    STEPS = {
        "wineserver_wait": True, "registry_to_disk": "exited", "_end_provision_session": None, "reg_set": True,
        "provision_graphics_driver": "wayland", "write_font_replacement": True,
        "install_microsoft": {"step": "microsoft", "ok": True}, "stage_natives": {"step": "natives", "ok": True},
        "ensure_photoshop_caption": "present", "ensure_indesign_menu_win10": [], "ensure_photoshop_wintab": [],
        "ensure_lightroom_system_dpi": "present", "ensure_acrobat_protected_mode_off": "present",
        "ensure_upi_system_db": "present", "provision_photoshop_detection": None, "seed_adobe_clean": {"ok": True},
        "register_prefix_fonts": 0, "ensure_ui_font_substitutes": {"ok": True}, "ensure_gdiplus_cjk_links": {"ok": True},
        "ensure_system_text_settings": {"ok": True}, "_repair_roman_defaults": ([], [], False),
        "_ms_core_fonts_status": (["arial.ttf"] * 6, []), "install_corefonts": False,
        "_roman_default_status": [("arial.ttf", "real", None)],
        "register_app_desktop_entries": {"entries": [], "programs": [], "caches": {}, "superseded": [], "file_icons": 0,
                                         "claimed_types": []},
        "register_webview2": ("154.0.4258.62", "microsoft"),
        "install_mono_gecko": {"mono": {"status": "present"}, "gecko": {"arches": ["x86_64: present"]}},
        "register_mshtml": {"ok": True}, "apply_theme": {"ok": True}, "post_update_work": None,
    }

    def provision(self, *argv, env=None, **steps):
        """`prefix provision` with STEPS, changed by `steps`. Returns (exit code, its JSON)."""
        buf = io.StringIO()
        ps = [mock.patch.object(self.cli, n, return_value=v) for n, v in {**self.STEPS, **steps}.items()]
        for p in ps:
            p.start()
        try:
            with mock.patch.dict(os.environ, {**self.env, "NEUTRON_WINE_VERSION": VER, **(env or {})}), \
                    mock.patch.object(self.cli, "resolve_wine", return_value=(self.wine, True)), redirect_stdout(buf):
                try:
                    rc = self.cli.main(["--json", "prefix", "provision", *(argv or (self.p,))])
                except SystemExit as e:
                    rc = e.code
        finally:
            for p in ps:
                p.stop()
        return rc, json.loads(buf.getvalue().strip().splitlines()[-1])

    def ran(self, p=None):
        return os.path.exists(os.path.join(p or self.p, "wine-ran"))


class FailedSteps(Base):
    NATIVES = {"step": "natives", "ok": False, "detail": "neutron-wine-11.10-256 is damaged (system32/d3d11.dll)"}

    def incomplete(self, p=None):
        return self.cli._provision_incomplete(p or self.p)

    def test_all_steps_done_is_ok(self):
        rc, out = self.provision()
        self.assertEqual((rc, out["ok"], out["failed_steps"]), (0, True, []), out)
        self.assertNotIn("reason", out)
        self.assertFalse(self.incomplete())

    def test_a_failed_required_step_is_not_ok(self):
        for name, step, fix in (
                ("microsoft", {"step": "microsoft", "ok": False, "detail": "could not download the Microsoft components"},
                 "install_microsoft"), ("natives", self.NATIVES, "stage_natives")):
            with self.subTest(step=name):
                rc, out = self.provision(**{fix: step})
                self.assertEqual((rc, out["ok"]), (1, False), out)
                self.assertEqual(out["failed_steps"], [{"step": name, "detail": step["detail"]}])
                self.assertIn(step["detail"], out["reason"])
                self.assertTrue(self.incomplete(), "the next update must try again")
        self.assertEqual(self.provision()[0], 0)
        self.assertFalse(self.incomplete(), "a complete provision clears it")

    def test_missing_core_fonts_are_not_ok(self):
        rc, out = self.provision(_ms_core_fonts_status=([], ["arial.ttf"]))
        self.assertEqual((rc, [f["step"] for f in out["failed_steps"]]), (1, ["ms_core_fonts"]))

    def test_a_wineboot_that_fails_or_never_ends_in_an_existing_prefix_is_not_ok(self):
        self.wine_exits(1)
        rc, out = self.provision()
        self.assertEqual((rc, out["ok"], out["failed_steps"][0]["step"]), (1, False, "init"), out)
        self.assertIn("exited with 1", out["reason"])
        self.assertTrue(self.incomplete())
        self.wine_exits(0)
        real = subprocess.run

        def run(cmd, *a, **k):
            if "wineboot" in cmd:
                raise subprocess.TimeoutExpired(cmd, k["timeout"])
            return real(cmd, *a, **k)
        with mock.patch.object(self.cli.subprocess, "run", run):
            rc, out = self.provision()
        self.assertEqual((rc, out["failed_steps"][0]["step"]), (1, "init"))
        self.assertIn("10 minutes", out["reason"])

    def slow_start(self, sleeps, say, limit):
        """A provision whose first Wine start takes `sleeps` seconds: (exit code, its JSON lines)."""
        with open(self.wine, "w") as f:
            f.write('#!/bin/sh\n[ "$1" = wineboot ] && exec sleep %s\nexit 0\n' % sleeps)
        buf = io.StringIO()
        patches = [mock.patch.object(self.cli, n, return_value=v) for n, v in self.STEPS.items()]
        patches += [mock.patch.object(self.cli, "FIRST_START_SAY", say), mock.patch.object(self.cli, "FIRST_START_LIMIT", limit),
                    mock.patch.object(self.cli, "resolve_wine", return_value=(self.wine, True)),
                    mock.patch.dict(os.environ, {**self.env, "NEUTRON_WINE_VERSION": VER})]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        begun = time.monotonic()
        with redirect_stdout(buf):
            try:
                rc = self.cli.main(["--json", "--progress", "prefix", "provision", self.p])
            except SystemExit as e:
                rc = e.code
        self.took = time.monotonic() - begun
        return rc, [json.loads(line) for line in buf.getvalue().splitlines()]

    def notes(self, lines):
        return [e["msg"] for e in lines if e.get("event") == "note" and "Still working" in e["msg"]]

    def test_the_first_start_has_ten_minutes_and_a_word_after_two(self):
        self.assertEqual((self.cli.FIRST_START_SAY, self.cli.FIRST_START_LIMIT), (120, 600))

    def test_a_slow_first_start_says_so_once_and_succeeds(self):
        rc, lines = self.slow_start(1.5, say=0.2, limit=30)          # seven times the wait: still one message
        self.assertEqual((rc, lines[-1]["ok"]), (0, True), lines[-1])
        self.assertEqual(len(self.notes(lines)), 1, lines)
        stages = [(e.get("event"), e.get("stage")) for e in lines]
        self.assertLess(stages.index(("progress", "init")), stages.index(("note", "init")))
        self.assertLess(stages.index(("note", "init")), stages.index(("progress", "graphics")))

    def test_a_normal_first_start_says_nothing(self):
        rc, lines = self.slow_start(0, say=5, limit=30)
        self.assertEqual((rc, self.notes(lines)), (0, []))

    def test_a_first_start_that_never_ends_fails_at_the_limit(self):
        rc, lines = self.slow_start(60, say=0.2, limit=1)
        self.assertLess(self.took, 30)
        self.assertEqual((rc, lines[-1]["ok"], lines[-1]["failed_steps"][0]["step"]), (1, False, "init"), lines[-1])
        self.assertIn("ran longer than", lines[-1]["reason"])
        self.assertEqual(len(self.notes(lines)), 1)
        self.assertTrue(self.incomplete())

    def test_mud_huts_provision_waits_for_a_whole_slow_one(self):
        with mock.patch.object(self.cli, "_called_by_mudhut", return_value=True), \
                mock.patch.object(self.cli, "_lock_folder", return_value=False) as lock:
            self.assertEqual(self.provision()[0], self.cli.EX_RUNNING)
        self.assertGreater(lock.call_args.kwargs["wait"], self.cli.FIRST_START_LIMIT + 300)

    def test_a_prefix_taken_off_the_list_can_be_added_again(self):
        """Its folder was on a drive that was not plugged in when `prefix remove` took it off the list (2026-12-26)."""
        self.assertEqual(self.provision()[0], 0)
        away = self.p + "-unplugged"
        os.rename(self.p, away)
        buf = io.StringIO()
        with mock.patch.dict(os.environ, self.env), redirect_stdout(buf):
            self.assertEqual(self.cli.main(["--json", "prefix", "remove", self.p, "--yes"]), 0)
        self.assertEqual(json.loads(buf.getvalue())["add_again"], "neutron prefix provision " + self.p)
        os.rename(away, self.p)
        self.assertEqual(self.cli.neutron_prefixes(), [])
        self.assertEqual(self.provision()[0], 0)
        self.assertEqual(self.cli.neutron_prefixes(), [self.p])

    def test_an_optional_step_is_named_and_stays_ok(self):
        # No WebView2 (offline): the apps run, the sign-in window does not. Said, not a failed provision.
        rc, out = self.provision(register_webview2=(None, "offline"))
        self.assertEqual((rc, out["ok"], [f["step"] for f in out["failed_steps"]]), (0, True, ["webview2"]))

    def test_a_whole_runtime_from_before_the_bundled_dlls_is_no_failure(self):
        # Mud Hut provisions with the prefix's own runtime: an old one would fail every Adobe update there.
        real = self.cli.stage_natives
        with mock.patch.object(self.cli, "_runtime_damage", return_value=None):
            step = real(self.wine, self.p)
        self.assertFalse(step["ok"])
        rc, out = self.provision(stage_natives=step)
        self.assertEqual((rc, out["ok"], [f["step"] for f in out["failed_steps"]]), (0, True, ["natives"]), out)
        self.assertFalse(self.incomplete())
        step = real(self.wine, self.p)                       # this one is no whole runtime: its natives.json is gone
        rc, out = self.provision(stage_natives=step)
        self.assertEqual((rc, out["ok"]), (1, False), out)

    def test_overrides_that_were_not_written_are_a_failure(self):
        # Without its overrides the prefix starts Wine's own DLLs instead of the ones just copied.
        d = os.path.join(self.rt, "share", "neutron")
        os.makedirs(d)
        with open(os.path.join(d, "natives.json"), "w") as f:
            json.dump({"files": []}, f)
        for ok in (True, False):
            with self.subTest(reg_import=ok), mock.patch.object(self.cli, "reg_import", return_value=ok), \
                    mock.patch.object(self.cli, "ms_fetch", return_value={"ok": True, "fetched": []}), \
                    mock.patch.object(self.cli, "vc14_missing", return_value=[]), \
                    mock.patch.object(self.cli, "MS_FILES", {}):
                for step in (self.cli.stage_natives(self.wine, self.p), self.cli.install_microsoft(self.wine, self.p)):
                    self.assertEqual(step["ok"], ok, step)
                    self.assertEqual("overrides could not be written" in step.get("detail", ""), not ok)

    def test_microsoft_only_does_not_fail_on_a_slow_wineboot(self):
        # Mud Hut runs it before Adobe's installer and stops when it fails; its full provision afterwards reports.
        self.wine_exits(1)
        rc, out = self.provision("--microsoft-only", self.p)
        self.assertEqual((rc, out["ok"]), (0, True), out)
        rc, out = self.provision("--microsoft-only", self.p, install_microsoft={"step": "microsoft", "ok": False, "detail": "x"})
        self.assertEqual((rc, out["ok"]), (1, False), out)

    # --- update ---------------------------------------------------------------------------------------------------
    def update(self, answers):
        """_reprovision_prefixes with `prefix provision` answering `answers[prefix]` (exit code, JSON)."""
        calls = []

        def run(cmd, stdout=None, **_k):
            p = cmd[-1]
            calls.append(p)
            rc, out = answers[p]
            os.write(stdout.fileno(), b"Wine says hello\n" + json.dumps(out).encode() + b"\n")
            return subprocess.CompletedProcess(cmd, rc)
        with mock.patch.object(self.cli.subprocess, "run", run), mock.patch.dict(os.environ, self.env), \
                mock.patch.object(self.cli, "neutron_prefixes", return_value=[self.p]), \
                mock.patch.object(self.cli, "_prefix_procs", return_value=[]):
            return self.cli._reprovision_prefixes(VER, True, keep_test_builds=True), calls

    def test_update_says_what_failed_and_tries_again_next_time(self):
        self.provision(stage_natives=self.NATIVES)                  # left the runtime's stamp in the prefix
        bad = (1, {"ok": False, "reason": "natives: damaged", "failed_steps": [{"step": "natives", "detail": "damaged"}]})
        step, calls = self.update({self.p: bad})
        self.assertEqual(calls, [self.p], "a prefix whose last provision failed was skipped as up to date")
        self.assertEqual((step["ok"], step["failed"], step["moved"]), (False, [self.p], []))
        self.assertIn("natives: damaged", step["detail"])
        self.assertIn(self.p, step["detail"])

    def test_update_names_an_optional_step_that_failed(self):
        self.provision(stage_natives=self.NATIVES)
        step, _ = self.update({self.p: (0, {"ok": True, "failed_steps": [{"step": "webview2", "detail": "offline"}]})})
        self.assertEqual((step["ok"], step["moved"]), (True, [self.p]))
        self.assertIn("webview2: offline", step["detail"])

    def test_a_provision_that_never_ends_does_not_stop_the_update(self):
        self.provision(stage_natives=self.NATIVES)
        with mock.patch.object(self.cli.subprocess, "run", side_effect=subprocess.TimeoutExpired("neutron", 1800)), \
                mock.patch.object(self.cli, "neutron_prefixes", return_value=[self.p]), \
                mock.patch.object(self.cli, "_prefix_procs", return_value=[]):
            step = self.cli._reprovision_prefixes(VER, True, keep_test_builds=True)
        self.assertEqual((step["ok"], step["failed"]), (False, [self.p]))
        self.assertIn("30 minutes", step["detail"])

    def slow_update(self, as_json, progress, seconds=2.5, say=0.2):
        """An update whose one prefix has a slow Wine start, `prefix provision` being a real process of the real CLI
        with STEPS' answers. Returns (the prefixes step, stdout lines, stderr)."""
        with open(self.wine, "w") as f:
            f.write('#!/bin/sh\ncase "$1" in wineboot) sleep %s;; esac\nexit 0\n' % seconds)
        with open(_CLI) as f:
            head, tail = f.read().rsplit('\nif __name__ == "__main__":', 1)
        child = os.path.join(self.home, "neutron-child")
        fakes = "\n".join("%s = lambda *_a, _r=%r, **_k: _r" % (n, v) for n, v in self.STEPS.items())
        with open(child, "w") as f:
            f.write("%s\n%s\nFIRST_START_SAY = %s\nresolve_wine = lambda *_a: (%r, True)\n"
                    'if __name__ == "__main__":%s' % (head, fakes, say, self.wine, tail))
        self.cli._mark_provision_incomplete(self.p, True)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {**self.env, "NEUTRON_POST_UPDATE": "0"}), \
                mock.patch.object(self.cli, "__file__", child), \
                mock.patch.object(self.cli, "neutron_prefixes", return_value=[self.p]), \
                redirect_stdout(out), contextlib.redirect_stderr(err):
            step = self.cli._reprovision_prefixes(VER, as_json, keep_test_builds=True,
                                                  args=SimpleNamespace(json=as_json, progress=progress))
        return step, out.getvalue().splitlines(), err.getvalue()

    def test_update_says_that_wine_is_still_working(self):
        step, out, err = self.slow_update(False, False)
        self.assertEqual((step["ok"], step["moved"]), (True, [self.p]), step)
        self.assertEqual((out, err.count(self.cli.STILL_WORKING)), ([], 1), err)
        step, out, _err = self.slow_update(True, True)
        self.assertTrue(step["ok"], step)
        self.assertEqual([json.loads(line) for line in out],
                         [{"event": "note", "stage": "prefixes", "msg": self.cli.STILL_WORKING}])

    def test_update_says_nothing_when_wine_is_quick_or_nobody_listens(self):
        self.assertNotIn(self.cli.STILL_WORKING, self.slow_update(False, False, seconds=0, say=30)[2])
        step, out, err = self.slow_update(True, False)
        self.assertEqual((step["ok"], out, err.count(self.cli.STILL_WORKING)), (True, [], 0))

    def test_update_leaves_a_complete_prefix_alone(self):
        self.provision()
        step, calls = self.update({})
        self.assertEqual((calls, step["ok"]), ([], True))


class Locks(Base):
    def held_elsewhere(self, folder):
        """Another process holds the lock of `folder` (the kernel drops it when that process ends)."""
        os.makedirs(folder, exist_ok=True)
        r, w = os.pipe()
        child = subprocess.Popen([sys.executable, "-c", "import fcntl,os,sys,time\n"
                                  "fcntl.flock(os.open(sys.argv[1], os.O_RDONLY), fcntl.LOCK_EX)\n"
                                  "os.write(int(sys.argv[2]), b'x')\ntime.sleep(60)", folder, str(w)], pass_fds=(w,))
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        os.close(w)
        self.assertEqual(os.read(r, 1), b"x")
        os.close(r)
        return child

    def test_a_second_provision_of_the_prefix_is_refused(self):
        with mock.patch.object(self.cli, "cmd_teardown") as teardown:
            child = self.held_elsewhere(self.p)
            rc, out = self.provision()
            self.assertEqual((rc, out["ok"]), (self.cli.EX_RUNNING, False), out)
            self.assertIn("already being set up", out["reason"])
            self.assertFalse(self.ran(), "wine was started beside the other provision")
            teardown.assert_not_called()
            other = self.prefix("Programs")
            self.assertEqual(self.provision(other)[0], 0, "another prefix is not affected")
            child.kill()
            child.wait()
            self.assertEqual(self.provision()[0], 0, "a dead holder leaves no lock")

    def test_the_lock_leaves_no_file_behind(self):
        self.provision()
        self.assertFalse([n for n in os.listdir(self.p) if "lock" in n])

    def test_a_provision_makes_the_prefix_busy_for_update_and_launch(self):
        self.held_elsewhere(self.p)
        self.assertEqual(self.cli._busy_for_provision(self.p), ["Neutron, setting this prefix up"])
        buf = io.StringIO()
        with mock.patch.dict(os.environ, self.env), redirect_stdout(buf), self.assertRaises(SystemExit) as e:
            self.cli.main(["--json", "launch", "photoshop", "--prefix", self.p])
        self.assertEqual(e.exception.code, self.cli.EX_RUNNING)
        self.assertIn("being set up", json.loads(buf.getvalue())["reason"])

    def test_a_second_setup_update_or_runtime_install_is_refused(self):
        self.held_elsewhere(self.cli.NEUTRON_DATA_DIR)
        no = ["--no-mudhut", "--no-collider", "--no-ntsync"]
        for argv in (["setup", *no], ["update", *no], ["runtime", "install", "--version", "11.10-999"]):
            buf = io.StringIO()
            with self.subTest(argv=argv), mock.patch.dict(os.environ, self.env), redirect_stdout(buf), \
                    mock.patch.object(self.cli, "_setup_checks", return_value=([], [])), \
                    mock.patch.object(self.cli, "prereq_plan", return_value={}), \
                    mock.patch.object(self.cli, "_plan_with_ntsync", return_value={}), \
                    mock.patch.object(self.cli, "_install_cli", side_effect=AssertionError("started")), \
                    mock.patch.object(self.cli, "_gh_latest", side_effect=AssertionError("started")), \
                    mock.patch.object(self.cli, "ms_fetch", side_effect=AssertionError("started")), \
                    mock.patch.object(self.cli, "_download", side_effect=AssertionError("started")):
                with self.assertRaises(SystemExit) as e:
                    self.cli.main(["--json", *argv])
                self.assertEqual(e.exception.code, self.cli.EX_RUNNING)
                self.assertIn("Another Neutron setup or update is running", json.loads(buf.getvalue())["reason"])

    def test_what_a_provision_started_does_not_keep_the_lock(self):
        # Wine's server and services outlive the command that started them.
        code = ("import importlib.machinery, importlib.util, subprocess, sys;"
                "l = importlib.machinery.SourceFileLoader('n', sys.argv[1]);"
                "n = importlib.util.module_from_spec(importlib.util.spec_from_loader('n', l)); l.exec_module(n);"
                "assert n._lock_folder(sys.argv[2]);"
                "print(subprocess.Popen(['sleep', '60'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,"
                " start_new_session=True).pid)")
        r = subprocess.run([sys.executable, "-c", code, _CLI, self.p], env={**os.environ, **self.env},
                           capture_output=True, text=True, timeout=60)
        self.addCleanup(os.kill, int(r.stdout), 9)
        self.assertFalse(self.cli._locked_elsewhere(self.p))

    def refused(self, *argv):
        buf = io.StringIO()
        with mock.patch.dict(os.environ, self.env), redirect_stdout(buf), \
                mock.patch.object(self.cli, "cmd_teardown", side_effect=AssertionError("closed the session")), \
                mock.patch.object(self.cli, "neutron_prefixes", return_value=[self.p]):
            with self.assertRaises(SystemExit) as e:
                self.cli.main(["--json", *argv])
        out = json.loads(buf.getvalue())
        self.assertEqual((e.exception.code, out["ok"]), (self.cli.EX_RUNNING, False), out)
        return out["reason"]

    def test_nothing_is_installed_into_or_removed_from_a_prefix_being_set_up(self):
        self.held_elsewhere(self.p)
        exe = os.path.join(self.home, "setup.exe")
        open(exe, "w").close()
        for argv in (["prefix", "remove", self.p, "--yes"], ["programs", "install", "--prefix", self.p, exe],
                     ["programs", "dotnet", "--prefix", self.p], ["plugins", "install", "--prefix", self.p, exe],
                     ["programs", "remove", "--prefix", self.p, "tool"]):
            with self.subTest(argv=argv[:2]):
                self.assertIn("being set up", self.refused(*argv))
        self.assertIn("setup or update is running", self.refused("uninstall", "--yes", "--delete-prefixes"))
        self.assertTrue(os.path.isdir(os.path.join(self.p, "drive_c")))

    def test_uninstall_and_prune_wait_for_a_setup_or_update(self):
        old = os.path.join(self.cli.NEUTRON_RUNTIMES_DIR, "neutron-wine-11.10-100")
        os.makedirs(os.path.join(old, "bin"))
        open(os.path.join(old, "bin", "wine"), "w").close()
        self.held_elsewhere(self.cli.NEUTRON_DATA_DIR)
        for argv in (["uninstall", "--yes"], ["runtime", "prune", "--yes"]):
            with self.subTest(argv=argv[:2]):
                self.assertIn("setup or update is running", self.refused(*argv))
        self.assertTrue(os.path.isfile(self.wine))
        self.assertTrue(os.path.isdir(old))

    def test_setup_installs_the_runtime_under_its_own_lock(self):
        self.assertTrue(self.cli._lock_folder(self.home))
        self.assertTrue(self.cli._lock_folder(self.home))
        self.assertFalse(self.cli._locked_elsewhere(self.home))


class Busy(Base):
    def mudhut_lock(self):
        d = os.path.join(self.p, ".mudhut")
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, "lock")

    def test_an_open_app_is_named_and_nothing_starts(self):
        for ids, programs, others, names in ((["photoshop"], [], [], "Photoshop"), ([], ["program-tool"], [], "tool"),
                                             ([], [], ["ProductManager.exe"], "ProductManager.exe")):
            for argv in ((self.p,), ("--microsoft-only", self.p)):
                with self.subTest(open=names, argv=argv[:-1]):
                    rc, out = self.provision(*argv, _running_app_ids=ids, _running_program_ids=programs,
                                             _third_party_names=others)
                    self.assertEqual((rc, out["ok"], out["running"]), (self.cli.EX_RUNNING, False, ids + programs + others))
                    self.assertIn(names, out["reason"])
                    self.assertFalse(self.ran())
        self.assertFalse(self.cli._provision_incomplete(self.p))

    def test_refused_while_mud_hut_works_in_the_prefix(self):
        with open(self.mudhut_lock(), "w") as f:
            child = subprocess.Popen(["flock", "-x", "-o", f.name, "sleep", "30"])
            self.addCleanup(child.wait)
            self.addCleanup(child.kill)
        for _ in range(100):
            if self.cli.mudhut_busy(self.p) is not None:
                break
            time.sleep(0.05)
        rc, out = self.provision()
        self.assertEqual((rc, out["ok"]), (self.cli.EX_RUNNING, False), out)
        self.assertIn("Mud Hut", out["reason"])
        self.assertFalse(self.ran())

    def test_mud_huts_own_call_passes(self):
        # The process that holds the lock is one that started this provision. Here: this test holds it and runs the CLI
        # through a shell, as a wrapper script would. No runtime there, so the answer past the guards is EX_DEP or ours.
        code = ("import importlib.machinery, importlib.util, sys; l = importlib.machinery.SourceFileLoader('n', sys.argv[1]);"
                "n = importlib.util.module_from_spec(importlib.util.spec_from_loader('n', l)); l.exec_module(n);"
                "print(n._called_by_mudhut(sys.argv[2]), n.mudhut_busy(sys.argv[2]) is not None)")

        def ask():
            return subprocess.run(["sh", "-c", '"$@"; true', "x", sys.executable, "-c", code, _CLI, self.p],
                                  env={**os.environ, **self.env}, capture_output=True, text=True, timeout=60).stdout.split()
        with open(self.mudhut_lock(), "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            self.assertEqual(ask(), ["True", "True"])
            self.assertFalse(self.cli._called_by_mudhut(self.prefix("Other")), "only for the prefix it works in")
        self.assertEqual(ask(), ["False", "False"])
        with mock.patch.object(self.cli, "_called_by_mudhut", return_value=True), \
                mock.patch.object(self.cli, "mudhut_busy", return_value={"command": "install"}):
            rc, out = self.provision(_running_app_ids=["photoshop"])
        self.assertEqual((rc, out["ok"]), (0, True), out)

    def test_mud_huts_call_passes_while_another_of_its_files_closes(self):
        # Mud Hut opens and closes files all the time: one that is gone between the listing and the look at it.
        lock, real, seen = os.path.realpath(self.mudhut_lock()), os.readlink, []

        def readlink(path, *a, **k):
            if "/fd/" in str(path):
                seen.append(path)
                if len(seen) == 1:
                    raise FileNotFoundError(path)
                return lock
            return real(path, *a, **k)
        with mock.patch.object(self.cli.os, "readlink", readlink), \
                mock.patch.object(self.cli, "_self_and_ancestors", return_value={os.getpid(), os.getppid()}), \
                mock.patch.object(self.cli.os, "listdir", return_value=["3", "4"]):
            self.assertTrue(self.cli._called_by_mudhut(self.p))

    def test_update_tells_to_close_the_app_not_to_provision(self):
        p = self.prefix("Older", stamp=4000)
        busy = [{"prefix": p, "running": ["photoshop"]}]
        with mock.patch.object(self.cli, "neutron_prefixes", return_value=[p]), mock.patch.dict(os.environ, self.env):
            got = self.cli._prefixes_behind(VER, busy=busy)
            self.assertEqual([(e["prefix"], e["command"], e["running"]) for e in got], [(p, "neutron update", ["photoshop"])])
            self.assertEqual(self.cli._prefixes_behind(VER)[0]["command"], "neutron prefix provision " + p)

    def test_a_dll_is_replaced_never_written_in_place(self):
        # A running app has the old file mapped: writing into it changes the code it runs.
        src, dst = os.path.join(self.home, "new.dll"), os.path.join(self.p, "drive_c", "windows", "d3d11.dll")
        for path, text in ((src, "new"), (dst, "old")):
            with open(path, "w") as f:
                f.write(text)
        with open(dst) as mapped:
            self.cli._copy_into_place(src, dst)
            self.assertEqual(mapped.read(), "old")
        with open(dst) as f:
            self.assertEqual(f.read(), "new")
        with self.assertRaises(OSError):
            self.cli._copy_into_place(os.path.join(self.home, "missing"), dst)
        with mock.patch.object(self.cli.os, "replace", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.cli._copy_into_place(src, dst)
        self.assertEqual(os.listdir(os.path.dirname(dst)), ["d3d11.dll"])
        for fn in (self.cli.stage_natives, self.cli.install_microsoft):
            self.assertNotIn("shutil.copyfile", inspect.getsource(fn))


if __name__ == "__main__":
    unittest.main()
