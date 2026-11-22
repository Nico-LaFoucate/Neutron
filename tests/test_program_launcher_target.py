"""A launcher entry that names the program it starts (2026-11-17, Toon Boom Harmony 27.1 Premium, lab team/tb).

Harmony's Start-menu entries run `wstart.exe HarmonyPremium.exe` and `wstart.exe Play.exe`: wstart sets up the
environment, starts the exe named in its first argument from its own folder and exits 0. Windows calls that a successful
start. `neutron programs launch harmony-27-1-premium` said "process exited immediately (code 0)" while Harmony (and its
License Wizard) came up: the launcher hand-off looked for a process of the entry's exe (wstart.exe, gone) or of a folder
only one entry claims (all four entries share win64\\bin). Checked here:
- launch through such an entry supervises the program it named (KNOWN-BAD on the CLI before: launched False);
- `programs list` counts HarmonyPremium.exe as Harmony running and not as Play (both entries are wstart.exe);
- neutron-appenv.conf gives HarmonyPremium.exe and Play.exe each their own entry's settings;
- an argument that is not an exe beside the launcher (a path, a document, a missing file) changes nothing;
- a process started with a bare name (wstart runs `HarmonyPremium.exe`, so /proc/<pid>/cmdline[0] has no path) is read
  as the drive_c image it maps (KNOWN-BAD before: "HarmonyPremium.exe", which matched no program, so the live launch
  still said "exited immediately" with the hand-off above in place).

Nothing here starts wine (the lab covers that: team/tb). Helpers come from tests/test_programs.py.

Run:  python3 tests/test_program_launcher_target.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_programs as tp          # noqa: E402  (module, so its TestCase is not collected here)
from test_appenv import parse_conf  # noqa: E402

BIN = r"C:\Program Files (x86)\Toon Boom Animation\Toon Boom Harmony 27.1 Premium\win64\bin"


class LauncherTarget(unittest.TestCase):
    setUp = tp.Programs.setUp
    file = tp.Programs.file
    shortcut = tp.Programs.shortcut
    install = tp.Programs.install
    launch_program = tp.Programs.launch_program
    programs_list = tp.Programs.programs_list

    def harmony(self):
        """What the Harmony 27.1 Premium MSI leaves behind (lab, 2026-11-17), reduced to the parts that matter."""
        for exe in ("wstart.exe", "HarmonyPremium.exe", "Play.exe", "LicenseWizard.exe", "lmtools.exe"):
            self.file(BIN[3:] + "\\" + exe)
        folder = os.path.join(self.start, "Harmony 27.1 Premium")
        self.shortcut(folder, "Harmony 27.1 Premium", BIN + r"\wstart.exe", args="HarmonyPremium.exe", workdir=BIN + "\\")
        self.shortcut(folder, "Play", BIN + r"\wstart.exe", args="Play.exe", workdir=BIN + "\\")
        self.shortcut(os.path.join(folder, "License Tools"), "License Wizard 2.0", BIN + r"\LicenseWizard.exe")
        self.shortcut(os.path.join(folder, "License Tools"), "FlexLM Tools", BIN + r"\lmtools.exe")

    @staticmethod
    def running(exe):
        return (BIN + "\\" + exe).replace("\\", "/")

    def test_launch_through_wstart_supervises_the_program_it_named(self):
        self.install(writes=self.harmony)
        rc, seen, out = self.launch_program("harmony-27-1-premium", exit_code=0,
                                            procs=[(9, self.running("HarmonyPremium.exe"))])
        result = tp.json.loads(out.getvalue())
        self.assertEqual((rc, result["launched"], result["pid"]), (self.cli.EX_OK, True, 9))
        self.assertEqual(os.path.basename(seen["cmd"][1]), "wstart.exe")      # still started the way Windows does
        self.assertEqual(seen["cmd"][2:], ["HarmonyPremium.exe"])

    def test_a_launcher_whose_program_never_appears_still_fails(self):
        self.install(writes=self.harmony)
        rc, _, out = self.launch_program("harmony-27-1-premium", exit_code=0,
                                         procs=[(7, self.running("LicenseWizard.exe"))])
        result = tp.json.loads(out.getvalue())
        self.assertEqual((rc, result["launched"]), (self.cli.EX_FAIL, False))

    def test_entries_sharing_the_launcher_are_told_apart_by_what_they_started(self):
        self.install(writes=self.harmony)
        progs = self.programs_list([(9, self.running("HarmonyPremium.exe"))])
        self.assertEqual([i for i, p in progs.items() if p["running"]], ["harmony-27-1-premium"])
        progs = self.programs_list([(10, self.running("Play.exe"))])
        self.assertEqual([i for i, p in progs.items() if p["running"]], ["play"])

    def test_each_started_program_gets_its_own_entrys_settings(self):
        self.install(writes=self.harmony)
        sections = parse_conf(os.path.join(self.prefix, self.cli.APPENV_CONF))
        app = lambda exe: dict(sections[(BIN + "\\" + exe).lower()])["NEUTRON_APP"]
        self.assertEqual(app("HarmonyPremium.exe"), "program-harmony-27-1-premium")
        self.assertEqual(app("Play.exe"), "program-play")
        self.assertEqual(app("wstart.exe"), "program-harmony-27-1-premium")    # the shared launcher: first entry

    def test_arguments_that_are_not_a_program_beside_the_launcher_change_nothing(self):
        self.install(writes=self.harmony)
        now = {"exe": BIN + r"\wstart.exe"}
        for args in ('"C:\\Users\\artist\\scene.xstage"', r"..\other\HarmonyPremium.exe", "Missing.exe", "-batch",
                     "", r"C:\x\HarmonyPremium.exe"):
            self.assertIsNone(self.cli._program_launched_exe(self.prefix, dict(now, args=args)), args)
        self.assertEqual(self.cli._program_launched_exe(self.prefix, dict(now, args='"Play.exe" -x')),
                         BIN + r"\Play.exe")

    def test_a_bare_name_command_line_is_read_as_the_image_it_maps(self):
        img = os.path.join(self.dc, *BIN[3:].split("\\"), "HarmonyPremium.exe")
        maps = ("140000000-140001000 r--p 00000000 00:1f 448 %s\n"
                "7f00-7f01 r-xp 00000000 00:1f 9 /rt/lib/wine/x86_64-windows/ntdll.dll\n" % img)
        files = {"cmdline": b"HarmonyPremium.exe\0", "maps": maps.encode()}
        with tp.mock.patch.object(self.cli, "_proc_read", side_effect=lambda pid, name: files.get(name, b"")):
            self.assertEqual(self.cli._proc_win_exe(9), self.running("HarmonyPremium.exe"))
            files["cmdline"] = b"Other.exe\0"                    # not mapped: left as it was
            self.assertEqual(self.cli._proc_win_exe(9), "Other.exe")
            files["cmdline"] = (BIN + "\\LicenseWizard.exe\0--x\0").encode()   # a full path: unchanged
            self.assertEqual(self.cli._proc_win_exe(9), self.running("LicenseWizard.exe"))


if __name__ == "__main__":
    unittest.main()
