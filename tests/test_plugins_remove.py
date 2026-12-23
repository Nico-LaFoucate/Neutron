#!/usr/bin/env python3
"""`neutron plugins remove` (2026-12-23): a plugin's files go to the desktop's trash, a vendor's program is uninstalled
by its own uninstaller, and nothing else is ever touched: not what Adobe installed with its apps, not what a link
points to, not a file outside the prefix's plugin folders.

Each refusal is checked against the thing it protects: the test looks at the files afterwards, and its counterpart
shows the same command working when the reason to refuse is gone.

Run:  cd tests && python3 test_plugins_remove.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import fcntl
import io
import json
import os
import shutil
import struct
import unittest
import urllib.parse
from contextlib import redirect_stdout
from unittest import mock

import test_plugins
from test_programs_remove import UNINSTALL, reg_section

MC = ("Program Files", "Adobe", "Common", "Plug-ins", "7.0", "MediaCore")
VST3 = ("Program Files", "Common Files", "VST3")
CEP = ("Program Files (x86)", "Common Files", "Adobe", "CEP", "extensions")
CEP64 = ("Program Files", "Common Files", "Adobe", "CEP", "extensions")
MANIFESTS = ("Program Files (x86)", "Common Files", "Adobe", "Installers", "uninstallXml")
PS = ("Program Files", "Adobe", "Adobe Photoshop 2026")
AE = ("Program Files", "Adobe", "Adobe After Effects 2026", "Support Files")
MSI_CODE, MSI_PACKED = "{1D19CE5C-2077-4B58-B662-E420C8F195F6}", "C5EC91D1770285B46B264E028C1F596F"


def inno_log(*paths, encoding="utf-16-le"):
    """An unins000.dat as Inno Setup writes one: a 448-byte header, then blocks behind (size, ~size, checksum)."""
    body = b"".join(b"\xfe" + struct.pack("<i", -len(p.encode(encoding))) + p.encode(encoding) + b"\xff\x82\x00"
                    for p in paths)
    out = b"Inno Setup Uninstall Log (b)".ljust(448, b"\0")
    for i in range(0, len(body), 64):               # small blocks, so a path crosses from one into the next
        block = body[i:i + 64]
        out += struct.pack("<III", len(block), len(block) ^ 0xFFFFFFFF, 0) + block
    return out


class PluginsRemove(unittest.TestCase):
    app = test_plugins.Plugins.app
    file = test_plugins.Plugins.file
    zxp = test_plugins.Plugins.zxp
    sign = test_plugins.Plugins.sign
    ccx = test_plugins.Plugins.ccx
    install = test_plugins.Plugins.install
    drive = test_plugins.Plugins.drive
    uxp_dir = test_plugins.Plugins.uxp_dir
    system_uxp_dir = test_plugins.Plugins.system_uxp_dir
    registry = test_plugins.Plugins.registry
    old_install = test_plugins.Plugins.old_install

    def setUp(self):
        test_plugins.Plugins.setUp(self)
        self.trash = os.path.join(self.env["XDG_DATA_HOME"], "Trash")

    # --- helpers --------------------------------------------------------------------------------------------------------

    def run_cli(self, *argv, running=()):
        args = self.cli.build_parser().parse_args(["--json", "plugins", *argv, "--prefix", self.prefix])
        buf = io.StringIO()
        with mock.patch.dict(os.environ, self.env), redirect_stdout(buf), \
                mock.patch.object(self.cli, "_running_app_ids", return_value=list(running)):
            try:
                rc = args.func(args)
            except SystemExit as e:
                rc = e.code
        return rc, json.loads(buf.getvalue())

    def remove(self, *argv, **kw):
        return self.run_cli("remove", *argv, **kw)

    def items(self):
        return {i["id"]: i for i in self.run_cli("list")[1]["items"]}

    def put(self, *parts, data="x"):
        """A file in drive_c, with its folders."""
        p = self.drive(*parts)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb" if isinstance(data, bytes) else "w") as f:
            f.write(data)
        return p

    def manifest(self, name, *targets):
        """One of the manifests Adobe's installer keeps, naming what it installed."""
        self.put(*MANIFESTS, name, data="<Package><Commands>%s</Commands></Package>" % "".join(
            '<Delete%s target="%s"/>' % ("Directory" if t.endswith("\\") else "File", t.replace("&", "&amp;"))
            for t in targets))

    def reg(self, *sections, name="system.reg"):
        with open(os.path.join(self.prefix, name), "w") as f:
            f.write("WINE REGISTRY Version 2\n\n" + "\n".join(sections))

    def vendor(self, key="VendorFX_is1", name="Vendor FX", folder="Vendor FX", **values):
        """A vendor's product: its uninstaller in its own folder, and its Uninstall entry."""
        self.put("Program Files", folder, "unins000.exe")
        return reg_section(UNINSTALL + key, {"DisplayName": name, "Publisher": "Vendor", "UninstallString":
                                             '"C:\\Program Files\\%s\\unins000.exe"' % folder, **values})

    def tree(self):
        """Every path of the test's home (prefix, trash and settings) with its kind and content."""
        out = {}
        for root, dirs, files in os.walk(self.home):
            for n in dirs + files:
                p = os.path.join(root, n)
                if os.path.islink(p):
                    out[p] = os.readlink(p)
                elif os.path.isfile(p):
                    with open(p, "rb") as f:
                        out[p] = f.read()
                else:
                    out[p] = None
        return out

    def refused(self, *argv, code=1, says="", **kw):
        """The command is refused, with and without --dry-run, and no file anywhere changed."""
        before = self.tree()
        for extra in ((), ("--dry-run",)):
            rc, out = self.remove(*argv, *extra, **kw)
            self.assertEqual((rc, out["ok"]), (code, False), out)
            self.assertIn(says, out["reason"])
            self.assertEqual(self.tree(), before)
        return out

    def trashed(self, name, path):
        """`remove name` moves `path` to the trash, where the file manager can restore it."""
        before = self.tree()
        rc, out = self.remove(name, "--dry-run")
        self.assertEqual((rc, out["action"], out["dry_run"]), (0, "trash", True), out)
        self.assertEqual(self.tree(), before)
        rc, out = self.remove(name)
        self.assertEqual((rc, out["ok"], out["result"]), (0, True, "trashed"), out)
        self.assertFalse(os.path.lexists(path))
        self.assertEqual(out["trash"], os.path.join(self.trash, "files", os.path.basename(path)))
        self.assertTrue(os.path.lexists(out["trash"]))
        with open(os.path.join(self.trash, "info", os.path.basename(path) + ".trashinfo")) as f:
            self.assertIn("Path=%s\n" % urllib.parse.quote(os.path.realpath(os.path.dirname(path)) + "/"
                                                           + os.path.basename(path)), f.read())
        return out

    # --- each kind of plugin --------------------------------------------------------------------------------------------

    def test_an_extension_panel(self):
        self.install(self.zxp("good.zxp"))
        self.trashed("Example Panel", self.drive(*CEP, "com.example.panel"))
        self.assertTrue(os.path.isfile(os.path.join(self.trash, "files", "com.example.panel", "CSXS", "manifest.xml")))
        self.assertEqual(self.items(), {})

    def test_a_uxp_plugin(self):
        self.app("photoshop")
        self.install(self.ccx("p.ccx"))
        self.assertEqual(list(self.items()), ["uxp-user:com.example.uxp_1.0.0"])
        self.trashed("com.example.uxp", os.path.join(self.uxp_dir(), "com.example.uxp_1.0.0"))

    def test_shared_effects_a_file_and_a_folder(self):
        keep = self.put(*MC, "Other.aex")
        aex, folder = self.put(*MC, "Effect.aex"), self.put(*MC, "VendorFX", "sub", "Fx.aex", data="fx")
        self.trashed("Effect", aex)                                                  # without its extension
        self.trashed(self.drive(*MC, "VendorFX") + "/", self.drive(*MC, "VendorFX"))  # by its path
        with open(os.path.join(self.trash, "files", "VendorFX", "sub", "Fx.aex")) as f:
            self.assertEqual(f.read(), "fx")
        self.assertFalse(os.path.exists(folder))
        self.assertTrue(os.path.exists(keep))

    def test_a_vst3_bundle(self):
        self.put(*VST3, "EQ.vst3", "Contents", "x86_64-win", "EQ.vst3")
        self.trashed("vst3:EQ.vst3", self.drive(*VST3, "EQ.vst3"))

    def test_one_apps_own_plugins_and_scripts(self):
        self.app("photoshop")
        self.app("aftereffects")
        self.manifest("PHSP_27_AdobePhotoshop27-Core.pimx", "[INSTALLDIR]\\Plug-ins\\Desktop.ini")
        self.manifest("AEFT_26_AdobeAfterEffects26.pimx", "[INSTALLDIR]\\Adobe After Effects 2026\\Support Files\\a.dll")
        plug, script = self.put(*PS, "Plug-ins", "Filter.8bf"), self.put(*AE, "Scripts", "ScriptUI Panels", "Mine.jsx")
        self.assertEqual({i: v["app"] for i, v in self.items().items()},
                         {"photoshop-plugins:Filter.8bf": "photoshop", "aftereffects-scripts:Mine.jsx": "aftereffects"})
        self.trashed("Filter.8bf", plug)
        self.trashed("Mine.jsx", script)

    def test_two_of_the_same_name_go_to_the_trash_side_by_side(self):
        for _ in range(2):
            self.put(*MC, "Effect.aex")
            self.assertEqual(self.remove("Effect.aex")[0], 0)
        self.assertEqual(sorted(os.listdir(os.path.join(self.trash, "files"))), ["Effect.aex", "Effect.aex.2"])

    # --- only what `plugins list` shows ----------------------------------------------------------------------------------

    def test_the_old_lists_are_as_before(self):
        self.put(*MC, "Effect.aex")
        self.put(*VST3, "EQ.vst3")
        self.reg(self.vendor())
        rc, out = self.run_cli("list")
        self.assertEqual((out["shared"], out["vst3"]), (["Effect.aex"], ["EQ.vst3"]))
        self.assertEqual(out["programs"], [{"name": "Vendor FX", "publisher": "Vendor", "version": None}])
        self.assertEqual({i["id"]: i["name"] for i in out["items"]}, {
            "shared:Effect.aex": "Effect.aex", "vst3:EQ.vst3": "EQ.vst3", "program:HKLM\\VendorFX_is1": "Vendor FX"})

    def test_adobes_own_plugins_are_never_items(self):
        self.app("photoshop")
        self.manifest("PHSP_27_AdobePhotoshop27-Core.pimx", "[INSTALLDIR]\\Plug-ins\\Desktop.ini",
                      "[INSTALLDIR]\\Plug-ins\\Generator\\", "[INSTALLDIR]\\Plug-ins\\Curves & Co\\Curves.8bf",
                      "[INSTALLDIR]\\Presets\\Scripts\\Photomerge.jsx")
        self.put(*PS, "Plug-ins", "Generator", "readme")
        self.put(*PS, "Plug-ins", "curves & co", "Curves.8bf")          # Windows names have no case
        self.put(*PS, "Presets", "Scripts", "Photomerge.jsx")
        self.put(*PS, "Plug-ins", "Thumbs.db")
        self.put(*PS, "Plug-ins", "Mine.8bf")
        self.assertEqual(list(self.items()), ["photoshop-plugins:Mine.8bf"])
        self.refused("Generator", says="never removes what Adobe installed")
        self.refused(self.drive(*PS, "Plug-ins", "curves & co"))
        self.refused("photoshop-scripts:Photomerge.jsx")

    def test_without_adobes_manifest_nothing_in_an_apps_folder_is_an_item(self):
        self.app("photoshop")
        self.put(*PS, "Plug-ins", "Mine.8bf")
        self.refused("Mine.8bf")
        self.manifest("ILST_30_AdobeIllustrator30-Core.pimx", "[InstallDir]\\Plug-ins\\Tools\\Pen.aip")   # another app's
        self.refused("Mine.8bf")
        self.manifest("PHSP_27_AdobePhotoshop27-Core.pimx", "[INSTALLDIR]\\Photoshop.exe")
        self.trashed("Mine.8bf", self.drive(*PS, "Plug-ins", "Mine.8bf"))

    def test_adobes_and_neutrons_files_in_the_shared_folders(self):
        for n in ("dummy.txt", "Neutron.prm", "Neutron.prm.neutron-disabled", ".neutron-new-x.aex", "desktop.ini"):
            self.put(*MC, n)
        for ext in ("com.adobe.panel", "CC_LIBRARIES_PANEL_EXTENSION_4_15_60"):
            self.put(*CEP, ext, "CSXS", "manifest.xml", data='<x ExtensionBundleName="Adobe Panel"/>')
        self.manifest("LIBS_4_CCLibraries.pimx",
                      "[AdobeCommon]\\CEP\\extensions\\CC_LIBRARIES_PANEL_EXTENSION_4_15_60\\CSXS\\manifest.xml")
        self.put("Program Files", "Common Files", "Adobe", "UXP", "Plugins", "External", "com.adobe.x_1", "manifest.json",
                 data=json.dumps({"id": "com.adobe.x", "version": "1"}))
        self.assertEqual(self.items(), {})
        self.assertEqual(self.run_cli("list")[1]["shared"], [])
        for n in ("dummy.txt", "Neutron.prm.neutron-disabled", "Adobe Panel", "com.adobe.x"):
            self.refused(n)

    def test_panels_in_the_64_bit_folder(self):
        """The same folder name in the three folders panels are in is three panels, each removed alone."""
        user = self.run_cli("folder")[1]["folders"]["uxp"].split("AppData")[0]
        roots = {"extensions": self.drive(*CEP), "extensions-x64": self.drive(*CEP64),
                 "extensions-user": os.path.join(user, "AppData", "Roaming", "Adobe", "CEP", "extensions")}
        ids = {}
        for n, (scope, root) in enumerate(sorted(roots.items())):
            man = os.path.join(root, "com.example.panel", "CSXS", "manifest.xml")
            os.makedirs(os.path.dirname(man))
            with open(man, "w") as f:
                f.write('<x ExtensionBundleId="com.example.panel" ExtensionBundleName="Panel" '
                        'ExtensionBundleVersion="%d.0"/>' % n)
            ids[scope + ":com.example.panel"] = os.path.join(root, "com.example.panel")
        self.assertEqual({k: v["path"] for k, v in self.items().items()}, ids)
        self.assertEqual(sorted(e["path"] for e in self.run_cli("list")[1]["extensions"]), sorted(ids.values()))
        out = self.refused("Panel", says="3 plugins here match")
        self.assertEqual({i["id"] for i in out["matches"]}, set(ids))
        self.trashed("extensions-x64:com.example.panel", ids.pop("extensions-x64:com.example.panel"))
        self.assertEqual({k: v["path"] for k, v in self.items().items()}, ids)
        for p in ids.values():
            self.assertTrue(os.path.isfile(os.path.join(p, "CSXS", "manifest.xml")))

    def test_a_vendors_panel_in_the_64_bit_folder(self):
        self.put(*CEP64, "com.vendor.panel", "CSXS", "manifest.xml", data='<x ExtensionBundleName="Vendor Panel"/>')
        self.reg(self.vendor(InstallLocation="C:\\Program Files\\Common Files\\Adobe\\CEP\\extensions\\com.vendor.panel"))
        out = self.refused("extensions-x64:com.vendor.panel", says="Vendor FX")
        self.assertEqual([p["name"] for p in out["installed_by"]], ["Vendor FX"])

    def test_adobes_panels_in_either_folder(self):
        """Adobe's libraries panel says whose it is only inside; without Adobe's manifests its id is enough."""
        for root in (CEP, CEP64):
            for ext, inside in (("CC_LIBRARIES_PANEL_EXTENSION_4_15_60", "com.adobe.DesignLibraries.angular.2015.1"),
                                ("com.adobe.panel", "x")):
                self.put(*root, ext, "CSXS", "manifest.xml",
                         data='<ExtensionManifest ExtensionBundleId="%s" ExtensionBundleName="DesignLibrary"/>' % inside)
        listed = self.run_cli("list")[1]
        self.assertEqual((listed["items"], listed["extensions"]), ([], []))
        self.refused("DesignLibrary")
        for scope in ("extensions", "extensions-x64"):
            self.refused(scope + ":CC_LIBRARIES_PANEL_EXTENSION_4_15_60")
        self.refused(self.drive(*CEP64, "CC_LIBRARIES_PANEL_EXTENSION_4_15_60"))

    def test_nothing_outside_the_plugin_folders(self):
        self.put(*MC, "Effect.aex")
        outside = self.file("mine.aex")
        self.refused(outside)
        self.refused(self.drive(*MC))                                   # the folder itself
        self.refused(self.drive(*MC, "..", "MediaCore"))
        self.refused(self.drive(*MC, "..", "..", "..", "..", "..", "..", "users"))
        self.refused(self.prefix)
        self.refused("shared:../Effect.aex")
        self.refused("")

    def test_a_name_with_two_meanings_is_refused(self):
        self.app("photoshop")
        self.put(*MC, "Glow.aex")
        self.put(*VST3, "Glow.vst3")
        out = self.refused("glow", says="2 plugins here match")
        self.assertEqual(sorted(i["id"] for i in out["matches"]), ["shared:Glow.aex", "vst3:Glow.vst3"])
        self.trashed("shared:Glow.aex", self.drive(*MC, "Glow.aex"))
        self.trashed("glow", self.drive(*VST3, "Glow.vst3"))

    # --- links -----------------------------------------------------------------------------------------------------------

    def test_a_linked_plugin_only_loses_its_link(self):
        real = os.path.join(self.files, "Dev Panel")
        os.makedirs(os.path.join(real, "CSXS"))
        with open(os.path.join(real, "CSXS", "manifest.xml"), "w") as f:
            f.write(test_plugins.MANIFEST)
        aex = self.file("Linked.aex", "keep")
        os.makedirs(self.drive(*CEP))
        os.makedirs(self.drive(*MC))
        os.symlink(real, self.drive(*CEP, "com.example.panel"))
        os.symlink(aex, self.drive(*MC, "Linked.aex"))
        os.symlink("/nowhere/at/all", self.drive(*MC, "Broken.aex"))
        out = self.trashed("Example Panel", self.drive(*CEP, "com.example.panel"))
        self.assertTrue(out["link"])
        self.assertIn("only the link", out["note"])
        self.trashed("Linked.aex", self.drive(*MC, "Linked.aex"))
        self.trashed("Broken.aex", self.drive(*MC, "Broken.aex"))
        self.assertTrue(os.path.isfile(os.path.join(real, "CSXS", "manifest.xml")))
        with open(aex) as f:
            self.assertEqual(f.read(), "keep")
        self.assertTrue(all(os.path.islink(os.path.join(self.trash, "files", n))
                            for n in ("com.example.panel", "Linked.aex", "Broken.aex")))

    def test_a_link_to_another_disk_goes_to_the_trash_of_its_own(self):
        """The trash is chosen by where the link is, not by where it leads."""
        os.makedirs(self.drive(*MC))
        os.symlink("/proc/self", self.drive(*MC, "Far.aex"))
        self.trashed("Far.aex", self.drive(*MC, "Far.aex"))

    def test_a_linked_plugin_folder_is_refused(self):
        shared = os.path.join(self.home, "my-plugins")
        os.makedirs(shared)
        open(os.path.join(shared, "Effect.aex"), "w").close()
        os.makedirs(os.path.dirname(self.drive(*MC)))
        os.symlink(shared, self.drive(*MC))
        self.assertEqual(list(self.items()), ["shared:Effect.aex"])
        self.refused("Effect.aex", says="is a link to " + shared)
        self.assertTrue(os.path.isfile(os.path.join(shared, "Effect.aex")))

    def test_a_prefix_behind_a_link_is_fine(self):
        self.put(*MC, "Effect.aex")
        real, self.prefix = self.prefix, os.path.join(self.home, "Link")
        os.symlink(real, self.prefix)
        self.trashed("Effect.aex", self.drive(*MC, "Effect.aex"))

    # --- the trash -------------------------------------------------------------------------------------------------------

    def test_without_a_trash_nothing_is_removed(self):
        self.put(*MC, "Effect.aex")
        os.makedirs(os.path.dirname(self.trash), exist_ok=True)
        open(self.trash, "w").close()                                   # a file where the trash folder should be
        self.refused("Effect.aex", says="deletes nothing for good")
        os.remove(self.trash)
        os.makedirs(self.trash, mode=0o500)                             # one that cannot be written to
        self.refused("Effect.aex", says="the trash is not available")
        os.chmod(self.trash, 0o700)
        self.trashed("Effect.aex", self.drive(*MC, "Effect.aex"))

    def test_a_failing_move_leaves_everything(self):
        self.put(*MC, "Effect.aex")
        with mock.patch.object(self.cli.os, "rename", side_effect=OSError(28, "No space left on device")):
            rc, out = self.remove("Effect.aex")
        self.assertEqual(rc, 1)
        self.assertIn("Nothing was changed", out["reason"])
        self.assertTrue(os.path.isfile(self.drive(*MC, "Effect.aex")))
        self.assertEqual(os.listdir(os.path.join(self.trash, "info")), [])

    # --- a vendor's installer ----------------------------------------------------------------------------------------------

    def owned(self, name, keep):
        out = self.refused(name, says="belongs to Vendor FX")
        self.assertEqual(out["installed_by"], [{"id": out["installed_by"][0]["id"], "name": "Vendor FX", "removable": True}])
        self.assertIn("neutron plugins remove 'Vendor FX' --prefix", out["reason"])
        self.trashed(keep, self.drive(*MC, keep))                       # beside it, and not the vendor's

    def test_a_plugin_inno_setup_installed_names_its_program(self):
        for enc in ("utf-16-le", "latin-1"):
            with self.subTest(enc):
                shutil.rmtree(self.trash, True)
                self.reg(self.vendor())
                self.put(*MC, "VendorFX", "Fx.aex")
                self.put(*MC, "Vendor.aex")
                self.put("Program Files", "Vendor FX", "unins000.dat", data=inno_log(
                    "C:\\Program Files\\Vendor FX\\readme.txt", "\\".join(("C:",) + MC + ("Vendor.aexe",)),
                    "\\".join(("C:",) + MC + ("VendorFX", "Fx.aex")), encoding=enc))
                self.owned("VendorFX", "Vendor.aex")                    # "Vendor.aexe" in the log is another file

    def test_a_plugin_windows_installer_installed_names_its_program(self):
        self.put(*MC, "VendorFX", "Fx.aex")
        self.put(*MC, "VendorFX2.aex")
        self.reg(reg_section(UNINSTALL + MSI_CODE, {"DisplayName": "Vendor FX", "Publisher": "Vendor",
                                                    "WindowsInstaller": 1, "UninstallString": "MsiExec.exe /X" + MSI_CODE}),
                 reg_section("Software\\Microsoft\\Windows\\CurrentVersion\\Installer\\UserData\\S-1-5-18\\Components\\"
                             + "A" * 32, {MSI_PACKED: "\\".join(("C:",) + MC + ("VendorFX", "Fx.aex"))}))
        self.owned("VendorFX", "VendorFX2.aex")

    def test_a_plugin_folder_that_is_the_install_folder_names_its_program(self):
        folder = "\\".join(("C:",) + MC)
        self.put(*MC, "VendorFX", "unins000.exe")
        self.put(*MC, "VendorFX2", "Fx.aex")
        self.reg(reg_section(UNINSTALL + "V", {"DisplayName": "Vendor FX", "InstallLocation": folder + "\\VendorFX\\",
                                               "UninstallString": folder + "\\VendorFX\\unins000.exe"}))
        self.owned("VendorFX", "VendorFX2")

    def test_an_installer_that_used_the_whole_plugin_folder_claims_only_its_own(self):
        folder = "\\".join(("C:",) + MC)
        for n in ("unins000.exe", "Vendor.aex", "Mine.aex"):
            self.put(*MC, n)
        self.put(*MC, "unins000.dat", data=inno_log(folder + "\\Vendor.aex"))
        self.reg(reg_section(UNINSTALL + "V", {"DisplayName": "Vendor FX", "InstallLocation": folder,
                                               "UninstallString": folder + "\\unins000.exe"}))
        for n in ("unins000.exe", "unins000.dat"):
            self.refused(n, says="belongs to Vendor FX")
        self.owned("Vendor.aex", "Mine.aex")

    def test_a_program_that_cannot_be_uninstalled_any_more_claims_nothing(self):
        self.reg(self.vendor())
        self.put("Program Files", "Vendor FX", "unins000.dat", data=inno_log("\\".join(("C:",) + MC + ("Fx.aex",))))
        self.put(*MC, "Fx.aex")
        self.refused("Fx.aex", says="belongs to Vendor FX")
        os.remove(self.drive("Program Files", "Vendor FX", "unins000.exe"))
        self.trashed("Fx.aex", self.drive(*MC, "Fx.aex"))

    def test_a_program_of_the_same_name_is_pointed_out(self):
        self.reg(self.vendor(name="Vendor Pro-Q 4.13"))
        self.put(*VST3, "Vendor Pro-Q 4.vst3")
        out = self.trashed("Vendor Pro-Q 4.vst3", self.drive(*VST3, "Vendor Pro-Q 4.vst3"))
        self.assertEqual([p["name"] for p in out["maybe_installed_by"]], ["Vendor Pro-Q 4.13"])

    def uninstall(self, name, leave_entry=False):
        """`remove name` with a stand-in for the uninstaller that takes its entry out, as a real one does."""
        ran = []

        def fake(args, prefix, path, wine, kind="plugin", command=None, verb="install"):
            ran.append(command)
            if not leave_entry:
                self.reg()
            return {"ok": True, "exit_code": 0, "log": "/x.log"}
        with mock.patch.object(self.cli, "resolve_wine", return_value=("/x/wine", True)), \
                mock.patch.object(self.cli, "stamp_mismatch", return_value=None), \
                mock.patch.object(self.cli, "registry_to_disk", return_value="exited"), \
                mock.patch.object(self.cli, "_run_installer", side_effect=fake):
            return self.remove(name) + (ran,)

    def test_a_vendors_program_runs_its_own_uninstaller(self):
        self.reg(self.vendor())
        before = self.tree()
        rc, out = self.remove("Vendor FX", "--dry-run")
        self.assertEqual((rc, out["action"]), (0, "uninstall"))
        self.assertEqual(self.tree(), before)
        rc, out, ran = self.uninstall("Vendor FX")
        self.assertEqual((rc, out["result"], out["uninstall_entry_removed"]), (0, "uninstalled", True), out)
        self.assertEqual(ran, [["C:\\Program Files\\Vendor FX\\unins000.exe"]])
        self.assertFalse(os.path.exists(self.trash))

    def test_a_cancelled_uninstaller_is_no_success(self):
        self.reg(self.vendor())
        rc, out, ran = self.uninstall("Vendor FX", leave_entry=True)
        self.assertEqual((rc, out["ok"], len(ran)), (1, False, 1))
        self.assertIn("still installed", out["reason"])

    def test_adobes_and_hidden_programs_are_not_items_and_a_vendors_for_adobe_is(self):
        self.reg(self.vendor("A", "Genuine Service", "A", Publisher="Adobe Inc."),
                 self.vendor("B", "Vendor FX Part", "B", SystemComponent=1),
                 self.vendor("C", "Vendor FX for Adobe After Effects", "C"))
        self.assertEqual(list(self.items()), ["program:HKLM\\C"])
        self.refused("Genuine Service")
        self.refused("Vendor FX Part")

    # --- Adobe's own lists of UXP plugins ----------------------------------------------------------------------------------

    def test_adobes_uxp_registry_stops_naming_it(self):
        mine, old = self.old_install("com.example.pr", "1.0.0"), self.old_install("com.example.pr", "0.9.0")
        entry = lambda pid, v: {"name": "É", "pluginId": pid, "versionString": v,  # noqa: E731
                                "path": "$systemPlugins\\External\\%s_%s" % (pid, v)}
        other = entry("com.other", "2.0.0")
        reg = self.registry("premierepro.json", [other, entry("com.example.pr", "1.0.0")])
        os.chmod(reg, 0o640)
        # The old version's leftover folder is not the one listed: the list stays.
        out = self.trashed(old, old)
        self.assertNotIn("registry", out)
        with open(reg) as f:
            self.assertEqual(len(json.load(f)["plugins"]), 2)
        out = self.trashed("com.example.pr", mine)
        with open(reg, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"plugins": [other]})
        self.assertEqual(os.stat(reg).st_mode & 0o777, 0o640)
        self.assertEqual(out["registry"][0]["entries"], [entry("com.example.pr", "1.0.0")])
        self.assertIn("install it again", out["note"])
        self.assertEqual(os.listdir(os.path.dirname(reg)), ["premierepro.json"])

    def test_a_uxp_registry_that_cannot_be_kept_right_stops_it(self):
        mine = self.old_install("com.example.pr", "1.0.0")
        reg = self.registry("premierepro.json", [])
        with open(reg, "w") as f:
            f.write('{"plugins":[{"pluginId":"com.example.pr"')
        self.refused("com.example.pr", says="cannot be read")
        self.registry("premierepro.json", [{"pluginId": "com.example.pr", "path": "x\\com.example.pr_1.0.0"}])
        before = self.tree()
        with mock.patch.object(self.cli, "trash_path", side_effect=OSError("no")):
            self.assertEqual(self.remove("com.example.pr")[0], 1)
        self.assertEqual(self.tree(), before)
        self.assertTrue(os.path.isdir(mine))

    # --- open apps and Mud Hut -------------------------------------------------------------------------------------------

    def test_an_open_adobe_app_or_a_mud_hut_job_stops_it(self):
        self.put(*MC, "Effect.aex")
        self.refused("Effect.aex", code=3, says="close After Effects first", running=["aftereffects"])
        lock = os.path.join(self.prefix, ".mudhut", "lock")
        os.makedirs(os.path.dirname(lock))
        with open(lock, "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            self.refused("Effect.aex", code=3, says="Wait for that to finish")
        self.trashed("Effect.aex", self.drive(*MC, "Effect.aex"))

    def test_a_prefix_that_is_not_there(self):
        self.prefix = os.path.join(self.home, "nope")
        rc, out = self.remove("Effect.aex")
        self.assertEqual((rc, out["ok"]), (2, False))


if __name__ == "__main__":
    unittest.main()
