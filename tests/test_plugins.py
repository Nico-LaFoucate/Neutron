#!/usr/bin/env python3
"""`neutron plugins install|list|folder` (2026-10-26).

Plugins go where their Windows installers put them: .aex/.prm into the MediaCore folder After Effects, Premiere Pro and
Media Encoder share, Photoshop and Illustrator plugins into the app's Plug-ins folder, scripts into the app's scripts
folder, a .zxp unpacked into the CEP extensions folder under its bundle id with its signature checked BEFORE anything is
replaced. Vendor installers run in the prefix; that path needs Wine and is covered by the lab, not here.

Run:  python3 tests/test_plugins.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from unittest import mock

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli(env):
    with mock.patch.dict(os.environ, env):
        spec = importlib.util.spec_from_loader(
            "neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod


MANIFEST = ('<?xml version="1.0"?><ExtensionManifest Version="7.0" ExtensionBundleId="com.example.panel" '
            'ExtensionBundleVersion="1.2.0" ExtensionBundleName="Example Panel"></ExtensionManifest>')


class Plugins(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="neutron-test-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.env = {"HOME": self.home, "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
                    "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
                    "XDG_CACHE_HOME": os.path.join(self.home, ".cache")}
        self.cli = _load_cli(self.env)
        self.prefix = os.path.join(self.home, "Adobe")
        os.makedirs(os.path.join(self.prefix, "drive_c", "users", "u"))
        self.files = os.path.join(self.home, "files")
        os.makedirs(self.files)

    def app(self, app_id, year="2026"):
        exe = os.path.join(self.prefix, self.cli.APP_PROFILES[app_id]["exe"].replace("2025", year).replace("2024", year))
        os.makedirs(os.path.dirname(exe), exist_ok=True)
        open(exe, "w").close()

    def file(self, name, data="x"):
        p = os.path.join(self.files, name)
        with open(p, "w") as f:
            f.write(data)
        return p

    def zxp(self, name, drop_signed_file=False, unsigned=False):
        """A .zxp whose META-INF/signatures.xml carries the real digests of its files, as CEP checks them."""
        tree = os.path.join(self.files, name + ".tree")
        os.makedirs(os.path.join(tree, "CSXS"))
        with open(os.path.join(tree, "CSXS", "manifest.xml"), "w") as f:
            f.write(MANIFEST)
        with open(os.path.join(tree, "index.js"), "w") as f:
            f.write("console.log(1)")
        if not unsigned:
            self.sign(tree)
        if drop_signed_file:
            os.remove(os.path.join(tree, "index.js"))
        path = os.path.join(self.files, name)
        with zipfile.ZipFile(path, "w") as z:
            for root, _d, fs in os.walk(tree):
                for f in fs:
                    full = os.path.join(root, f)
                    z.write(full, os.path.relpath(full, tree))
        return path

    def sign(self, tree):
        """Write a META-INF/signatures.xml the way cep_signature_status reads one."""
        import base64, hashlib
        refs = []
        for rel in ("CSXS/manifest.xml", "index.js"):
            with open(os.path.join(tree, rel), "rb") as f:
                digest = base64.b64encode(hashlib.sha256(f.read()).digest()).decode()
            refs.append('<Reference URI="%s"><DigestMethod Algorithm="http://www.w3.org/2001/04/xmlenc#sha256"/>'
                        '<DigestValue>%s</DigestValue></Reference>' % (rel, digest))
        os.makedirs(os.path.join(tree, "META-INF"))
        with open(os.path.join(tree, "META-INF", "signatures.xml"), "w") as f:
            f.write('<?xml version="1.0"?><signatures><Signature Id="PackageSignature"><SignedInfo>%s</SignedInfo>'
                    '</Signature></signatures>' % "".join(refs))

    def install(self, *argv):
        args = self.cli.build_parser().parse_args(["--json", "plugins", "install", "--prefix", self.prefix, *argv])
        buf = io.StringIO()
        with mock.patch.dict(os.environ, self.env), redirect_stdout(buf):
            try:
                rc = args.func(args)
            except SystemExit as e:
                rc = e.code
        return rc, json.loads(buf.getvalue())

    def drive(self, *parts):
        return os.path.join(self.prefix, "drive_c", *parts)

    def test_signature_reader_accepts_the_test_package(self):
        tree = os.path.join(self.files, "t")
        os.makedirs(os.path.join(tree, "CSXS"))
        with open(os.path.join(tree, "CSXS", "manifest.xml"), "w") as f:
            f.write(MANIFEST)
        with open(os.path.join(tree, "index.js"), "w") as f:
            f.write("console.log(1)")
        self.sign(tree)
        self.assertEqual(self.cli.cep_signature_status(tree), ([], []))

    def test_shared_plugins_go_to_mediacore(self):
        aex = self.file("Effect.aex")
        folder = os.path.join(self.files, "VendorFX")
        os.makedirs(os.path.join(folder, "sub"))
        open(os.path.join(folder, "sub", "Fx.aex"), "w").close()
        rc, out = self.install(aex, folder)
        self.assertEqual(rc, 0, out)
        mc = self.drive("Program Files", "Adobe", "Common", "Plug-ins", "7.0", "MediaCore")
        self.assertTrue(os.path.isfile(os.path.join(mc, "Effect.aex")))
        self.assertTrue(os.path.isfile(os.path.join(mc, "VendorFX", "sub", "Fx.aex")))

    def test_vst3_file_and_bundle_go_to_common_vst3(self):
        single = self.file("Single.vst3")
        bundle = os.path.join(self.files, "Pro-Q.vst3")
        os.makedirs(os.path.join(bundle, "Contents", "x86_64-win"))
        open(os.path.join(bundle, "Contents", "x86_64-win", "Pro-Q.vst3"), "w").close()
        rc, out = self.install(single, bundle)
        self.assertEqual(rc, 0, out)
        vst3 = self.drive("Program Files", "Common Files", "VST3")
        self.assertTrue(os.path.isfile(os.path.join(vst3, "Single.vst3")))
        self.assertTrue(os.path.isfile(os.path.join(vst3, "Pro-Q.vst3", "Contents", "x86_64-win", "Pro-Q.vst3")))
        self.assertEqual(self.cli.plugins_inventory(self.prefix)["vst3"], ["Pro-Q.vst3", "Single.vst3"])
        self.assertIn("Scan for Plug-Ins", out["installed"][0]["note"])

    def test_an_installer_that_adds_vst3_says_how_to_load_it(self):
        exe = self.file("setup.exe")
        vst3 = self.drive("Program Files", "Common Files", "VST3")

        def fake_installer(args, prefix, path, wine):
            os.makedirs(vst3, exist_ok=True)
            open(os.path.join(vst3, "Vendor EQ.vst3"), "w").close()
            return {"ok": True}
        with mock.patch.object(self.cli, "_running_app_ids", return_value=[]), \
             mock.patch.object(self.cli, "resolve_wine", return_value=("/x/wine", True)), \
             mock.patch.object(self.cli, "stamp_mismatch", return_value=False), \
             mock.patch.object(self.cli, "_run_installer", side_effect=fake_installer):
            rc, out = self.install(exe)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["installed"][0]["vst3"], ["Vendor EQ.vst3"])
        self.assertIn("Manage Audio Plug-ins", out["installed"][0]["note"])

    def test_replacing_keeps_the_old_file_for_a_running_app(self):
        aex = self.file("Effect.aex", "new")
        mc = self.drive("Program Files", "Adobe", "Common", "Plug-ins", "7.0", "MediaCore")
        os.makedirs(mc)
        with open(os.path.join(mc, "Effect.aex"), "w") as f:
            f.write("old")
        held = open(os.path.join(mc, "Effect.aex"))         # an app with the plugin loaded
        self.addCleanup(held.close)
        rc, out = self.install(aex)
        self.assertEqual(rc, 0)
        self.assertTrue(out["installed"][0]["replaced"])
        self.assertEqual(held.read(), "old")                  # replaced by rename, not rewritten in place
        with open(os.path.join(mc, "Effect.aex")) as f:
            self.assertEqual(f.read(), "new")

    def tree(self, root, files):
        """Write {relative path: text} under `root`."""
        for rel, text in files.items():
            p = os.path.join(root, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(text)
        return root

    def read_tree(self, root):
        out = {}
        for d, _dirs, files in os.walk(root):
            for n in files:
                with open(os.path.join(d, n)) as f:
                    out[os.path.relpath(os.path.join(d, n), root)] = f.read()
        return out

    def test_a_folder_is_added_to_the_one_already_there(self):
        mc = self.drive("Program Files", "Adobe", "Common", "Plug-ins", "7.0", "MediaCore")
        self.tree(os.path.join(mc, "Vendor"), {"A.aex": "a", "a.license": "key", "B.aex": "old", "Presets/mine.ffx": "m"})
        held = open(os.path.join(mc, "Vendor", "B.aex"))      # an app with the plugin loaded
        self.addCleanup(held.close)
        src = self.tree(os.path.join(self.files, "Vendor"), {"B.aex": "new", "Presets/theirs.ffx": "t"})
        rc, out = self.install(src)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.read_tree(os.path.join(mc, "Vendor")),
                         {"A.aex": "a", "a.license": "key", "B.aex": "new", "Presets/mine.ffx": "m",
                          "Presets/theirs.ffx": "t"})
        self.assertEqual(held.read(), "old")
        self.assertEqual((out["installed"][0]["merged"], out["installed"][0]["replaced"]), (True, True))
        self.assertEqual(os.listdir(mc), ["Vendor"])          # nothing of Neutron's left beside it

    def test_a_folder_named_like_one_of_adobes_keeps_adobes_plugins(self):
        self.app("illustrator")
        plugs = self.cli.plugin_dir(self.prefix, "illustrator")
        self.tree(os.path.join(plugs, "Tools"), {"Pen.aip": "adobe"})
        rc, out = self.install(self.tree(os.path.join(self.files, "Tools"), {"Vendor.aip": "v"}))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.read_tree(os.path.join(plugs, "Tools")), {"Pen.aip": "adobe", "Vendor.aip": "v"})

    def test_a_file_and_a_folder_with_one_name_change_nothing(self):
        mc = self.drive("Program Files", "Adobe", "Common", "Plug-ins", "7.0", "MediaCore")
        self.tree(os.path.join(mc, "Vendor"), {"Presets": "a file", "A.aex": "a"})
        src = self.tree(os.path.join(self.files, "Vendor"), {"A.aex": "new", "Presets/x.ffx": "x"})
        rc, out = self.install(src)
        self.assertNotEqual(rc, 0)
        self.assertIn("nothing was changed", out["installed"][0]["reason"])
        self.assertEqual(self.read_tree(os.path.join(mc, "Vendor")), {"Presets": "a file", "A.aex": "a"})
        self.assertEqual(os.listdir(mc), ["Vendor"])

    def test_a_vst3_bundle_is_replaced_whole(self):
        vst3 = self.drive("Program Files", "Common Files", "VST3")
        self.tree(os.path.join(vst3, "Eq.vst3"), {"Contents/old.dll": "old"})
        rc, out = self.install(self.tree(os.path.join(self.files, "Eq.vst3"), {"Contents/new.dll": "new"}))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.read_tree(vst3), {"Eq.vst3/Contents/new.dll": "new"})

    def test_names_that_differ_in_case_are_one_name(self):
        """As on Windows: a new version whose files are spelled in another case replaces the old one, instead of leaving
        two copies of the plugin for the app to load."""
        mc = self.drive("Program Files", "Adobe", "Common", "Plug-ins", "7.0", "MediaCore")
        self.tree(os.path.join(mc, "Vendor"), {"Effect.aex": "old", "a.license": "key", "Presets/Mine.ffx": "m"})
        rc, out = self.install(self.tree(os.path.join(self.files, "vendor"), {"effect.AEX": "new", "presets/x.ffx": "x"}))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.read_tree(mc), {"Vendor/Effect.aex": "new", "Vendor/a.license": "key",
                                              "Vendor/Presets/Mine.ffx": "m", "Vendor/Presets/x.ffx": "x"})

    def test_a_vst3_bundle_is_back_when_the_new_one_cannot_take_its_place(self):
        vst3 = self.drive("Program Files", "Common Files", "VST3")
        self.tree(os.path.join(vst3, "Eq.vst3"), {"Contents/eq.dll": "old"})
        src = self.tree(os.path.join(self.files, "Eq.vst3"), {"Contents/eq.dll": "new"})
        real = os.rename

        def rename(a, b):
            if os.path.basename(a).startswith(".neutron-new-"):
                raise OSError(5, "Input/output error")
            return real(a, b)
        with mock.patch.object(self.cli.os, "rename", rename):
            rc, _out = self.install(src)
        self.assertNotEqual(rc, 0)
        self.assertEqual(self.read_tree(vst3), {"Eq.vst3/Contents/eq.dll": "old"})

    def test_a_vst3_file_and_a_vst3_folder_replace_each_other(self):
        vst3 = self.drive("Program Files", "Common Files", "VST3")
        folder = self.tree(os.path.join(self.files, "a", "Eq.vst3"), {"Contents/eq.dll": "folder"})
        self.tree(os.path.join(self.files, "b"), {"Eq.vst3": "file"})
        for src, want in ((os.path.join(self.files, "b", "Eq.vst3"), {"Eq.vst3": "file"}),
                          (folder, {"Eq.vst3/Contents/eq.dll": "folder"}),
                          (os.path.join(self.files, "b", "Eq.vst3"), {"Eq.vst3": "file"})):
            rc, out = self.install(src)
            self.assertEqual(rc, 0, out)
            self.assertEqual(self.read_tree(vst3), want)

    def test_photoshop_plugin_needs_photoshop(self):
        f8 = self.file("Filter.8bf")
        rc, out = self.install(f8)
        self.assertNotEqual(rc, 0)
        self.assertIn("Photoshop is not installed", out["installed"][0]["reason"])
        self.app("photoshop")
        rc, out = self.install(f8)
        self.assertEqual(rc, 0, out)
        self.assertTrue(out["installed"][0]["to"].endswith(os.path.join("Adobe Photoshop 2026", "Plug-ins", "Filter.8bf")))

    def test_scripts_need_the_app(self):
        js = self.file("Panel.jsx")
        self.app("aftereffects")
        rc, out = self.install(js)
        self.assertNotEqual(rc, 0)
        self.assertIn("--app", out["installed"][0]["reason"])
        rc, out = self.install("--app", "aftereffects", js)
        self.assertEqual(rc, 0, out)
        self.assertTrue(out["installed"][0]["to"].endswith(os.path.join("Scripts", "ScriptUI Panels", "Panel.jsx")))

    def test_zxp_unpacks_under_its_bundle_id(self):
        rc, out = self.install(self.zxp("good.zxp"))
        self.assertEqual(rc, 0, out)
        r = out["installed"][0]
        self.assertEqual((r["id"], r["version"], r["signature"]), ("com.example.panel", "1.2.0", "valid"))
        self.assertTrue(os.path.isfile(self.drive("Program Files (x86)", "Common Files", "Adobe", "CEP", "extensions",
                                                  "com.example.panel", "CSXS", "manifest.xml")))

    def test_a_damaged_zxp_changes_nothing(self):
        self.assertEqual(self.install(self.zxp("good.zxp"))[0], 0)
        rc, out = self.install(self.zxp("bad.zxp", drop_signed_file=True))
        self.assertNotEqual(rc, 0)
        self.assertIn("nothing was changed", out["installed"][0]["reason"])
        ext = self.drive("Program Files (x86)", "Common Files", "Adobe", "CEP", "extensions")
        self.assertEqual(self.cli.cep_signature_status(os.path.join(ext, "com.example.panel")), ([], []))
        self.assertEqual([n for n in os.listdir(ext) if n.startswith(".")], [])

    def damage(self, path, compress=False):
        """Spoil the packed data of the last file in a zip (its list of files stays right)."""
        if compress:
            names = {}
            with zipfile.ZipFile(path) as z:
                names = {i.filename: z.read(i) for i in z.infolist()}
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
                for n, data in names.items():
                    z.writestr(n, data)
        with zipfile.ZipFile(path) as z:
            last = max(z.infolist(), key=lambda i: i.header_offset)
        with open(path, "r+b") as f:
            at = last.header_offset + 30 + len(last.filename.encode())
            f.seek(at)
            byte = f.read(1)[0]
            f.seek(at)
            f.write(b"\xff" if compress else bytes([byte ^ 0xff]))      # 0xff: no kind of deflate block
        return path

    def test_a_package_that_does_not_unpack_fails_alone(self):
        self.app("photoshop")
        self.assertEqual(self.install(self.zxp("good.zxp"))[0], 0)
        ext = self.drive("Program Files (x86)", "Common Files", "Adobe", "CEP", "extensions")
        for compress in (False, True):
            zxp = self.damage(self.zxp("bad%d.zxp" % compress), compress)
            ccx = self.damage(self.ccx("bad%d.ccx" % compress), compress)
            rc, out = self.install(zxp, ccx, self.file("Effect.aex"))
            self.assertNotEqual(rc, 0)
            self.assertEqual([r["ok"] for r in out["installed"]], [False, False, True], out)
            for r in out["installed"][:2]:
                self.assertIn("damaged", r["reason"])
                self.assertIn("Download it again", r["reason"])
            self.assertEqual(os.listdir(ext), ["com.example.panel"])
            self.assertEqual(os.listdir(self.uxp_dir()), [])

    def test_a_full_disk_while_unpacking_leaves_nothing_behind(self):
        self.app("photoshop")
        self.assertEqual(self.install(self.zxp("good.zxp"))[0], 0)
        self.assertEqual(self.install(self.ccx("good.ccx"))[0], 0)
        ext = self.drive("Program Files (x86)", "Common Files", "Adobe", "CEP", "extensions")
        real = zipfile.ZipFile.extractall

        def full(zf, path, *a):
            real(zf, path, *a)
            raise OSError(28, "No space left on device")
        with mock.patch.object(zipfile.ZipFile, "extractall", full):
            rc, out = self.install(self.zxp("new.zxp"), self.ccx("new.ccx", version="2.0.0"))
        self.assertNotEqual(rc, 0)
        for r in out["installed"]:
            self.assertIn("No space left", r["reason"])
            self.assertNotIn("damaged", r["reason"])
        self.assertEqual(os.listdir(ext), ["com.example.panel"])
        self.assertEqual(os.listdir(self.uxp_dir()), ["com.example.uxp_1.0.0"])

    def test_the_old_version_is_back_when_the_new_one_cannot_take_its_place(self):
        self.app("photoshop")
        self.assertEqual(self.install(self.zxp("good.zxp"))[0], 0)
        self.assertEqual(self.install(self.ccx("good.ccx"))[0], 0)
        real = os.rename

        def rename(a, b):
            if os.path.basename(a).startswith(".neutron-new-"):
                raise OSError(5, "Input/output error")
            return real(a, b)
        with mock.patch.object(self.cli.os, "rename", rename):
            rc, out = self.install(self.zxp("new.zxp"), self.ccx("new.ccx", version="2.0.0"))
        self.assertEqual([r["ok"] for r in out["installed"]], [False, False], out)
        ext = self.drive("Program Files (x86)", "Common Files", "Adobe", "CEP", "extensions")
        self.assertEqual(os.listdir(ext), ["com.example.panel"])
        self.assertEqual(os.listdir(self.uxp_dir()), ["com.example.uxp_1.0.0"])

    def test_neutrons_half_unpacked_folder_is_not_an_extension(self):
        self.assertEqual(self.install(self.zxp("good.zxp"))[0], 0)
        ext = self.drive("Program Files (x86)", "Common Files", "Adobe", "CEP", "extensions")
        shutil.copytree(os.path.join(ext, "com.example.panel"), os.path.join(ext, ".neutron-new-com.example.panel"))
        self.assertEqual([i for i, _m in self.cli._cep_manifests(self.prefix)], ["com.example.panel"])

    def test_unsigned_zxp_installs_with_a_note(self):
        rc, out = self.install(self.zxp("unsigned.zxp", unsigned=True))
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["installed"][0]["signature"], "unsigned")
        self.assertIn("PlayerDebugMode", out["installed"][0]["note"])

    def ccx(self, name, pid="com.example.uxp", version="1.0.0", host="PS", extra=None):
        """A .ccx: a zip with a UXP manifest.json at its root."""
        path = os.path.join(self.files, name)
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("manifest.json", json.dumps({"id": pid, "name": "Example UXP", "version": version,
                                                    "manifestVersion": 5, "host": {"app": host, "minVersion": "24.0"}}))
            z.writestr("index.html", "<html></html>")
            for n in extra or ():
                z.writestr(n, "x")
        return path

    def uxp_dir(self):
        """The per-user fallback folder `plugins install` unpacks into."""
        return self.drive("users", "u", "AppData", "Roaming", "Adobe", "UXP", "Plugins", "External")

    def system_uxp_dir(self):
        """The all-users fallback folder: Adobe's installer agent's, and where Neutron put plugins before 2026-11-12."""
        return self.drive("Program Files", "Common Files", "Adobe", "UXP", "Plugins", "External")

    def test_ccx_unpacks_into_the_uxp_fallback_folder(self):
        self.app("photoshop")
        rc, out = self.install(self.ccx("p.ccx"))
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.isfile(os.path.join(self.uxp_dir(), "com.example.uxp_1.0.0", "manifest.json")))
        self.assertEqual(out["installed"][0]["apps"], ["photoshop"])
        self.assertIn("Plugins menu", out["installed"][0]["note"])
        self.assertEqual([(e["id"], e["version"]) for e in self.cli.plugins_inventory(self.prefix)["uxp"]],
                         [("com.example.uxp", "1.0.0")])

    def test_a_new_ccx_version_replaces_the_old(self):
        self.app("photoshop")
        self.install(self.ccx("a.ccx", version="1.0.0"))
        rc, out = self.install(self.ccx("b.ccx", version="1.1.0"))
        self.assertEqual(rc, 0, out)
        self.assertTrue(out["installed"][0]["replaced"])
        self.assertEqual(sorted(os.listdir(self.uxp_dir())), ["com.example.uxp_1.1.0"])

    def test_ccx_needs_its_app_and_safe_paths(self):
        rc, out = self.install(self.ccx("p.ccx"))
        self.assertNotEqual(rc, 0)
        self.assertIn("Photoshop, which is not installed", out["installed"][0]["reason"])
        self.app("photoshop")
        rc, out = self.install(self.ccx("bad.ccx", extra=["../escape.js"]))
        self.assertNotEqual(rc, 0)
        self.assertIn("unsafe path", out["installed"][0]["reason"])
        self.assertFalse(os.path.exists(self.uxp_dir()) and os.listdir(self.uxp_dir()))

    def test_ccx_warns_when_a_per_user_registry_exists(self):
        self.app("photoshop")
        reg = self.drive("users", "u", "AppData", "Roaming", "Adobe", "UXP", "PluginsInfo", "v1")
        os.makedirs(reg)
        open(os.path.join(reg, "PS.json"), "w").close()
        rc, out = self.install(self.ccx("p.ccx"))
        self.assertEqual(rc, 0, out)
        self.assertIn("PS.json", out["installed"][0]["note"])

    # PluginsInfo\v1\premierepro.json as Adobe's installer agent (UPIA) wrote it in the lab (2026-11-12, after installing
    # Animation Composer). With it in place Premiere no longer reads the all-users folder, only what it lists; UPIA
    # rewrites it from its own database on its next install, so an entry Neutron added would not last.
    UPIA_ENTRY = {"hostMinVersion": "25.1.0", "name": "Animation Composer for Premiere",
                  "path": "$systemPlugins\\External\\com.misterhorse.animationcomposer.premiere.uxp_2.2.3",
                  "pluginId": "com.misterhorse.animationcomposer.premiere.uxp", "status": "enabled", "type": "uxp",
                  "versionString": "2.2.3"}

    def registry(self, name, entries):
        reg = self.drive("Program Files", "Common Files", "Adobe", "UXP", "PluginsInfo", "v1")
        os.makedirs(reg, exist_ok=True)
        with open(os.path.join(reg, name), "w") as f:
            json.dump({"plugins": entries}, f, sort_keys=True, separators=(",", ":"))
        return os.path.join(reg, name)

    def old_install(self, pid, version, host="premierepro"):
        """A plugin folder as `plugins install` left it in the all-users folder before 2026-11-12."""
        d = os.path.join(self.system_uxp_dir(), "%s_%s" % (pid, version))
        os.makedirs(d)
        with open(os.path.join(d, "manifest.json"), "w") as f:
            json.dump({"id": pid, "version": version, "host": {"app": host, "minVersion": "25.0"}}, f)
        return d

    def test_ccx_goes_to_the_per_user_folder_and_leaves_adobes_registry_alone(self):
        self.app("premiere")
        reg = self.registry("premierepro.json", [self.UPIA_ENTRY])
        before = open(reg).read()
        rc, out = self.install(self.ccx("p.ccx", pid="com.example.pr", host="premierepro"))
        self.assertEqual(rc, 0, out)
        self.assertEqual(os.listdir(self.uxp_dir()), ["com.example.pr_1.0.0"])
        self.assertFalse(os.path.exists(self.system_uxp_dir()))
        self.assertEqual(open(reg).read(), before)
        self.assertNotIn("registry", out["installed"][0]["note"])

    def test_old_installs_move_once_adobes_registry_leaves_them_out(self):
        self.app("premiere")
        mine = self.old_install("com.example.pr", "1.0.0")
        adobes_old = self.old_install("com.misterhorse.animationcomposer.premiere.uxp", "2.2.2")   # UPIA's leftover
        self.assertEqual(self.cli.uxp_migrate_to_user_folder(self.prefix), [])   # no registry: it still loads
        self.assertTrue(os.path.isdir(mine))
        self.registry("premierepro.json", [self.UPIA_ENTRY])
        self.assertEqual(self.cli.uxp_migrate_to_user_folder(self.prefix), ["com.example.pr_1.0.0"])
        self.assertEqual(os.listdir(self.uxp_dir()), ["com.example.pr_1.0.0"])
        self.assertTrue(os.path.isdir(adobes_old))
        self.assertEqual(self.cli.uxp_migrate_to_user_folder(self.prefix), [])

    def test_a_new_version_removes_the_old_all_users_copy(self):
        self.app("premiere")
        old = self.old_install("com.example.pr", "1.0.0")
        rc, out = self.install(self.ccx("p.ccx", pid="com.example.pr", host="premierepro", version="1.1.0"))
        self.assertEqual(rc, 0, out)
        self.assertTrue(out["installed"][0]["replaced"])
        self.assertFalse(os.path.exists(old))   # both would load while no registry exists
        self.assertEqual(os.listdir(self.uxp_dir()), ["com.example.pr_1.1.0"])
        self.assertEqual([(e["id"], e["version"]) for e in self.cli.plugins_inventory(self.prefix)["uxp"]],
                         [("com.example.pr", "1.1.0")])

    def test_unknown_types_are_refused(self):
        rc, out = self.install(self.file("readme.txt"))
        self.assertNotEqual(rc, 0)
        self.assertIn("not a plugin type", out["installed"][0]["reason"])
        self.assertIn(".ccx", out["installed"][0]["reason"])

    def test_installers_wait_for_closed_apps(self):
        exe = self.file("setup.exe")
        with mock.patch.object(self.cli, "_running_app_ids", return_value=["aftereffects"]):
            rc, out = self.install(exe)
        self.assertNotEqual(rc, 0)
        self.assertIn("close After Effects first", out["installed"][0]["reason"])

    def test_list_reads_extensions_and_vendor_programs(self):
        self.install(self.zxp("good.zxp"))
        with open(os.path.join(self.prefix, "system.reg"), "w") as f:
            f.write('WINE REGISTRY Version 2\n\n'
                    '[Software\\\\Microsoft\\\\Windows\\\\CurrentVersion\\\\Uninstall\\\\BorisFX] 1700000000\n'
                    '"DisplayName"="Boris FX Sapphire"\n"Publisher"="Boris FX"\n"DisplayVersion"="2026.0"\n\n'
                    '[Software\\\\Wow6432Node\\\\Microsoft\\\\Windows\\\\CurrentVersion\\\\Uninstall\\\\Adobe] 1700000000\n'
                    '"DisplayName"="Adobe Genuine Service"\n"Publisher"="Adobe Inc."\n\n')
        inv = self.cli.plugins_inventory(self.prefix)
        self.assertEqual([e["id"] for e in inv["extensions"]], ["com.example.panel"])
        self.assertEqual(inv["programs"], [{"name": "Boris FX Sapphire", "publisher": "Boris FX", "version": "2026.0"}])


if __name__ == "__main__":
    unittest.main()
