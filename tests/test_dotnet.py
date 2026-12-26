"""Microsoft .NET Framework 4.8 as an opt-in step (`neutron programs dotnet`, C169): telling .NET Framework programs
from native ones, telling Microsoft's .NET from Wine Mono, and what the install writes."""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)

import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import struct
import subprocess
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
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


def make_pe(clr_version=None, far=True):
    """A minimal PE32+ exe. With clr_version, a CLR header and a metadata root naming that runtime, the metadata past the
    first 64 KB (far) as in a large program."""
    size = 0x30000
    b = bytearray(size)
    b[0:2] = b"MZ"
    struct.pack_into("<I", b, 0x3c, 0x80)
    b[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", b, 0x84, 0x8664, 1, 0, 0, 0, 240, 0x22)     # 1 section, 240-byte optional header
    opt = 0x98
    struct.pack_into("<H", b, opt, 0x20b)
    va, raw = 0x1000, 0x400
    struct.pack_into("<8sIIII", b, opt + 240, b".text", 0x2f000, va, 0x2f000, raw)
    if clr_version:
        cli_rva = 0x2000
        meta_rva = 0x13000 if far else 0x3000
        struct.pack_into("<II", b, opt + 112 + 14 * 8, cli_rva, 72)
        struct.pack_into("<IHHII", b, cli_rva - va + raw, 72, 2, 5, meta_rva, 0x100)
        meta = meta_rva - va + raw
        name = clr_version.encode() + b"\0\0"
        struct.pack_into("<IHHII", b, meta, 0x424A5342, 1, 1, 0, len(name))
        b[meta + 16:meta + 16 + len(name)] = name
    return bytes(b)


class DotnetTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="neutron-dotnet-")
        self.addCleanup(shutil.rmtree, self.home)
        self.cli = _load_cli({"HOME": self.home, "XDG_DATA_HOME": os.path.join(self.home, "share")})
        self.prefix = os.path.join(self.home, "prefix")
        self.win = os.path.join(self.prefix, "drive_c", "windows")
        for d in ("system32", "syswow64", "temp"):
            os.makedirs(os.path.join(self.win, d))
        self.reg(None)
        self.mscoree(wine=True)

    def file(self, rel, data):
        p = os.path.join(self.prefix, "drive_c", *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def reg(self, release):
        """system.reg with the NDP\\v4\\Full key (release None: no key), as Wine writes it."""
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

    # --- which programs need it -------------------------------------------------------------------------------

    def test_a_dotnet_framework_exe_names_its_runtime_even_when_its_metadata_is_far_in(self):
        p = self.file("Program Files/vMix/vMix64.exe", make_pe("v4.0.30319", far=True))
        self.assertEqual(self.cli._exe_clr_version(p), "v4.0.30319")
        self.assertEqual(self.cli._program_needs_dotnet({"path": p}), "4.8")

    def test_a_native_exe_needs_nothing(self):
        p = self.file("Program Files/VSDC/VideoEditor.exe", make_pe(None))
        self.assertIsNone(self.cli._exe_clr_version(p))
        self.assertIsNone(self.cli._program_needs_dotnet({"path": p}))
        self.assertIsNone(self.cli._program_needs_dotnet({"path": None}))

    def test_a_dotnet_2_exe_is_not_offered_4_8(self):
        p = self.file("Program Files/Old/old.exe", make_pe("v2.0.50727", far=False))
        self.assertEqual(self.cli._program_needs_dotnet({"path": p}), "3.5")

    # --- Microsoft's .NET, not Wine Mono's claim ---------------------------------------------------------------

    def test_wine_monos_release_value_is_not_microsofts_dotnet(self):
        self.reg(533320)                         # what Wine Mono writes
        self.assertFalse(self.cli.dotnet48_installed(self.prefix))

    def test_microsofts_mscoree_and_release_are(self):
        self.reg(528049)
        self.mscoree(wine=False)
        self.assertTrue(self.cli.dotnet48_installed(self.prefix))

    def test_an_older_framework_is_not_4_8(self):
        self.reg(378389)                         # 4.5
        self.mscoree(wine=False)
        self.assertFalse(self.cli.dotnet48_installed(self.prefix))

    def test_a_cancelled_install_is_not_dotnet_4_8(self):
        """2026-12-26, lab: Ctrl+C left .NET 4.0's files, Wine Mono came back with its Release value, and the second
        `programs dotnet` answered ok ("repaired") without installing anything."""
        self.reg(533320)                         # Wine Mono's
        for clr in ((4, 0, 30319, 1), None):
            self.mscoree(wine=False, clr=clr)
            self.assertFalse(self.cli.dotnet48_installed(self.prefix), clr)
        rc, result, _regs, runs = self.run_dotnet()
        self.assertEqual((rc, result["status"]), (self.cli.EX_OK, "installed"))
        self.assertEqual(len(runs), 2)           # both of Microsoft's installers ran
        self.mscoree(wine=False)
        os.remove(os.path.join(self.win, "Microsoft.NET", "Framework", "v4.0.30319", "clr.dll"))
        self.assertFalse(self.cli.dotnet48_installed(self.prefix), "32-bit half missing")

    def test_provision_leaves_mono_out_of_a_prefix_with_microsofts_dotnet(self):
        self.reg(528049)
        self.mscoree(wine=False)
        with mock.patch.object(self.cli, "_mono_gecko_versions", return_value=("10.0.0", "2.47.4")), \
             mock.patch.object(self.cli, "_resolve_gecko_tree", return_value=None), \
             mock.patch.object(self.cli.subprocess, "run", side_effect=AssertionError("Mono's installer ran")):
            res = self.cli.install_mono_gecko("/rt/bin/wine", self.prefix)
        self.assertEqual(res["mono"]["status"], "microsoft-dotnet")

    # --- the install ------------------------------------------------------------------------------------------

    def run_dotnet(self, running=(), finish=True, mono_left=(), restore=None, wine_run=None):
        """`neutron --json programs dotnet` with Wine replaced. `restore`: stands in for _restore_wine_mono (default: Mono
        is back); `wine_run`: called with each installer's name first. An exception that leaves the CLI is raised."""
        regs, runs, restored = [], [], []
        self.regs, before_run = regs, wine_run
        self.restored = restored

        def reg_import(wine, prefix, sections, tag="neutron"):
            regs.append(sections)
            return True

        def wine_run(wine, prefix, argv, timeout=120, overrides=None):
            runs.append((os.path.basename(argv[0]), tuple(argv[1:]), overrides))
            if before_run:
                before_run(os.path.basename(argv[0]))
            if finish and os.path.basename(argv[0]).startswith("ndp48"):
                self.reg(528049)
                self.mscoree(wine=False)
                for d in ("Framework", "Framework64"):
                    self.file("windows/Microsoft.NET/%s/v4.0.30319/RegAsm.exe" % d, b"MZ")
            return 0
        out = io.StringIO()
        with mock.patch.object(self.cli, "resolve_wine", return_value=("/rt/bin/wine", True)), \
             mock.patch.object(self.cli, "stamp_mismatch", return_value=None), \
             mock.patch.object(self.cli, "mudhut_busy", return_value=None), \
             mock.patch.object(self.cli, "_running_app_ids", return_value=list(running)), \
             mock.patch.object(self.cli, "_running_program_ids", return_value=[]), \
             mock.patch.object(self.cli, "_fetch_dotnet", return_value=None), \
             mock.patch.object(self.cli, "_ms_cached", side_effect=lambda sha: self.file("cache/" + sha, b"MZ")), \
             mock.patch.object(self.cli, "_remove_wine_mono", return_value=["Wine Mono Windows Support"]), \
             mock.patch.object(self.cli, "_wine_mono_entries", return_value=list(mono_left)), \
             mock.patch.object(self.cli, "_restore_wine_mono", side_effect=lambda w, p: restored.append(p) or (
                 restore(w, p) if restore else {"status": "installed"})), \
             mock.patch.object(self.cli, "_wine_run", side_effect=wine_run), \
             mock.patch.object(self.cli, "reg_import", side_effect=reg_import), \
             mock.patch.object(self.cli, "wineserver_wait"), \
             mock.patch.object(self.cli, "_dotnet48_winrt_missing", return_value=[]), \
             mock.patch.object(self.cli, "_reg_query_dword",
                               side_effect=lambda w, p, k, n: self.cli._system_reg_value(p, self.cli.DOTNET_NDP_KEY, n)), \
             redirect_stdout(out):
            try:
                rc = self.cli.main(["--json", "programs", "dotnet", "--prefix", self.prefix])
            except SystemExit as e:
                rc = e.code
        lines = [json.loads(l) for l in out.getvalue().splitlines() if l.strip().startswith("{")]
        return rc, lines[-1], regs, runs

    def test_install_runs_4_0_then_4_8_as_winetricks_does(self):
        rc, result, regs, runs = self.run_dotnet()
        self.assertEqual((rc, result["ok"], result["status"]), (self.cli.EX_OK, True, "installed"))
        self.assertEqual([(r[0], r[2]) for r in runs],
                         [("dotNetFx40_Full_x86_x64.exe", "fusion=b"), ("ndp48-x86-x64-allos-enu.exe", "fusion=b")])
        versions = [s[r"HKEY_CURRENT_USER\Software\Wine"]["Version"] for s in regs
                    if r"HKEY_CURRENT_USER\Software\Wine" in s]
        self.assertEqual(versions, ["winxp", "win7", None])        # back to the default afterwards

    def test_install_writes_the_32_bit_onlyuselatestclr_where_it_is_read(self):
        _rc, _result, regs, _runs = self.run_dotnet()
        final = regs[-1]
        self.assertEqual(final[r"HKEY_LOCAL_MACHINE\Software\Wow6432Node\Microsoft\.NETFramework"],
                         {"OnlyUseLatestCLR": 1})
        self.assertEqual(final[r"HKEY_LOCAL_MACHINE\Software\Microsoft\.NETFramework"], {"OnlyUseLatestCLR": 1})
        self.assertEqual(final[r"HKEY_CURRENT_USER\Software\Wine\DllOverrides"], {"mscoree": "native"})

    def test_install_reports_a_failed_framework_and_puts_mono_back(self):
        rc, result, _regs, _runs = self.run_dotnet(finish=False)
        self.assertEqual((rc, result["ok"], result["status"]), (self.cli.EX_FAIL, False, "failed"))
        self.assertIn("Wine Mono is back", result["reason"])
        self.assertEqual(self.restored, [self.prefix])

    OVERRIDES = r"HKEY_CURRENT_USER\Software\Wine\DllOverrides"

    def restore_with(self, status):
        """The real _restore_wine_mono with Mono's installer answering `status`; the registry as it is when it runs."""
        real = self.cli._restore_wine_mono

        def mono(_wine, _prefix):
            self.at_mono = [s[self.OVERRIDES] for s in self.regs if self.OVERRIDES in s][-1]
            return {"mono": {"status": status}}

        def restore(wine, prefix):
            with mock.patch.object(self.cli, "install_mono_gecko", side_effect=mono):
                return real(wine, prefix)
        return restore

    def test_a_failed_install_takes_out_what_asked_for_microsofts_mscoree(self):
        """`mscoree=native` with Wine's own mscoree in place keeps Wine Mono from loading (N31)."""
        rc, result, regs, _runs = self.run_dotnet(finish=False, restore=self.restore_with("installed"))
        self.assertEqual((rc, result["ok"]), (self.cli.EX_FAIL, False))
        self.assertEqual(self.at_mono, {"mscoree": None})                  # before Mono's installer runs
        self.assertEqual([s[self.OVERRIDES] for s in regs if self.OVERRIDES in s][-1], {"mscoree": None})
        for key in (r"HKEY_LOCAL_MACHINE\Software\Microsoft\.NETFramework",
                    r"HKEY_LOCAL_MACHINE\Software\Wow6432Node\Microsoft\.NETFramework"):
            self.assertEqual([s[key] for s in regs if key in s][-1], {"OnlyUseLatestCLR": None})
        self.assertIn("Wine Mono is back", result["reason"])

    def test_microsofts_mscoree_from_the_4_0_step_keeps_its_override(self):
        rc, _result, regs, _runs = self.run_dotnet(finish=False, restore=self.restore_with("installed"),
                                                   wine_run=lambda _name: self.mscoree(wine=False))
        self.assertEqual(rc, self.cli.EX_FAIL)
        self.assertEqual([s[self.OVERRIDES] for s in regs if self.OVERRIDES in s][-1], {"mscoree": "native"})

    def test_mono_is_not_called_back_when_it_is_not(self):
        for status in ("error", "no-source", "ran"):
            _rc, result, regs, _runs = self.run_dotnet(finish=False, restore=self.restore_with(status))
            self.assertNotIn("Mono is back", result["reason"])
            self.assertIn("neutron prefix provision", result["reason"])
            # nothing claims a .NET Framework that is not there
            ndp = "HKEY_LOCAL_MACHINE\\" + self.cli.DOTNET_NDP_KEY
            self.assertEqual([s[ndp] for s in regs if ndp in s][-1], {"Install": None, "Version": None})

    def test_mono_still_listed_stops_before_microsofts_installers(self):
        # They take Mono's NDP keys for an installed .NET and exit 0 having done nothing (lab, 11-03).
        rc, result, _regs, runs = self.run_dotnet(mono_left=[("{6F51A098}", "Wine Mono Windows Support")])
        self.assertEqual((rc, result["status"], runs), (self.cli.EX_FAIL, "failed", []))
        self.assertEqual(self.restored, [self.prefix])

    # --- an install that is cut short -------------------------------------------------------------------------

    WINE_KEY = r"HKEY_CURRENT_USER\Software\Wine"

    def pending(self):
        return os.path.join(self.prefix, "neutron-dotnet-pending.json")

    def windows_versions(self, regs=None):
        return [s[self.WINE_KEY]["Version"] for s in (self.regs if regs is None else regs) if self.WINE_KEY in s]

    def user_reg(self, version):
        with open(os.path.join(self.prefix, "user.reg"), "w") as f:
            f.write("WINE REGISTRY Version 2\n\n[Software\\\\Wine] 1793714852\n#time=1dd6b9cab18023a\n"
                    + ('"Version"="%s"\n' % version if version else ""))

    def test_ctrl_c_puts_mono_and_the_windows_version_back(self):
        def stop(name):
            raise KeyboardInterrupt
        with self.assertRaises(IndexError):                             # it ends with no result line
            self.run_dotnet(wine_run=stop)
        self.assertEqual(self.restored, [self.prefix])
        self.assertIsNone(self.windows_versions()[-1])
        self.assertFalse(os.path.exists(self.pending()))

    def test_the_interrupt_still_ends_the_install(self):
        args = SimpleNamespace(json=True, progress=False)
        for exc in (KeyboardInterrupt(), OSError(28, "No space left on device")):
            with mock.patch.object(self.cli, "_fetch_dotnet", return_value=None), \
                 mock.patch.object(self.cli, "_replace_mono_with_dotnet48", side_effect=exc), \
                 mock.patch.object(self.cli, "reg_import", return_value=True), \
                 mock.patch.object(self.cli, "dotnet48_installed", return_value=False), \
                 mock.patch.object(self.cli, "_restore_wine_mono", return_value={"status": "installed"}) as restore, \
                 self.assertRaises(type(exc)):
                self.cli.install_dotnet48("/rt/bin/wine", self.prefix, args)
            restore.assert_called_once()

    def test_a_disk_that_fills_puts_mono_back_and_says_why(self):
        with mock.patch.object(self.cli.shutil, "copyfile", side_effect=OSError(28, "No space left on device")):
            rc, result, regs, _runs = self.run_dotnet()
        self.assertEqual((rc, result["ok"]), (self.cli.EX_FAIL, False))
        self.assertIn("No space left", result["reason"])
        self.assertEqual(self.restored, [self.prefix])
        self.assertIsNone(self.windows_versions(regs)[-1])

    def test_a_disk_with_no_room_is_refused_before_anything_changes(self):
        with mock.patch.object(self.cli.shutil, "disk_usage", return_value=SimpleNamespace(free=300 << 20)):
            rc, result, regs, runs = self.run_dotnet()
        self.assertEqual((rc, regs, runs, self.restored), (self.cli.EX_FAIL, [], [], []))
        self.assertIn("not enough free disk space", result["reason"])

    def killed(self, version="win10"):
        """What a `programs dotnet` killed during Microsoft's 4.8 installer leaves (no cleanup ran)."""
        self.user_reg("win7")
        with open(self.pending(), "w") as f:
            json.dump({"windows_version": version}, f)

    def test_the_prefixs_version_is_written_down_before_it_changes(self):
        self.user_reg("win10")
        seen = []

        def look(_name):
            with open(self.pending()) as f:
                seen.append(json.load(f)["windows_version"])
        rc, _result, regs, _runs = self.run_dotnet(wine_run=look)
        self.assertEqual((rc, seen), (self.cli.EX_OK, ["win10", "win10"]))
        self.assertEqual(self.windows_versions(regs), ["winxp", "win7", "win10"])
        self.assertFalse(os.path.exists(self.pending()))

    def test_a_second_run_does_not_take_windows_7_for_the_prefixs_own_version(self):
        for version in (None, "win10"):
            self.setUp()
            self.killed(version)
            rc, _result, regs, _runs = self.run_dotnet()
            self.assertEqual(rc, self.cli.EX_OK)
            self.assertEqual(self.windows_versions(regs), ["winxp", "win7", version])
            self.assertFalse(os.path.exists(self.pending()))

    def test_a_second_run_with_the_framework_in_puts_the_version_back(self):
        self.killed(None)
        self.reg(528049)
        self.mscoree(wine=False)
        rc, result, regs, runs = self.run_dotnet()
        self.assertEqual((rc, result["status"], runs, self.restored), (self.cli.EX_OK, "present", [], []))
        self.assertEqual(self.windows_versions(regs), [None])
        self.assertFalse(os.path.exists(self.pending()))

    def finish(self, reg_ok=True):
        regs = []
        with mock.patch.object(self.cli, "reg_import",
                               side_effect=lambda w, p, s, tag="": regs.append(s) or reg_ok), \
             mock.patch.object(self.cli, "_restore_wine_mono", return_value={"status": "installed"}) as restore:
            out = self.cli.finish_interrupted_dotnet("/rt/bin/wine", self.prefix)
        return out, self.windows_versions(regs), restore.call_count

    def test_provision_and_launch_put_back_what_a_killed_install_left(self):
        self.assertEqual(self.finish(), (None, [], 0))                  # nothing to do in any other prefix
        self.killed("win10")
        self.assertEqual(self.finish(reg_ok=False)[1:], (["win10"], 1))
        self.assertTrue(os.path.exists(self.pending()))                 # not done: the next one tries again
        out, versions, restored = self.finish()
        self.assertEqual((out["windows_version"], versions, restored), ("win10", ["win10"], 1))
        self.assertFalse(os.path.exists(self.pending()))
        for command in (self.cli.cmd_launch, self.cli.cmd_prefix_provision):
            self.assertIn("finish_interrupted_dotnet", command.__code__.co_names)

    def test_a_running_install_is_left_alone(self):
        answers = []

        def other(_name):
            answers.append(self.cli.finish_interrupted_dotnet("/rt/bin/wine", self.prefix))
            answers.append(self.cli.install_dotnet48("/rt/bin/wine", self.prefix, SimpleNamespace(
                json=True, progress=False))["reason"][:42] if len(answers) < 2 else None)
        rc, _result, regs, _runs = self.run_dotnet(wine_run=other)
        self.assertEqual(rc, self.cli.EX_OK)
        self.assertEqual(answers[:2], [None, ".NET Framework is already being added to t"])
        self.assertEqual(self.windows_versions(regs), ["winxp", "win7", None])

    def test_a_closed_terminal_puts_everything_back(self):
        import signal
        was = signal.getsignal(signal.SIGHUP)

        def close(_name):
            os.kill(os.getpid(), signal.SIGHUP)
        with self.assertRaises(IndexError):                             # it ends with no result line
            self.run_dotnet(wine_run=close)
        self.assertEqual((self.restored, self.windows_versions()[-1]), ([self.prefix], None))
        self.assertFalse(os.path.exists(self.pending()))
        self.assertEqual(signal.getsignal(signal.SIGHUP), was)

    def test_a_disk_that_fills_during_the_copy_gives_its_space_back(self):
        """What was copied so far would keep the disk full, and putting things back needs a little space."""
        def copy(_src, dst):
            with open(dst, "wb") as f:
                f.write(b"part")
            raise OSError(28, "No space left on device")
        left = []
        with mock.patch.object(self.cli.shutil, "copyfile", side_effect=copy):
            self.run_dotnet(restore=lambda _w, _p: left.append(os.listdir(os.path.join(self.win, "temp"))) or
                            {"status": "installed"})
        self.assertEqual(left, [[]])

    def test_mono_goes_back_even_when_the_version_does_not_and_the_next_launch_tries_again(self):
        args = SimpleNamespace(json=True, progress=False)

        def cut_short(reg_ok, status):
            with mock.patch.object(self.cli, "_fetch_dotnet", return_value=None), \
                 mock.patch.object(self.cli, "_replace_mono_with_dotnet48", side_effect=KeyboardInterrupt), \
                 mock.patch.object(self.cli, "reg_import", side_effect=None if reg_ok else OSError(28, "full"),
                                   return_value=True), \
                 mock.patch.object(self.cli, "dotnet48_installed", return_value=False), \
                 mock.patch.object(self.cli, "_restore_wine_mono", return_value={"status": status}) as restore, \
                 self.assertRaises(KeyboardInterrupt):
                self.cli.install_dotnet48("/rt/bin/wine", self.prefix, args)
            restore.assert_called_once()
            return os.path.exists(self.pending())
        self.assertTrue(cut_short(False, "installed"))
        self.assertTrue(cut_short(True, "error"))           # no display left for Mono's installer, as at a logout
        self.assertFalse(cut_short(True, "installed"))

    def test_mono_that_stays_after_a_killed_run_does_not_keep_windows_7(self):
        self.killed("win10")
        rc, _result, regs, runs = self.run_dotnet(mono_left=[("{6F51A098}", "Wine Mono Windows Support")])
        self.assertEqual((rc, runs), (self.cli.EX_FAIL, []))
        self.assertEqual(self.windows_versions(regs)[-1:], ["win10"])
        self.assertFalse(os.path.exists(self.pending()))

    def test_mono_is_looked_for_in_a_registry_that_is_on_disk(self):
        """system.reg still lists the Mono taken out a moment ago until the server saves it."""
        steps = []
        with mock.patch.object(self.cli, "reg_import", return_value=True), \
             mock.patch.object(self.cli, "registry_to_disk", side_effect=lambda *_a: steps.append("saved")), \
             mock.patch.object(self.cli, "install_mono_gecko",
                               side_effect=lambda *_a: steps.append("mono") or {"mono": {"status": "installed"}}):
            self.cli._restore_wine_mono("/rt/bin/wine", self.prefix)
        self.assertEqual(steps, ["saved", "mono"])

    def test_an_installer_that_is_cut_short_takes_its_own_programs_with_it(self):
        """Microsoft's packages start a Setup.exe of their own, which subprocess.run does not end."""
        pids = os.path.join(self.home, "pids")
        wine = os.path.join(self.home, "wine")
        with open(wine, "w") as f:
            f.write("#!/bin/bash\n(exec -a 'C:\\\\x\\\\Setup.exe' sleep 60) &\necho $! > %s.part\nmv %s.part %s\nwait\n"
                    % (pids, pids, pids))
        os.chmod(wine, 0o755)
        other = subprocess.Popen(["C:\\Tool\\tool.exe", "60"], executable="/usr/bin/sleep",       # an app of the user's
                                 env={**os.environ, "WINEPREFIX": self.prefix})
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        self.assertIsNone(self.cli._wine_run(wine, self.prefix, ["setup.exe"], timeout=1))
        with open(pids) as f:
            pid = int(f.read())
        for _ in range(50):
            if self.cli._proc_start(pid) is None:
                break
            time.sleep(0.05)
        self.assertIsNone(self.cli._proc_start(pid))
        self.assertIsNone(other.poll())

    def test_a_file_system_without_locks_does_not_stop_the_install(self):
        import fcntl
        with mock.patch.object(fcntl, "flock", side_effect=OSError(95, "Operation not supported")):
            rc, result, _regs, _runs = self.run_dotnet()
        self.assertEqual((rc, result["status"]), (self.cli.EX_OK, "installed"))
        with mock.patch.object(fcntl, "flock", side_effect=BlockingIOError(11, "busy")), \
                mock.patch.object(self.cli, "_refuse_while_set_up"):                 # it has a lock of its own
            rc, result, _regs, runs = self.run_dotnet_again()
        self.assertEqual((rc, runs), (self.cli.EX_FAIL, []))
        self.assertIn("already being added", result["reason"])

    def run_dotnet_again(self):
        self.reg(None)
        self.mscoree(wine=True)
        return self.run_dotnet()

    def test_the_mono_listing_is_read_from_stderr_where_uninstaller_writes_it(self):
        listing = SimpleNamespace(stdout="", stderr="{6F51A098-3BDC-5018-8634-4728247AD42F}|||Wine Mono Windows Support\n"
                                                    "{11111111-0000-0000-0000-000000000000}|||Something Else\n")
        with mock.patch.object(self.cli.subprocess, "run", return_value=listing):
            self.assertEqual(self.cli._wine_mono_entries("/rt/bin/wine", self.prefix),
                             [("{6F51A098-3BDC-5018-8634-4728247AD42F}", "Wine Mono Windows Support")])

    def test_the_check_after_install_asks_the_running_server(self):
        # system.reg can lag the wineserver; a just-finished install read from it looked failed.
        self.mscoree(wine=False)
        answer = SimpleNamespace(stdout="\nHKEY_LOCAL_MACHINE\\Software\\Microsoft\\NET Framework Setup\\NDP\\v4\\Full\n"
                                        "    Release    REG_DWORD    0x80eb1\n", stderr="")
        with mock.patch.object(self.cli.subprocess, "run", return_value=answer):
            self.assertTrue(self.cli.dotnet48_installed(self.prefix, "/rt/bin/wine"))
        self.assertFalse(self.cli.dotnet48_installed(self.prefix))   # system.reg has no key here

    def test_wine_mscoree_stays_when_there_was_no_mono_to_take_out(self):
        with mock.patch.object(self.cli, "_wine_mono_entries", return_value=[]):
            self.assertEqual(self.cli._remove_wine_mono("/rt/bin/wine", self.prefix), [])
        self.assertTrue(self.cli._is_wine_builtin(os.path.join(self.win, "system32", "mscoree.dll")))

    def test_install_waits_for_the_apps_to_close(self):
        rc, result, _regs, runs = self.run_dotnet(running=["photoshop"])
        self.assertEqual((rc, result["running"], runs), (self.cli.EX_RUNNING, ["photoshop"], []))

    def test_a_prefix_with_it_is_left_alone(self):
        self.reg(528049)
        self.mscoree(wine=False)
        rc, result, regs, runs = self.run_dotnet()
        self.assertEqual((rc, result["status"], regs, runs), (self.cli.EX_OK, "present", [], []))


if __name__ == "__main__":
    unittest.main()
