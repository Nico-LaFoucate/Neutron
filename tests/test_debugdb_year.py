#!/usr/bin/env python3
"""With two yearly versions installed, the live Debug Database is the newest year's (2026-11-14).

After Effects 2027 (27.0) installed beside 2026 (26.0): `launch` starts 2027, but find_debug_databases ranked the
genuine databases by line count before version and picked 26.0 (207 lines) over 27.0 (206), so the DirectX-display
fix and Collider's status went to the 2026 file. The major version now ranks before the key count. The older
26.0-vs-26.3 case still holds: After Effects 2026 keeps a genuine 26.0 database and a 3-line stub at 26.3, and the
marker picks 26.0.

2026-12-30: only the installed years count, and each of them gets its value. The newest settings folder was taken
whatever was installed: with After Effects 2027 removed again and its 27.0 left behind, every launch of 2026 wrote the
value into 27.0. InstalledYears starts from such prefixes.

Nothing here starts wine.

Run:  python3 tests/test_debugdb_year.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import argparse
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_programs as tp                          # noqa: E402


def _db(root, user, subdir, ver, lines, marker=True):
    d = os.path.join(root, "drive_c", "users", user, "AppData", "Roaming", "Adobe", subdir, ver)
    os.makedirs(d, exist_ok=True)
    body = ("AEDebugDatabaseVersion\t1\n" if marker else "") + "".join("Key%d\t0\n" % i for i in range(lines))
    with open(os.path.join(d, "Debug Database.txt"), "w") as f:
        f.write(body)
    return os.path.join(d, "Debug Database.txt")


class DebugDatabaseYear(unittest.TestCase):
    def setUp(self):
        self.cli = tp._load_cli({})
        self.tmp = tempfile.TemporaryDirectory()
        self.p = self.tmp.name
        os.makedirs(os.path.join(self.p, "drive_c", "Program Files", "Adobe", "Adobe After Effects 2026"))

    def tearDown(self):
        self.tmp.cleanup()

    def pick(self):
        return dict((label, path) for label, path, _ in self.cli.find_debug_databases(self.p, "u"))["aftereffects"]

    def install_2027(self):
        os.makedirs(os.path.join(self.p, "drive_c", "Program Files", "Adobe", "Adobe After Effects 2027"))

    def test_newest_year_wins_over_more_keys(self):
        self.install_2027()
        _db(self.p, "u", "After Effects", "26.0", 207)
        new = _db(self.p, "u", "After Effects", "27.0", 206)
        self.assertEqual(self.pick(), new)

    def test_genuine_still_beats_stub_within_one_year(self):
        real = _db(self.p, "u", "After Effects", "26.0", 184)
        _db(self.p, "u", "After Effects", "26.3", 2, marker=False)
        self.assertEqual(self.pick(), real)

    def test_genuine_newest_year_beats_newer_stub(self):
        self.install_2027()
        _db(self.p, "u", "After Effects", "26.0", 184)
        new = _db(self.p, "u", "After Effects", "27.0", 180)
        _db(self.p, "u", "After Effects", "27.1", 2, marker=False)
        self.assertEqual(self.pick(), new)


APPS = {   # label: (install folder, exe below it, settings folder)
    "premiere": ("Adobe Premiere Pro %s", ("Adobe Premiere Pro.exe",), "Premiere Pro"),
    "aftereffects": ("Adobe After Effects %s", ("Support Files", "AfterFX.exe"), "After Effects"),
    "mediaencoder": ("Adobe Media Encoder %s", ("Adobe Media Encoder.exe",), "Adobe Media Encoder"),
}
NVIDIA, AMD = [("0x10de", "nvidia")], [("0x1002", "amdgpu")]


class InstalledYears(unittest.TestCase):
    def setUp(self):
        self.cli = tp._load_cli({})
        self.tmp = tempfile.TemporaryDirectory()
        self.p = self.tmp.name
        os.makedirs(os.path.join(self.p, "drive_c", "users", "u"))
        sys32 = os.path.join(self.p, "drive_c", "windows", "system32")
        os.makedirs(sys32)
        with open(os.path.join(sys32, "dxgi.dll"), "wb") as f:
            f.write(b"MZ...DxgiSwapChain::Present...")       # a runtime that shows Adobe's DirectX display
        self.cli._running_app_ids = lambda prefix: []
        self.gpus(NVIDIA)

    def tearDown(self):
        self.tmp.cleanup()

    def gpus(self, gpus):
        self.cli.drm_gpus = lambda *a, **k: gpus

    def install(self, label, year, exe=True):
        folder, rel, _ = APPS[label]
        path = os.path.join(self.p, "drive_c", "Program Files", "Adobe", folder % year, *rel)
        os.makedirs(os.path.dirname(path))
        if exe:
            open(path, "w").close()
        return path

    def db(self, label, ver, value=None, lines=200, marker=True):
        path = _db(self.p, "u", APPS[label][2], ver, lines, marker)
        if value:
            with open(path, "a") as f:
                f.write("DS.DisableDirectXDisplay\t%s\tfalse\n" % value)
        return path

    def path(self, label, ver):
        return os.path.join(self.p, "drive_c", "users", "u", "AppData", "Roaming", "Adobe", APPS[label][2], ver,
                            "Debug Database.txt")

    def value(self, path):
        with open(path) as f:
            return self.cli._display_fix_value(f.read())

    def launch(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.cli._display_fix_before_launch(self.p)

    def command(self, func):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            func(argparse.Namespace(path=self.p, json=True))
        return json.loads(out.getvalue())

    def doctor(self):
        return {c["name"]: c for c in self.cli.doctor_checks(self.p)}

    def test_leftover_of_a_removed_year_is_ignored_and_kept(self):
        """The measured layout: After Effects 26.0 (real), 26.3 (stub) and the 27.0 of a removed 2027."""
        for label in ("aftereffects", "mediaencoder"):
            with self.subTest(label):
                self.install(label, 2026)
                live = self.db(label, "26.0")
                stub = self.db(label, "26.3", lines=2, marker=False)
                left = self.db(label, "27.0")
                self.launch()
                self.assertEqual([self.value(f) for f in (live, stub, left)], ["true", None, None])

    def test_app_folder_without_its_exe_is_not_installed(self):
        """An uninstall that leaves third-party plug-ins behind keeps the app's folder."""
        self.install("aftereffects", 2026)
        self.install("aftereffects", 2027, exe=False)
        live, left = self.db("aftereffects", "26.0"), self.db("aftereffects", "27.0")
        self.launch()
        self.assertEqual([self.value(live), self.value(left)], ["true", None])

    def test_every_installed_year_gets_its_value(self):
        for label in ("aftereffects", "mediaencoder"):
            with self.subTest(label):
                self.install(label, 2026)
                self.install(label, 2027)
                old, new = self.db(label, "26.0"), self.db(label, "27.0")
                self.launch()
                self.assertEqual([self.value(old), self.value(new)], ["true", "true"])

    def test_each_year_gets_the_value_of_its_own_version(self):
        """Without CUDA After Effects 2025 keeps `true` and 2026 and newer Adobe's default."""
        self.gpus(AMD)
        for year in (2025, 2026, 2027):
            self.install("aftereffects", year)
        a = self.db("aftereffects", "25.0", "false")
        b = self.db("aftereffects", "26.0", "true")
        c = self.db("aftereffects", "27.0", "true")
        self.launch()
        self.assertEqual([self.value(f) for f in (a, b, c)], ["true", "false", "false"])

    def folder(self, label, ver):
        return os.path.dirname(self.path(label, ver))

    def test_never_run_year_beside_used_settings_gets_nothing_before_its_first_start(self):
        """Adobe may offer to take over the older settings only while the new version's folder does not exist."""
        for label, removed in (("aftereffects", False), ("mediaencoder", True), ("premiere", True)):
            with self.subTest(label):
                if not removed:
                    self.install(label, 2024)
                self.install(label, 2025)
                old = self.db(label, "24.0")
                before = open(old).read()
                self.launch()
                self.assertFalse(os.path.exists(self.folder(label, "25.0")))
                if removed:
                    self.assertEqual(open(old).read(), before)
                else:
                    self.assertEqual(self.value(old), "true")
                new = self.db(label, "25.0", "false")                                # its first start wrote this
                self.launch()
                self.assertEqual(self.value(new), "true")

    def test_other_prefs_without_a_database_are_settings_too(self):
        self.install("aftereffects", 2025)
        os.makedirs(self.folder("aftereffects", "24.0"))
        open(os.path.join(self.folder("aftereffects", "24.0"), "Adobe After Effects 24.0 Prefs.txt"), "w").close()
        self.launch()
        self.assertFalse(os.path.exists(self.folder("aftereffects", "25.0")))

    def test_the_file_is_still_created_when_no_year_has_settings(self):
        self.install("mediaencoder", 2025)
        self.launch()
        self.install("mediaencoder", 2026)       # 25.0 holds only the one-line file the CLI made: no settings
        self.launch()
        for ver in ("25.0", "26.0"):
            self.assertEqual(open(self.path("mediaencoder", ver)).read(), "DS.DisableDirectXDisplay\ttrue\tfalse\n")

    def test_waiting_for_the_first_start_is_not_an_error(self):
        says = "Premiere 25.0: applied automatically after the first start"
        self.install("premiere", 2025)
        self.db("premiere", "24.0", "true")                                          # 2024 removed, or beside it
        for beside in (False, True):
            with self.subTest(beside=beside):
                if beside:
                    self.install("premiere", 2024)
                info = self.command(self.cli.cmd_prefix_info)
                self.assertEqual((info["display_fix_pending"], info["display_fix_needed"], info["display_fix_applied"]),
                                 (says, True, False))
                fix = self.doctor()["display_fix"]
                self.assertEqual((fix["ok"], fix.get("pending"), fix["detail"]), (True, True, "pending — " + says))
                out = self.command(self.cli.cmd_apply_display_fix)
                self.assertTrue(out["ok"])
                self.assertIn(("pending-first-run", "applied automatically after the first start"),
                              [(r["state"], r.get("reason")) for r in out["apps"] if r["app"] == "premiere"])
        self.db("premiere", "25.0", "true")
        self.assertIsNone(self.command(self.cli.cmd_prefix_info)["display_fix_pending"])
        self.assertEqual((self.doctor()["display_fix"]["ok"], self.doctor()["display_fix"].get("pending")), (True, None))

    def test_years_before_2022_have_their_own_numbers(self):
        for label, ver in (("premiere", "14.0"), ("aftereffects", "17.0"), ("mediaencoder", "14.0")):
            with self.subTest(label):
                self.install(label, 2020)
                db = self.db(label, ver)
                left = self.db(label, "27.0")
                self.launch()
                self.assertEqual([self.value(db), self.value(left)], ["true", None])

    def test_a_copy_that_names_no_year_keeps_its_databases(self):
        self.install("aftereffects", "CC")
        db, copy = self.db("aftereffects", "26.0"), self.db("aftereffects", "26.0.bak")
        self.launch()
        self.assertEqual([self.value(db), self.value(copy)], ["true", None])

    def test_premiere_status_is_of_the_installed_year(self):
        """Premiere 2025 with a leftover 26.0: Collider's card showed no pill and doctor passed, both by the 26.0 of a
        Premiere that is gone."""
        exe = self.install("premiere", 2025)
        live = self.db("premiere", "25.0", "false")
        left = self.db("premiere", "26.0", "true")
        info = self.command(self.cli.cmd_prefix_info)
        self.assertEqual((info["debug_database"], info["display_fix_needed"], info["display_fix_applied"]),
                         (live, True, False))
        self.assertEqual((self.doctor()["debug-database"]["detail"], self.doctor()["display_fix"]["ok"]), (live, False))
        out = self.command(self.cli.cmd_apply_display_fix)
        self.assertEqual((out["ok"], out["changed"], out["debug_database"]), (True, True, live))
        self.assertEqual([self.value(live), self.value(left)], ["true", "true"])     # 26.0 as it was
        info = self.command(self.cli.cmd_prefix_info)
        self.assertEqual((info["display_fix_needed"], info["display_fix_applied"]), (True, True))
        self.assertTrue(self.doctor()["display_fix"]["ok"])
        os.unlink(exe)
        self.install("premiere", 2026)
        os.unlink(left)                                                              # 2026 only, never run
        info = self.command(self.cli.cmd_prefix_info)
        self.assertEqual((info["debug_database"], info["display_fix_needed"], info["display_fix_applied"]),
                         (None, False, True))

    def test_doctor_checks_every_installed_premiere(self):
        self.install("premiere", 2025)
        self.install("premiere", 2026)
        self.db("premiere", "26.0", "false")
        old = self.db("premiere", "25.0", "false")
        self.assertFalse(self.doctor()["display_fix"]["ok"])                         # 2025 needs `true`
        self.command(self.cli.cmd_apply_display_fix)
        self.assertEqual(self.value(old), "true")
        self.assertTrue(self.doctor()["display_fix"]["ok"])


if __name__ == "__main__":
    unittest.main()
