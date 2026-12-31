#!/usr/bin/env python3
"""`runtime install --version A --manifest <B>` must not install B labelled A.

The manifest was only resolved first when --version was absent, so with both
given the manifest's artifact was unpacked into neutron-wine-<A> and the
origin record said A -- a mislabelled runtime that stamps, menu pins and
update logic then trust. An empty --version/--manifest/--repo (an unset shell
variable) also silently fell back to the default runtime and reported
success.

Run:  python3 -m unittest test_runtime_manifest_version   (from tests/)
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import contextlib
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import tarfile
import tempfile
import unittest

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
_spec = importlib.util.spec_from_loader("neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
N = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(N)


class ManifestVersion(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = os.path.join(self.tmp.name, "neutron-wine-11.10-222", "bin")
        os.makedirs(root)
        with open(os.path.join(root, "wine"), "w") as f:
            f.write("222")
        self.tarball = os.path.join(self.tmp.name, "neutron-wine-11.10-222.tar.xz")
        with tarfile.open(self.tarball, "w:xz") as tar:
            tar.add(os.path.join(self.tmp.name, "neutron-wine-11.10-222"),
                    arcname="neutron-wine-11.10-222")
        with open(self.tarball, "rb") as f:
            sha = hashlib.sha256(f.read()).hexdigest()
        self.manifest = os.path.join(self.tmp.name, "manifest.json")
        with open(self.manifest, "w") as f:
            json.dump({"version": "11.10-222", "sha256": sha,
                       "artifact": "neutron-wine-11.10-222.tar.xz",
                       "url": "file://" + self.tarball,
                       "unpack_root": "neutron-wine-11.10-222"}, f)

    def install(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                rc = N.main(["--json", "runtime", "install", *argv])
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue()

    def test_version_and_manifest_disagreeing_is_refused(self):
        rc, out = self.install("--version", "11.10-111", "--manifest", self.manifest)
        self.assertNotEqual(rc, 0)
        self.assertIn("does not match", out)
        self.assertFalse(os.path.exists(
            os.path.join(N.NEUTRON_RUNTIMES_DIR, "neutron-wine-11.10-111")))

    def test_manifest_alone_installs_its_own_version(self):
        rc, out = self.install("--manifest", self.manifest)
        self.assertEqual(rc, 0, out)
        wine = os.path.join(N.NEUTRON_RUNTIMES_DIR, "neutron-wine-11.10-222", "bin", "wine")
        with open(wine) as f:
            self.assertEqual(f.read(), "222")

    def test_empty_values_are_refused(self):
        for argv in (("--version", ""), ("--manifest", ""), ("--repo", "")):
            rc, out = self.install(*argv)
            self.assertNotEqual(rc, 0, argv)
            self.assertIn("is empty", out, argv)


if __name__ == "__main__":
    unittest.main()
