#!/usr/bin/env python3
"""A damaged runtime is installed again by setup, update and `runtime install` (tool review N9, 2026-12-23).

A runtime folder with a bin/wine counted as installed whatever else was gone (an interrupted prune or forced install, a
disk fault, a power loss), so `neutron update`, which the message about a damaged DLL told the user to run, answered
"already-installed" every time. Now files missing against the install record, a DLL that does not match natives.json, or
(a runtime installed before the record) an incomplete tree make it damaged, and it is replaced. The replacement is one
rename of a finished folder, with the old one kept until then; prune renames a runtime away before it deletes it.

Run:  python3 tests/test_runtime_repair.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
import time
import types
import unittest
from contextlib import redirect_stdout
from unittest import mock

import test_runtime_prune_and_uninstall as tr

VER = "11.10-256"
NAME = "neutron-wine-" + VER


class Repair(tr.FakeHome):
    def setUp(self):
        super().setUp()
        self.dist = os.path.join(self.home, "dist")
        src = os.path.join(self.home, "src", NAME)
        for rel, body in (("bin/wine", "#!/bin/sh\n"), ("lib/wine/x86_64-windows/ntdll.dll", "n"),
                          ("lib/neutron/d3d11.dll", "good"), ("share/wine/wine.inf", "")):
            os.makedirs(os.path.dirname(os.path.join(src, rel)), exist_ok=True)
            with open(os.path.join(src, rel), "w") as f:
                f.write(body)
        os.makedirs(os.path.join(src, "share", "neutron"))
        with open(os.path.join(src, "share", "neutron", "natives.json"), "w") as f:
            json.dump({"files": [{"file": "lib/neutron/d3d11.dll", "dll": "d3d11", "prefix_dir": "system32",
                                  "sha256": hashlib.sha256(b"good").hexdigest(), "override": {}}]}, f)
        os.makedirs(self.dist)
        tarball = os.path.join(self.dist, NAME + ".tar.xz")
        with tarfile.open(tarball, "w:xz") as t:
            t.add(src, arcname=NAME)
        with open(tarball, "rb") as f:
            sha = hashlib.sha256(f.read()).hexdigest()
        with open(os.path.join(self.dist, NAME + ".manifest.json"), "w") as f:
            json.dump({"version": VER, "artifact": NAME + ".tar.xz", "sha256": sha, "unpack_root": NAME}, f)
        self.root = os.path.join(self.rt, NAME)
        self.dll = os.path.join(self.root, "lib", "neutron", "d3d11.dll")

    def install(self):
        """What setup and update do for the runtime, from a local folder."""
        return self.cli._install_runtime(types.SimpleNamespace(json=True), self.dist)

    def whole(self):
        with open(self.dll) as f:
            self.assertEqual(f.read(), "good")
        self.assertTrue(os.path.isfile(os.path.join(self.root, "bin", "wine")))
        self.assertTrue(os.path.isfile(os.path.join(self.root, "lib", "wine", "x86_64-windows", "ntdll.dll")))
        self.assertEqual(os.listdir(self.rt), [NAME], "nothing else is left in the runtimes folder")

    def test_a_whole_runtime_is_not_downloaded_again(self):
        self.assertEqual(self.install(), (VER, "installed"))
        self.whole()
        with mock.patch.object(self.cli, "_sync_tree", side_effect=AssertionError("installed again")):
            self.assertEqual(self.install(), (VER, "already-installed"))
            self.assertEqual(self.install(), (VER, "already-installed"), "the record survives the check")
            open(os.path.join(self.root, "a-file-of-the-users"), "w").close()
            self.assertEqual(self.install(), (VER, "already-installed"))

    def test_a_dll_that_changed_is_repaired(self):
        self.install()
        with open(self.dll, "w") as f:
            f.write("bad!")
        self.assertIn("d3d11.dll", self.cli._runtime_damage(self.root))
        self.assertEqual(self.install(), (VER, "installed"))
        self.whole()

    def test_a_missing_file_is_repaired(self):
        self.install()
        os.remove(os.path.join(self.root, "lib", "wine", "x86_64-windows", "ntdll.dll"))
        self.assertIn("missing", self.cli._runtime_damage(self.root))
        self.assertEqual(self.install(), (VER, "installed"))
        self.whole()

    def test_an_incomplete_runtime_from_before_the_record_is_repaired_once(self):
        os.makedirs(os.path.join(self.root, "bin"))
        open(os.path.join(self.root, "bin", "wine"), "w").close()        # all an interrupted deletion left
        self.assertEqual(self.install(), (VER, "installed"))
        self.whole()
        self.assertEqual(self.install(), (VER, "already-installed"))

    def test_a_damaged_runtime_in_use_is_left_and_said(self):
        self.install()
        with open(self.dll, "w") as f:
            f.write("bad!")
        exe = os.path.join(self.root, "bin", "sleep")
        shutil.copy("/bin/sleep", exe)
        self.procs.append(subprocess.Popen([exe, "60"]))
        time.sleep(0.2)
        with self.assertRaisesRegex(RuntimeError, "is damaged .*close"):
            self.install()
        self.assertTrue(os.path.isfile(exe))

    def test_a_failed_download_keeps_the_old_one(self):
        self.install()
        with open(self.dll, "w") as f:
            f.write("bad!")
        os.remove(os.path.join(self.dist, NAME + ".tar.xz"))
        with self.assertRaisesRegex(RuntimeError, "download failed"):
            self.install()
        self.assertTrue(os.path.isfile(os.path.join(self.root, "bin", "wine")))

    def test_the_old_tree_is_never_merged_with_the_new_one(self):
        # rmtree used to leave files behind silently, and the new tree was then moved INTO the old folder.
        self.install()
        with open(self.dll, "w") as f:
            f.write("bad!")
        with mock.patch.object(self.cli.shutil, "rmtree", lambda *a, **k: None):
            self.assertEqual(self.install(), (VER, "installed"))
        self.assertFalse(os.path.exists(os.path.join(self.root, NAME)))
        with open(self.dll) as f:
            self.assertEqual(f.read(), "good")

    def test_the_message_names_a_command_that_repairs_it(self):
        self.install()
        with open(self.dll, "w") as f:
            f.write("bad!")
        p = self.prefix("Adobe", 1)
        with mock.patch.object(self.cli, "reg_import", return_value=True):
            step = self.cli.stage_natives(os.path.join(self.root, "bin", "wine"), p)
        self.assertFalse(step["ok"])
        self.assertIn("`neutron runtime install --version %s`" % VER, step["detail"])

    def test_an_interrupted_prune_leaves_no_half_runtime(self):
        self.runtime("neutron-wine-11.10-100", 1000)
        self.runtime("neutron-wine-11.10-101", 2000)
        with mock.patch.object(self.cli.shutil, "rmtree", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.call("--json", "runtime", "prune", "--yes")
        self.assertFalse(os.path.exists(os.path.join(self.rt, "neutron-wine-11.10-100")))
        rc, text = self.call("--json", "runtime", "prune", "--yes")          # the next prune finishes the job
        self.assertEqual(rc, 0, text)
        self.assertEqual(os.listdir(self.rt), ["neutron-wine-11.10-101"])


if __name__ == "__main__":
    unittest.main()
