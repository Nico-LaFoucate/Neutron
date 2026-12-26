#!/usr/bin/env python3
"""`neutron programs install|list|launch` (2026-11-03).

Other Windows programs (FL Studio, ...) go into an Adobe prefix beside the apps, as they share one Windows install. The
shortcuts an installer puts in the Start menu and on the desktop say what it installed, as on Windows; each one that
starts a program gets a record in <prefix>/neutron-programs.json and a menu entry running `neutron programs launch`,
which is `neutron launch` for that program. The installer itself runs in Wine; that part is covered by the lab, here it
is replaced by a stand-in that writes the shortcuts a real installer writes.

Run:  python3 tests/test_programs.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import contextlib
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
from types import SimpleNamespace
from unittest import mock

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli(env):
    with mock.patch.dict(os.environ, env):
        spec = importlib.util.spec_from_loader(
            "neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod


def make_lnk(target, args="", workdir="", icon="", icon_index=0, unicode=True, count_nul=False, idlist=True,
             description=""):
    """A shortcut as Windows' IShellLink writes it: a header, an ID list, a LinkInfo with the target, then the strings.
    `count_nul` counts each string's terminating NUL, as NSIS does (FL Studio's installer)."""
    flags = (0x1 if idlist else 0) | 0x2 | (0x4 if description else 0) | (0x10 if workdir else 0) \
        | (0x20 if args else 0) | (0x40 if icon else 0) | (0x80 if unicode else 0)
    header = struct.pack("<I16sIIQQQIiIHHII", 0x4C, b"\x01\x14\x02\0\0\0\0\0\xc0\0\0\0\0\0\0F", flags, 0x20,
                         0, 0, 0, 0, icon_index, 1, 0, 0, 0, 0)
    body = header
    if idlist:
        body += struct.pack("<H", 4) + b"\x02\0\0\0"        # one empty item, then the terminator
    volume = struct.pack("<IIII", 0x11, 3, 0x1234, 0x10) + b"\0"
    hsize = 0x24 if unicode else 0x1C
    base_a = target.encode("cp1252", "replace") + b"\0"
    suffix_a = b"\0"
    vol_off = hsize
    base_off = vol_off + len(volume)
    suffix_off = base_off + len(base_a)
    tail = volume + base_a + suffix_a
    extra = b""
    if unicode:
        base_u_off = suffix_off + len(suffix_a)
        base_u = target.encode("utf-16-le") + b"\0\0"
        suffix_u_off = base_u_off + len(base_u)
        tail += base_u + b"\0\0"
        extra = struct.pack("<II", base_u_off, suffix_u_off)
    size = hsize + len(tail)
    body += struct.pack("<IIIIIII", size, hsize, 1, vol_off, base_off, 0, suffix_off) + extra + tail
    for s in (description, workdir, args, icon):
        if not s:
            continue
        s2 = s + ("\0" if count_nul else "")
        body += struct.pack("<H", len(s2)) + (s2.encode("utf-16-le") if unicode else s2.encode("cp1252"))
    return body + struct.pack("<I", 0)                      # no extra data blocks


def make_pe(subsystem, pe32plus=True):
    """The headers of a PE image as a linker writes them, up to the optional header's Subsystem field (2 = a window
    program, 3 = a console program), with a DOS stub between the MZ header and the PE header as real exes have."""
    lfanew = 0x80
    dos = b"MZ" + b"\0" * 0x3a + struct.pack("<I", lfanew) + b"\x0e\x1f" * ((lfanew - 0x40) // 2)
    coff = struct.pack("<HHIIIHH", 0x8664 if pe32plus else 0x14c, 0, 0, 0, 0, 240 if pe32plus else 224, 0x22)
    opt = bytearray(240 if pe32plus else 224)
    struct.pack_into("<H", opt, 0, 0x20b if pe32plus else 0x10b)
    struct.pack_into("<H", opt, 68, subsystem)
    return dos + b"PE\0\0" + coff + bytes(opt)


class Programs(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="neutron-test-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.env = {"HOME": self.home, "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
                    "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
                    "XDG_CACHE_HOME": os.path.join(self.home, ".cache")}
        self.cli = _load_cli(self.env)
        self.prefix = os.path.join(self.home, "Neutron-Prefixes", "Adobe2026")
        self.dc = os.path.join(self.prefix, "drive_c")
        os.makedirs(os.path.join(self.dc, "users", "artist"))
        self.start = os.path.join(self.dc, "ProgramData", "Microsoft", "Windows", "Start Menu", "Programs")
        self.desktop = os.path.join(self.dc, "users", "Public", "Desktop")
        self.installer = os.path.join(self.home, "Downloads", "flstudio_win64.exe")
        os.makedirs(os.path.dirname(self.installer))
        open(self.installer, "w").close()

    def file(self, rel, data=b"MZ"):
        p = os.path.join(self.dc, *rel.split("\\"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def shortcut(self, folder, name, target, **kw):
        os.makedirs(folder, exist_ok=True)
        p = os.path.join(folder, name + ".lnk")
        with open(p, "wb") as f:
            f.write(make_lnk(target, **kw))
        return p

    def fl_studio(self):
        """What FL Studio 2026's installer leaves behind (lab, 2026-11-03), reduced to the parts that matter."""
        self.file(r"Program Files\Image-Line\FL Studio 2026\FL64.exe")
        self.file(r"Program Files\Image-Line\FL Studio 2026\uninstall.exe")
        self.file(r"Program Files\FL Cloud Plugins\FL Cloud Plugins.exe")
        os.makedirs(os.path.join(self.dc, "Program Files", "Image-Line", "Shared", "Start"), exist_ok=True)
        fl = r"C:\Program Files\Image-Line\FL Studio 2026"
        kw = dict(workdir=fl, icon=fl + r"\FL64.exe", count_nul=True)
        self.shortcut(os.path.join(self.start, "Image-Line"), "FL Studio 2026", fl + r"\FL64.exe", **kw)
        self.shortcut(os.path.join(self.start, "Image-Line"), "More...", r"C:\Program Files\Image-Line\Shared\Start",
                      **kw)
        self.shortcut(self.start, "FL Cloud Plugins", r"C:\Program Files\FL Cloud Plugins\FL Cloud Plugins.EXE",
                      workdir=r"C:\Program Files\FL Cloud Plugins")
        self.shortcut(self.desktop, "FL Studio 2026", fl + r"\FL64.exe", **kw)
        self.shortcut(os.path.join(self.start, "Image-Line"), "Uninstall FL Studio", fl + r"\uninstall.exe", **kw)

    # --- shortcuts ---------------------------------------------------------------------------------------------

    def test_reads_a_unicode_shortcut_as_nsis_writes_it(self):
        p = self.shortcut(self.start, "x", r"C:\Program Files\X\x.exe", args="/Reset", workdir=r"C:\Program Files\X",
                          icon=r"C:\Program Files\X\x.exe", icon_index=2, count_nul=True)
        self.assertEqual(self.cli._read_lnk(p), {
            "target": r"C:\Program Files\X\x.exe", "relpath": "", "args": "/Reset",
            "workdir": r"C:\Program Files\X", "icon": r"C:\Program Files\X\x.exe", "icon_index": 2,
            "description": ""})

    def test_reads_an_ansi_shortcut(self):
        p = self.shortcut(self.start, "x", r"C:\Program Files\X\x.exe", args="-a", unicode=False, idlist=False)
        lnk = self.cli._read_lnk(p)
        self.assertEqual((lnk["target"], lnk["args"]), (r"C:\Program Files\X\x.exe", "-a"))

    def test_not_a_shortcut(self):
        p = os.path.join(self.home, "x.lnk")
        with open(p, "wb") as f:
            f.write(b"[InternetShortcut]\nURL=https://example.com\n")
        self.assertIsNone(self.cli._read_lnk(p))
        self.assertIsNone(self.cli._read_lnk(os.path.join(self.home, "missing.lnk")))

    def test_paths_match_without_regard_to_case(self):
        exe = self.file(r"Program Files\FL Cloud Plugins\FL Cloud Plugins.exe")
        self.assertEqual(self.cli._prefix_unix_path(self.prefix, r"c:\PROGRAM FILES\fl cloud plugins\FL Cloud Plugins.EXE"),
                         exe)
        self.assertIsNone(self.cli._prefix_unix_path(self.prefix, r"C:\Program Files\Nope\x.exe"))
        self.assertIsNone(self.cli._prefix_unix_path(self.prefix, r"Z:\home\x.exe"))

    def test_shortcut_arguments_split_as_windows_splits_them(self):
        split = self.cli._win_split_args
        self.assertEqual(split(""), [])
        self.assertEqual(split("/Reset"), ["/Reset"])
        self.assertEqual(split(r'"C:\a b\c.txt" /x'), [r"C:\a b\c.txt", "/x"])
        self.assertEqual(split(r'a\\"b c" d'), [r"a\b c", "d"])
        self.assertEqual(split(r'a\"b'), ['a"b'])
        self.assertEqual(split(r'C:\dir\ x'), ["C:\\dir\\", "x"])
        self.assertEqual(split('""'), [""])

    def test_programs_are_the_shortcuts_that_start_an_exe(self):
        self.fl_studio()
        progs = self.cli._programs_from_shortcuts(self.prefix, sorted(self.cli._shortcut_state(self.prefix)))
        self.assertEqual([(p["id"], p["name"]) for p in progs],
                         [("fl-cloud-plugins", "FL Cloud Plugins"), ("fl-studio-2026", "FL Studio 2026")])
        fl = progs[1]
        # the Start-menu shortcut wins over the desktop one; the exe is named as it is on disk
        self.assertIn("Start Menu", fl["shortcut"])
        self.assertEqual(progs[0]["exe"], r"C:\Program Files\FL Cloud Plugins\FL Cloud Plugins.exe")
        self.assertEqual(fl["workdir"], r"C:\Program Files\Image-Line\FL Studio 2026")

    def test_startup_folder_shortcuts_are_not_programs(self):
        """Avid's installers (lab avid, 2026-11-15) put Avid Link and Avid Background Services Manager in the user's
        Start Menu\\Programs\\StartUp folder; Windows starts those at login, they are not menu entries."""
        self.file(r"Program Files\Avid\Avid Link\AvidLink.exe")
        self.file(r"Program Files\Avid\Bg\BgManager.exe")
        user_start = os.path.join(self.dc, "users", "artist", "AppData", "Roaming", "Microsoft", "Windows", "Start Menu",
                                  "Programs")
        a = self.shortcut(os.path.join(self.start, "Avid"), "Avid Link", r"C:\Program Files\Avid\Avid Link\AvidLink.exe")
        b = self.shortcut(os.path.join(user_start, "StartUp"), "Avid Link", r"C:\Program Files\Avid\Avid Link\AvidLink.exe")
        c = self.shortcut(os.path.join(user_start, "StartUp"), "Avid Background Services Manager",
                          r"C:\Program Files\Avid\Bg\BgManager.exe")
        progs = self.cli._programs_from_shortcuts(self.prefix, [a, b, c])
        self.assertEqual([p["id"] for p in progs], ["avid-link"])

    def test_same_name_twice_gets_two_ids(self):
        self.file(r"Program Files\A\a.exe")
        self.file(r"Program Files\B\b.exe")
        a = self.shortcut(os.path.join(self.start, "A"), "Tool", r"C:\Program Files\A\a.exe")
        b = self.shortcut(os.path.join(self.start, "B"), "Tool", r"C:\Program Files\B\b.exe")
        ids = [p["id"] for p in self.cli._programs_from_shortcuts(self.prefix, [a, b], taken={"tool"})]
        self.assertEqual(ids, ["tool-2", "tool-3"])

    def test_changed_shortcuts_are_new_and_rewritten_ones(self):
        self.fl_studio()
        before = self.cli._shortcut_state(self.prefix)
        self.assertEqual(self.cli._changed_shortcuts(self.prefix, before), [])
        p = os.path.join(self.start, "Image-Line", "FL Studio 2026.lnk")
        st = os.stat(p)
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
        self.assertEqual(self.cli._changed_shortcuts(self.prefix, before), [p])

    # --- waiting for an installer ------------------------------------------------------------------------------

    def test_installer_stages(self):
        stage = self.cli._installer_stage
        here = ("z:/home/artist/downloads/", "/home/artist/downloads/")
        self.assertTrue(stage("Z:/home/artist/Downloads/flstudio_win64.exe", here))
        self.assertTrue(stage("/home/artist/Downloads/flstudio_win64.exe", here))   # as `wine <path>` names it
        self.assertTrue(stage("C:/users/artist/AppData/Local/Temp/is-ABC.tmp/setup.tmp", here))
        self.assertTrue(stage("C:/windows/Temp/x/setup.exe", here))
        self.assertTrue(stage("C:/windows/system32/msiexec.exe", here))
        self.assertFalse(stage("C:/Program Files (x86)/Microsoft/EdgeUpdate/MicrosoftEdgeUpdate.exe", here))
        self.assertFalse(stage("C:/Program Files/Image-Line/FL Studio 2026/FL64.exe", here))
        self.assertFalse(stage("C:/Program Files/Adobe/Adobe Photoshop 2026/Photoshop.exe", here))

    def wait(self, polls, exes):
        """Run _wait_installer_stages over a scripted sequence of process lists; returns (result, polls used)."""
        calls = []

        def procs(_prefix):
            calls.append(1)
            return polls[min(len(calls), len(polls)) - 1]
        with mock.patch.object(self.cli, "_prefix_procs", side_effect=procs), \
             mock.patch.object(self.cli, "_proc_win_exe", side_effect=lambda pid: exes[pid]), \
             mock.patch.object(self.cli.time, "sleep"):
            return self.cli._wait_installer_stages(self.prefix, {1}, self.installer, timeout=5), len(calls)

    def test_wait_ignores_what_runs_on_after_the_install(self):
        exes = {1: "C:/Program Files/Adobe/Adobe Photoshop 2026/Photoshop.exe",
                2: "C:/Program Files (x86)/Microsoft/EdgeUpdate/MicrosoftEdgeUpdate.exe",
                3: "C:/Program Files/Image-Line/FL Studio 2026/FL64.exe"}
        ok, n = self.wait([[(1, "Photoshop.exe", True), (2, "MicrosoftEdgeUp", True), (3, "FL64.exe", True)]], exes)
        self.assertEqual((ok, n), (True, 3))

    def test_wait_waits_for_a_later_stage(self):
        exes = {5: "C:/users/artist/AppData/Local/Temp/is-ABC.tmp/setup.tmp", 6: "C:/windows/system32/msiexec.exe"}
        stage, msi = [(5, "setup.tmp", True)], [(6, "msiexec.exe", True)]
        ok, n = self.wait([stage, stage, [], msi, []], exes)
        self.assertEqual((ok, n), (True, 7))       # quiet once, then msiexec, then three quiet polls

    def test_wait_gives_up_at_the_timeout(self):
        exes = {5: "C:/users/artist/AppData/Local/Temp/x/setup.exe"}
        with mock.patch.object(self.cli.time, "time", side_effect=[0, 1, 2, 9]):
            ok, _n = self.wait([[(5, "setup.exe", True)]], exes)
        self.assertFalse(ok)

    # --- install, list, launch ---------------------------------------------------------------------------------

    def install(self, writes=None, rc=0):
        """`neutron --json programs install` with the installer replaced by `writes` (default: FL Studio's)."""
        def fake_installer(args, prefix, path, wine, kind="plugin"):
            self.assertEqual(kind, "program")
            (writes or self.fl_studio)()
            return {"ok": rc == 0, "exit_code": rc, "log": "/x.log"}
        out = io.StringIO()
        with mock.patch.object(self.cli, "resolve_wine", return_value=("/rt/neutron-wine-11.10-172/bin/wine", True)), \
             mock.patch.object(self.cli, "stamp_mismatch", return_value=None), \
             mock.patch.object(self.cli, "_run_installer", side_effect=fake_installer), \
             mock.patch.object(self.cli, "_prefix_procs", return_value=[]), \
             mock.patch.object(self.cli, "refresh_desktop_caches", return_value={}), \
             redirect_stdout(out):
            rc = self.cli.main(["--json", "programs", "install", "--prefix", self.prefix, self.installer])
        return rc, json.loads(out.getvalue())

    def entry(self, program_id):
        p = os.path.join(self.cli.APPS_DIR, "neutron-program-%s-adobe2026.desktop" % program_id)
        with open(p) as f:
            return f.read()

    def test_install_records_programs_and_makes_menu_entries(self):
        rc, out = self.install()
        self.assertEqual(rc, self.cli.EX_OK)
        self.assertTrue(out["ok"])
        self.assertEqual([p["name"] for p in out["programs"]], ["FL Cloud Plugins", "FL Studio 2026"])
        with open(os.path.join(self.prefix, "neutron-programs.json")) as f:
            self.assertEqual([p["id"] for p in json.load(f)["programs"]], ["fl-cloud-plugins", "fl-studio-2026"])
        body = self.entry("fl-studio-2026")
        exec_line = next(l for l in body.splitlines() if l.startswith("Exec="))
        toks = self.cli.desktop_exec_args(exec_line[5:])
        self.assertIn("NEUTRON_WINE_VERSION=11.10-172", toks)
        self.assertIn("NEUTRON_WAYLAND_APP_ID=neutron-program-fl-studio-2026-adobe2026", toks)
        self.assertEqual(toks[toks.index("neutron"):], ["neutron", "programs", "launch", "fl-studio-2026",
                                                         "--prefix", self.prefix])
        self.assertIn("Name=FL Studio 2026\n", body)
        self.assertIn("StartupWMClass=neutron-program-fl-studio-2026-adobe2026\n", body)
        # the prefix's menu entries name it, so `update` and `uninstall` find it as they find the apps'
        self.assertIn(os.path.realpath(self.prefix), self.cli.neutron_prefixes())

    def studio(self, version, args=""):
        """A program whose folder carries its version, as its installer of `version` leaves it: the same shortcut."""
        old = os.path.join(self.dc, "Program Files", "Foo")
        shutil.rmtree(old, ignore_errors=True)
        self.file(r"Program Files\Foo\%s\Foo.exe" % version)
        return self.shortcut(os.path.join(self.start, "Foo"), "Foo Studio", r"C:\Program Files\Foo\%s\Foo.exe" % version,
                             args=args)

    def records(self):
        with open(os.path.join(self.prefix, "neutron-programs.json")) as f:
            return [(p["id"], p["exe"]) for p in json.load(f)["programs"]]

    def program_entries(self):
        return sorted(n for n in os.listdir(self.cli.APPS_DIR) if n.startswith("neutron-program-"))

    def test_an_update_that_moves_the_exe_keeps_one_record(self):
        self.install(writes=lambda: self.studio("1.0"))
        rc, out = self.install(writes=lambda: self.studio("2.0.10", args="--v=2.0.10"))
        self.assertEqual(rc, self.cli.EX_OK)
        self.assertEqual([p["id"] for p in out["programs"]], ["foo-studio"])
        self.assertEqual(self.records(), [("foo-studio", r"C:\Program Files\Foo\2.0.10\Foo.exe")])
        self.assertEqual(self.program_entries(), ["neutron-program-foo-studio-adobe2026.desktop"])
        self.assertIn("Name=Foo Studio\n", self.entry("foo-studio"))

    def test_a_program_that_updates_itself_keeps_one_record_and_its_origin(self):
        self.install(writes=lambda: self.studio("1.0"))
        added = self.cli._record_programs(self.prefix, [self.studio("2.0")], adobe=False)      # the launch watch's call
        self.assertEqual([p["id"] for p in added], ["foo-studio"])
        self.assertEqual(self.records(), [("foo-studio", r"C:\Program Files\Foo\2.0\Foo.exe")])
        self.assertEqual(self.cli._load_programs(self.prefix)[0]["origin"], self.cli.PROGRAM_ORIGIN_INSTALL)

    def test_two_programs_that_trade_places_stay_two(self):
        """An update that points the known shortcut at a new exe and gives the old exe a shortcut of its own."""
        self.install(writes=lambda: self.studio("1.0"))

        def update():
            self.file(r"Program Files\Foo\2.0\Foo.exe")
            self.shortcut(os.path.join(self.start, "Foo"), "Foo Studio", r"C:\Program Files\Foo\2.0\Foo.exe")
            self.shortcut(os.path.join(self.start, "Foo"), "Foo Studio Classic", r"C:\Program Files\Foo\1.0\Foo.exe")
        self.install(writes=update)
        self.assertEqual(sorted(self.records()), [("foo-studio", r"C:\Program Files\Foo\2.0\Foo.exe"),
                                                  ("foo-studio-classic", r"C:\Program Files\Foo\1.0\Foo.exe")])

    def test_records_an_earlier_update_doubled_become_one(self):
        self.install(writes=lambda: self.studio("1.0"))
        first = self.cli._load_programs(self.prefix)[0]
        self.studio("3.0")
        self.cli._save_programs(self.prefix, [first] + [
            dict(first, id="foo-studio-%d" % n, exe=r"C:\Program Files\Foo\%d.0\Foo.exe" % n) for n in (2, 3)])
        with mock.patch.object(self.cli, "refresh_desktop_caches", return_value={}):
            with open(os.path.join(self.cli.APPS_DIR, "neutron-program-foo-studio-3-adobe2026.desktop"), "w") as f:
                f.write(self.entry("foo-studio").replace("launch foo-studio", "launch foo-studio-3"))
            self.cli.register_program_desktop_entries(self.prefix, "11.10-172")
        self.assertEqual(self.records(), [("foo-studio", r"C:\Program Files\Foo\3.0\Foo.exe")])
        self.assertEqual(self.program_entries(), ["neutron-program-foo-studio-adobe2026.desktop"])

    def test_menu_entries_have_one_main_category(self):
        """Windows' Start menu has no categories; a Linux menu files an entry without one under "Other". Each program
        gets one main category by what it does, as the apps' entries do (11-04)."""
        self.install()
        self.assertIn("Categories=AudioVideo;Audio;\n", self.entry("fl-studio-2026"))
        self.assertIn("Categories=AudioVideo;Audio;\n", self.entry("fl-cloud-plugins"))
        if shutil.which("desktop-file-validate"):
            import subprocess
            p = os.path.join(self.cli.APPS_DIR, "neutron-program-fl-studio-2026-adobe2026.desktop")
            r = subprocess.run(["desktop-file-validate", p], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout.strip()), (0, ""), r.stdout)

    def test_category_of_other_programs_from_their_shortcut(self):
        cat = lambda **kw: self.cli._program_categories(self.prefix, dict({"exe": r"C:\Program Files\Q\q.exe",
                                                                           "description": ""}, **kw))
        self.assertEqual(cat(name="Filmora", exe=r"C:\Program Files\Wondershare\Filmora\filmora.exe"),
                         "AudioVideo;Video;")
        self.assertEqual(cat(name="Q", description="Edit and retouch your photos"), "Graphics;")
        self.assertEqual(cat(name="Q Studio", description="Digital audio workstation"), "AudioVideo;Audio;")
        self.assertEqual(cat(name="Q Live", description="Live streaming and recording"), "AudioVideo;Video;")
        self.assertEqual(cat(name="Q", description="3D modeler"), "Graphics;3DGraphics;")
        self.assertEqual(cat(name="Q Settings"), "Utility;")
        self.assertEqual(cat(name="Q", description="Mount a disk image"), "Utility;")
        self.assertEqual(cat(name="Q", description="Image editor"), "Graphics;")
        # a record from before descriptions were kept: read from its shortcut
        exe = r"C:\Program Files\Q\q.exe"
        self.file(r"Program Files\Q\q.exe")
        lnk = self.shortcut(self.start, "Q", exe, description="Paint and draw")
        rec = {"name": "Q", "exe": exe, "shortcut": r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Q.lnk"}
        self.assertTrue(os.path.isfile(lnk))
        self.assertEqual(self.cli._program_categories(self.prefix, rec), "Graphics;")

    def test_an_entry_written_without_a_category_gets_one(self):
        self.install()
        p = os.path.join(self.cli.APPS_DIR, "neutron-program-fl-studio-2026-adobe2026.desktop")
        with open(p) as f:
            old = f.read().replace("Categories=AudioVideo;Audio;\n", "")
        with open(p, "w") as f:
            f.write(old)
        with mock.patch.object(self.cli, "refresh_desktop_caches", return_value={}):
            self.cli.register_program_desktop_entries(self.prefix, "11.10-172")
        self.assertIn("Categories=AudioVideo;Audio;\n", self.entry("fl-studio-2026"))

    def test_an_entry_without_an_icon_of_its_own_names_the_icon_setup_installs(self):
        """Fedora 45 and Ubuntu 26.04 VMs (2026-11-29): a program with no icon got Icon=collider, a name nothing
        installs (setup puts Collider's icon in as neutron-collider), so the menu showed a generic icon."""
        self.install()
        self.assertIn("Icon=%s\n" % self.cli.COLLIDER_ICON, self.entry("fl-studio-2026"))
        self.assertEqual(self.cli.COLLIDER_ICON, "neutron-collider")

    def test_reinstall_keeps_the_id(self):
        self.install()
        rc, out = self.install()            # the same installer again rewrites the same shortcuts
        self.assertEqual(rc, self.cli.EX_OK)
        with open(os.path.join(self.prefix, "neutron-programs.json")) as f:
            self.assertEqual([p["id"] for p in json.load(f)["programs"]], ["fl-cloud-plugins", "fl-studio-2026"])

    def test_an_installer_that_adds_no_program_says_so(self):
        rc, out = self.install(writes=lambda: None)
        self.assertEqual(rc, self.cli.EX_FAIL)
        self.assertFalse(out["ok"])
        self.assertIn("plugins install", out["reason"])

    def test_not_an_installer(self):
        p = os.path.join(self.home, "Downloads", "x.vst3")
        open(p, "w").close()
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit):
            self.cli.main(["--json", "programs", "install", "--prefix", self.prefix, p])
        self.assertIn("plugins install", json.loads(out.getvalue())["reason"])

    def test_an_uninstalled_program_loses_its_entry(self):
        self.install()
        os.remove(os.path.join(self.dc, "Program Files", "FL Cloud Plugins", "FL Cloud Plugins.exe"))
        with mock.patch.object(self.cli, "refresh_desktop_caches", return_value={}):
            written = self.cli.register_program_desktop_entries(self.prefix, "11.10-172")
        self.assertEqual([w["program"] for w in written], ["fl-studio-2026"])
        self.assertFalse(os.path.exists(os.path.join(self.cli.APPS_DIR,
                                                     "neutron-program-fl-cloud-plugins-adobe2026.desktop")))
        self.assertEqual([p["id"] for p in self.cli._load_programs(self.prefix)], ["fl-studio-2026"])

    def test_provision_rewrites_the_programs_entries_with_the_new_runtime(self):
        self.install()
        with mock.patch.object(self.cli, "_menu_runtime_version", return_value="11.10-173"), \
             mock.patch.object(self.cli, "install_neutron_mime_package"), \
             mock.patch.object(self.cli, "refresh_desktop_caches", return_value={}):
            r = self.cli.register_app_desktop_entries(self.prefix)
        self.assertEqual(len(r["programs"]), 2)
        self.assertIn("NEUTRON_WINE_VERSION=11.10-173", self.entry("fl-studio-2026"))

    def test_list(self):
        self.install()
        out = io.StringIO()
        with mock.patch.object(self.cli, "_prefix_procs", return_value=[(7, "FL64.exe", True)]), \
             mock.patch.object(self.cli, "_proc_win_exe",
                               return_value="C:/Program Files/Image-Line/FL Studio 2026/FL64.exe"), \
             redirect_stdout(out):
            self.cli.main(["--json", "programs", "list", "--prefix", self.prefix])
        progs = {p["id"]: p for p in json.loads(out.getvalue())["programs"]}
        self.assertTrue(progs["fl-studio-2026"]["running"])
        self.assertFalse(progs["fl-cloud-plugins"]["running"])

    def test_launch_hands_cmd_launch_the_programs_profile(self):
        self.install()
        seen = {}

        def fake_launch(args):
            seen.update(vars(args))
            return 0
        with mock.patch.object(self.cli, "cmd_launch", side_effect=fake_launch):
            self.cli.main(["programs", "launch", "FL Studio 2026", "--prefix", self.prefix])
        prof = seen["program_profile"]
        self.assertEqual(seen["app"], "program-fl-studio-2026")
        self.assertEqual(prof["exe"], os.path.join(self.dc, "Program Files", "Image-Line", "FL Studio 2026", "FL64.exe"))
        self.assertEqual(prof["cwd"], os.path.join(self.dc, "Program Files", "Image-Line", "FL Studio 2026"))
        self.assertEqual((prof["args"], prof["dxvk_conf"]), ([], "neutron-programs-dxvk.conf"))

    def launch_program(self, program="fl-studio-2026", exit_code=None, procs=()):
        """`neutron programs launch PROGRAM` with the process start mocked: (rc, Popen's arguments, stdout).
        exit_code: the started process has already exited with it; procs: [(pid, Windows exe)] running in the prefix."""
        seen = {}

        def popen(cmd, **kw):
            seen.update(kw, cmd=cmd)
            return SimpleNamespace(pid=4242, poll=lambda: exit_code, returncode=exit_code)
        exes = dict(procs)
        logs = os.path.join(self.home, "logs")
        with mock.patch.object(self.cli, "resolve_wine", return_value=("/rt/neutron-wine-11.10-172/bin/wine", True)), \
             mock.patch.object(self.cli, "stamp_mismatch", return_value=None), \
             mock.patch.object(self.cli, "session_display", return_value="wayland"), \
             mock.patch.object(self.cli, "apply_session_display"), \
             mock.patch.object(self.cli, "resolve_launch_scale", return_value=(1.75, "test")), \
             mock.patch.object(self.cli, "reg_set"), \
             mock.patch.object(self.cli, "drm_gpus", return_value=[]), \
             mock.patch.object(self.cli, "boot_gpu_vendor", return_value=None), \
             mock.patch.object(self.cli, "ensure_lightroom_system_dpi", return_value=None), \
             mock.patch.object(self.cli, "NEUTRON_LOGS_DIR", logs), \
             mock.patch.object(self.cli.subprocess, "Popen", side_effect=popen), \
             mock.patch.object(self.cli.time, "sleep"), \
             mock.patch.object(self.cli, "_start_program_scheme_watch") as self.scheme_watch, \
             mock.patch.object(self.cli, "_prefix_procs", return_value=[(pid, "x.exe", True) for pid, _e in procs]), \
             mock.patch.object(self.cli, "_proc_win_exe", side_effect=lambda pid: exes.get(pid, "")), \
             redirect_stdout(io.StringIO()) as out:
            try:
                rc = self.cli.main(["--json", "programs", "launch", program, "--prefix", self.prefix])
            except SystemExit as e:                     # die() on a failed launch
                rc = e.code
        return rc, seen, out

    def vsdc(self):
        """VSDC Free Video Editor 11.3's Start-menu folder (lab, 2026-11-03): four entries, three in one folder."""
        ve = r"C:\Program Files\FlashIntegro\VideoEditor"
        for exe in ("VideoEditor.exe", "Activation.exe", "Updater.exe", r"Tools\ScreenRecorder.exe", "Converter.exe"):
            self.file("Program Files\\FlashIntegro\\VideoEditor\\" + exe)
        folder = os.path.join(self.start, "FlashIntegro")
        self.shortcut(folder, "VSDC Free Video Editor", ve + r"\VideoEditor.exe", workdir=ve)
        self.shortcut(folder, "Product Activation", ve + r"\Activation.exe", workdir=ve)
        self.shortcut(folder, "Product Updater", ve + r"\Updater.exe", workdir=ve)
        self.shortcut(folder, "VSDC Free Screen Recorder", ve + r"\Tools\ScreenRecorder.exe", workdir=ve)

    FILMORA = r"C:\users\artist\AppData\Local\Wondershare\Wondershare Filmora"

    def filmora(self):
        """Filmora 16's Start-menu entry runs a launcher that starts the app from a version folder and exits 0."""
        self.file(self.FILMORA[3:] + r"\Wondershare Filmora Launcher.exe")
        self.file(self.FILMORA[3:] + r"\16.0.12.22388\Wondershare Filmora.exe")
        self.shortcut(os.path.join(self.start, "Wondershare"), "Wondershare Filmora 16",
                      self.FILMORA + r"\Wondershare Filmora Launcher.exe", workdir=self.FILMORA)

    def programs_list(self, procs):
        out = io.StringIO()
        exes = dict(procs)
        with mock.patch.object(self.cli, "_prefix_procs", return_value=[(pid, "x.exe", True) for pid, _e in procs]), \
             mock.patch.object(self.cli, "_proc_win_exe", side_effect=lambda pid: exes[pid]), \
             redirect_stdout(out):
            self.cli.main(["--json", "programs", "list", "--prefix", self.prefix])
        return {p["id"]: p for p in json.loads(out.getvalue())["programs"]}

    def test_entries_sharing_a_folder_count_only_the_exe_that_runs(self):
        self.install(writes=self.vsdc)
        ve = "C:/Program Files/FlashIntegro/VideoEditor/"
        progs = self.programs_list([(7, ve + "VideoEditor.exe"), (8, ve + "Converter.exe")])
        self.assertEqual((progs["vsdc-free-video-editor"]["running"], progs["vsdc-free-video-editor"]["pid"]), (True, 7))
        # Converter.exe sits in the folder of three entries equally: it is none of them.
        self.assertEqual([i for i, p in progs.items() if p["running"]], ["vsdc-free-video-editor"])

    def test_a_launcher_entry_counts_the_program_it_started(self):
        self.install(writes=self.filmora)
        app = self.FILMORA.replace("\\", "/") + "/16.0.12.22388/Wondershare Filmora.exe"
        progs = self.programs_list([(9, app)])
        self.assertEqual((progs["wondershare-filmora-16"]["running"], progs["wondershare-filmora-16"]["pid"]), (True, 9))

    def test_apps_says_whether_the_program_itself_runs_or_only_something_from_its_folder(self):
        self.install(writes=self.filmora)
        folder = self.FILMORA.replace("\\", "/")

        def running(*procs):
            out, exes = io.StringIO(), dict(procs)
            with mock.patch.object(self.cli, "_prefix_procs", return_value=[(p, "x.exe", True) for p, _e in procs]), \
                    mock.patch.object(self.cli, "_proc_win_exe", side_effect=lambda pid: exes[pid]), redirect_stdout(out):
                self.cli.main(["--json", "apps", "--prefix", self.prefix])
            p = {p["id"]: p for p in json.loads(out.getvalue())["programs"]}["program-wondershare-filmora-16"]
            return p["running"], p["pid"], p["own_exe"]
        helper = (9, folder + "/16.0.12.22388/Updater.exe")
        self.assertEqual(running(helper), (True, 9, False))
        self.assertEqual(running(helper, (10, folder + "/Wondershare Filmora Launcher.exe")), (True, 10, True))
        self.assertEqual(running(), (False, None, None))

    def test_a_process_that_is_just_ending_is_no_program(self):
        """2026-12-26, lab: closing Photoshop beside Premiere Pro listed a program that was never started as still
        running. An ending process has no command line left, and "" was equal to the empty launcher exe of every
        program without one."""
        self.install(writes=self.vsdc)
        self.assertEqual([i for i, p in self.programs_list([(7, "")]).items() if p["running"]], [])
        with mock.patch.object(self.cli, "_prefix_procs", return_value=[(7, "x.exe", True)]), \
             mock.patch.object(self.cli, "_proc_win_exe", return_value=""):
            self.assertEqual(self.cli._running_program_ids(self.prefix), [])

    def capcut(self):
        """CapCut 9.7: Start-menu and desktop entries for one launcher, differing only in a --src argument; the launcher
        starts the app from a version folder below it and exits 0."""
        apps = r"C:\users\artist\AppData\Local\CapCut\Apps"
        self.file(apps[3:] + r"\CapCut.exe")
        self.file(apps[3:] + r"\9.7.0.4153\CapCut.exe")
        self.shortcut(self.start, "CapCut", apps + r"\CapCut.exe", args="--src3", workdir=apps)
        self.shortcut(self.desktop, "CapCut", apps + r"\CapCut.exe", args="--src1", workdir=apps)

    def vmix(self):
        """vMix 29: a .NET Framework 4 program (its exe has a CLR header)."""
        from test_dotnet import make_pe
        self.file(r"Program Files (x86)\vMix\vMix64.exe", make_pe("v4.0.30319"))
        self.shortcut(os.path.join(self.start, "vMix"), "vMix (x64)", r"C:\Program Files (x86)\vMix\vMix64.exe",
                      workdir=r"C:\Program Files (x86)\vMix")

    def test_installing_a_dotnet_program_says_it_needs_dotnet(self):
        rc, out = self.install(writes=self.vmix)
        self.assertEqual(out["needs_dotnet"], ["vMix (x64)"])
        self.assertIn("neutron programs dotnet", out["dotnet_note"])
        rc, out = self.install(writes=self.fl_studio)
        self.assertNotIn("needs_dotnet", out)

    def test_apps_tells_collider_which_programs_need_dotnet(self):
        self.install(writes=self.vmix)
        out = io.StringIO()
        with mock.patch.object(self.cli, "_prefix_procs", return_value=[]), redirect_stdout(out):
            self.cli.main(["--json", "apps", "--prefix", self.prefix])
        result = json.loads(out.getvalue())
        progs = {p["id"]: p for p in result["programs"]}
        self.assertEqual((progs["program-vmix-x64"]["needs_dotnet"], result["dotnet48"]), ("4.8", False))

    def test_a_desktop_shortcut_to_a_start_menu_program_is_that_program(self):
        rc, out = self.install(writes=self.capcut)
        self.assertEqual([(p["id"], p["args"]) for p in out["programs"]], [("capcut", "--src3")])

    def test_entries_for_one_exe_count_together(self):
        def two_entries():
            self.capcut()
            apps = r"C:\users\artist\AppData\Local\CapCut\Apps"
            self.shortcut(self.start, "CapCut (safe mode)", apps + r"\CapCut.exe", args="--safe", workdir=apps)
        self.install(writes=two_entries)
        app = "C:/users/artist/AppData/Local/CapCut/Apps/9.7.0.4153/CapCut.exe"
        progs = self.programs_list([(11, app)])
        self.assertEqual(sorted(i for i, p in progs.items() if p["running"]), ["capcut", "capcut-safe-mode"])

    def test_launch_through_a_launcher_supervises_the_program_it_started(self):
        self.install(writes=self.filmora)
        app = self.FILMORA.replace("\\", "/") + "/16.0.12.22388/Wondershare Filmora.exe"
        rc, _, out = self.launch_program("wondershare-filmora-16", exit_code=0, procs=[(9, app)])
        result = json.loads(out.getvalue())
        self.assertEqual((rc, result["launched"], result["pid"]), (self.cli.EX_OK, True, 9))

    def test_launch_that_fails_at_once_still_fails(self):
        self.install(writes=self.filmora)
        app = self.FILMORA.replace("\\", "/") + "/16.0.12.22388/Wondershare Filmora.exe"
        for code, procs in ((1, [(9, app)]), (0, [])):
            rc, _, out = self.launch_program("wondershare-filmora-16", exit_code=code, procs=procs)
            result = json.loads(out.getvalue())
            self.assertEqual((rc, result["launched"]), (self.cli.EX_FAIL, False), code)
            self.assertIn("exited immediately (code %d)" % code, result["reason"])

    # --- console programs ---------------------------------------------------------------------------------------

    def test_reads_whether_an_exe_is_a_console_program(self):
        sub = self.cli._pe_subsystem
        self.assertEqual(sub(self.file(r"x\gui64.exe", make_pe(2))), 2)
        self.assertEqual(sub(self.file(r"x\cui64.exe", make_pe(3))), 3)
        self.assertEqual(sub(self.file(r"x\cui32.exe", make_pe(3, pe32plus=False))), 3)
        self.assertEqual(sub(self.file(r"x\gui32.exe", make_pe(2, pe32plus=False))), 2)
        # not a PE image: a bare MZ, a truncated header, a script, a missing file
        self.assertIsNone(sub(self.file(r"x\mz.exe", b"MZ")))
        self.assertIsNone(sub(self.file(r"x\short.exe", make_pe(3)[:0x80 + 24 + 60])))
        self.assertIsNone(sub(self.file(r"x\run.bat", b"@echo off\r\n" * 20)))
        self.assertIsNone(sub(os.path.join(self.dc, "nope.exe")))

    def console_program(self, args=""):
        """FL Studio's entry, its exe a console program (as Maxon's Commandline 2026 is) started in its own folder."""
        self.install()
        fl = r"C:\Program Files\Image-Line\FL Studio 2026"
        self.shortcut(os.path.join(self.start, "Image-Line"), "FL Studio 2026", fl + r"\FL64.exe", args=args,
                      workdir=fl)
        return self.file(r"Program Files\Image-Line\FL Studio 2026\FL64.exe", make_pe(3))

    def test_a_console_program_opens_in_a_console_window(self):
        exe = self.console_program(args="-nogui")
        rc, seen, out = self.launch_program()
        self.assertEqual(rc, self.cli.EX_OK)
        # start /wait creates it with a console of its own, as the Start menu does, and waits for it; /d keeps its folder
        self.assertEqual(seen["cmd"], ["/rt/neutron-wine-11.10-172/bin/wine", "start", "/wait",
                                       "/d", r"C:\Program Files\Image-Line\FL Studio 2026", "/unix", exe, "-nogui"])
        self.assertEqual(seen["cwd"], os.path.dirname(exe))
        self.assertTrue(json.loads(out.getvalue())["launched"])

    def test_a_window_program_starts_as_before(self):
        self.install()
        exe = self.file(r"Program Files\Image-Line\FL Studio 2026\FL64.exe", make_pe(2))
        rc, seen, _ = self.launch_program()
        self.assertEqual(rc, self.cli.EX_OK)
        self.assertEqual(seen["cmd"], ["/rt/neutron-wine-11.10-172/bin/wine", exe])

    def test_console_window_kill_switch(self):
        exe = self.console_program()
        with mock.patch.dict(os.environ, {"NEUTRON_CUI_CONSOLE": "0"}):
            rc, seen, _ = self.launch_program()
        self.assertEqual(rc, self.cli.EX_OK)
        self.assertEqual(seen["cmd"], ["/rt/neutron-wine-11.10-172/bin/wine", exe])

    def test_launch_runs_the_program_through_the_app_launch_path(self):
        self.install()
        # The shortcut's own arguments reach the program: point the Start-menu shortcut at FL Studio's reset mode.
        fl = r"C:\Program Files\Image-Line\FL Studio 2026"
        self.shortcut(os.path.join(self.start, "Image-Line"), "FL Studio 2026", fl + r"\FL64.exe", args="/Reset",
                      workdir=fl)
        rc, seen, out = self.launch_program()
        self.assertEqual(rc, self.cli.EX_OK)
        exe = os.path.join(self.dc, "Program Files", "Image-Line", "FL Studio 2026", "FL64.exe")
        self.assertEqual(seen["cmd"], ["/rt/neutron-wine-11.10-172/bin/wine", exe, "/Reset"])
        self.assertEqual(seen["cwd"], os.path.dirname(exe))
        env = seen["env"]
        self.assertEqual(env["WINEPREFIX"], self.prefix)
        self.assertEqual(env["NEUTRON_WAYLAND_APP_ID"], "neutron-program-fl-studio-2026-adobe2026")
        self.assertEqual(env["DXVK_CONFIG_FILE"], os.path.join(self.prefix, "neutron-programs-dxvk.conf"))
        self.assertIn("winemenubuilder.exe=d", env["WINEDLLOVERRIDES"])
        self.assertTrue(env["WINEDEBUG"].startswith("fixme-all"))
        with open(env["DXVK_CONFIG_FILE"]) as f:
            self.assertEqual(f.read(), self.cli.PROGRAMS_DXVK_CONF_BODY)
        result = json.loads(out.getvalue())
        self.assertTrue(result["launched"])
        self.assertTrue(os.path.basename(result["log"]).startswith("program-fl-studio-2026-adobe2026-"))

    def test_launch_gives_webview2_composition_swap_chains(self):
        self.install()
        rc, _, _ = self.launch_program()
        self.assertEqual(rc, self.cli.EX_OK)
        with open(os.path.join(self.prefix, "neutron-programs-dxvk.conf")) as f:
            conf = f.read()
        # Global keys first, then the section: a key after a [section] line belongs to that exe only.
        self.assertTrue(conf.startswith(self.cli.DXVK_GPL_LINE + "\ndxgi.hideNvidiaGpu = False\n"))
        self.assertIn("[msedgewebview2.exe]\ndxgi.enableDummyCompositionSwapchain = True\n", conf)

    def test_launch_keeps_what_the_user_added_to_the_programs_conf(self):
        self.install()
        conf_path = os.path.join(self.prefix, "neutron-programs-dxvk.conf")
        with open(conf_path, "w") as f:
            f.write(self.cli.DXVK_GPL_LINE + "\nd3d11.maxFeatureLevel = 12_1\n[game.exe]\ndxgi.syncInterval = 1\n")
        rc, _, _ = self.launch_program()
        self.assertEqual(rc, self.cli.EX_OK)
        with open(conf_path) as f:
            conf = f.read()
        # The GPU and composition keys land among the global lines, above the user's section, which keeps its own key.
        self.assertEqual(conf, self.cli.DXVK_GPL_LINE + "\nd3d11.maxFeatureLevel = 12_1\ndxgi.hideNvidiaGpu = False\n"
                         "dxgi.enableDummyCompositionSwapchain = True\n"
                         "[game.exe]\ndxgi.syncInterval = 1\n\n" + self.cli.PROGRAMS_DXVK_WEBVIEW2 + "\n"
                         + self.cli.PROGRAMS_DXVK_CEF)

    def test_launch_repairs_a_programs_conf_from_before_the_webview2_section(self):
        self.install()
        conf_path = os.path.join(self.prefix, "neutron-programs-dxvk.conf")
        with open(conf_path, "w") as f:
            f.write(self.cli.DXVK_GPL_LINE + "\n")       # what beta.38 wrote
        for _ in range(2):
            rc, _, _ = self.launch_program()
            self.assertEqual(rc, self.cli.EX_OK)
        with open(conf_path) as f:
            conf = f.read()
        self.assertEqual(conf, self.cli.PROGRAMS_DXVK_CONF_BODY)
        self.assertEqual(conf.count("[msedgewebview2.exe]"), 1)

    def test_launch_of_a_program_that_is_gone(self):
        self.install()
        os.remove(os.path.join(self.dc, "Program Files", "Image-Line", "FL Studio 2026", "FL64.exe"))
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit):
            self.cli.main(["--json", "programs", "launch", "fl-studio-2026", "--prefix", self.prefix])
        self.assertIn("not installed", json.loads(out.getvalue())["reason"])

    def test_plugins_install_points_a_program_at_programs_install(self):
        def fake_installer(args, prefix, path, wine, kind="plugin"):
            self.fl_studio()
            return {"ok": True, "exit_code": 0, "log": "/x.log"}
        out = io.StringIO()
        with mock.patch.object(self.cli, "resolve_wine", return_value=("/rt/neutron-wine-11.10-172/bin/wine", True)), \
             mock.patch.object(self.cli, "stamp_mismatch", return_value=None), \
             mock.patch.object(self.cli, "_running_app_ids", return_value=[]), \
             mock.patch.object(self.cli, "_run_installer", side_effect=fake_installer), \
             redirect_stdout(out):
            self.cli.main(["--json", "plugins", "install", "--prefix", self.prefix, self.installer])
        r = json.loads(out.getvalue())["installed"][0]
        self.assertEqual(r["programs"], ["FL Cloud Plugins", "FL Studio 2026"])
        self.assertIn("neutron programs install", r["note"])
        self.assertFalse(os.path.exists(os.path.join(self.prefix, "neutron-programs.json")))


    # --- Collider: the apps tab, launch and teardown by program id (C166) --------------------------------------

    def procs_world(self, alive):
        """Mocks for a prefix whose live processes are `alive` {pid: (comm, Windows exe)}; os.kill ends a pid."""
        def prefix_procs(_prefix):
            return [(pid, c, c not in self.cli.WINE_SYSTEM_PROCS) for pid, (c, _e) in sorted(alive.items())]

        def kill(pid, _sig):
            alive.pop(pid, None)
        return [mock.patch.object(self.cli, "_prefix_procs", side_effect=prefix_procs),
                mock.patch.object(self.cli, "_proc_win_exe", side_effect=lambda pid: alive[pid][1] if pid in alive else ""),
                mock.patch.object(self.cli.os, "kill", side_effect=kill)]

    def cli_run(self, argv, patches=()):
        out = io.StringIO()
        with contextlib.ExitStack() as st:
            for p in patches:
                st.enter_context(p)
            st.enter_context(redirect_stdout(out))
            try:
                rc = self.cli.main(argv)
            except SystemExit as e:
                rc = e.code
        return rc, json.loads(out.getvalue().strip().splitlines()[-1])

    def test_apps_lists_the_programs_beneath_the_apps(self):
        self.install()
        alive = {7: ("FL64.exe", "C:/Program Files/Image-Line/FL Studio 2026/FL64.exe")}
        _rc, out = self.cli_run(["--json", "apps", "--prefix", self.prefix], self.procs_world(alive))
        progs = {p["id"]: p for p in out["programs"]}
        self.assertEqual(sorted(progs), ["program-fl-cloud-plugins", "program-fl-studio-2026"])
        fl = progs["program-fl-studio-2026"]
        self.assertEqual((fl["running"], fl["pid"], fl["kind"], fl["installed"]), (True, 7, "program", True))
        self.assertTrue(fl["icon"] is None or fl["icon"].startswith("data:image/png;base64,"))
        self.assertFalse(progs["program-fl-cloud-plugins"]["running"])
        self.assertNotIn("program-fl-studio-2026", [a["id"] for a in out["apps"]])

    def test_launch_takes_a_program_id(self):
        self.install()
        # cmd_launch gets as far as the runtime with the program's profile in hand
        args = self.cli.build_parser().parse_args(["launch", "program-fl-studio-2026", "--prefix", self.prefix])
        args.json = True
        with mock.patch.object(self.cli, "resolve_wine", side_effect=RuntimeError("stop here")):
            try:
                self.cli.cmd_launch(args)
            except RuntimeError:
                pass
        self.assertEqual(args.program_profile["exe"],
                         os.path.join(self.dc, "Program Files", "Image-Line", "FL Studio 2026", "FL64.exe"))
        self.assertEqual(args.app, "program-fl-studio-2026")

    def ps_installed(self):
        exe = os.path.join(self.prefix, self.cli.APP_PROFILES["photoshop"]["exe"].replace("2025", "2026"))
        os.makedirs(os.path.dirname(exe), exist_ok=True)
        open(exe, "w").close()

    def world(self):
        return {10: ("Photoshop.exe", "C:/Program Files/Adobe/Adobe Photoshop 2026/Photoshop.exe"),
                20: ("FL64.exe", "C:/Program Files/Image-Line/FL Studio 2026/FL64.exe"),
                21: ("ilbridge.exe", "C:/Program Files/Image-Line/FL Studio 2026/System/ilbridge.exe"),
                30: ("MicrosoftEdgeUp", "C:/Program Files (x86)/Microsoft/EdgeUpdate/MicrosoftEdgeUpdate.exe"),
                40: ("services.exe", "C:/windows/system32/services.exe")}

    def teardown(self, app, alive):
        patches = self.procs_world(alive) + [
            mock.patch.object(self.cli, "resolve_wine", return_value=("/rt/neutron-wine-11.10-173/bin/wine", True)),
            mock.patch.object(self.cli, "_post_wm_close", return_value=set()),
            mock.patch.object(self.cli.time, "sleep")]
        return self.cli_run(["--json", "teardown", "--app", app, "--force", "--prefix", self.prefix], patches)

    def test_closing_a_program_leaves_the_rest(self):
        self.install()
        self.ps_installed()
        alive = self.world()
        _rc, out = self.teardown("program-fl-studio-2026", alive)
        self.assertEqual(sorted(alive), [10, 30, 40])          # FL and its helper gone, nothing else
        self.assertEqual((out["killed"], out["swept_prefix"]), (2, False))
        self.assertEqual(out["still_running"], ["photoshop"])

    def test_closing_the_last_adobe_app_keeps_an_open_program(self):
        # Before programs, Photoshop's close swept the whole prefix: no Adobe app left meant nothing left.
        self.install()
        self.ps_installed()
        alive = self.world()
        _rc, out = self.teardown("photoshop", alive)
        self.assertNotIn(10, alive)
        self.assertIn(20, alive)
        self.assertEqual((out["swept_prefix"], out["still_running"]), (False, ["program-fl-studio-2026"]))


if __name__ == "__main__":
    unittest.main()
