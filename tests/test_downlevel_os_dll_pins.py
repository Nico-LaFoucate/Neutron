#!/usr/bin/env python3
"""Windows parts that Microsoft's .NET Framework 4.0 package drops as Windows XP downlevel copies stay Wine's.
The case (2026-11-15, lab agent crc): `neutron programs dotnet` runs dotNetFx40_Full_x86_x64.exe as Windows XP, which
writes Windows Vista SP2's evr.dll (and dxva2.dll, uiautomationcore.dll) into system32/syswow64. Wine, with no override,
loads the 2010 evr; its sample allocator has no IMFVideoSampleAllocatorCallback (Windows 7 and later), and Camera
Raw's Crop tool (its Generative Expand help video) crashed Bridge and Photoshop 2026 in Wine's mf.dll. On Windows 10
these DLLs are the operating system's own. Provision pins them builtin, every time it runs, so a prefix that already
got the 2010 files is repaired by the next `neutron update` / `prefix provision`.
Everything runs on a fake runtime and prefix in a temp directory; no wine is started (reg_import is replaced by a recorder).
Run:  python3 tests/test_downlevel_os_dll_pins.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import json
import os
import shutil
import tempfile
import unittest

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
OVR = r"HKEY_CURRENT_USER\Software\Wine\DllOverrides"
DOWNLEVEL = ("evr", "dxva2", "uiautomationcore")


def _load_cli():
    spec = importlib.util.spec_from_loader(
        "neutron_cli_downlevel", importlib.machinery.SourceFileLoader("neutron_cli_downlevel", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()


class DownlevelPins(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neutron-downlevel-")
        self.addCleanup(shutil.rmtree, self.tmp)
        self.runtimes = os.path.join(self.tmp, "runtimes")
        self.prefix = os.path.join(self.tmp, "Prefix")
        for d in ("system32", "syswow64"):
            os.makedirs(os.path.join(self.prefix, "drive_c", "windows", d))
        saved = (N.reg_import, N.NEUTRON_RUNTIMES_DIR)
        self.addCleanup(lambda: (setattr(N, "reg_import", saved[0]), setattr(N, "NEUTRON_RUNTIMES_DIR", saved[1])))
        self.reg_calls = []

        def reg_import(wine, prefix, sections, tag="neutron"):
            self.reg_calls.append(json.loads(json.dumps(sections)))
            return True
        N.reg_import = reg_import
        N.NEUTRON_RUNTIMES_DIR = self.runtimes
        root = os.path.join(self.runtimes, "neutron-wine-11.10-209")
        os.makedirs(os.path.join(root, "bin"))
        os.makedirs(os.path.join(root, "share", "neutron"))
        self.wine = os.path.join(root, "bin", "wine")
        with open(self.wine, "w") as f:
            f.write("#!/bin/sh\n")
        os.chmod(self.wine, 0o755)
        with open(os.path.join(root, "share", "neutron", "natives.json"), "w") as f:
            json.dump({"format": 1, "files": []}, f)

    def written(self):
        return {k.lower(): v for k, v in self.reg_calls[-1][OVR].items()}

    def test_the_pins_name_the_downlevel_parts_builtin(self):
        for dll in DOWNLEVEL:
            self.assertEqual(N.PROVISION_DLL_OVERRIDES.get(dll), "builtin", dll)

    def test_provision_writes_them_even_with_the_2010_files_in_the_prefix(self):
        for d in ("system32", "syswow64"):
            with open(os.path.join(self.prefix, "drive_c", "windows", d, "evr.dll"), "wb") as f:
                f.write(b"MZ" + b"\0" * 62 + b"evrenderer.dll 6.0.6002.18084")
        N.stage_natives(self.wine, self.prefix)
        w = self.written()
        for dll in DOWNLEVEL:
            self.assertEqual(w.get(dll), "builtin", dll)
        self.assertTrue(os.path.exists(os.path.join(self.prefix, "drive_c", "windows", "system32", "evr.dll")))

    def test_dotnet_keeps_microsofts_mscoree_and_does_not_unpin_them(self):
        ovr = {k.lower(): v for k, v in N.DOTNET_REG[OVR].items()}
        self.assertEqual(ovr.get("mscoree"), "native")
        for dll in DOWNLEVEL:
            self.assertNotIn(dll, ovr)


if __name__ == "__main__":
    unittest.main()
