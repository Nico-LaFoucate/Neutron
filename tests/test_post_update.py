#!/usr/bin/env python3
"""Tests for the post-update work: a new CLI finishes the setup it adds (2026-12-07, r243 "call 2").

`neutron update` is run by the CLI the user has. beta.47's update downloads beta.48 ("this run finishes with the old
version") and moves every prefix to the new runtime with beta.47's provision code, so the prefixes reached 11.10-243
without MFC 4.2 (beta.48's Microsoft step adds it) and beta.48's doctor reported "microsoft-components 2 missing (mfc42,
mfc42u)". beta.48 now completes that itself: the first `launch` / `programs launch` adds what the launched prefix lacks
(quick, capped, never stopping the launch), `update` and `setup` do it for every prefix, `prefix provision` checks; the
marker (POST_UPDATE_MARKER) records the version once no prefix lacks anything. Query commands never do it.

Everything runs on fake prefixes in a temp directory; no wine is started and nothing is downloaded.

Run:  python3 tests/test_post_update.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import contextlib
import importlib.machinery
import importlib.util
import inspect
import io
import json
import os
import shutil
import socket
import tempfile
import unittest
import urllib.error
from unittest import mock

_CLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli():
    spec = importlib.util.spec_from_loader(
        "neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()

MFC = ("mfc42/x86/mfc42.dll", "mfc42/x86/mfc42u.dll")
WINE_STUB = b"MZ" + b"\0" * 62 + b"Wine builtin DLL"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neutron-postupd-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data = os.path.join(self.tmp, "data")
        self.ms = os.path.join(self.tmp, "microsoft")
        os.makedirs(os.path.join(self.ms, "files"))
        for k, (_dl, _m, sha, d, _n) in N.MS_FILES.items():      # the cache holds every file ...
            self._cache(sha)
        self.prefixes = []
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for v in ("NEUTRON_MFC42", "NEUTRON_POST_UPDATE"):
            os.environ.pop(v, None)
        for name, val in (("NEUTRON_DATA_DIR", self.data), ("MICROSOFT_DIR", self.ms),
                          ("POST_UPDATE_MARKER", os.path.join(self.data, "post-update.json")),
                          ("neutron_prefixes", lambda: list(self.prefixes)),
                          ("mudhut_busy", lambda p: None),
                          ("_ms_have", lambda sha: os.path.isfile(os.path.join(self.ms, "files", sha)))):
            p = mock.patch.object(N, name, val)
            p.start()
            self.addCleanup(p.stop)

    def _cache(self, sha):
        with open(os.path.join(self.ms, "files", sha), "w") as f:
            f.write("microsoft " + sha)

    def _uncache(self, key):
        os.remove(os.path.join(self.ms, "files", N.MS_FILES[key][2]))

    def prefix(self, name, lacks=(), overrides=None):
        """A prefix an older CLI provisioned: every Microsoft file with a destination, Microsoft's (not a Wine
        builtin), the overrides in user.reg -- except the `lacks` keys."""
        p = os.path.realpath(os.path.join(self.tmp, name))
        win = os.path.join(p, "drive_c", "windows")
        for k, (_dl, _m, sha, d, n) in N.MS_FILES.items():
            if d and k not in lacks:
                os.makedirs(os.path.join(win, d), exist_ok=True)
                with open(os.path.join(win, d, n), "w") as f:
                    f.write("microsoft " + sha)
        os.makedirs(os.path.join(win, "syswow64"), exist_ok=True)
        ovr = dict(N.MS_OVERRIDES) if overrides is None else overrides
        with open(os.path.join(p, "user.reg"), "w") as f:
            f.write("WINE REGISTRY Version 2\n\n[Software\\\\Wine\\\\DllOverrides] 1733000000\n#time=1\n")
            for n, v in ovr.items():
                f.write(f'"{n}"="{v}"\n')
            f.write("\n[Software\\\\Wine\\\\Other] 1\n\"x\"=\"y\"\n")
        self.prefixes.append(p)
        return p

    def path(self, p, key):
        _dl, _m, _sha, d, n = N.MS_FILES[key]
        return os.path.join(p, "drive_c", "windows", d, n)

    def marker(self):
        try:
            with open(N.POST_UPDATE_MARKER) as f:
                return json.load(f)
        except OSError:
            return None


class Marker(Base):
    def test_pending_without_marker(self):
        self.assertTrue(N.post_update_pending())

    def test_done_for_this_version(self):
        N._post_update_mark_done()
        self.assertEqual(self.marker()["cli"], N.CLI_VERSION)
        self.assertFalse(N.post_update_pending())

    def test_pending_when_an_older_cli_wrote_it(self):
        os.makedirs(self.data)
        with open(N.POST_UPDATE_MARKER, "w") as f:
            json.dump({"cli": "1.0.0-beta.47"}, f)
        self.assertTrue(N.post_update_pending())

    def test_unreadable_marker_is_pending(self):
        os.makedirs(self.data)
        for body in ("{", "[]", '"x"'):
            with open(N.POST_UPDATE_MARKER, "w") as f:
                f.write(body)
            self.assertTrue(N.post_update_pending(), body)

    def test_switch_off(self):
        a = self.prefix("A", lacks=MFC)
        os.environ["NEUTRON_POST_UPDATE"] = "0"
        self.assertFalse(N.post_update_pending())
        self.assertIsNone(N.post_update_work(fix=[a]))
        self.assertIsNone(N.post_update_before_launch("/x/wine", a))
        self.assertFalse(os.path.exists(self.path(a, MFC[0])))
        self.assertIsNone(self.marker())

    def test_done_means_no_work_and_no_scan(self):
        a = self.prefix("A", lacks=MFC)
        N._post_update_mark_done()
        with mock.patch.object(N, "ms_prefix_missing") as scan:
            self.assertIsNone(N.post_update_work(fix=[a]))
            self.assertIsNone(N.post_update_before_launch("/x/wine", a))
        scan.assert_not_called()
        self.assertFalse(os.path.exists(self.path(a, MFC[0])))


class Missing(Base):
    def test_complete_prefix_lacks_nothing(self):
        self.assertEqual(N.ms_prefix_missing(self.prefix("A")), {"files": [], "overrides": []})

    def test_prefix_updated_by_beta47_lacks_mfc42(self):
        self.assertEqual(N.ms_prefix_missing(self.prefix("A", lacks=MFC)), {"files": list(MFC), "overrides": []})

    def test_wine_builtin_is_missing(self):
        a = self.prefix("A")
        key = "d3dcompiler/x64/d3dcompiler_47.dll"
        with open(self.path(a, key), "wb") as f:
            f.write(WINE_STUB)
        self.assertEqual(N.ms_prefix_missing(a)["files"], [key])

    def test_another_build_stays(self):
        """A program's own mfc42.dll (VC6-era setups) and any other build: provision's and doctor's business."""
        a = self.prefix("A")
        for key in (MFC[0], "ucrt/x86/ucrtbase.dll"):
            with open(self.path(a, key), "wb") as f:
                f.write(b"MZ another build")
        self.assertEqual(N.ms_prefix_missing(a)["files"], [])

    def test_mfc42_switched_off(self):
        os.environ["NEUTRON_MFC42"] = "0"
        self.assertEqual(N.ms_prefix_missing(self.prefix("A", lacks=MFC))["files"], [])

    def test_missing_override(self):
        ovr = dict(N.MS_OVERRIDES)
        del ovr["gdiplus"]
        self.assertEqual(N.ms_prefix_missing(self.prefix("A", overrides=ovr))["overrides"], ["gdiplus"])

    def test_override_set_otherwise_stays(self):
        ovr = dict(N.MS_OVERRIDES, gdiplus="builtin")
        self.assertEqual(N.ms_prefix_missing(self.prefix("A", overrides=ovr))["overrides"], [])

    def test_unreadable_user_reg_adds_no_override(self):
        a = self.prefix("A")
        os.remove(os.path.join(a, "user.reg"))
        self.assertEqual(N.ms_prefix_missing(a)["overrides"], [])


class Work(Base):
    def test_update_completes_every_prefix_then_marks(self):
        a, b = self.prefix("A", lacks=MFC), self.prefix("B", lacks=MFC)
        with mock.patch.object(N, "ms_fetch", wraps=N.ms_fetch) as fetch, \
                mock.patch.object(N, "_http_get") as get:
            res = N.post_update_work(fix=[a, b])
        get.assert_not_called()                                   # cached first: nothing downloaded
        self.assertTrue(fetch.called)
        self.assertTrue(res["ok"] and res["completed"], res)
        self.assertEqual(res["added"], {a: ["syswow64/mfc42.dll", "syswow64/mfc42u.dll"],
                                        b: ["syswow64/mfc42.dll", "syswow64/mfc42u.dll"]})
        for p in (a, b):
            for k in MFC:
                with open(self.path(p, k)) as f:
                    self.assertEqual(f.read(), "microsoft " + N.MS_FILES[k][2])
            self.assertEqual(N.ms_prefix_missing(p), {"files": [], "overrides": []})
            self.assertEqual([f for f in os.listdir(os.path.join(p, "drive_c", "windows", "syswow64"))
                              if ".neutron-" in f], [])           # no temp copies left
        self.assertEqual(self.marker()["cli"], N.CLI_VERSION)
        self.assertIsNone(N.post_update_work(fix=[a, b]))         # done: nothing pending

    def test_launch_fixes_its_prefix_only_and_the_marker_waits(self):
        a, b = self.prefix("A", lacks=MFC), self.prefix("B", lacks=MFC)
        res = N.post_update_work(fix=[a], wine="/x/wine", max_download=N.POST_UPDATE_LAUNCH_MAX_DOWNLOAD)
        self.assertTrue(res["ok"])
        self.assertFalse(res["completed"])
        self.assertEqual(res["waiting"], [b])
        self.assertTrue(os.path.isfile(self.path(a, MFC[0])))
        self.assertFalse(os.path.exists(self.path(b, MFC[0])))
        self.assertIsNone(self.marker())
        res = N.post_update_work(fix=[b])                          # B's launch: now every prefix has it
        self.assertTrue(res["completed"])
        self.assertEqual(self.marker()["cli"], N.CLI_VERSION)

    def test_complete_prefixes_mark_without_copying(self):
        """A fresh install (setup by this CLI) or a provision: nothing lacks anything -> marked, nothing written."""
        a = self.prefix("A")
        with mock.patch.object(N, "ms_complete_prefix") as complete:
            res = N.post_update_work()
        complete.assert_not_called()
        self.assertTrue(res["completed"])
        self.assertEqual(self.marker()["cli"], N.CLI_VERSION)
        self.assertEqual(N.ms_prefix_missing(a)["files"], [])

    def test_provision_only_checks_the_others(self):
        self.prefix("A")
        b = self.prefix("B", lacks=MFC)
        res = N.post_update_work()
        self.assertEqual((res["ok"], res["completed"], res["waiting"], res["added"]), (True, False, [b], {}))
        self.assertFalse(os.path.exists(self.path(b, MFC[0])))
        self.assertIsNone(self.marker())

    def test_prefix_mud_hut_installs_into_waits(self):
        a = self.prefix("A", lacks=MFC)
        with mock.patch.object(N, "mudhut_busy", lambda p: {"pid": 1}):
            res = N.post_update_work(fix=[a])
        self.assertEqual(res["waiting"], [a])
        self.assertFalse(os.path.exists(self.path(a, MFC[0])))
        self.assertIsNone(self.marker())

    def test_mfc42_switched_off_marks_without_it(self):
        os.environ["NEUTRON_MFC42"] = "0"
        a = self.prefix("A", lacks=MFC)
        res = N.post_update_work(fix=[a])
        self.assertTrue(res["completed"])
        self.assertFalse(os.path.exists(self.path(a, MFC[0])))

    def test_program_build_of_mfc42_is_never_replaced(self):
        a = self.prefix("A", lacks=(MFC[1],))
        with open(self.path(a, MFC[0]), "wb") as f:
            f.write(b"MZ the program's own mfc42")
        N.post_update_work(fix=[a])
        with open(self.path(a, MFC[0]), "rb") as f:
            self.assertEqual(f.read(), b"MZ the program's own mfc42")
        self.assertTrue(os.path.isfile(self.path(a, MFC[1])))

    def test_missing_override_written_through_the_launch_wine(self):
        ovr = dict(N.MS_OVERRIDES)
        del ovr["gdiplus"]
        a = self.prefix("A", overrides=ovr)
        with mock.patch.object(N, "reg_import", return_value=True) as reg, \
                mock.patch.object(N, "wine_for_prefix") as wfp:
            res = N.post_update_work(fix=[a], wine="/rt/bin/wine")
        wfp.assert_not_called()
        reg.assert_called_once_with("/rt/bin/wine", a, {"HKEY_CURRENT_USER\\Software\\Wine\\DllOverrides":
                                                        {"gdiplus": "native,builtin"}}, tag="neutron-microsoft")
        self.assertEqual(res["added"], {a: ["override gdiplus"]})
        self.assertTrue(res["completed"])

    def test_font_added_registers_the_fonts(self):
        key = next(k for k, v in N.MS_FILES.items() if v[3] == "Fonts")
        a = self.prefix("A", lacks=(key,))
        with mock.patch.object(N, "register_prefix_fonts") as reg, \
                mock.patch.object(N, "wine_for_prefix", return_value=("/rt/bin/wine", None)):
            res = N.post_update_work(fix=[a])
        reg.assert_called_once_with("/rt/bin/wine", a)
        self.assertTrue(res["completed"])

    def test_one_prefix_failing_never_stops_the_others(self):
        a, b = self.prefix("A", lacks=MFC), self.prefix("B", lacks=MFC)
        real = N.ms_complete_prefix

        def boom(p, *a_, **k):
            if p == a:
                raise OSError(28, "No space left on device")
            return real(p, *a_, **k)
        with mock.patch.object(N, "ms_complete_prefix", boom):
            res = N.post_update_work(fix=[a, b])
        self.assertFalse(res["ok"])
        self.assertIn("No space left", res["failed"][a])
        self.assertTrue(os.path.isfile(self.path(b, MFC[0])))
        self.assertIsNone(self.marker())


class Offline(Base):
    def setUp(self):
        super().setUp()
        for k in MFC:                       # beta.47's update never fetched VC6RedistSetup_deu.exe
            if os.path.exists(os.path.join(self.ms, "files", N.MS_FILES[k][2])):
                self._uncache(k)
        p = mock.patch.object(N, "have", lambda tool: True)
        p.start()
        self.addCleanup(p.stop)

    def test_launch_offline_logs_one_line_and_goes_on(self):
        a = self.prefix("A", lacks=MFC)
        err = urllib.error.URLError(OSError(101, "Network is unreachable"))
        logs = []
        with mock.patch.object(N, "_download_once", side_effect=err) as once, \
                mock.patch.object(N.time, "sleep") as sleep, \
                mock.patch.object(N, "log", logs.append):
            res = N.post_update_before_launch("/rt/bin/wine", a, as_json=True)
        self.assertEqual(once.call_count, 1)                     # one short try, no retries
        sleep.assert_not_called()
        self.assertEqual(once.call_args[0][3], N.QUICK_DOWNLOAD["timeout"])
        self.assertFalse(res["ok"])
        self.assertIn("VC6RedistSetup_deu.exe", res["failed"][a])
        line = [m for m in logs if m.startswith("Microsoft components not added")]
        self.assertEqual(len(logs), 1, logs)                      # ONE line, nothing from ms_fetch besides
        self.assertEqual(len(line), 1, logs)
        self.assertIn("the app starts without them", line[0])
        self.assertIn("Network is unreachable", line[0])
        self.assertFalse(os.path.exists(self.path(a, MFC[0])))
        self.assertIsNone(self.marker())                          # the next launch or update tries again
        self.assertTrue(N.post_update_pending())

    def test_name_lookup_failure_is_not_retried_either(self):
        a = self.prefix("A", lacks=MFC)
        err = urllib.error.URLError(socket.gaierror(-3, "Temporary failure in name resolution"))
        with mock.patch.object(N, "_download_once", side_effect=err) as once, \
                mock.patch.object(N.time, "sleep") as sleep, mock.patch.object(N, "log"):
            res = N.post_update_before_launch("/rt/bin/wine", a)
        self.assertEqual(once.call_count, 1)
        sleep.assert_not_called()
        self.assertFalse(res["ok"])

    def test_online_launch_downloads_only_whats_missing(self):
        a = self.prefix("A", lacks=MFC)
        fetched = []

        def fake_fetch(as_json=True, only=None, quick=False):
            fetched.append((sorted(only), quick))
            for k in only:
                self._cache(N.MS_FILES[k][2])
            return {"ok": True, "fetched": sorted(only), "present": [], "failed": {}}
        logs = []
        with mock.patch.object(N, "ms_fetch", fake_fetch), mock.patch.object(N, "log", logs.append):
            res = N.post_update_before_launch("/rt/bin/wine", a)
        self.assertEqual(fetched, [(list(MFC), True)])
        self.assertTrue(res["completed"])
        self.assertIn("Microsoft components added for this version of Neutron: mfc42.dll, mfc42u.dll", logs)

    def test_launch_never_downloads_much(self):
        """A prefix whose Microsoft step never ran (GDI+ = ~107 MB of Windows 7 SP1) waits for `neutron update`."""
        key = "gdiplus/x64/gdiplus.dll"
        a = self.prefix("A", lacks=MFC + (key,))
        self._uncache(key)
        with mock.patch.object(N, "ms_fetch") as fetch, mock.patch.object(N, "log"):
            res = N.post_update_before_launch("/rt/bin/wine", a)
        fetch.assert_not_called()
        self.assertIn("MiB of downloads", res["failed"][a])
        self.assertIn("neutron update", res["failed"][a])

    def test_any_error_never_stops_the_launch(self):
        a = self.prefix("A", lacks=MFC)
        logs = []
        with mock.patch.object(N, "post_update_work", side_effect=RuntimeError("bad")), \
                mock.patch.object(N, "log", logs.append):
            self.assertIsNone(N.post_update_before_launch("/rt/bin/wine", a))
        self.assertEqual(len(logs), 1)
        self.assertIn("the app starts anyway", logs[0])

    def test_quick_download_stops_at_its_deadline(self):
        class Body(io.BytesIO):
            headers = {"Content-Length": str(3 << 20)}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        dest = os.path.join(self.tmp, "dl")
        with mock.patch("urllib.request.urlopen", return_value=Body(b"x" * (3 << 20))):
            with self.assertRaises(TimeoutError):
                N._download("https://example.invalid/f", dest, True, timeout=1, deadline=0, retry=False)


class WhereItRuns(Base):
    def test_query_commands_never_run_it(self):
        a = self.prefix("A", lacks=MFC)
        with mock.patch.object(N, "post_update_work") as work, \
                mock.patch.object(N, "post_update_before_launch") as before, \
                mock.patch.object(N, "ms_complete_prefix") as complete, \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            for argv in (["--json", "prefix", "list"], ["--json", "prefix", "info", a], ["--json", "runtime", "list"],
                         ["prefix", "list"], ["--version"]):
                try:
                    N.main(argv)
                except SystemExit:
                    pass
        work.assert_not_called()
        before.assert_not_called()
        complete.assert_not_called()
        self.assertFalse(os.path.exists(self.path(a, MFC[0])))
        self.assertIsNone(self.marker())

    def test_setup_commands_run_it(self):
        self.assertIn("post_update_before_launch(wine, prefix, args.json)", inspect.getsource(N.cmd_launch))
        self.assertIn("post_update_work(fix=neutron_prefixes()", inspect.getsource(N.cmd_setup))
        self.assertIn("post_update_work(as_json=args.json)", inspect.getsource(N.cmd_prefix_provision))
        self.assertIn("return cmd_launch(args)", inspect.getsource(N.cmd_programs_launch))

    def test_uninstall_removes_the_marker(self):
        self.assertIn("owned.append(POST_UPDATE_MARKER)", inspect.getsource(N.cmd_uninstall))


if __name__ == "__main__":
    unittest.main()
