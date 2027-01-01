#!/usr/bin/env python3
"""The Arch and Debian packaging files stay in step with the CLI and with packaging/nix/sources.json.

Known-bad: remove one 32-bit library from arch/PKGBUILD or debian/control.in, or change a version in sources.json without
running packaging/sources.py pkgbuild, and a test here fails.

Run:  python3 tests/test_packaging_files.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
PKG = os.path.join(ROOT, "packaging")


def _load(name, path):
    spec = importlib.util.spec_from_loader(name, importlib.machinery.SourceFileLoader(name, path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load("neutron_cli", os.path.join(ROOT, "bin", "neutron"))
S = _load("packaging_sources", os.path.join(PKG, "sources.py"))
U = _load("update_sources", os.path.join(PKG, "nix", "update-sources.py"))


def _read(*parts):
    with open(os.path.join(PKG, *parts), encoding="utf-8") as f:
        return f.read()


class PackagingFiles(unittest.TestCase):
    def test_pkgbuild_matches_the_pins(self):
        self.assertEqual(S.pkgbuild(S.load()), _read("arch", "PKGBUILD"))

    def test_arch_depends_on_every_32_bit_library(self):
        depends = re.search(r"(?ms)^depends=\((.*?)^\)", _read("arch", "PKGBUILD")).group(1).split()
        for lib, _why, packages in N.LIB32_LIBS:
            self.assertIn(packages["arch"], depends, lib)

    def test_debian_depends_on_every_32_bit_library(self):
        field = re.search(r"(?ms)^Depends:(.*?)^\S", _read("debian", "control.in")).group(1)
        depends = [d.split()[0] for d in field.replace("\n", " ").split(",") if d.strip()]
        for lib, _why, packages in N.LIB32_LIBS:
            self.assertIn(packages["debian"], depends, lib)

    def test_versions(self):
        def v(cli, rev=1):
            entry = {"version": "1"}
            return S.versions({"cli": {"version": cli}, "mudhut": entry, "collider": entry, "package": {"revision": rev}})
        self.assertEqual((v("1.0.0-beta.64")["ARCH_VERSION"], v("1.0.0-beta.64")["DEB_VERSION"]),
                         ("1.0.0beta64", "1.0.0~beta.64-1"))
        self.assertEqual((v("1.0.0")["ARCH_VERSION"], v("1.0.0", 3)["DEB_VERSION"]), ("1.0.0", "1.0.0-3"))

    def test_marker_names_the_package_managers_commands(self):
        for channel, package, command in (("pacman", "neutron-collider", "sudo pacman -Syu"),
                                          ("apt", "neutron-collider", "sudo apt update && sudo apt install neutron-collider"),
                                          ("aur", "neutron-collider-bin", "paru -Syu (or: yay -Syu)")):
            m = json.loads(S.marker(S.load(), channel, package))
            self.assertEqual((m["channel"], m["package"], m["update_command"]), (channel, package, command))
            self.assertIn(package, m["remove_command"])
            self.assertEqual(m["provides"]["collider"], "/usr/bin/neutron-collider")

    def test_revision(self):
        def run(changed, args):
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, "sources.json")
                old = {p: {"version": "1", "url": "u", "hash": "h"} for p in U.PARTS}
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(dict(old, package={"revision": 2}), f)
                with mock.patch.object(U, "entry", lambda part, tag: {"version": changed, "url": "u", "hash": "h"}), \
                        mock.patch.object(sys, "argv", ["x", "--file", path] + args), mock.patch("builtins.print"):
                    U.main()
                with open(path, encoding="utf-8") as f:
                    return json.load(f)["package"]["revision"]
        self.assertEqual(run("2", ["--cli", "v2"]), 1)
        self.assertEqual(run("2", ["--collider", "v2"]), 3)
        self.assertEqual(run("1", ["--collider", "v1"]), 2)

    def test_no_script_reads_our_signing_folder(self):
        for folder, _dirs, files in os.walk(PKG):
            for name in files:
                with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as f:
                    self.assertNotIn(".config/neutron-signing", f.read(), name)


if __name__ == "__main__":
    unittest.main()
