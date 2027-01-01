#!/usr/bin/env python3
"""Collider's menu entry names its window class (2026-10-27).

Ubuntu 26.04 VM, the no-terminal install test: Collider launched from its menu entry showed a gear in
GNOME's dock. GNOME ties a window to a .desktop entry by StartupWMClass (or the entry's file name);
Collider's window class is "collider", as in the AppImage's own Collider.desktop, and
neutron-collider.desktop had no StartupWMClass.

Known-bad: NEUTRON_CLI_UNDER_TEST=<pre-fix copy> fails.

Run:  python3 tests/test_collider_menu_entry.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
import tempfile
import unittest
from unittest import mock

_CLI = os.environ.get("NEUTRON_CLI_UNDER_TEST") or \
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli():
    spec = importlib.util.spec_from_loader(
        "neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()


class ColliderEntry(unittest.TestCase):
    def test_names_the_window_class(self):
        with tempfile.TemporaryDirectory() as tmp:
            apps = os.path.join(tmp, "applications")
            appimage = os.path.join(tmp, "Collider.AppImage")
            open(appimage, "w").close()
            with mock.patch.object(N, "APPS_DIR", apps), \
                    mock.patch.object(N, "refresh_desktop_caches", lambda *a: None):
                N._collider_desktop_entry(appimage)
            with open(os.path.join(apps, "neutron-collider.desktop")) as f:
                lines = f.read().splitlines()
            self.assertIn("StartupWMClass=collider", lines)
            self.assertIn("Name=Collider", lines)   # the app's name; "Neutron Collider" up to 1.0.0-beta.65


    def _write(self, tmp, keep_own=False):
        """_collider_desktop_entry with --appimage-extract faked (it drops one PNG); returns the icon folder."""
        apps = os.path.join(tmp, "applications")
        if keep_own:
            os.makedirs(apps)
            open(os.path.join(apps, "collider.desktop"), "w").close()
        appimage = os.path.join(tmp, "Collider.AppImage")
        open(appimage, "w").close()

        def extract(cmd, cwd=None, **kw):
            os.makedirs(os.path.join(cwd, "squashfs-root"))
            with open(os.path.join(cwd, "squashfs-root", "collider.png"), "wb") as f:
                f.write(b"\x89PNG")
        with mock.patch.object(N, "APPS_DIR", apps), \
                mock.patch.object(N.subprocess, "run", extract), \
                mock.patch.object(N, "refresh_desktop_caches", lambda *a: None):
            N._collider_desktop_entry(appimage)
        return apps, os.path.join(tmp, "icons", "hicolor", "256x256", "apps")

    def test_installs_the_icon_the_menu_entries_name(self):
        """Every entry the CLI writes for an app or program without an icon of its own says Icon=COLLIDER_ICON
        (Fedora 45 + Ubuntu 26.04 VMs, 2026-11-29: they said Icon=collider, which nothing installs)."""
        with tempfile.TemporaryDirectory() as tmp:
            apps, icons = self._write(tmp)
            self.assertTrue(os.path.isfile(os.path.join(icons, N.COLLIDER_ICON + ".png")))
            with open(os.path.join(apps, "neutron-collider.desktop")) as f:
                self.assertIn("Icon=%s" % N.COLLIDER_ICON, f.read().splitlines())

    def test_installs_the_icon_when_keeping_the_users_own_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            apps, icons = self._write(tmp, keep_own=True)
            self.assertTrue(os.path.isfile(os.path.join(icons, N.COLLIDER_ICON + ".png")))
            self.assertFalse(os.path.exists(os.path.join(apps, "neutron-collider.desktop")))


if __name__ == "__main__":
    unittest.main()
