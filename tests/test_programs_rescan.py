#!/usr/bin/env python3
"""`neutron update` and `prefix provision` give programs already in the Start menu their menu entries (2026-11-27).

A program another program installed before 1.0.0-beta.44 (VEGAS Pro from Boris FX Hub) has a Start-menu shortcut and
no record, so no menu entry: the launch watch finds only shortcuts written while it runs (lab hub44 e1: the Hub opened
and closed with VEGAS already installed, still no entry). His call (11-27): update and provision record the programs
already in a prefix's Start menu that have none, Adobe's own entries left as they are, so nobody reinstalls a program
for its entry; and every shortcut Windows shows counts ("If Windows puts it there too then it's fine": VEGAS's
"Install RLM License"). Records already there stay as they are. NEUTRON_PROGRAMS_RESCAN=0 turns it off.

Run (from tests/):  python3 test_programs_rescan.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import inspect
import io
import json
import os
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest import mock

import test_programs as tp

VEGAS = r"C:\Program Files\VEGAS\VEGAS Pro 2027\vegas2027.exe"
RLM = r"C:\windows\system32\notepad.exe"
AUDITION = r"C:\Program Files\Adobe\Adobe Audition 2026\Adobe Audition.exe"
HUB = r"C:\Program Files\Boris FX\Boris FX Hub\BorisFXHub.exe"
RT = "/rt/neutron-wine-11.10-231/bin/wine"


class ProgramsRescan(unittest.TestCase):
    setUp, file, shortcut, entry = tp.Programs.setUp, tp.Programs.file, tp.Programs.shortcut, tp.Programs.entry

    def user_start(self):
        return os.path.join(self.dc, "users", "artist", "AppData", "Roaming", "Microsoft", "Windows", "Start Menu",
                            "Programs")

    def hub_installed_vegas_before_beta44(self):
        """The Hub recorded (`programs install`), VEGAS installed by it with no record (lab hub44, H2 after k1): VEGAS'
        Start-menu folder with its RLM shortcut, its desktop shortcut, and an Adobe app's shortcut."""
        self.file(HUB[3:])
        self.shortcut(os.path.join(self.start, "Boris FX"), "Boris FX Hub", HUB)
        self.cli._record_programs(self.prefix, sorted(self.cli._shortcut_state(self.prefix)))
        self.file(VEGAS[3:])
        self.file(RLM[3:])
        self.file(AUDITION[3:])
        folder = os.path.join(self.start, "Boris FX Vegas Pro 2027")
        self.shortcut(folder, "Vegas Pro 2027", VEGAS)
        self.shortcut(folder, "Install RLM License", RLM, args=r"C:\ProgramData\GenArts\rlm\floating-client.lic")
        self.shortcut(os.path.join(self.dc, "users", "artist", "Desktop"), "Vegas Pro 2027", VEGAS)
        self.shortcut(self.start, "Adobe Audition 2026", AUDITION)

    def ids(self):
        return [p["id"] for p in self.cli._load_programs(self.prefix)]

    def update(self, env=None):
        """`neutron --json update`, the pieces that download replaced; returns its programs_added step."""
        args = SimpleNamespace(json=True, install_prereqs=False, yes=False, from_dir=None, no_ntsync=True,
                               no_mudhut=True, no_collider=True, runtime_version=None, progress=False)
        out = io.StringIO()
        # NEUTRON_POST_UPDATE=0: these fake prefixes have none of Microsoft's files (tests/test_post_update.py).
        with mock.patch.dict(os.environ, {"NEUTRON_POST_UPDATE": "0", **(env or {})}), \
             mock.patch.multiple(self.cli, _setup_checks=mock.Mock(return_value=([], [])),   # one block: Python before 3.15 allows 20
                                 prereq_plan=mock.Mock(return_value={}),
                                 _plan_with_ntsync=mock.Mock(return_value={}),
                                 _kwin_home_rule_remove=mock.Mock(return_value=False)), \
             mock.patch.object(self.cli, "_installed", return_value={"neutron_wine": "11.10-231"}), \
             mock.patch.object(self.cli, "_save_installed"), \
             mock.patch.object(self.cli, "_gh_latest", return_value={"version": self.cli.CLI_VERSION}), \
             mock.patch.object(self.cli, "_install_cli", return_value=("/x/neutron", self.cli.CLI_VERSION)), \
             mock.patch.object(self.cli, "_link_on_path", return_value=None), \
             mock.patch.object(self.cli, "_install_runtime", return_value=("11.10-231", "present")), \
             mock.patch.object(self.cli, "ms_fetch", return_value={"ok": True, "fetched": [], "present": []}), \
             mock.patch.object(self.cli, "_reprovision_prefixes", return_value={"step": "prefixes", "ok": True}), \
             mock.patch.object(self.cli, "_prefixes_behind", return_value=[]), \
             mock.patch.object(self.cli, "neutron_prefixes", return_value=[self.prefix]), \
             mock.patch.object(self.cli, "resolve_wine", return_value=(RT, True)), \
             mock.patch.object(self.cli, "stamp_mismatch", return_value=None), \
             mock.patch.object(self.cli, "_prefix_procs", return_value=[]), \
             mock.patch.object(self.cli, "refresh_desktop_caches", return_value={}), \
             mock.patch.object(self.cli, "event"), \
             redirect_stdout(out):
            rc = self.cli.cmd_setup(args, updating=True)
        self.assertEqual(rc, self.cli.EX_OK)
        return next(s for s in json.loads(out.getvalue())["steps"] if s["step"] == "programs_added")

    def provision_desktop_step(self):
        """What provision does at its desktop_entries step: record the Start menu's programs, then the entries."""
        with mock.patch.object(self.cli, "resolve_wine", return_value=(RT, True)), \
             mock.patch.object(self.cli, "_prefix_procs", return_value=[]), \
             mock.patch.object(self.cli, "refresh_desktop_caches", return_value={}):
            added, missing = self.cli.record_start_menu_programs(self.prefix)
            res = self.cli.register_app_desktop_entries(self.prefix)
        return added, missing, res

    # --- update -------------------------------------------------------------------------------------------------

    def test_update_records_programs_already_in_the_start_menu(self):
        self.hub_installed_vegas_before_beta44()
        step = self.update()
        self.assertEqual(sorted(p["name"] for p in step["programs"]), ["Install RLM License", "Vegas Pro 2027"])
        self.assertEqual(self.ids(), ["boris-fx-hub", "install-rlm-license", "vegas-pro-2027"])
        body = self.entry("vegas-pro-2027")
        self.assertIn("NEUTRON_WINE_VERSION=11.10-231", body)          # pinned to the prefix's runtime
        self.assertIn("programs launch vegas-pro-2027", body)
        self.assertEqual({p["entry"] for p in step["programs"]},
                         {"neutron-program-vegas-pro-2027-adobe2026.desktop",
                          "neutron-program-install-rlm-license-adobe2026.desktop"})

    def test_adobe_apps_are_left_out(self):
        self.hub_installed_vegas_before_beta44()
        self.update()
        self.assertFalse(any("audition" in i for i in self.ids()))
        self.assertEqual([f for f in os.listdir(self.cli.APPS_DIR) if "audition" in f.lower()], [])

    def test_the_desktop_shortcut_is_the_start_menu_program(self):
        self.hub_installed_vegas_before_beta44()
        self.update()
        self.assertEqual(sum(1 for p in self.cli._load_programs(self.prefix) if p["exe"] == VEGAS), 1)
        self.assertIn("Start Menu", next(p for p in self.cli._load_programs(self.prefix) if p["exe"] == VEGAS)["shortcut"])

    def test_a_second_update_adds_nothing(self):
        self.hub_installed_vegas_before_beta44()
        self.update()
        with open(os.path.join(self.prefix, "neutron-programs.json")) as f:
            before = f.read()
        step = self.update()
        self.assertEqual(step["programs"], [])
        with open(os.path.join(self.prefix, "neutron-programs.json")) as f:
            self.assertEqual(f.read(), before)

    def test_update_makes_one_of_a_record_an_earlier_update_doubled(self):
        self.hub_installed_vegas_before_beta44()
        self.update()
        progs = self.cli._load_programs(self.prefix)
        self.cli._save_programs(self.prefix, progs + [dict(progs[0], id=progs[0]["id"] + "-2")])
        step = self.update()
        self.assertEqual(step["programs"], [])
        self.assertEqual(self.ids(), [p["id"] for p in progs])

    def test_recorded_programs_stay_as_they_are(self):
        """A record the user or an earlier version made keeps its id, name and arguments, even when its shortcut was
        written again since (a rescan is not an install: it never replaces a record)."""
        self.hub_installed_vegas_before_beta44()
        progs = self.cli._load_programs(self.prefix)
        progs[0]["name"] = "My Hub"
        self.cli._save_programs(self.prefix, progs)
        hub_lnk = os.path.join(self.start, "Boris FX", "Boris FX Hub.lnk")
        st = os.stat(hub_lnk)
        os.utime(hub_lnk, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
        self.update()
        hub = next(p for p in self.cli._load_programs(self.prefix) if p["id"] == "boris-fx-hub")
        self.assertEqual(hub, progs[0])
        self.assertEqual(self.ids().count("boris-fx-hub"), 1)

    def test_a_shortcut_whose_program_is_gone_is_skipped_with_a_note(self):
        self.hub_installed_vegas_before_beta44()
        self.shortcut(self.user_start(), "Old Tool", r"C:\Program Files\Old Tool\oldtool.exe")
        step = self.update()
        self.assertNotIn("old-tool", self.ids())
        self.assertEqual([(m["name"], m["target"]) for m in step["skipped"]],
                         [("Old Tool", r"C:\Program Files\Old Tool\oldtool.exe")])
        self.assertIn("Old Tool", step["detail"])

    def test_a_per_user_start_menu_shortcut_counts(self):
        self.file(r"Program Files\Tool\tool.exe")
        self.shortcut(os.path.join(self.user_start(), "Tool"), "Tool", r"C:\Program Files\Tool\tool.exe")
        self.update()
        self.assertEqual(self.ids(), ["tool"])

    def test_the_kill_switch(self):
        self.hub_installed_vegas_before_beta44()
        step = self.update(env={"NEUTRON_PROGRAMS_RESCAN": "0"})
        self.assertTrue(step.get("off"))
        self.assertEqual(self.ids(), ["boris-fx-hub"])

    def test_a_prefix_with_no_runtime_for_its_stamp_waits_for_its_provision(self):
        self.hub_installed_vegas_before_beta44()
        with mock.patch.object(self.cli, "wine_for_prefix", return_value=(None, {"reason": "x"})):
            step = self.update()
        self.assertEqual(step["programs"], [])
        self.assertEqual(step["not_looked_at"], [self.prefix])
        self.assertEqual(self.ids(), ["boris-fx-hub"])

    # --- provision ----------------------------------------------------------------------------------------------

    def test_provision_records_them_and_makes_their_entries(self):
        self.hub_installed_vegas_before_beta44()
        added, missing, res = self.provision_desktop_step()
        self.assertEqual(sorted(f["id"] for f in added), ["install-rlm-license", "vegas-pro-2027"])
        self.assertEqual(missing, [])
        self.assertIn("vegas-pro-2027", {e["program"] for e in res["programs"]})
        self.assertIn("NEUTRON_WINE_VERSION=11.10-231", self.entry("vegas-pro-2027"))
        added, _m, _r = self.provision_desktop_step()
        self.assertEqual(added, [])

    def test_provision_records_them_before_its_desktop_entries_step(self):
        src = inspect.getsource(self.cli.cmd_prefix_provision)
        self.assertLess(src.index("record_start_menu_programs(prefix)"),
                        src.index("register_app_desktop_entries(prefix)"))
        self.assertIn('"programs_added"', inspect.getsource(self.cli._programs_added_step))


if __name__ == "__main__":
    unittest.main()
