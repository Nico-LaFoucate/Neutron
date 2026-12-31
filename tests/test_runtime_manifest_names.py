#!/usr/bin/env python3
"""`runtime install --manifest`: the names in a manifest stay in Neutron's download folder (2026-12-31).

`artifact` and `unpack_root` were joined to the download folder as they came, and the download was written before its
checksum was looked at: "../x" landed beside it, and an absolute path replaced that file. The version is a folder name too.

Run:  python3 tests/test_runtime_manifest_names.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import contextlib
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import tarfile
import tempfile
import unittest

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
_spec = importlib.util.spec_from_loader("ncli_names", importlib.machinery.SourceFileLoader("ncli_names", _CLI))
N = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(N)
ROOT = "neutron-wine-11.10-222"


class ManifestNames(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = t.name
        os.makedirs(os.path.join(self.tmp, ROOT, "bin"))
        with open(os.path.join(self.tmp, ROOT, "bin", "wine"), "w") as f:
            f.write("222")
        self.tar = os.path.join(self.tmp, ROOT + ".tar.xz")
        with tarfile.open(self.tar, "w:xz") as tar:
            tar.add(os.path.join(self.tmp, ROOT), arcname=ROOT)
        self.victim = os.path.join(self.tmp, "victim.txt")
        with open(self.victim, "w") as f:
            f.write("mine")
        self.addCleanup(shutil.rmtree, os.path.join(N.NEUTRON_RUNTIMES_DIR, ROOT), ignore_errors=True)

    def install(self, **change):
        with open(self.tar, "rb") as f:
            sha = hashlib.sha256(f.read()).hexdigest()
        path = os.path.join(self.tmp, "manifest.json")
        with open(path, "w") as f:
            json.dump({"version": "11.10-222", "sha256": sha, "artifact": ROOT + ".tar.xz", "url": "file://" + self.tar,
                       "unpack_root": ROOT, **change}, f)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                rc = N.main(["--json", "runtime", "install", "--manifest", path])
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue()

    def files(self):
        d = N.NEUTRON_RUNTIMES_DIR
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def test_names_that_leave_the_folder_are_refused(self):
        before = self.files()
        for change in ({"artifact": "../evil.tar.xz"}, {"artifact": self.victim}, {"artifact": ".."}, {"artifact": 7},
                       {"artifact": self.victim, "sha256": "0" * 64}, {"unpack_root": "../" + ROOT},
                       {"unpack_root": self.tmp}, {"unpack_root": "."}, {"version": "../../x"}, {"version": "x/../../y"}):
            rc, out = self.install(**change)
            self.assertNotEqual(rc, 0, change)
            self.assertIn("is not a", out, change)
            self.assertEqual(self.files(), before, change)
        with open(self.victim) as f:
            self.assertEqual(f.read(), "mine")

    def test_an_ordinary_manifest_installs(self):
        rc, out = self.install()
        self.assertEqual(rc, 0, out)
        self.assertIn(ROOT, self.files())


if __name__ == "__main__":
    unittest.main()
