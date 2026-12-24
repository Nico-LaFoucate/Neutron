#!/usr/bin/env python3
"""Two prefixes with one folder name keep their own menu entries, icons, app ids and links (2026-12-23).

A prefix's id was its folder name in lowercase letters, digits and dashes. ~/Neutron-Prefixes/Adobe and /mnt/ssd/Adobe
were both `adobe`, and two names in Chinese both `prefix`, so whichever was provisioned last took the other's launcher:
its menu entry and dock pin opened the other prefix's app, and the first prefix had none.

Run (from tests/):  python3 test_same_named_prefixes.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import os
import shutil
import tempfile
import unittest
from unittest import mock

from test_programs import _load_cli, make_lnk

SCHEME_REG = ('WINE REGISTRY Version 2\n\n#arch=win64\n\n[Software\\\\Classes\\\\foosignin] 1\n"URL Protocol"=""\n\n'
              '[Software\\\\Classes\\\\foosignin\\\\shell\\\\open\\\\command] 1\n@="C:\\\\Foo\\\\login.exe %1"\n\n')


class SameNamedPrefixes(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="neutron-test-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.cli = _load_cli({"HOME": self.home, "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
                              "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
                              "XDG_CACHE_HOME": os.path.join(self.home, ".cache")})

    def prefix(self, *parts, app="photoshop", program=True):
        p = os.path.join(self.home, *parts)
        if app:
            exe = os.path.join(p, self.cli.APP_PROFILES[app]["exe"])
            os.makedirs(os.path.dirname(exe), exist_ok=True)
            open(exe, "w").close()
        start = os.path.join(p, "drive_c", "ProgramData", "Microsoft", "Windows", "Start Menu", "Programs")
        os.makedirs(start, exist_ok=True)
        if program:
            os.makedirs(os.path.join(p, "drive_c", "Foo"), exist_ok=True)
            open(os.path.join(p, "drive_c", "Foo", "foo.exe"), "w").close()
            with open(os.path.join(start, "Foo.lnk"), "wb") as f:
                f.write(make_lnk(r"C:\Foo\foo.exe"))
            self.cli._record_programs(p, sorted(self.cli._shortcut_state(p)))
        with open(os.path.join(p, "user.reg"), "w") as f:
            f.write(SCHEME_REG)
        return p

    def provision(self, prefix):
        """What provision does for the menu."""
        with mock.patch.object(self.cli, "install_neutron_mime_package"), \
             mock.patch.object(self.cli, "refresh_desktop_caches", return_value={}), \
             mock.patch.object(self.cli, "_pe_extract_icon_png", return_value=prefix.encode()), \
             mock.patch.object(self.cli, "_menu_runtime_version", return_value="11.10-256"):
            return self.cli.register_app_desktop_entries(prefix)

    def entries(self, prefix=None):
        """{entry file: the prefix it opens}, for one prefix when given."""
        out = {}
        for n in sorted(os.listdir(self.cli.APPS_DIR)):
            for p in self.cli._exec_prefixes(os.path.join(self.cli.APPS_DIR, n)):
                if prefix in (None, p):
                    out[n] = p
        return out

    def text(self, entry):
        with open(os.path.join(self.cli.APPS_DIR, entry)) as f:
            return f.read()

    def check_apart(self, a, b):
        self.provision(a)
        first = {n: self.text(n) for n in self.entries(a)}
        self.provision(b)
        self.assertEqual(len(first), 3, first)                          # Photoshop, Foo and the links
        self.assertEqual({n: self.text(n) for n in self.entries(a)}, first)       # nothing of the first one's changed
        self.assertEqual(len(self.entries(b)), 3, self.entries())
        self.assertNotEqual(self.cli._prefix_slug(a), self.cli._prefix_slug(b))
        shop = next(n for n in self.entries(b) if "photoshop" in n)
        ident = shop[:-len(".desktop")]
        self.assertIn("StartupWMClass=%s\n" % ident, self.text(shop))
        self.assertIn("NEUTRON_WAYLAND_APP_ID=%s" % ident, self.text(shop))
        env = {}
        self.cli._apply_app_env(env, "photoshop", self.cli.APP_PROFILES["photoshop"], b, "/x.conf")
        self.assertEqual(env["NEUTRON_WAYLAND_APP_ID"], ident)            # a launch from Collider has the same id
        icons = os.path.join(self.cli.DATA_HOME, "icons", "hicolor", "256x256", "apps")
        for p in (a, b):
            with open(os.path.join(icons, "neutron-photoshop-%s.png" % self.cli._prefix_slug(p)), "rb") as f:
                self.assertEqual(f.read(), p.encode())
        # It stays so, whichever is provisioned next.
        before = self.entries()
        for p in (a, b, b, a):
            self.provision(p)
        self.assertEqual(self.entries(), before)

    def test_one_folder_name_in_two_places(self):
        a, b = self.prefix("Neutron-Prefixes", "Adobe"), self.prefix("ssd", "Adobe")
        self.check_apart(a, b)
        self.assertIn("neutron-photoshop-adobe.desktop", self.entries(a))   # the first one's name and pins stay
        shop = next(n for n in self.entries(b) if "photoshop" in n)
        self.assertIn("Name=Photoshop (ssd/Adobe)\n", self.text(shop))

    def test_two_names_with_no_latin_letters(self):
        self.check_apart(self.prefix("Neutron-Prefixes", "素材"), self.prefix("Neutron-Prefixes", "Реклама"))

    def test_a_name_that_ends_like_another_is_not_that_name(self):
        a = self.prefix("Neutron-Prefixes", "My Adobe")
        self.provision(a)
        b = self.prefix("Neutron-Prefixes", "Adobe")
        self.provision(b)
        self.assertIn("neutron-photoshop-adobe.desktop", self.entries(b))
        self.assertIn("neutron-photoshop-my-adobe.desktop", self.entries(a))

    def test_prefixes_that_overwrote_each_other_get_apart(self):
        """What an earlier Neutron left: the last one provisioned has the shared entries, the first one the rest."""
        a, b = self.prefix("Neutron-Prefixes", "Adobe"), self.prefix("ssd", "Adobe")
        with mock.patch.object(self.cli, "_prefix_slug", self.cli._prefix_name_slug):
            self.provision(self.prefix("Neutron-Prefixes", "Adobe", app="premiere"))
            self.provision(b)
        self.assertEqual((len(self.entries(a)), len(self.entries(b))), (1, 3))
        for p in (a, b):
            self.provision(p)
        self.assertEqual((len(self.entries(a)), len(self.entries(b))), (4, 3), self.entries())

    def test_a_program_whose_entry_gets_a_new_name_keeps_its_links_and_its_runtime(self):
        """The default of a scheme named the entry that goes; it is the new entry's from then on, not nobody's. And an
        entry re-made on its own (the scheme watch) keeps the runtime the old one pinned."""
        a, b = self.prefix("Neutron-Prefixes", "Adobe"), self.prefix("ssd", "Adobe")
        with mock.patch.object(self.cli, "_prefix_slug", self.cli._prefix_name_slug):
            self.provision(self.prefix("Neutron-Prefixes", "Adobe"))
        with open(os.path.join(b, "user.reg"), "a") as f:
            f.write('[Software\\\\Classes\\\\foolink] 1\n"URL Protocol"=""\n\n'
                    '[Software\\\\Classes\\\\foolink\\\\shell\\\\open\\\\command] 1\n@="C:\\\\Foo\\\\foo.exe %1"\n\n')
        self.assertEqual(self.cli._program_entry_pin(b, "foo"), None)       # `a`'s entry is not b's
        entry = os.path.join(self.cli.APPS_DIR, "neutron-program-foo-adobe.desktop")
        with open(entry) as f:
            text = f.read().replace(a, b).replace("11.10-256", "11.10-200")
        with open(entry, "w") as f:
            f.write(text)
        mimeapps = os.path.join(self.cli.CONFIG_HOME, "mimeapps.list")
        os.makedirs(os.path.dirname(mimeapps), exist_ok=True)
        with open(mimeapps, "w") as f:
            f.write("[Default Applications]\nx-scheme-handler/foolink=neutron-program-foo-adobe.desktop\n")
        self.assertEqual(self.cli._program_entry_pin(b, "foo"), "11.10-200")
        self.provision(b)
        new = "neutron-program-foo-%s.desktop" % self.cli._prefix_slug(b)
        self.assertNotEqual(new, os.path.basename(entry))
        self.assertIn(new, self.entries(b))
        self.assertFalse(os.path.exists(entry))
        with open(mimeapps) as f:
            self.assertIn("x-scheme-handler/foolink=%s\n" % new, f.read())

    def test_a_prefix_moved_elsewhere_keeps_its_entries(self):
        a = self.prefix("Neutron-Prefixes", "Adobe")
        self.provision(a)
        names = sorted(self.entries(a))
        os.makedirs(os.path.join(self.home, "big"))
        b = os.path.join(self.home, "big", "Adobe")
        shutil.move(a, b)
        self.provision(b)
        self.assertEqual(sorted(self.entries()), names)
        self.assertEqual(set(self.entries().values()), {b})

    def test_a_prefix_on_a_drive_that_is_not_mounted_keeps_its_entries(self):
        mount = tempfile.mkdtemp(prefix="neutron-test-mount-")            # outside the home folder, as /mnt is
        self.addCleanup(shutil.rmtree, mount, True)
        a = self.prefix(os.path.join(mount, "Adobe"))
        self.provision(a)
        before = self.entries(a)
        shutil.rmtree(a)                                                   # the empty mount point is left
        self.provision(self.prefix("Neutron-Prefixes", "Adobe"))
        self.assertEqual(self.entries(a), before)

    def test_logs_of_one_are_never_the_others(self):
        a, b = self.prefix("Neutron-Prefixes", "Adobe"), self.prefix("ssd", "Adobe")
        self.provision(a)
        self.provision(b)
        logs = self.cli.NEUTRON_LOGS_DIR
        os.makedirs(logs, exist_ok=True)
        for i in range(30):
            open(os.path.join(logs, "photoshop-%s-20261223-1000%02d.log" % (self.cli._prefix_slug(b), i)), "w").close()
        self.assertIsNone(self.cli._newest_log("photoshop", a))
        self.assertIsNotNone(self.cli._newest_log("photoshop", b))
        self.cli._prune_app_logs(logs, "photoshop", self.cli._prefix_slug(a), keep=1)
        self.assertEqual(len(os.listdir(logs)), 30)

    def test_the_shader_cache_folder_keeps_its_name(self):
        b = self.prefix("ssd", "Adobe")
        before = self.cli._vkd3d_cache_dir(b)
        self.provision(self.prefix("Neutron-Prefixes", "Adobe"))
        self.provision(b)
        self.assertEqual(self.cli._vkd3d_cache_dir(b), before)


if __name__ == "__main__":
    unittest.main()
