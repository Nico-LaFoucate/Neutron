#!/usr/bin/env python3
"""Programs an Adobe app brings along get no record, no menu entry and no Collider card (Discussion #68, 2026-12-09).

The reporter: "Why did a load of Maxon software install without me asking?" After Effects' installer installs Maxon
Cinema 4D: a package in Adobe's install database (caps\\hdpim.db, AEFT ...AllTrial_maxon) puts Maxon's installer in
[AdobeCommon]\\Keyfiles\\AfterEffects\\26\\CustomHook\\win and runs it; Maxon's installer writes its Uninstall entry
(Publisher Maxon, DisplayName "Maxon Cinema 4D 2026") and four Start-menu shortcuts, which the Start-menu rescan of
1.0.0-beta.44 turned into programs. His call (12-09): in an Adobe prefix, list only the programs the user installs; what
an Adobe app brings along stays hidden, its files untouched (After Effects uses Cinema 4D). The prefixes here are
reduced copies of his Adobe2026 (registry values, hdpim row and shortcuts as measured there 12-09).

Run (from tests/):  python3 test_programs_adobe_bundled.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import os
import sqlite3
import struct
import unittest
from unittest import mock

import test_programs as tp
import test_programs_rescan as tr

C4D_DIR = r"C:\Program Files\Maxon Cinema 4D 2026"
C4D = {"Maxon Cinema 4D 2026": C4D_DIR + r"\Cinema 4D.exe", "Commandline 2026": C4D_DIR + r"\Commandline.exe",
       "Team Render Client 2026": C4D_DIR + r"\Cinema 4D Team Render Client.exe",
       "Team Render Server 2026": C4D_DIR + r"\Cinema 4D Team Render Server.exe"}
C4D_IDS = ["commandline-2026", "maxon-cinema-4d-2026", "team-render-client-2026", "team-render-server-2026"]
HOOK = r"Program Files\Common Files\Adobe\Keyfiles\AfterEffects\26\CustomHook\win"
MH = r"C:\Program Files\Mister Horse Product Manager\ProductManager.exe"
RT = tr.RT


def _string(key, value):
    """A version resource String: {wLength, wValueLength in WCHARs, wType=1, szKey, padding, Value}."""
    k = (key + "\0").encode("utf-16-le")
    v = (value + "\0").encode("utf-16-le")
    head = 6 + len(k)
    pad = b"\0" * ((4 - head % 4) % 4)
    body = struct.pack("<HHH", 0, len(value) + 1, 1) + k + pad + v
    body = struct.pack("<H", len(body)) + body[2:]
    return body + b"\0" * ((4 - len(body) % 4) % 4)


def make_versioned_pe(strings):
    """A PE32+ image with a .rsrc section holding a VS_VERSIONINFO with these StringFileInfo strings, as a linker lays
    the headers out (the resource data directory points into the section)."""
    table = b"".join(_string(k, v) for k, v in strings.items())
    key = "VS_VERSION_INFO\0".encode("utf-16-le")
    head = 6 + len(key)
    vs = struct.pack("<HHH", 0, 0, 0) + key + b"\0" * ((4 - head % 4) % 4) + table
    vs = struct.pack("<H", len(vs)) + vs[2:]
    lfanew = 0x80
    dos = b"MZ" + b"\0" * 0x3a + struct.pack("<I", lfanew) + b"\0" * (lfanew - 0x40)
    coff = struct.pack("<HHIIIHH", 0x8664, 1, 0, 0, 0, 240, 0x22)
    opt = bytearray(240)
    struct.pack_into("<H", opt, 0, 0x20b)
    struct.pack_into("<H", opt, 68, 2)
    struct.pack_into("<I", opt, 108, 16)
    struct.pack_into("<II", opt, 112 + 2 * 8, 0x1000, len(vs))
    sec = b".rsrc\0\0\0" + struct.pack("<IIII", len(vs), 0x1000, len(vs), 0x400) + b"\0" * 16
    hdr = dos + b"PE\0\0" + coff + bytes(opt) + sec
    return hdr + b"\0" * (0x400 - len(hdr)) + vs


def reg_escape(s):
    return s.replace("\\", "\\\\").replace('"', '\\"')


class AdobeBundledPrograms(unittest.TestCase):
    setUp, file, shortcut, entry = tp.Programs.setUp, tp.Programs.file, tp.Programs.shortcut, tp.Programs.entry
    update, provision_desktop_step, ids, user_start = (tr.ProgramsRescan.update, tr.ProgramsRescan.provision_desktop_step,
                                                       tr.ProgramsRescan.ids, tr.ProgramsRescan.user_start)

    # --- the prefix -----------------------------------------------------------------------------------------------

    def uninstall_entry(self, key, **values):
        with open(os.path.join(self.prefix, "system.reg"), "a") as f:
            f.write("\n[Software\\\\Microsoft\\\\Windows\\\\CurrentVersion\\\\Uninstall\\\\%s] 1788476129\n" % key)
            f.write("#time=1dd3bf7513aebbc\n")
            for k, v in values.items():
                f.write('"%s"="%s"\n' % (k, reg_escape(v)))

    def hdpim(self, target):
        db = os.path.join(self.dc, "Program Files (x86)", "Common Files", "Adobe", "caps", "hdpim.db")
        os.makedirs(os.path.dirname(db), exist_ok=True)
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE IF NOT EXISTS package_installation_meta_info ( SAPCode varchar(36), ProductVersion "
                    "varchar(36), ProcessorFamily varchar(36), PackageName  varchar(36), PackageVersion varchar(36), "
                    "Key TEXT, Value TEXT)")
        rows = [("AEFT", "26.3", "64Bit", "AdobeAfterEffects26AllTrial", "26.3.0.87", "TargetFolderList",
                 r"[INSTALLDIR]\Adobe After Effects 2026,[AdobeCommon]\Keyfiles\AfterEffects\26\Icons"),
                ("AEFT", "26.3", "64Bit", "AdobeAfterEffects26AllTrial_maxon", "26.3.0.87", "Type", "non-core"),
                ("AEFT", "26.3", "64Bit", "AdobeAfterEffects26AllTrial_maxon", "26.3.0.87", "TargetFolderList", target)]
        con.executemany("INSERT INTO package_installation_meta_info VALUES (?,?,?,?,?,?,?)", rows)
        con.commit()
        con.close()

    def after_effects_with_cinema_4d(self, target=r"[AdobeCommon]\Keyfiles\AfterEffects\26\CustomHook\win"):
        """What After Effects 2026's install leaves (his Adobe2026, 12-09), reduced: AE's shortcut, Adobe's hdpim row
        for the maxon package, the hook installer Adobe ran, Maxon's Uninstall entry, its files and shortcuts."""
        with open(os.path.join(self.prefix, "system.reg"), "w") as f:
            f.write("WINE REGISTRY Version 2\n;; All keys relative to \\\\Machine\n\n#arch=win64\n")
        self.file(r"Program Files\Adobe\Adobe After Effects 2026\Support Files\AfterFX.exe")
        self.shortcut(self.start, "Adobe After Effects 2026",
                      r"C:\Program Files\Adobe\Adobe After Effects 2026\Support Files\AfterFX.exe")
        self.hdpim(target)
        self.file(HOOK + r"\Cinema 4D Installer.exe", make_versioned_pe(
            {"CompanyName": "Maxon", "ProductName": "Maxon Cinema 4D", "ProductVersion": "2026.2.0"}))
        self.uninstall_entry("Maxon Cinema 4D f4a960524c541648658c2ab2e1f9f5dcf13ef8f82835940926af072d835a0ea0",
                             DisplayIcon=C4D_DIR + "/Cinema 4D.exe", DisplayName="Maxon Cinema 4D 2026",
                             DisplayVersion="2026.2.0", InstallLocation=C4D_DIR, Publisher="Maxon",
                             UninstallString='"%s\\uninstall.exe"' % C4D_DIR)
        for name, exe in C4D.items():
            self.file(exe[3:])
            self.shortcut(os.path.join(self.start, "Maxon", "Maxon Cinema 4D"), name, exe, workdir=C4D_DIR)
        self.file(C4D_DIR[3:] + r"\uninstall.exe")

    def mister_horse(self):
        """A program he installed into the same prefix with `programs install` (11-12), before records said so."""
        self.file(MH[3:])
        self.uninstall_entry("{78852439-2432-49D4-A2C0-26367D44C81A}", DisplayName="Mister Horse Product Manager",
                             Publisher="Mister Horse", InstallLocation=r"C:\Program Files\Mister Horse Product Manager")
        lnk = self.shortcut(self.user_start(), "Mister Horse Product Manager", MH)
        self.cli._record_programs(self.prefix, [lnk])

    def beta44_rescan_made_entries(self):
        """His state since beta.44: the rescan (main's code, the filter off) recorded Maxon's four programs."""
        with mock.patch.dict(os.environ, {"NEUTRON_HIDE_ADOBE_BUNDLED": "0"}):
            self.update()
        self.assertEqual(self.ids(), ["mister-horse-product-manager"] + C4D_IDS)
        for i in C4D_IDS:
            self.assertIn("programs launch " + i, self.entry(i))

    def entries(self):
        d = self.cli.APPS_DIR
        return sorted(f for f in (os.listdir(d) if os.path.isdir(d) else []) if f.startswith("neutron-program-"))

    def entry_bytes(self):
        out = {}
        for e in self.entries():
            with open(os.path.join(self.cli.APPS_DIR, e), "rb") as f:
                out[e] = f.read()
        return out

    def c4d_files(self):
        out = {}
        for root, _d, files in os.walk(os.path.join(self.dc, "Program Files", "Maxon Cinema 4D 2026")):
            for f in files:
                with open(os.path.join(root, f), "rb") as fh:
                    out[os.path.join(root, f)] = fh.read()
        for root, _d, files in os.walk(os.path.join(self.start, "Maxon")):
            for f in files:
                with open(os.path.join(root, f), "rb") as fh:
                    out[os.path.join(root, f)] = fh.read()
        return out

    # --- the signal ---------------------------------------------------------------------------------------------

    def test_the_hook_installer_names_the_program(self):
        self.after_effects_with_cinema_4d()
        hooks = self.cli._adobe_hook_installers(self.prefix)
        self.assertEqual([os.path.basename(h) for h in hooks], ["Cinema 4D Installer.exe"])
        self.assertEqual(self.cli._pe_version_strings(hooks[0])["CompanyName"], "Maxon")
        self.assertEqual(self.cli._pe_version_strings(hooks[0])["ProductName"], "Maxon Cinema 4D")
        self.assertEqual(self.cli.adobe_bundled_dirs(self.prefix), ["c:/program files/maxon cinema 4d 2026/"])

    def test_a_hook_named_as_its_exe(self):
        """After Effects 2027's row names the installer itself (his Adobe2027)."""
        self.after_effects_with_cinema_4d(target=r"[AdobeCommon]\Keyfiles\AfterEffects\26\CustomHook\win"
                                                 r"\Cinema 4D Installer.exe")
        self.assertEqual(self.cli.adobe_bundled_dirs(self.prefix), ["c:/program files/maxon cinema 4d 2026/"])

    def test_no_adobe_install_database_no_bundled_programs(self):
        self.mister_horse()
        self.assertEqual(self.cli.adobe_bundled_dirs(self.prefix), [])

    def test_a_hook_whose_installer_is_gone_names_nothing(self):
        self.after_effects_with_cinema_4d()
        os.remove(os.path.join(self.dc, *HOOK.split("\\"), "Cinema 4D Installer.exe"))
        self.assertEqual(self.cli.adobe_bundled_dirs(self.prefix), [])

    # --- update and provision -----------------------------------------------------------------------------------

    def test_update_removes_the_entries_the_rescan_made_and_keeps_the_files(self):
        self.after_effects_with_cinema_4d()
        self.mister_horse()
        self.beta44_rescan_made_entries()
        files = self.c4d_files()
        step = self.update()
        self.assertEqual(self.ids(), ["mister-horse-product-manager"])
        self.assertEqual(self.entries(), ["neutron-program-mister-horse-product-manager-adobe2026.desktop"])
        self.assertEqual(sorted(h["program"] for h in step["hidden"]), C4D_IDS)
        self.assertIn("Maxon Cinema 4D 2026", step["detail"])
        self.assertEqual(step["programs"], [])
        self.assertEqual(self.c4d_files(), files)                          # Cinema 4D itself is untouched
        # and the next update neither brings them back nor says anything
        step = self.update()
        self.assertEqual((step["programs"], step["hidden"]), ([], []))
        self.assertEqual(self.ids(), ["mister-horse-product-manager"])

    def test_an_older_clis_update_leaves_them_and_the_first_launch_removes_them(self):
        """b49 clean room, 12-09: beta.48 runs the whole update to beta.49, so its programs step keeps the entries;
        beta.49's post-update work (the first launch, or its own update) removes them, files untouched."""
        self.after_effects_with_cinema_4d()
        self.mister_horse()
        self.beta44_rescan_made_entries()
        files = self.c4d_files()
        os.makedirs(os.path.dirname(self.cli.POST_UPDATE_MARKER), exist_ok=True)
        with open(self.cli.POST_UPDATE_MARKER, "w") as f:               # beta.48's update finished its own work
            f.write('{"cli": "1.0.0-beta.48"}')
        with mock.patch.dict(os.environ, {"NEUTRON_POST_UPDATE": ""}), \
             mock.patch.object(self.cli, "neutron_prefixes", return_value=[self.prefix]), \
             mock.patch.object(self.cli, "mudhut_busy", return_value=False), \
             mock.patch.object(self.cli, "ms_prefix_missing", return_value={"files": [], "overrides": []}), \
             mock.patch.object(self.cli, "_prefix_runtime_version", return_value="11.10-231"), \
             mock.patch.object(self.cli, "resolve_wine", return_value=(tr.RT, True)), \
             mock.patch.object(self.cli, "_prefix_procs", return_value=[]), \
             mock.patch.object(self.cli, "refresh_desktop_caches", return_value={}):
            res = self.cli.post_update_before_launch(tr.RT, self.prefix)
            self.assertEqual(sorted(res["hidden"][self.prefix]), sorted(C4D))
            self.assertTrue(res["completed"])
            self.assertIsNone(self.cli.post_update_work())             # done: the next launch does nothing
        self.assertEqual(self.ids(), ["mister-horse-product-manager"])
        self.assertEqual(self.entries(), ["neutron-program-mister-horse-product-manager-adobe2026.desktop"])
        self.assertEqual(self.c4d_files(), files)

    def test_provision_order(self):
        import inspect
        src = inspect.getsource(self.cli.cmd_prefix_provision)
        self.assertLess(src.index("hide_adobe_bundled_programs(prefix)"), src.index("record_start_menu_programs(prefix)"))
        self.assertLess(src.index("hide_adobe_bundled_programs(prefix)"), src.index("register_app_desktop_entries(prefix)"))

    def test_provision_steps_remove_the_entries(self):
        self.after_effects_with_cinema_4d()
        self.mister_horse()
        self.beta44_rescan_made_entries()
        with mock.patch.object(self.cli, "resolve_wine", return_value=(RT, True)), \
             mock.patch.object(self.cli, "_prefix_procs", return_value=[]), \
             mock.patch.object(self.cli, "refresh_desktop_caches", return_value={}):
            hidden = self.cli.hide_adobe_bundled_programs(self.prefix)
            added, _m = self.cli.record_start_menu_programs(self.prefix)
            self.cli.register_app_desktop_entries(self.prefix)
        self.assertEqual(sorted(h["id"] for h in hidden), C4D_IDS)
        self.assertEqual(added, [])
        self.assertEqual(self.entries(), ["neutron-program-mister-horse-product-manager-adobe2026.desktop"])

    def test_a_fresh_prefix_never_gets_them(self):
        self.after_effects_with_cinema_4d()
        step = self.update()
        self.assertEqual((self.ids(), step["programs"], step["hidden"]), ([], [], []))
        self.assertEqual(self.entries(), [])

    def test_a_program_the_user_installed_in_the_prefix_is_still_found(self):
        """The rescan still records what no Adobe install brought: VEGAS from Boris FX Hub (tests/test_programs_rescan)."""
        self.after_effects_with_cinema_4d()
        tr.ProgramsRescan.hub_installed_vegas_before_beta44(self)
        step = self.update()
        self.assertEqual(sorted(p["name"] for p in step["programs"]), ["Install RLM License", "Vegas Pro 2027"])
        self.assertFalse(any(i in self.ids() for i in C4D_IDS))

    def test_another_program_of_the_same_maker_is_not_bundled(self):
        """Only the product the hook installed: a Maxon App of the user's own stays a program."""
        self.after_effects_with_cinema_4d()
        app = r"C:\Program Files\Maxon\Maxon App\Maxon App.exe"
        self.file(app[3:])
        self.uninstall_entry("Maxon App", DisplayName="Maxon App", Publisher="Maxon",
                             InstallLocation=r"C:\Program Files\Maxon\Maxon App")
        self.shortcut(os.path.join(self.start, "Maxon"), "Maxon App", app)
        self.update()
        self.assertEqual(self.ids(), ["maxon-app"])

    def test_programs_install_of_the_same_program_is_the_users(self):
        """Installed on purpose with `programs install` (Collider's Install): kept, and kept by the next update."""
        self.after_effects_with_cinema_4d()
        for p in [os.path.join(r, f) for r, _d, fs in os.walk(os.path.join(self.start, "Maxon")) for f in fs]:
            os.remove(p)

        def maxon_installer():
            for name, exe in C4D.items():
                self.shortcut(os.path.join(self.start, "Maxon", "Maxon Cinema 4D"), name, exe, workdir=C4D_DIR)
        rc, out = tp.Programs.install(self, writes=maxon_installer)
        self.assertEqual(rc, self.cli.EX_OK)
        self.assertEqual(sorted(p["id"] for p in out["programs"]), C4D_IDS)
        self.assertTrue(all(p["origin"] == "programs install" for p in self.cli._load_programs(self.prefix)))
        step = self.update()
        self.assertEqual(step["hidden"], [])
        self.assertEqual(sorted(self.ids()), C4D_IDS)

    def test_the_launch_watch_leaves_them_out(self):
        """Mud Hut installing After Effects while a program runs: the watch's shortcuts include Maxon's."""
        self.after_effects_with_cinema_4d()
        found = self.cli._record_programs(self.prefix, sorted(self.cli._shortcut_state(self.prefix)), adobe=False)
        self.assertEqual(found, [])

    def test_the_kill_switch(self):
        self.after_effects_with_cinema_4d()
        self.mister_horse()
        self.beta44_rescan_made_entries()
        step = self.update(env={"NEUTRON_HIDE_ADOBE_BUNDLED": "0"})
        self.assertEqual(step["hidden"], [])
        self.assertEqual(self.ids(), ["mister-horse-product-manager"] + C4D_IDS)

    def test_a_programs_only_prefix_is_byte_identical(self):
        tr.ProgramsRescan.hub_installed_vegas_before_beta44(self)
        self.update()
        with open(os.path.join(self.prefix, "neutron-programs.json"), "rb") as f:
            before = f.read()
        entries = self.entry_bytes()
        step = self.update()
        self.assertEqual(step["hidden"], [])
        with open(os.path.join(self.prefix, "neutron-programs.json"), "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(self.entry_bytes(), entries)


if __name__ == "__main__":
    unittest.main()
