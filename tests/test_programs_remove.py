#!/usr/bin/env python3
"""`neutron programs remove` (Discussion #70, 2026-12-10: "Seems neither Neutron CLI nor Collider offer a way to
uninstall installed programs, whether Creative Apps or extra Apps.").

As Windows' Apps settings does: the program's own uninstaller from the Uninstall entry its installer wrote (a Windows
Installer product: `msiexec /x {ProductCode} /qb`), then Neutron's records, menu entries and icons of what it uninstalled.
The uninstaller itself runs in Wine (the lab covers that); here it is replaced by a stand-in that does what a real one
does to the prefix. Also: provision removes the menu entry of an Adobe app no longer installed in the prefix (what
`mudhut remove` relies on).

Run:  cd tests && python3 test_programs_remove.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

import test_programs
from test_programs import _load_cli

FL = r"C:\Program Files\Image-Line\FL Studio 2026"
CAVALRY_CODE = "{1D19CE5C-2077-4B58-B662-E420C8F195F6}"
CAVALRY_PACKED = "C5EC91D1770285B46B264E028C1F596F"


def reg_section(key, values):
    """One .reg section as Wine writes it (strings escaped, REG_EXPAND_SZ as str(2):, dwords)."""
    def esc(s):
        return s.replace("\\", "\\\\").replace('"', '\\"')
    lines = ["[%s] 1793913686" % esc(key), "#time=1dd6d6b9d9297d0"]
    for n, v in values.items():
        if isinstance(v, int):
            lines.append('"%s"=dword:%08x' % (esc(n), v))
        elif isinstance(v, tuple):          # ("expand", "...")
            lines.append('"%s"=str(2):"%s"' % (esc(n), esc(v[1])))
        else:
            lines.append('"%s"="%s"' % (esc(n), esc(v)))
    return "\n".join(lines) + "\n"


UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall" + "\\"


class ProgramsRemove(unittest.TestCase):
    setUp = test_programs.Programs.setUp
    file = test_programs.Programs.file
    shortcut = test_programs.Programs.shortcut
    fl_studio = test_programs.Programs.fl_studio
    install = test_programs.Programs.install
    entry = test_programs.Programs.entry

    # --- the prefix's registry ------------------------------------------------------------------------------------

    def write_reg(self, sections, name="system.reg"):
        with open(os.path.join(self.prefix, name), "w") as f:
            f.write("WINE REGISTRY Version 2\n;; All keys relative to \\\\Machine\n\n" + "\n".join(sections))

    def fl_registry(self, fl=True, cloud=True, extra=()):
        """The Uninstall entries FL Studio 2026's installer writes (lab prefix PgI-cavalry, 12-10), and the shared
        runtimes beside them."""
        s = []
        if fl:
            s.append(reg_section(UNINSTALL + "FL Studio 2026", {
                "DisplayName": "FL Studio 2026", "Publisher": "Image-Line",
                "DisplayIcon": FL + r"\Data\System\icon.ico,0", "UninstallString": FL + r"\uninstall.exe"}))
        if cloud:
            s.append(reg_section(UNINSTALL + "FL Cloud Plugins_is1", {
                "DisplayName": "FL Cloud Plugins version 2.0.4", "InstallLocation": "C:\\Program Files\\FL Cloud Plugins\\",
                "UninstallString": '"C:\\Program Files\\FL Cloud Plugins\\unins000.exe"',
                "QuietUninstallString": '"C:\\Program Files\\FL Cloud Plugins\\unins000.exe" /SILENT'}))
        s.append(reg_section(UNINSTALL + "FL Studio ASIO", {
            "DisplayName": "FL Studio ASIO", "Publisher": "Image-Line",
            "UninstallString": r"C:\Program Files\Image-Line\FL Studio ASIO\uninstall.exe"}))
        s.append(reg_section(UNINSTALL + "{43B0D101-A022-48F4-9D04-BA404CEB1D53}", {
            "DisplayName": "Microsoft Visual C++ 2022 X64 Minimum Runtime - 14.44.35211",
            "Publisher": "Microsoft Corporation", "InstallLocation": "",
            "UninstallString": ("expand", "MsiExec.exe /I{43B0D101-A022-48F4-9D04-BA404CEB1D53}"),
            "WindowsInstaller": 1, "SystemComponent": 1}))
        s.append(reg_section(UNINSTALL + "{6F51A098-3BDC-5018-8634-4728247AD42F}", {
            "DisplayName": "Wine Mono Windows Support", "Publisher": "The Wine Project", "InstallLocation": "",
            "UninstallString": ("expand", "MsiExec.exe /I{6F51A098-3BDC-5018-8634-4728247AD42F}"),
            "WindowsInstaller": 1}))
        self.write_reg(s + list(extra))

    def cavalry_sections(self):
        """Cavalry 2.8's MSI (lab PgI-cavalry): no InstallLocation; its exe is a component's key path."""
        return [reg_section(UNINSTALL + CAVALRY_CODE, {
                    "DisplayName": "Cavalry", "Publisher": "Scene Group Ltd.", "InstallLocation": "",
                    "UninstallString": ("expand", "MsiExec.exe /X" + CAVALRY_CODE), "WindowsInstaller": 1}),
                reg_section(r"Software\Microsoft\Windows\CurrentVersion\Installer\UserData\S-1-5-21-0-0-0-1000"
                            r"\Components\ACDD8D0EB8521675294BDBD0E23298EF",
                            {CAVALRY_PACKED: r"C:\Program Files\Cavalry\Cavalry.exe"})]

    def cavalry(self):
        self.file(r"Program Files\Cavalry\Cavalry.exe")
        self.shortcut(os.path.join(self.start, "Cavalry"), "Cavalry", r"C:\Program Files\Cavalry\Cavalry.exe")

    def prog(self, pid):
        return self.cli._program_now(self.prefix, next(p for p in self.cli._load_programs(self.prefix)
                                                      if p["id"] == pid))

    # --- finding the uninstaller ---------------------------------------------------------------------------------

    def test_packed_product_code(self):
        self.assertEqual(self.cli._msi_unpack_guid(CAVALRY_PACKED), CAVALRY_CODE)

    def test_nsis_uninstaller_found_by_its_folder(self):
        self.install()
        self.fl_registry()
        e, how = self.cli._program_uninstall_entry(self.prefix, self.prog("fl-studio-2026"))
        self.assertEqual((e["key"], how), ("FL Studio 2026", "uninstaller-folder"))
        cmd, path, why = self.cli._uninstall_command(self.prefix, e)
        self.assertEqual((cmd, why), ([os.path.join(self.dc, "Program Files", "Image-Line", "FL Studio 2026",
                                                    "uninstall.exe")], None))

    def test_inno_uninstaller_found_by_install_location_and_its_quiet_command(self):
        self.install()
        self.fl_registry()
        e, how = self.cli._program_uninstall_entry(self.prefix, self.prog("fl-cloud-plugins"))
        self.assertEqual((e["key"], how), ("FL Cloud Plugins_is1", "install-location"))
        self.file(r"Program Files\FL Cloud Plugins\unins000.exe")
        cmd, _p, _w = self.cli._uninstall_command(self.prefix, e, quiet=True)
        self.assertEqual(cmd[1:], ["/SILENT"])

    def test_msi_product_found_by_its_component_and_removed_through_msiexec(self):
        self.cavalry()
        self.install(writes=self.cavalry)
        self.fl_registry(extra=self.cavalry_sections())
        e, how = self.cli._program_uninstall_entry(self.prefix, self.prog("cavalry"))
        self.assertEqual((e["key"], how), (CAVALRY_CODE, "windows-installer"))
        self.assertEqual(self.cli._uninstall_command(self.prefix, e), (["msiexec", "/x", CAVALRY_CODE, "/qb"], None, None))
        self.assertEqual(self.cli._uninstall_command(self.prefix, e, quiet=True)[0],
                         ["msiexec", "/x", CAVALRY_CODE, "/qn"])

    def test_shared_components_are_never_chosen(self):
        """A program with no entry of its own gets none: never the Visual C++ runtime, Wine Mono or a folder at
        the top of Program Files."""
        def lone():
            self.file(r"Program Files\Lone\lone.exe")
            self.shortcut(self.start, "Lone", r"C:\Program Files\Lone\lone.exe")
        self.install(writes=lone)
        self.fl_registry(extra=[reg_section(UNINSTALL + "Greedy", {
            "DisplayName": "Greedy", "InstallLocation": "C:\\Program Files\\",
            "UninstallString": r"C:\Program Files\greedy-uninstall.exe"})])
        e, how = self.cli._program_uninstall_entry(self.prefix, self.prog("lone"))
        self.assertEqual((e, how), (None, None))

    def test_two_entries_claiming_one_program_are_ambiguous(self):
        self.install()
        self.fl_registry(extra=[reg_section(UNINSTALL + "FL Studio 2026 (copy)", {
            "DisplayName": "FL Studio 2026 again", "UninstallString": FL + r"\uninstall2.exe"})])
        e, how = self.cli._program_uninstall_entry(self.prefix, self.prog("fl-studio-2026"))
        self.assertIsNone(e)
        self.assertEqual(how, ["FL Studio 2026", "FL Studio 2026 again"])

    def vendor(self, b_values=None, a_values=None):
        """Two products of one vendor: Foo A records the vendor's folder as its InstallLocation; Foo B, in a folder
        below it, records none."""
        def programs():
            for n in "AB":
                self.file(r"Program Files\Foo\%s\%s.exe" % (n, n.lower()))
                self.file(r"Program Files\Foo\%s\uninstall.exe" % n)
                self.shortcut(os.path.join(self.start, "Foo"), "Foo " + n, r"C:\Program Files\Foo\%s\%s.exe" % (n, n.lower()))
        self.install(writes=programs)
        self.a_section = reg_section(UNINSTALL + "FooA", a_values or {
            "DisplayName": "Foo A", "InstallLocation": "C:\\Program Files\\Foo\\",
            "UninstallString": r"C:\Program Files\Foo\A\uninstall.exe"})
        self.b_section = reg_section(UNINSTALL + "FooB", b_values or {
            "DisplayName": "Foo B", "DisplayIcon": r"C:\Program Files\Foo\B\b.exe",
            "UninstallString": r"C:\Program Files\Foo\B\uninstall.exe"})
        self.write_reg([self.a_section, self.b_section])

    def test_the_closest_folder_wins_over_a_vendor_folder(self):
        for b in ({"DisplayName": "Foo B", "UninstallString": r"C:\Program Files\Foo\B\uninstall.exe"}, None):
            self.vendor(b_values=b)
            for pid, key in (("foo-a", "FooA"), ("foo-b", "FooB")):
                e, how = self.cli._program_uninstall_entry(self.prefix, self.prog(pid))
                self.assertEqual((e and e["key"]), key, how)
        rc, out, runs = self.remove("foo-b", uninstaller=lambda c: shutil.rmtree(
            os.path.join(self.dc, "Program Files", "Foo", "B")))
        self.assertEqual((rc, runs), (self.cli.EX_OK, [[r"C:\Program Files\Foo\B\uninstall.exe"]]), out)

    def test_an_add_on_in_the_programs_folder_does_not_take_its_place(self):
        """An add-on's uninstaller may be closer to the program's exe than the folder the program recorded. The program's
        entry has its icon as well, so it is the program's."""
        self.vendor(a_values={"DisplayName": "Foo", "InstallLocation": "C:\\Program Files\\Foo",
                              "DisplayIcon": r"C:\Program Files\Foo\A\a.exe,0",
                              "UninstallString": r"C:\Program Files\Foo\uninstall.exe"},
                    b_values={"DisplayName": "Add-on", "UninstallString": r"C:\Program Files\Foo\A\uninstall-add-on.exe"})
        e, how = self.cli._program_uninstall_entry(self.prefix, self.prog("foo-a"))
        self.assertEqual((e and e["key"], how), ("FooA", "install-location"))

    def test_an_icon_and_a_folder_of_two_products_are_ambiguous(self):
        """The program's icon is in one product's entry and the only folder around it in another's: either may be
        right (a product in its vendor's folder; an add-on that shows its host's icon), so nothing is run."""
        self.vendor(b_values={"DisplayName": "Foo B", "DisplayIcon": r"C:\Program Files\Foo\B\b.exe,0",
                              "UninstallString": r"C:\ProgramData\Setup Files\FooB\uninstall.exe"})
        rc, out, runs = self.remove("foo-b")
        self.assertEqual((rc, runs), (self.cli.EX_FAIL, []))
        self.assertEqual(out["candidates"], ["Foo A", "Foo B"])

    def test_uninstalling_one_product_keeps_its_vendors_other_programs(self):
        self.vendor()

        def uninstall_a(_c):
            shutil.rmtree(os.path.join(self.dc, "Program Files", "Foo", "A"))
            self.write_reg([self.b_section])
        rc, out, _runs = self.remove("foo-a", uninstaller=uninstall_a)
        self.assertEqual(rc, self.cli.EX_OK, out)
        self.assertEqual((out["removed"], out["left_in_place"]), (["foo-a"], []))
        self.assertEqual([p["id"] for p in self.cli._load_programs(self.prefix)], ["foo-b"])
        self.assertEqual(self.cli._forgotten_programs(self.prefix), [])
        self.assertIn("Name=Foo B", self.entry("foo-b"))

    def test_a_program_another_entry_may_claim_is_not_forgotten(self):
        """Foo B's own entry cannot be told from Foo A's while both are there. Once Foo A is gone, Foo B's is left, so it
        is still installed."""
        self.vendor(b_values={"DisplayName": "Foo B", "DisplayIcon": r"C:\Program Files\Foo\B\b.exe,0",
                              "UninstallString": r"C:\ProgramData\Setup Files\FooB\uninstall.exe"})

        def uninstall_a(_c):
            shutil.rmtree(os.path.join(self.dc, "Program Files", "Foo", "A"))
            self.write_reg([self.b_section])
        rc, out, _runs = self.remove("foo-a", uninstaller=uninstall_a)
        self.assertEqual((rc, out["left_in_place"]), (self.cli.EX_OK, []), out)
        self.assertEqual([p["id"] for p in self.cli._load_programs(self.prefix)], ["foo-b"])
        self.assertEqual(self.cli._forgotten_programs(self.prefix), [])

    def test_files_a_products_own_uninstaller_leaves_are_not_its_vendors_other_product(self):
        """Foo B's uninstaller takes its entry and leaves b.exe. Foo A's folder holds b.exe as well, but Foo B is gone: its
        menu entry goes and the answer names the file left."""
        self.vendor()
        rc, out, _runs = self.remove("foo-b", uninstaller=lambda _c: self.write_reg([self.a_section]))
        self.assertEqual(rc, self.cli.EX_OK, out)
        self.assertEqual((out["removed"], [p["program"] for p in out["left_in_place"]]), (["foo-b"], ["foo-b"]))
        self.assertEqual([p["id"] for p in self.cli._load_programs(self.prefix)], ["foo-a"])
        self.assertEqual([p["name"] for p in self.cli._forgotten_programs(self.prefix)], ["Foo B"])

    # --- the command ---------------------------------------------------------------------------------------------

    def remove(self, *extra, uninstaller=None, procs=None, win_exe=""):
        """`neutron --json programs remove ...` with the uninstaller replaced by `uninstaller` (called with the
        command it was given)."""
        runs = []

        def fake_run(args, prefix, path, wine, kind="plugin", command=None, verb="install"):
            self.assertEqual((kind, verb), ("program", "uninstall"))
            runs.append(command)
            if uninstaller:
                uninstaller(command)
            return {"ok": True, "exit_code": 0, "log": "/u.log"}
        out = io.StringIO()
        with mock.patch.object(self.cli, "resolve_wine", return_value=("/rt/neutron-wine-11.10-172/bin/wine", True)), \
             mock.patch.object(self.cli, "stamp_mismatch", return_value=None), \
             mock.patch.object(self.cli, "_run_installer", side_effect=fake_run), \
             mock.patch.object(self.cli, "registry_to_disk", return_value="exited"), \
             mock.patch.object(self.cli, "_prefix_procs", return_value=procs or []), \
             mock.patch.object(self.cli, "_proc_win_exe", return_value=win_exe), \
             mock.patch.object(self.cli, "refresh_desktop_caches", return_value={}), \
             redirect_stdout(out):
            try:
                rc = self.cli.main(["--json", "programs", "remove", "--prefix", self.prefix] + list(extra))
            except SystemExit as e:
                rc = e.code
        return rc, json.loads(out.getvalue()), runs

    def uninstall_fl(self, _command):
        """What FL Studio's uninstall.exe does: its files and shortcuts go, and its Uninstall entry."""
        shutil.rmtree(os.path.join(self.dc, "Program Files", "Image-Line", "FL Studio 2026"))
        for d in (os.path.join(self.start, "Image-Line"),):
            shutil.rmtree(d, True)
        os.remove(os.path.join(self.desktop, "FL Studio 2026.lnk"))
        self.fl_registry(fl=False)

    def test_remove_runs_the_uninstaller_then_neutrons_part_goes(self):
        self.install()
        self.fl_registry()
        mimeapps = os.path.join(self.cli.CONFIG_HOME, "mimeapps.list")
        os.makedirs(os.path.dirname(mimeapps), exist_ok=True)
        with open(mimeapps, "w") as f:
            f.write("[Default Applications]\nx-scheme-handler/flstudio=neutron-program-fl-studio-2026-adobe2026.desktop\n"
                    "text/plain=org.kde.kate.desktop\n")
        rc, out, runs = self.remove("FL Studio 2026", uninstaller=self.uninstall_fl)
        self.assertEqual(rc, self.cli.EX_OK, out)
        self.assertEqual(runs, [[FL + r"\uninstall.exe"]])
        self.assertEqual((out["result"], out["removed"], out["uninstaller"]["found_by"]),
                         ("uninstalled", ["fl-studio-2026"], "uninstaller-folder"))
        self.assertEqual(out["entries_removed"], ["neutron-program-fl-studio-2026-adobe2026.desktop"])
        self.assertTrue(out["uninstall_entry_removed"])
        self.assertEqual([p["id"] for p in self.cli._load_programs(self.prefix)], ["fl-cloud-plugins"])
        self.assertTrue(os.path.isfile(os.path.join(self.cli.APPS_DIR,
                                                    "neutron-program-fl-cloud-plugins-adobe2026.desktop")))
        with open(mimeapps) as f:
            text = f.read()
        self.assertNotIn("flstudio", text)
        self.assertIn("text/plain=org.kde.kate.desktop", text)

    def test_msi_program_is_removed_with_msiexec(self):
        self.cavalry()
        self.install(writes=self.cavalry)
        self.fl_registry(extra=self.cavalry_sections())

        def msiexec(command):
            os.remove(os.path.join(self.dc, "Program Files", "Cavalry", "Cavalry.exe"))
            self.fl_registry()
        rc, out, runs = self.remove("cavalry", uninstaller=msiexec)
        self.assertEqual(rc, self.cli.EX_OK, out)
        self.assertEqual(runs, [["msiexec", "/x", CAVALRY_CODE, "/qb"]])
        self.assertEqual(out["removed"], ["cavalry"])

    def test_a_cancelled_uninstall_changes_nothing_and_offers_forget(self):
        self.install()
        self.fl_registry()
        rc, out, runs = self.remove("fl-studio-2026")
        self.assertEqual(rc, self.cli.EX_FAIL)
        self.assertEqual(len(runs), 1)
        self.assertIn("still installed", out["reason"])
        self.assertIn("--forget", out["reason"])
        self.assertEqual(len(self.cli._load_programs(self.prefix)), 2)
        self.assertIn("Name=FL Studio 2026", self.entry("fl-studio-2026"))

    def test_no_uninstaller_runs_nothing_and_offers_forget(self):
        self.install()
        self.fl_registry(fl=False)
        rc, out, runs = self.remove("FL Studio 2026")
        self.assertEqual((rc, runs), (self.cli.EX_FAIL, []))
        self.assertIn("no uninstaller", out["reason"])
        self.assertIn("--forget", out["reason"])

    def test_an_uninstaller_that_is_gone_runs_nothing(self):
        self.install()
        self.fl_registry()
        os.remove(os.path.join(self.dc, "Program Files", "Image-Line", "FL Studio 2026", "uninstall.exe"))
        rc, out, runs = self.remove("FL Studio 2026")
        self.assertEqual((rc, runs), (self.cli.EX_FAIL, []))
        self.assertIn("not there any more", out["reason"])

    def test_files_the_uninstaller_left_stay_and_the_record_goes(self):
        """The entry gone, the exe still there: the uninstaller is done; Neutron deletes nothing it left."""
        self.install()
        self.fl_registry()
        rc, out, _runs = self.remove("FL Studio 2026", uninstaller=lambda c: self.fl_registry(fl=False))
        self.assertEqual(rc, self.cli.EX_OK, out)
        self.assertEqual([x["program"] for x in out["left_in_place"]], ["fl-studio-2026"])
        self.assertTrue(os.path.isfile(os.path.join(self.dc, "Program Files", "Image-Line", "FL Studio 2026",
                                                    "FL64.exe")))
        self.assertEqual([p["id"] for p in self.cli._load_programs(self.prefix)], ["fl-cloud-plugins"])
        # its shortcuts are still in the Start menu: the rescan of provision/update does not bring it back
        self.assertEqual(self.cli.record_start_menu_programs(self.prefix)[0], [])

    def test_forget_drops_only_neutrons_part_and_stays_forgotten(self):
        self.install()
        self.fl_registry(fl=False)
        rc, out, runs = self.remove("FL Studio 2026", "--forget")
        self.assertEqual((rc, runs, out["result"]), (self.cli.EX_OK, [], "forgot"))
        self.assertTrue(os.path.isfile(os.path.join(self.dc, "Program Files", "Image-Line", "FL Studio 2026",
                                                    "FL64.exe")))
        self.assertFalse(os.path.exists(os.path.join(self.cli.APPS_DIR,
                                                     "neutron-program-fl-studio-2026-adobe2026.desktop")))
        self.assertEqual(self.cli.record_start_menu_programs(self.prefix)[0], [])
        with open(os.path.join(self.prefix, "neutron-programs.json")) as f:
            self.assertEqual([x["name"] for x in json.load(f)["forgotten"]], ["FL Studio 2026"])
        # its own installer run again brings it back
        self.install(writes=lambda: None)
        self.cli._record_programs(self.prefix, sorted(self.cli._shortcut_state(self.prefix)),
                                  origin=self.cli.PROGRAM_ORIGIN_INSTALL)
        self.assertIn("fl-studio-2026", [p["id"] for p in self.cli._load_programs(self.prefix)])
        with open(os.path.join(self.prefix, "neutron-programs.json")) as f:
            self.assertNotIn("forgotten", json.load(f))

    def test_a_program_already_uninstalled_loses_its_entry(self):
        self.install()
        self.fl_registry()
        shutil.rmtree(os.path.join(self.dc, "Program Files", "Image-Line", "FL Studio 2026"))
        os.remove(os.path.join(self.desktop, "FL Studio 2026.lnk"))
        shutil.rmtree(os.path.join(self.start, "Image-Line"))
        rc, out, runs = self.remove("fl-studio-2026")
        self.assertEqual((rc, runs, out["result"]), (self.cli.EX_OK, [], "already-uninstalled"))

    def test_refuses_while_the_program_is_open(self):
        self.install()
        self.fl_registry()
        rc, out, runs = self.remove("FL Studio 2026", procs=[(7, "FL64.exe", True)],
                                    win_exe="C:/Program Files/Image-Line/FL Studio 2026/FL64.exe")
        self.assertEqual((rc, runs), (self.cli.EX_RUNNING, []))
        self.assertEqual(out["running"], ["FL Studio 2026"])

    def test_a_name_two_programs_carry_is_refused(self):
        self.install()
        progs = self.cli._load_programs(self.prefix)
        progs[0]["name"] = progs[1]["name"]
        self.cli._save_programs(self.prefix, progs)
        rc, out, runs = self.remove("FL Studio 2026")
        self.assertEqual((rc, runs), (self.cli.EX_FAIL, []))
        self.assertEqual(sorted(m["id"] for m in out["matches"]), ["fl-cloud-plugins", "fl-studio-2026"])

    def test_an_adobe_app_points_at_mudhut(self):
        self.install()
        rc, out, runs = self.remove("Media Encoder")
        self.assertEqual((rc, runs), (self.cli.EX_FAIL, []))
        self.assertIn("mudhut remove mediaencoder --prefix", out["reason"])

    def test_quiet_without_a_quiet_command_refuses(self):
        self.install()
        self.fl_registry()
        rc, out, runs = self.remove("FL Studio 2026", "--quiet")
        self.assertEqual((rc, runs), (self.cli.EX_FAIL, []))
        self.assertIn("QuietUninstallString", out["reason"])

    def test_saving_programs_keeps_the_forgotten_list(self):
        self.install()
        self.cli._forget_programs(self.prefix, {"fl-studio-2026"})
        self.cli._save_programs(self.prefix, self.cli._load_programs(self.prefix))
        self.assertEqual([x["name"] for x in self.cli._forgotten_programs(self.prefix)], ["FL Studio 2026"])


class GoneAppEntries(unittest.TestCase):
    """Provision (which `mudhut remove` runs after Adobe's uninstaller) removes the menu entry of an app no longer
    installed in the prefix, and only that prefix's."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="neutron-test-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.cli = _load_cli({"HOME": self.home, "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
                              "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
                              "XDG_CACHE_HOME": os.path.join(self.home, ".cache")})
        self.a = os.path.join(self.home, "Neutron-Prefixes", "Adobe2026")
        self.b = os.path.join(self.home, "Neutron-Prefixes", "Other")
        for p in (self.a, self.b):
            os.makedirs(os.path.join(p, "drive_c"))
        os.makedirs(self.cli.APPS_DIR, exist_ok=True)
        self.icons = os.path.join(self.cli.DATA_HOME, "icons", "hicolor", "256x256", "apps")
        os.makedirs(self.icons, exist_ok=True)

    def entry(self, app, prefix):
        name = "neutron-%s-%s.desktop" % (app, self.cli._prefix_slug(prefix))
        with open(os.path.join(self.cli.APPS_DIR, name), "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=X\nExec=env neutron launch %s --prefix %s\n" % (app, prefix))
        open(os.path.join(self.icons, name[:-len(".desktop")] + ".png"), "wb").close()
        return name

    def run_cleanup(self, prefix, written=()):
        return self.cli._remove_gone_app_entries(prefix, self.cli.APPS_DIR, self.icons, list(written))

    def test_the_entry_of_a_removed_app_goes_with_its_icon(self):
        gone = self.entry("mediaencoder", self.a)
        kept = self.entry("premiere", self.a)
        other = self.entry("mediaencoder", self.b)
        out = self.run_cleanup(self.a, [{"app": "premiere", "file": kept}])
        self.assertEqual(out, [{"app": "mediaencoder", "file": gone}])
        self.assertFalse(os.path.exists(os.path.join(self.cli.APPS_DIR, gone)))
        self.assertFalse(os.path.exists(os.path.join(self.icons, gone[:-len(".desktop")] + ".png")))
        for name in (kept, other):
            self.assertTrue(os.path.isfile(os.path.join(self.cli.APPS_DIR, name)))

    def test_kill_switch(self):
        gone = self.entry("mediaencoder", self.a)
        with mock.patch.dict(os.environ, {"NEUTRON_APP_ENTRY_CLEANUP": "0"}):
            self.assertEqual(self.run_cleanup(self.a), [])
        self.assertTrue(os.path.isfile(os.path.join(self.cli.APPS_DIR, gone)))

    def test_provision_reports_what_it_removed(self):
        self.entry("mediaencoder", self.a)
        with mock.patch.object(self.cli, "install_neutron_mime_package"), \
             mock.patch.object(self.cli, "refresh_desktop_caches", return_value={}), \
             mock.patch.object(self.cli, "_menu_runtime_version", return_value="11.10-246"):
            r = self.cli.register_app_desktop_entries(self.a)
        self.assertEqual([x["app"] for x in r["removed"]], ["mediaencoder"])


if __name__ == "__main__":
    unittest.main()
