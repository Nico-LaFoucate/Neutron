#!/usr/bin/env python3
"""`neutron update` puts back a menu entry that is missing (GitHub Neutron#95, 2026-12-30).

Someone deleted a program's .desktop file by hand; two updates did not bring it back, because update wrote entries only
for programs without a record and for prefixes it moved to a new runtime. Moving a prefix always wrote every entry
again, so a deleted one never stayed away for long either: update now does the same when no prefix has to move, and an
entry hidden in the desktop's menu editor (NoDisplay=true, Hidden=true) stays hidden through every rewrite.

Fake prefixes and runtimes in a temp directory; no wine is started and nothing is downloaded.

Run (from tests/):  python3 test_update_menu_entries.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import contextlib
import io
import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

import test_programs as tp

LATEST, OLDER = "11.10-278", "11.10-276"
FILMORA = r"C:\Program Files\Wondershare\Filmora\Filmora.exe"
PHOTOSHOP = r"Program Files\Adobe\Adobe Photoshop 2026\Photoshop.exe"


class MenuEntries(unittest.TestCase):
    file, shortcut = tp.Programs.file, tp.Programs.shortcut

    def setUp(self):
        tp.Programs.setUp(self)
        for stamp, v in ((5000, LATEST), (4000, OLDER)):
            rt = os.path.join(self.cli.NEUTRON_RUNTIMES_DIR, "neutron-wine-" + v)
            os.makedirs(os.path.join(rt, "bin"))
            os.makedirs(os.path.join(rt, "share", "wine"))
            wine = os.path.join(rt, "bin", "wine")
            with open(wine, "w") as f:
                f.write("#!/bin/sh\nexit 0\n")
            os.chmod(wine, 0o755)
            inf = os.path.join(rt, "share", "wine", "wine.inf")
            open(inf, "w").close()
            os.utime(inf, (stamp, stamp))
        self.stamp(5000)
        self.cli.remember_prefix(self.prefix)
        self.file(PHOTOSHOP)
        self.file(FILMORA[3:])
        self.shortcut(self.start, "Filmora", FILMORA)
        self.cli._record_programs(self.prefix, sorted(self.cli._shortcut_state(self.prefix)))
        self.cli.register_app_desktop_entries(self.prefix, LATEST)
        self.photoshop, self.filmora = (os.path.join(self.cli.APPS_DIR, n) for n in (
            "neutron-photoshop-adobe2026.desktop", "neutron-program-filmora-adobe2026.desktop"))
        self.assertTrue(os.path.isfile(self.photoshop) and os.path.isfile(self.filmora))

    def stamp(self, stamp):
        with open(os.path.join(self.prefix, ".update-timestamp"), "w") as f:
            f.write("%d\r\n" % stamp)

    def read(self, entry):
        with open(entry) as f:
            return f.read()

    def update(self, **replaced):
        """`neutron --json update` with the pieces that download replaced; its menu_entries step, or None."""
        args = SimpleNamespace(json=True, install_prereqs=False, yes=False, from_dir=None, no_ntsync=True,
                               no_mudhut=True, no_collider=True, runtime_version=None, progress=False)
        answers = {"_setup_checks": ([], []), "prereq_plan": {}, "_plan_with_ntsync": {},
                   "_gh_latest": {"version": self.cli.CLI_VERSION}, "_install_cli": ("/x/neutron", self.cli.CLI_VERSION),
                   "_link_on_path": None, "_install_runtime": (LATEST, "already-installed"),
                   "ms_fetch": {"ok": True, "fetched": [], "present": []}, "_kwin_home_rule_remove": False,
                   "_prefix_procs": [], "refresh_desktop_caches": {}, **replaced}
        out = io.StringIO()
        with contextlib.ExitStack() as st, contextlib.redirect_stdout(out):
            st.enter_context(mock.patch.dict(os.environ, {**self.env, "NEUTRON_POST_UPDATE": "0"}))
            for name, value in answers.items():
                st.enter_context(mock.patch.object(self.cli, name, return_value=value))
            self.cli.cmd_setup(args, updating=True)
        self.steps = json.loads(out.getvalue())["steps"]
        return next((s for s in self.steps if s["step"] == "menu_entries"), None)

    def test_a_deleted_entry_comes_back_and_the_step_says_so(self):
        os.remove(self.filmora)
        os.remove(self.photoshop)
        step = self.update()
        self.assertTrue(os.path.isfile(self.filmora), "the program's entry did not come back")
        self.assertTrue(os.path.isfile(self.photoshop), "the Adobe app's entry did not come back")
        self.assertEqual(sorted(m["name"] for m in step["restored"]), ["Filmora", "Photoshop"])
        self.assertIn("Filmora", step["detail"])
        self.assertIn("hide it", step["detail"])
        self.assertIn("NEUTRON_WINE_VERSION=" + LATEST, self.read(self.filmora))

    def test_nothing_missing_means_no_step_and_no_rewrite(self):
        with open(self.photoshop, "a") as f:
            f.write("X-Mine=1\n")
        self.assertIsNone(self.update())
        self.assertIn("X-Mine=1", self.read(self.photoshop))

    def test_a_hidden_entry_stays_hidden(self):
        for line in ("NoDisplay=true\n", "Hidden=true\n"):
            for entry in (self.filmora, self.photoshop):
                with open(entry, "a") as f:
                    f.write(line)
        self.assertIsNone(self.update())
        self.cli.register_app_desktop_entries(self.prefix, OLDER)              # as a move to another runtime does
        for entry in (self.filmora, self.photoshop):
            body = self.read(entry)
            self.assertIn("NEUTRON_WINE_VERSION=" + OLDER, body)
            self.assertEqual((body.count("NoDisplay=true\n"), body.count("Hidden=true\n")), (1, 1), body)

    def test_a_program_removed_through_neutron_stays_away(self):
        self.cli._forget_programs(self.prefix, ["filmora"])
        os.remove(self.filmora)
        self.assertIsNone(self.update())
        self.assertFalse(os.path.exists(self.filmora))

    def test_an_app_or_program_no_longer_there_gets_no_entry(self):
        for exe, entry in ((PHOTOSHOP, self.photoshop), (FILMORA[3:], self.filmora)):
            os.remove(os.path.join(self.dc, *exe.split("\\")))
            os.remove(entry)
        self.assertIsNone(self.update())

    def test_a_prefix_left_on_another_runtime_keeps_that_one(self):
        self.stamp(4000)
        self.cli.register_app_desktop_entries(self.prefix, OLDER)
        os.remove(self.filmora)
        left = {"step": "prefixes", "ok": True, "moved": [], "left": [
            {"prefix": self.prefix, "runtime": OLDER, "why": "a test build", "latest": LATEST, "command": "x"}]}
        self.assertEqual(len(self.update(_reprovision_prefixes=left)["restored"]), 1)
        self.assertIn("NEUTRON_WINE_VERSION=" + OLDER, self.read(self.filmora))

    def test_a_prefix_that_is_being_changed_is_left_alone(self):
        os.remove(self.filmora)
        self.assertIsNone(self.update(mudhut_busy={"command": "update"}))
        self.assertFalse(os.path.exists(self.filmora))

    def test_an_entry_that_cannot_be_written_is_named(self):
        os.remove(self.filmora)
        with mock.patch.object(self.cli, "register_app_desktop_entries", side_effect=OSError("No space left on device")):
            step = self.update()
        self.assertEqual((step["ok"], step["restored"]), (False, []))
        self.assertIn("No space left on device", step["detail"])


if __name__ == "__main__":
    unittest.main()
