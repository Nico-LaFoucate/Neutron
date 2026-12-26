"""Windows 10's .NET Framework 4.8 parts that the downlevel install leaves out (lab 11-05, Affinity 3.3's Canva sign-in
died with FileNotFoundException for System.Runtime.WindowsRuntime 4.0.0.0): `neutron programs dotnet` puts
System.Runtime.WindowsRuntime and System.Runtime.WindowsRuntime.UI.Xaml where the KB4486153 cab's manifests put them, after
an install and on a prefix that already has .NET 4.8 without them."""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)

import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import struct
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from test_report_and_menu_quoting import _tiny_pe

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli(env):
    with mock.patch.dict(os.environ, env):
        spec = importlib.util.spec_from_loader(
            "neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod


def _read(path):
    with open(path, "rb") as f:
        return f.read()


def _write(path, data):
    with open(path, "wb") as f:
        f.write(data)
    return path


def make_cab(members, kind=0, block=32768, reserve=20):
    """A one-folder Microsoft cabinet holding `members` ({name: bytes}) in order, stored (kind 0) like the .NET 4.8 update
    cabs, with a header reserve as theirs has."""
    names = list(members)
    stream = b"".join(members[n] for n in names)
    head_len = 36 + 4 + reserve
    folder_len = 8
    entries, uoff = b"", 0
    for n in names:
        entries += struct.pack("<IIHHHH", len(members[n]), uoff, 0, 0x5b21, 0, 0x20) + n.encode("latin-1") + b"\0"
        uoff += len(members[n])
    files_off = head_len + folder_len
    data_off = files_off + len(entries)
    chunks = [stream[i:i + block] for i in range(0, len(stream), block)] or [b""]
    data = b"".join(struct.pack("<IHH", 0, len(c), len(c)) + c for c in chunks)
    total = data_off + len(data)
    head = struct.pack("<4sIIIIIBBHHHHH", b"MSCF", 0, total, 0, files_off, 0, 3, 1, 1, len(names), 4, 0, 0)
    head += struct.pack("<HBB", reserve, 0, 0) + b"\0" * reserve
    folder = struct.pack("<IHH", data_off, len(chunks), kind)
    return head + folder + entries + data


class DotnetWinrtTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="neutron-dotnet-winrt-")
        self.addCleanup(shutil.rmtree, self.home)
        self.cli = _load_cli({"HOME": self.home, "XDG_DATA_HOME": os.path.join(self.home, "share")})
        self.prefix = os.path.join(self.home, "prefix")
        self.win = os.path.join(self.prefix, "drive_c", "windows")
        for d in ("system32", "syswow64", "temp"):
            os.makedirs(os.path.join(self.win, d))
        self.reg(None)
        self.mscoree(wine=True)
        # Stand-in contents for the four cab members, the pinned table rebuilt around them (same members and places).
        self.blobs = {m: (b"MZ" + m.encode() * 900)[: 70000 + 7 * i] for i, (m, *_r) in enumerate(self.cli.DOTNET48_WINRT)}
        self.table = tuple((m, hashlib.sha256(self.blobs[m]).hexdigest(), len(self.blobs[m]), places)
                           for m, _sha, _size, places in self.cli.DOTNET48_WINRT)
        self.cab = make_cab({"amd64_aaa.manifest": b"<?xml?>" * 50, **self.blobs, "x86_zzz.manifest": b"<?xml?>"})

    def reg(self, release):
        lines = ["WINE REGISTRY Version 2", ""]
        if release is not None:
            lines += [r"[Software\\Microsoft\\NET Framework Setup\\NDP\\v4\\Full] 1793714852",
                      "#time=1dd6b9cab18023a", '"Install"=dword:00000001', '"Release"=dword:%08x' % release,
                      '"Version"="4.8.03761"', ""]
        with open(os.path.join(self.prefix, "system.reg"), "w") as f:
            f.write("\n".join(lines) + "\n")

    def mscoree(self, wine, clr=(4, 8, 3761, 0)):
        """mscoree.dll, Wine's or Microsoft's; with Microsoft's its runtime of version `clr` (None: without one)."""
        for d in ("system32", "syswow64"):
            with open(os.path.join(self.win, d, "mscoree.dll"), "wb") as f:
                f.write(b"MZ" + (b"\0" * 62) + (b"Wine builtin DLL" if wine else b"Microsoft shim  ") + b"\0" * 400)
        for d in () if wine or not clr else ("Framework", "Framework64"):
            p = os.path.join(self.win, "Microsoft.NET", d, "v4.0.30319", "clr.dll")
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(_tiny_pe(clr))

    def placed(self):
        return {rel: _read(os.path.join(self.win, *rel.split("/")))
                for _m, _s, _z, places in self.table for rel in places
                if os.path.isfile(os.path.join(self.win, *rel.split("/")))}

    def run_dotnet(self, cab=None, unpacks=True):
        runs, regs = [], []
        cab = self.cab if cab is None else cab

        def wine_run(wine, prefix, argv, timeout=120, overrides=None):
            exe = os.path.basename(argv[0])
            runs.append((exe, tuple(argv[1:]), overrides))
            self.assertTrue(os.path.isfile(argv[0]), "the package is copied into the prefix before it runs")
            if exe.startswith("ndp48") and argv[1:2] == ["/x:C:\\windows\\temp\\neutron-ndp48"]:
                if unpacks:
                    d = os.path.join(self.win, "temp", "neutron-ndp48")
                    os.makedirs(d, exist_ok=True)
                    with open(os.path.join(d, self.cli.DOTNET48_WINRT_CAB), "wb") as f:
                        f.write(cab)
                    with open(os.path.join(d, "netfx_Full.mzz"), "wb") as f:
                        f.write(b"\0" * 1000)
            elif exe.startswith("ndp48"):
                self.reg(528049)
                self.mscoree(wine=False)
                for d in ("Framework", "Framework64"):
                    p = os.path.join(self.win, "Microsoft.NET", d, "v4.0.30319", "RegAsm.exe")
                    os.makedirs(os.path.dirname(p), exist_ok=True)
                    _write(p, b"MZ")
            return 0

        def reg_import(wine, prefix, sections, tag="neutron"):
            regs.append(sections)
            return True

        cache = os.path.join(self.home, "cache")
        os.makedirs(cache, exist_ok=True)
        out = io.StringIO()
        with mock.patch.object(self.cli, "DOTNET48_WINRT", self.table), \
             mock.patch.object(self.cli, "resolve_wine", return_value=("/rt/bin/wine", True)), \
             mock.patch.object(self.cli, "stamp_mismatch", return_value=None), \
             mock.patch.object(self.cli, "mudhut_busy", return_value=None), \
             mock.patch.object(self.cli, "_running_app_ids", return_value=[]), \
             mock.patch.object(self.cli, "_running_program_ids", return_value=[]), \
             mock.patch.object(self.cli, "_fetch_dotnet", return_value=None), \
             mock.patch.object(self.cli, "_ms_have", return_value=True), \
             mock.patch.object(self.cli, "_ms_cached", side_effect=lambda sha: _write(os.path.join(cache, sha), b"MZ")), \
             mock.patch.object(self.cli, "_remove_wine_mono", return_value=["Wine Mono Windows Support"]), \
             mock.patch.object(self.cli, "_wine_mono_entries", return_value=[]), \
             mock.patch.object(self.cli, "_restore_wine_mono", return_value={"status": "installed"}), \
             mock.patch.object(self.cli, "_wine_run", side_effect=wine_run), \
             mock.patch.object(self.cli, "reg_import", side_effect=reg_import), \
             mock.patch.object(self.cli, "wineserver_wait"), \
             mock.patch.object(self.cli, "_reg_query_dword",
                               side_effect=lambda w, p, k, n: self.cli._system_reg_value(p, self.cli.DOTNET_NDP_KEY, n)), \
             redirect_stdout(out):
            try:
                rc = self.cli.main(["--json", "programs", "dotnet", "--prefix", self.prefix])
            except SystemExit as e:
                rc = e.code
        lines = [json.loads(l) for l in out.getvalue().splitlines() if l.strip().startswith("{")]
        return rc, lines[-1], runs, regs

    # --- where they go ----------------------------------------------------------------------------------------

    def test_each_assembly_goes_to_the_gac_and_both_framework_folders_as_the_manifests_say(self):
        places = sorted(rel for _m, _s, _z, p in self.cli.DOTNET48_WINRT for rel in p)
        self.assertEqual(places, sorted([
            "Microsoft.NET/assembly/GAC_MSIL/System.Runtime.WindowsRuntime/v4.0_4.0.0.0__b77a5c561934e089/"
            "System.Runtime.WindowsRuntime.dll",
            "Microsoft.NET/assembly/GAC_MSIL/System.Runtime.WindowsRuntime.UI.Xaml/v4.0_4.0.0.0__b77a5c561934e089/"
            "System.Runtime.WindowsRuntime.UI.Xaml.dll",
            "Microsoft.NET/Framework/v4.0.30319/System.Runtime.WindowsRuntime.dll",
            "Microsoft.NET/Framework/v4.0.30319/System.Runtime.WindowsRuntime.UI.Xaml.dll",
            "Microsoft.NET/Framework64/v4.0.30319/System.Runtime.WindowsRuntime.dll",
            "Microsoft.NET/Framework64/v4.0.30319/System.Runtime.WindowsRuntime.UI.Xaml.dll"]))
        # msil components: GAC + Framework; amd64 NetFx4- components: Framework64 (the cab's manifests)
        for member, _sha, _size, p in self.cli.DOTNET48_WINRT:
            want = ("Microsoft.NET/Framework64/",) if member.startswith("amd64_netfx4-") else \
                   ("Microsoft.NET/assembly/GAC_MSIL/", "Microsoft.NET/Framework/")
            self.assertEqual(tuple(rel[:len(w)] for rel, w in zip(p, want)), want)

    # --- reading the cab --------------------------------------------------------------------------------------

    def test_the_stored_cab_gives_each_member_whole_across_data_blocks(self):
        path = os.path.join(self.home, "x.cab")
        _write(path, make_cab({"a.manifest": b"x" * 40000, **self.blobs}, block=4096))
        got = self.cli._cab_read_stored(path, list(self.blobs))
        self.assertEqual(got, self.blobs)

    def test_a_compressed_cab_is_refused_not_misread(self):
        path = os.path.join(self.home, "x.cab")
        _write(path, make_cab(self.blobs, kind=3))                     # LZX
        with self.assertRaisesRegex(ValueError, "compressed"):
            self.cli._cab_read_stored(path, list(self.blobs))

    def test_a_missing_member_is_named(self):
        path = os.path.join(self.home, "x.cab")
        _write(path, make_cab({"other.dll": b"MZ"}))
        with self.assertRaisesRegex(ValueError, "not in the cabinet"):
            self.cli._cab_read_stored(path, ["wanted.dll"])

    # --- the command ------------------------------------------------------------------------------------------

    def test_an_install_ends_with_them_in_place(self):
        rc, result, runs, _regs = self.run_dotnet()
        self.assertEqual((rc, result["ok"], result["status"], result["winrt"]), (self.cli.EX_OK, True, "installed", "added"))
        self.assertEqual([r[0] for r in runs], ["dotNetFx40_Full_x86_x64.exe", "ndp48-x86-x64-allos-enu.exe",
                                                "ndp48-x86-x64-allos-enu.exe"])
        self.assertEqual(runs[-1][1], ("/x:C:\\windows\\temp\\neutron-ndp48", "/q"))
        placed = self.placed()
        self.assertEqual(len(placed), 6)
        for member, _sha, _size, places in self.table:
            for rel in places:
                self.assertEqual(placed[rel], self.blobs[member])
        # nothing left behind: the unpacked package (about 2.3 GB for real) and the copied installer
        self.assertEqual(sorted(os.listdir(os.path.join(self.win, "temp"))), [])

    def test_rerunning_on_a_prefix_with_dotnet_but_not_them_repairs_it(self):
        self.reg(528049)
        self.mscoree(wine=False)
        rc, result, runs, regs = self.run_dotnet()
        self.assertEqual((rc, result["ok"], result["status"]), (self.cli.EX_OK, True, "repaired"))
        self.assertEqual(runs, [("ndp48-x86-x64-allos-enu.exe", ("/x:C:\\windows\\temp\\neutron-ndp48", "/q"), None)])
        self.assertEqual(regs, [])                     # .NET itself is not touched
        self.assertEqual(len(self.placed()), 6)
        rc, result, runs, _regs = self.run_dotnet()    # and then it is left alone
        self.assertEqual((rc, result["status"], runs), (self.cli.EX_OK, "present", []))

    def test_a_different_file_in_their_place_is_replaced_by_microsofts(self):
        self.reg(528049)
        self.mscoree(wine=False)
        member, _sha, _size, places = self.table[0]
        stand_in = os.path.join(self.win, *places[0].split("/"))
        os.makedirs(os.path.dirname(stand_in))
        _write(stand_in, b"MZ lab stand-in")
        rc, result, _runs, _regs = self.run_dotnet()
        self.assertEqual((rc, result["status"]), (self.cli.EX_OK, "repaired"))
        self.assertEqual(_read(stand_in), self.blobs[member])

    def test_a_checksum_mismatch_places_nothing_and_says_so(self):
        self.reg(528049)
        self.mscoree(wine=False)
        bad = dict(self.blobs)
        first = next(iter(bad))
        bad[first] = bad[first][:-1] + b"!"
        rc, result, _runs, _regs = self.run_dotnet(cab=make_cab(bad))
        self.assertEqual((rc, result["ok"], result["status"]), (self.cli.EX_FAIL, False, "failed"))
        self.assertIn("checksum mismatch", result["reason"])
        self.assertEqual(self.placed(), {})
        self.assertEqual(sorted(os.listdir(os.path.join(self.win, "temp"))), [])

    def test_a_package_that_does_not_unpack_is_reported(self):
        rc, result, _runs, _regs = self.run_dotnet(unpacks=False)
        self.assertEqual((rc, result["ok"], result["status"]), (self.cli.EX_FAIL, False, "failed"))
        self.assertIn("Windows Runtime support could not be added", result["reason"])
        self.assertEqual(self.placed(), {})


if __name__ == "__main__":
    unittest.main()
