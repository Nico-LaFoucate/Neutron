#!/usr/bin/env python3
"""A program's URL schemes come back to it from the browser (2026-11-05, Cavalry 2.8).

Cavalry opens Canva's sign-in in the default browser; Canva ends on a page that opens cavalry://auth/callback?... On
Windows the browser hands that link to the command Cavalry's installer registered under Classes\\cavalry\\shell\\open
(`"C:\\Program Files\\Cavalry\\Cavalry.exe" "%1"`); the new Cavalry.exe passes it to the running one over a named pipe
and exits. A Linux browser asks the desktop for the handler of x-scheme-handler/cavalry, which nothing answered: the
sign-in never came back. The program's menu entry now handles each scheme registered to its exe and takes the link as
%u, and `programs launch` hands it to the exe in the prefix where the program runs. The lab run (PgI-cavalry, 182)
proved the second half: `programs launch cavalry cavalry://show/preferences` with Cavalry open opened its Preferences.

Run (from tests/):  python3 test_program_url_schemes.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import configparser
import os
import shutil
import subprocess
import unittest
from unittest import mock

import test_programs as tp

CAVALRY = r"C:\Program Files\Cavalry\Cavalry.exe"

# What Cavalry 2.8's per-user MSI writes (lab, PgI-cavalry/user.reg; Registry table root -1 with no ALLUSERS = HKCU).
CAVALRY_USER_REG = r'''WINE REGISTRY Version 2
;; All keys relative to \\User\\S-1-5-21-0-0-0-1000

#arch=win64

[Software\\Classes\\cavalry] 1793913686
@="URL:Cavalry Protocol"
"URL Protocol"=""

[Software\\Classes\\cavalry\\DefaultIcon] 1793913686
@="C:\\Program Files\\Cavalry\\Cavalry.exe,0"

[Software\\Classes\\cavalry\\shell\\open\\command] 1793913686
@="\"C:\\Program Files\\Cavalry\\Cavalry.exe\" \"%1\""
'''


class ProgramUrlSchemes(unittest.TestCase):
    # test_programs' fixture: a test home and an Adobe2026 prefix, `programs install` with a stand-in installer.
    setUp, file, shortcut, fl_studio, install, entry = (tp.Programs.setUp, tp.Programs.file, tp.Programs.shortcut,
                                                        tp.Programs.fl_studio, tp.Programs.install, tp.Programs.entry)

    def cavalry(self, user_reg=CAVALRY_USER_REG, system_reg=""):
        self.file(CAVALRY[3:])
        self.shortcut(os.path.join(self.dc, "users", "artist", "AppData", "Roaming", "Microsoft", "Windows",
                                   "Start Menu", "Programs"), "Cavalry", CAVALRY)
        with open(os.path.join(self.prefix, "user.reg"), "w") as f:
            f.write(user_reg)
        if system_reg:
            with open(os.path.join(self.prefix, "system.reg"), "w") as f:
                f.write("WINE REGISTRY Version 2\n\n" + system_reg)

    def default(self, mime):
        cp = configparser.RawConfigParser()
        cp.optionxform = str
        cp.read(os.path.join(self.cli.CONFIG_HOME, "mimeapps.list"))
        return cp.get("Default Applications", mime, fallback=None)

    def test_the_menu_entry_handles_the_programs_scheme(self):
        rc, out = self.install(writes=self.cavalry)
        self.assertEqual(rc, self.cli.EX_OK)
        body = self.entry("cavalry")
        self.assertIn("MimeType=x-scheme-handler/cavalry;\n", body)
        exec_line = next(l for l in body.splitlines() if l.startswith("Exec="))
        toks = self.cli.desktop_exec_args(exec_line[5:])
        self.assertEqual(toks[toks.index("neutron"):], ["neutron", "programs", "launch", "cavalry",
                                                         "--prefix", self.prefix, "%u"])
        self.assertEqual(self.default("x-scheme-handler/cavalry"), "neutron-program-cavalry-adobe2026.desktop")
        self.assertEqual(next(e for e in out["entries"] if e["program"] == "cavalry")["mime"],
                         ["x-scheme-handler/cavalry"])
        self.assertIn("Categories=Graphics;2DGraphics;\n", body)
        if shutil.which("desktop-file-validate"):
            p = os.path.join(self.cli.APPS_DIR, "neutron-program-cavalry-adobe2026.desktop")
            r = subprocess.run(["desktop-file-validate", p], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout.strip()), (0, ""), r.stdout)

    def test_a_program_without_a_scheme_keeps_its_entry_as_it_was(self):
        self.install()
        body = self.entry("fl-studio-2026")
        self.assertNotIn("MimeType=", body)
        self.assertTrue(next(l for l in body.splitlines() if l.startswith("Exec=")).endswith("--prefix " + self.prefix))

    def test_hkcu_over_hklm_as_on_windows(self):
        """The same scheme in both: the per-user key is the one Windows uses. Here HKLM names another program."""
        other = ('[Software\\\\Classes\\\\cavalry] 1\n"URL Protocol"=""\n\n'
                 '[Software\\\\Classes\\\\cavalry\\\\shell\\\\open\\\\command] 1\n'
                 '@="C:\\\\Other\\\\other.exe \\"%1\\""\n')
        self.install(writes=lambda: self.cavalry(system_reg=other))
        self.assertIn("MimeType=x-scheme-handler/cavalry;\n", self.entry("cavalry"))
        self.install(writes=lambda: self.cavalry(user_reg="WINE REGISTRY Version 2\n", system_reg=other))
        self.assertNotIn("MimeType=", self.entry("cavalry"))

    def test_a_scheme_without_url_protocol_or_for_another_exe_is_not_its(self):
        no_protocol = CAVALRY_USER_REG.replace('"URL Protocol"=""\n', "")
        self.install(writes=lambda: self.cavalry(user_reg=no_protocol))
        self.assertNotIn("MimeType=", self.entry("cavalry"))
        elsewhere = CAVALRY_USER_REG.replace(r'\"C:\\Program Files\\Cavalry\\Cavalry.exe\" \"%1\"',
                                             r'\"C:\\Program Files\\Other\\Other.exe\" \"%1\"')
        self.install(writes=lambda: self.cavalry(user_reg=elsewhere))
        self.assertNotIn("MimeType=", self.entry("cavalry"))

    def test_an_unquoted_command_with_spaces_starts_its_exe(self):
        """Ableton Live 12's installer (InstallHelper --register, 11-05 lab PgI-ab1) writes the ableton: command without
        quotes around an exe path with spaces. Windows' CreateProcess tries the space-delimited prefixes of such a command
        as the program, so it starts Live, and Live's browser sign-in comes back on ableton:. A command for an exe that
        only shares the start of the path is not the program's."""
        live = r"C:\ProgramData\Ableton\Live 12 Trial\Program\Ableton Live 12 Trial.exe"
        unquoted = CAVALRY_USER_REG.replace(r'\"C:\\Program Files\\Cavalry\\Cavalry.exe\" \"%1\"',
                                            live.replace("\\", "\\\\") + r' \"%1\"')
        self.assertIn(r'@="C:\\ProgramData\\Ableton\\Live 12 Trial\\Program\\Ableton Live 12 Trial.exe \"%1\""', unquoted)
        classes = {"cavalry": {"URL Protocol": ""},
                   "cavalry\\shell\\open\\command": {"": live + ' "%1"'}}
        self.assertEqual(self.cli._program_url_schemes(classes, {"exe": live}), ["cavalry"])
        classes["cavalry\\shell\\open\\command"][""] = live
        self.assertEqual(self.cli._program_url_schemes(classes, {"exe": live}), ["cavalry"])
        classes["cavalry\\shell\\open\\command"][""] = live[:-4] + " Helper.exe \"%1\""
        self.assertEqual(self.cli._program_url_schemes(classes, {"exe": live}), [])
        classes["cavalry\\shell\\open\\command"][""] = r"C:\ProgramData\Ableton\Live 12 Trial\Program\Ableton.exe"
        self.assertEqual(self.cli._program_url_schemes(classes, {"exe": live}), [])
        # Through `programs install`: the program at that path gets the scheme on its menu entry.
        def writes():
            self.file(live[3:])
            self.shortcut(os.path.join(self.dc, "ProgramData", "Microsoft", "Windows", "Start Menu", "Programs"),
                          "Ableton Live 12 Trial", live)
            with open(os.path.join(self.prefix, "user.reg"), "w") as f:
                f.write(unquoted)
        rc, out = self.install(writes=writes)
        self.assertEqual(rc, self.cli.EX_OK)
        self.assertIn("MimeType=x-scheme-handler/cavalry;\n", self.entry("ableton-live-12-trial"))

    def test_url_protocol_stored_as_an_empty_hex_value_counts(self):
        """Ableton Live 12's installer writes "URL Protocol" empty with no terminator in HKLM; Wine saves it as `hex(1):`
        (11-05 lab, PgI-ab2/system.reg). The value is there, so the scheme is a URL protocol, as on Windows."""
        live = r"C:\ProgramData\Ableton\Live 12 Trial\Program\Ableton Live 12 Trial.exe"
        esc = live.replace("\\", "\\\\")
        system = ('[Software\\\\Classes\\\\ableton] 1\n@="URL:Live Protocol"\n"URL Protocol"=hex(1):\n\n'
                  '[Software\\\\Classes\\\\ableton\\\\Shell\\\\open\\\\command] 1\n'
                  '@="' + esc + ' \\"%1\\""\n')

        def writes():
            self.file(live[3:])
            self.shortcut(os.path.join(self.dc, "ProgramData", "Microsoft", "Windows", "Start Menu", "Programs"),
                          "Ableton Live 12 Trial", live)
            with open(os.path.join(self.prefix, "system.reg"), "w") as f:
                f.write("WINE REGISTRY Version 2\n\n" + system)
        rc, out = self.install(writes=writes)
        self.assertEqual(rc, self.cli.EX_OK)
        self.assertEqual(self.cli._reg_classes(self.prefix)["ableton"].get("URL Protocol"), "")
        self.assertIn("MimeType=x-scheme-handler/ableton;\n", self.entry("ableton-live-12-trial"))

    def test_web_and_mail_links_are_never_claimed(self):
        """A Windows browser in a prefix registers http/https/mailto; the desktop's own programs answer those."""
        reg = CAVALRY_USER_REG
        for scheme in ("https", "mailto", "ms-settings"):
            reg += CAVALRY_USER_REG.split("\n", 4)[4].replace("classes\\\\cavalry", "classes\\\\" + scheme) \
                .replace("Classes\\\\cavalry", "Classes\\\\" + scheme)
        self.install(writes=lambda: self.cavalry(user_reg=reg))
        self.assertIn("MimeType=x-scheme-handler/cavalry;\n", self.entry("cavalry"))
        self.assertIsNone(self.default("x-scheme-handler/https"))

    def test_a_handler_the_user_chose_stays(self):
        os.makedirs(os.path.join(self.cli.APPS_DIR), exist_ok=True)
        open(os.path.join(self.cli.APPS_DIR, "their-cavalry.desktop"), "w").close()
        os.makedirs(self.cli.CONFIG_HOME, exist_ok=True)
        with open(os.path.join(self.cli.CONFIG_HOME, "mimeapps.list"), "w") as f:
            f.write("[Default Applications]\nx-scheme-handler/cavalry=their-cavalry.desktop\n")
        self.install(writes=self.cavalry)
        self.assertEqual(self.default("x-scheme-handler/cavalry"), "their-cavalry.desktop")
        self.assertIn("MimeType=x-scheme-handler/cavalry;\n", self.entry("cavalry"))    # still offered

    def launch_link(self, link, running_in=None):
        """`neutron programs launch cavalry LINK --prefix <self.prefix>` with cmd_launch replaced: what it was given.
        running_in: the prefix whose Cavalry is running (else none is)."""
        seen = {}

        def fake_launch(args):
            seen.update(vars(args))
            return 0

        def pids(prefix):
            return {"cavalry": 4242} if running_in and os.path.realpath(prefix) == os.path.realpath(running_in) else {}
        with mock.patch.object(self.cli, "cmd_launch", side_effect=fake_launch), \
             mock.patch.object(self.cli, "_program_pids", side_effect=pids):
            self.cli.main(["programs", "launch", "cavalry", link, "--prefix", self.prefix])
        return seen

    def test_the_link_goes_to_the_exe_as_windows_registered_command_passes_it(self):
        self.install(writes=self.cavalry)
        link = "cavalry://auth/callback?code=abc&state=f1d7"
        seen = self.launch_link(link, running_in=self.prefix)
        self.assertEqual(seen["project_file"], link)
        self.assertEqual(self.cli._project_arg(link), link)          # never made a Z:\ path
        self.assertEqual(seen["program_profile"]["exe"], os.path.join(self.dc, *CAVALRY[3:].split("\\")))
        self.assertEqual(os.path.realpath(seen["prefix"]), os.path.realpath(self.prefix))

    def test_the_link_goes_to_the_prefix_where_the_program_runs(self):
        """The desktop's one default handler names one prefix; the sign-in was started in the other one."""
        self.install(writes=self.cavalry)
        first = self.prefix
        self.prefix = os.path.join(self.home, "Neutron-Prefixes", "Adobe2025")
        self.dc = os.path.join(self.prefix, "drive_c")
        os.makedirs(os.path.join(self.dc, "users", "artist"))
        self.install(writes=self.cavalry)
        self.assertEqual(self.default("x-scheme-handler/cavalry"), "neutron-program-cavalry-adobe2026.desktop")
        self.prefix = first                                           # the default handler's prefix
        seen = self.launch_link("cavalry://auth/callback?code=abc", running_in=os.path.join(self.home,
                                                                                             "Neutron-Prefixes",
                                                                                             "Adobe2025"))
        self.assertTrue(seen["prefix"].endswith("Adobe2025"))
        seen = self.launch_link("cavalry://auth/callback?code=abc")   # running nowhere: as asked
        self.assertTrue(seen["prefix"].endswith("Adobe2026"))

    def test_a_path_is_not_a_link(self):
        for arg in (r"C:\x\a.cv", "/home/a/b.cv", "b.cv", "Z:\\a"):
            self.assertIsNone(self.cli._url_scheme(arg), arg)
        self.assertEqual(self.cli._url_scheme("Cavalry://show/preferences"), "cavalry")


if __name__ == "__main__":
    unittest.main()
