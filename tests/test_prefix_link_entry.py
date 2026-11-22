#!/usr/bin/env python3
"""Every URL scheme a program in a prefix registers reaches its registered command from the browser (2026-11-20,
AutoCAD 2027).

AutoCAD's sign-in belongs to Autodesk Identity Manager, not to acad.exe. On "Sign in" it writes
HKCU\\Software\\Classes\\adskidmgr and adsk.idmgr ("URL Protocol", `"...\\AdskIdentityManager.exe" "%1"`), opens the
sign-in page in the default browser, and the page hands the reply back as an adskidmgr:// link. On Windows any
registered scheme reaches its command, whoever registered it. The desktop handlers came only from program menu entries,
for schemes whose command starts the program's own exe, so adskidmgr had none and the sign-in never came back (lab
acadsign 11-20). Each prefix now has a hidden link entry for every other scheme registered in it, which runs
`programs open-link`: the scheme's registered command in that prefix.

Run (from tests/):  python3 test_prefix_link_entry.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import configparser
import os
import unittest
from unittest import mock

import test_programs as tp

ACAD = r"C:\Program Files\Autodesk\AutoCAD 2027\acad.exe"
IDMGR = r"C:\Program Files\Autodesk\AdskIdentityManager\1.19.2.0\AdskIdentityManager.exe"


def scheme_reg(scheme, command, protocol=True):
    esc = command.replace("\\", "\\\\").replace('"', '\\"')
    return ('[Software\\\\Classes\\\\%s] 1\n@="URL:%s Protocol"\n%s\n'
            '[Software\\\\Classes\\\\%s\\\\shell\\\\open\\\\command] 1\n@="%s"\n\n'
            % (scheme, scheme, '"URL Protocol"=""\n' if protocol else "", scheme, esc))


# What Identity Manager writes when "Sign in with your Autodesk ID" is clicked (lab e1, 11-20, user.reg).
IDMGR_USER_REG = ("WINE REGISTRY Version 2\n\n#arch=win64\n\n"
                  + scheme_reg("adskidmgr", '"%s" "%%1"' % IDMGR)
                  + scheme_reg("adsk.idmgr", '"%s" "%%1"' % IDMGR))


class PrefixLinkEntry(unittest.TestCase):
    setUp_programs, file, shortcut, fl_studio, install = (tp.Programs.setUp, tp.Programs.file, tp.Programs.shortcut,
                                                          tp.Programs.fl_studio, tp.Programs.install)

    def setUp(self):
        self.setUp_programs()
        # Desktop entries outside Neutron: only the ones a test puts here, never the machine's own.
        self.system_share = os.path.join(self.home, "usr-share")
        os.makedirs(os.path.join(self.system_share, "applications"))
        p = mock.patch.dict(os.environ, {"XDG_DATA_DIRS": self.system_share})
        p.start()
        self.addCleanup(p.stop)

    def autocad(self, user_reg=IDMGR_USER_REG, system_reg=""):
        self.file(ACAD[3:])
        self.file(IDMGR[3:])
        self.shortcut(os.path.join(self.dc, "ProgramData", "Microsoft", "Windows", "Start Menu", "Programs"),
                      "AutoCAD 2027 - English", ACAD)
        with open(os.path.join(self.prefix, "user.reg"), "w") as f:
            f.write(user_reg)
        if system_reg:
            with open(os.path.join(self.prefix, "system.reg"), "w") as f:
                f.write("WINE REGISTRY Version 2\n\n" + system_reg)

    def link_entry(self, slug="adobe2026"):
        p = os.path.join(self.cli.APPS_DIR, "neutron-links-%s.desktop" % slug)
        if not os.path.isfile(p):
            return None
        with open(p) as f:
            return f.read()

    def default(self, mime):
        cp = configparser.RawConfigParser()
        cp.optionxform = str
        cp.read(os.path.join(self.cli.CONFIG_HOME, "mimeapps.list"))
        return cp.get("Default Applications", mime, fallback=None)

    def test_identity_managers_schemes_get_the_prefix_link_entry(self):
        rc, _out = self.install(writes=self.autocad)
        self.assertEqual(rc, self.cli.EX_OK)
        body = self.link_entry()
        self.assertIn("MimeType=x-scheme-handler/adsk.idmgr;x-scheme-handler/adskidmgr;\n", body)
        self.assertIn("NoDisplay=true\n", body)
        exec_line = next(l for l in body.splitlines() if l.startswith("Exec="))
        toks = self.cli.desktop_exec_args(exec_line[5:])
        self.assertEqual(toks[toks.index("neutron"):], ["neutron", "programs", "open-link", "--prefix", self.prefix,
                                                         "%u"])
        self.assertTrue(any(t.startswith("NEUTRON_WINE_VERSION=") for t in toks))
        self.assertEqual(self.default("x-scheme-handler/adskidmgr"), "neutron-links-adobe2026.desktop")
        self.assertEqual(self.default("x-scheme-handler/adsk.idmgr"), "neutron-links-adobe2026.desktop")
        # AutoCAD's own entry does not take them: its exe is acad.exe.
        with open(os.path.join(self.cli.APPS_DIR, "neutron-program-autocad-2027-english-adobe2026.desktop")) as f:
            self.assertNotIn("MimeType=", f.read())

    def test_a_scheme_a_program_entry_owns_stays_on_that_entry(self):
        """Cavalry-style: the command starts a recorded program's exe, so its own entry answers, not the link entry."""
        reg = IDMGR_USER_REG + scheme_reg("acadlink", '"%s" "%%1"' % ACAD)
        rc, _out = self.install(writes=lambda: self.autocad(user_reg=reg))
        self.assertEqual(rc, self.cli.EX_OK)
        with open(os.path.join(self.cli.APPS_DIR, "neutron-program-autocad-2027-english-adobe2026.desktop")) as f:
            self.assertIn("MimeType=x-scheme-handler/acadlink;\n", f.read())
        self.assertNotIn("acadlink", self.link_entry())

    def test_hklm_schemes_count_and_hkcu_wins(self):
        """A scheme only in HKLM is registered for every user, as on Windows; the same scheme in both: HKCU's command."""
        system = scheme_reg("adskidmgr", r'"C:\Old\old.exe" "%1"') + scheme_reg("adsklic", '"%s" "%%1"' % IDMGR)
        self.install(writes=lambda: self.autocad(system_reg=system))
        self.assertIn("x-scheme-handler/adsklic;", self.link_entry())
        classes = self.cli._reg_classes(self.prefix)
        self.assertIn("AdskIdentityManager.exe", self.cli._prefix_link_schemes(classes)["adskidmgr"])

    def test_web_mail_windows_and_unprotocoled_schemes_are_never_claimed(self):
        reg = IDMGR_USER_REG
        for s in ("https", "mailto", "file", "ms-settings"):
            reg += scheme_reg(s, '"%s" "%%1"' % IDMGR)
        reg += scheme_reg("notaprotocol", '"%s" "%%1"' % IDMGR, protocol=False)
        self.install(writes=lambda: self.autocad(user_reg=reg))
        body = self.link_entry()
        for s in ("https", "mailto", "file", "ms-settings", "notaprotocol"):
            self.assertNotIn("x-scheme-handler/%s;" % s, body)
            self.assertIsNone(self.default("x-scheme-handler/" + s))

    def test_a_scheme_a_native_application_handles_is_left_to_it(self):
        """A native Zoom (or Steam, Discord) lists its scheme: a Windows copy in a prefix does not take its links."""
        with open(os.path.join(self.system_share, "applications", "zoom.desktop"), "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=Zoom\nExec=zoom %u\n"
                    "MimeType=x-scheme-handler/zoommtg;x-scheme-handler/zoomus;\n")
        reg = IDMGR_USER_REG + scheme_reg("zoommtg", '"%s" "%%1"' % IDMGR)
        self.install(writes=lambda: self.autocad(user_reg=reg))
        self.assertNotIn("zoommtg", self.link_entry())
        self.assertIsNone(self.default("x-scheme-handler/zoommtg"))

    def test_a_handler_the_user_chose_stays(self):
        os.makedirs(self.cli.APPS_DIR, exist_ok=True)
        open(os.path.join(self.cli.APPS_DIR, "their.desktop"), "w").close()
        os.makedirs(self.cli.CONFIG_HOME, exist_ok=True)
        with open(os.path.join(self.cli.CONFIG_HOME, "mimeapps.list"), "w") as f:
            f.write("[Default Applications]\nx-scheme-handler/adskidmgr=their.desktop\n")
        self.install(writes=self.autocad)
        self.assertEqual(self.default("x-scheme-handler/adskidmgr"), "their.desktop")
        self.assertEqual(self.default("x-scheme-handler/adsk.idmgr"), "neutron-links-adobe2026.desktop")

    def test_per_prefix_entries_and_the_first_prefix_keeps_the_default(self):
        self.install(writes=self.autocad)
        first = self.prefix
        self.prefix = os.path.join(self.home, "Neutron-Prefixes", "AutoCAD")
        self.dc = os.path.join(self.prefix, "drive_c")
        os.makedirs(os.path.join(self.dc, "users", "artist"))
        self.install(writes=self.autocad)
        self.assertIn("--prefix %s" % first, self.link_entry("adobe2026"))
        self.assertIn("--prefix %s" % self.prefix, self.link_entry("autocad"))
        self.assertEqual(self.default("x-scheme-handler/adskidmgr"), "neutron-links-adobe2026.desktop")

    def test_kill_switch_and_an_unregistered_scheme_remove_the_entry(self):
        self.install(writes=self.autocad)
        self.assertIsNotNone(self.link_entry())
        with mock.patch.dict(os.environ, {"NEUTRON_LINK_ENTRY": "0"}):
            self.cli.register_program_desktop_entries(self.prefix, "11.10-221", refresh=False)
        self.assertIsNone(self.link_entry())
        self.cli.register_program_desktop_entries(self.prefix, "11.10-221", refresh=False)
        self.assertIsNotNone(self.link_entry())
        with open(os.path.join(self.prefix, "user.reg"), "w") as f:
            f.write("WINE REGISTRY Version 2\n")
        self.cli.register_program_desktop_entries(self.prefix, "11.10-221", refresh=False)
        self.assertIsNone(self.link_entry())

    def test_a_scheme_registered_while_the_program_runs_reaches_the_desktop(self):
        """Identity Manager writes its keys only when "Sign in" is clicked: the running program's scheme watch
        (refresh_program_schemes) re-makes the entries, keeping the pinned runtime."""
        self.install(writes=lambda: self.autocad(user_reg="WINE REGISTRY Version 2\n"))
        self.assertIsNone(self.link_entry())
        self.assertEqual(self.cli.refresh_program_schemes(self.prefix, "autocad-2027-english"), [])
        with open(os.path.join(self.prefix, "user.reg"), "w") as f:
            f.write(IDMGR_USER_REG)
        with mock.patch.object(self.cli, "refresh_desktop_caches", return_value={}):
            self.cli.refresh_program_schemes(self.prefix, "autocad-2027-english")
        body = self.link_entry()
        self.assertIn("x-scheme-handler/adskidmgr;", body)
        self.assertIn("NEUTRON_WINE_VERSION=11.10-172", body)      # the program entry's pin (install's runtime)

    def open_link(self, link, running=None):
        """`neutron programs open-link LINK --prefix <self.prefix>` with cmd_launch / cmd_programs_launch replaced.
        running: {prefix: Windows exe running there}."""
        seen = {}

        def fake(name):
            def f(args):
                seen.update(vars(args), called=name)
                return 0
            return f

        def procs(prefix):
            exe = (running or {}).get(os.path.realpath(prefix))
            return [(4242, "x", True)] if exe else []

        def win_exe(pid):
            return next(iter((running or {}).values())).replace("\\", "/")
        with mock.patch.object(self.cli, "cmd_launch", side_effect=fake("launch")), \
             mock.patch.object(self.cli, "cmd_programs_launch", side_effect=fake("programs_launch")), \
             mock.patch.object(self.cli, "_prefix_procs", side_effect=procs), \
             mock.patch.object(self.cli, "_proc_win_exe", side_effect=win_exe), \
             mock.patch.object(self.cli, "die", side_effect=lambda obj, code, js: (_ for _ in ()).throw(
                 SystemExit(obj["reason"]))):
            self.cli.main(["programs", "open-link", link, "--prefix", self.prefix])
        return seen

    def test_open_link_runs_the_registered_command_with_the_link(self):
        self.install(writes=self.autocad)
        link = "adskidmgr://com.autodesk.idmgr/idmgr/callback?code=FAKE&state=s1"
        seen = self.open_link(link)
        self.assertEqual(seen["called"], "launch")
        prof = seen["program_profile"]
        self.assertEqual(prof["exe"], os.path.join(self.dc, *IDMGR[3:].split("\\")))
        self.assertEqual(prof["args"], [link])
        self.assertTrue(prof["link"])
        self.assertIsNone(seen["project_file"])
        self.assertEqual(os.path.realpath(seen["prefix"]), os.path.realpath(self.prefix))

    def test_open_link_for_a_programs_own_scheme_is_programs_launch(self):
        reg = IDMGR_USER_REG + scheme_reg("acadlink", '"%s" "%%1"' % ACAD)
        self.install(writes=lambda: self.autocad(user_reg=reg))
        seen = self.open_link("acadlink://open?x=1")
        self.assertEqual((seen["called"], seen["name"], seen["project_file"]),
                         ("programs_launch", "autocad-2027-english", "acadlink://open?x=1"))

    def test_open_link_refuses_what_the_prefix_does_not_register(self):
        reg = IDMGR_USER_REG + scheme_reg("https", '"%s" "%%1"' % IDMGR)
        self.install(writes=lambda: self.autocad(user_reg=reg))
        for link in ("https://example.com/", "unknownscheme://x", "/home/a/file.dwg"):
            with self.assertRaises(SystemExit):
                self.open_link(link)

    def test_open_link_goes_to_the_prefix_where_its_program_runs(self):
        """Two prefixes register adskidmgr; the desktop default names the first; the sign-in runs in the second."""
        self.install(writes=self.autocad)
        first = self.prefix
        second = os.path.join(self.home, "Neutron-Prefixes", "AutoCAD")
        self.prefix, self.dc = second, os.path.join(second, "drive_c")
        os.makedirs(os.path.join(self.dc, "users", "artist"))
        self.install(writes=self.autocad)
        self.prefix = first
        with mock.patch.object(self.cli, "neutron_prefixes", return_value=[first, second]):
            seen = self.open_link("adskidmgr://x", running={os.path.realpath(second): IDMGR})
            self.assertEqual(os.path.realpath(seen["prefix"]), os.path.realpath(second))
            seen = self.open_link("adskidmgr://x")
            self.assertEqual(os.path.realpath(seen["prefix"]), os.path.realpath(first))
            seen = self.open_link("adskidmgr://x", running={os.path.realpath(first): IDMGR})
            self.assertEqual(os.path.realpath(seen["prefix"]), os.path.realpath(first))

    def test_an_adobe_apps_scheme_starts_the_app_with_its_profile(self):
        """Premiere 2025 registers adobe+ppro (Frame.io sign-in) in HKCU (lab prefix Ps-f221tP-base, user.reg): the link
        starts Premiere as its menu entry does, with the link, not with a program's settings."""
        ppro = r"C:\Program Files\Adobe\Adobe Premiere Pro 2025\Adobe Premiere Pro.exe"
        reg = IDMGR_USER_REG + scheme_reg("adobe+ppro", '"%s" "%%1"' % ppro)

        def writes():
            self.autocad(user_reg=reg)
            self.file(ppro[3:])
        self.install(writes=writes)
        self.assertIn("x-scheme-handler/adobe+ppro;", self.link_entry())
        seen = self.open_link("adobe+ppro://signin?code=x")
        self.assertEqual((seen["called"], seen["app"], seen["project_file"], seen["program_profile"]),
                         ("launch", "premiere", "adobe+ppro://signin?code=x", None))

    def test_link_command_substitution(self):
        self.file(IDMGR[3:])
        exe = os.path.join(self.dc, *IDMGR[3:].split("\\"))
        self.assertEqual(self.cli._link_command(self.prefix, '"%s" "%%1"' % IDMGR, "a://b c"), (exe, ["a://b c"]))
        self.assertEqual(self.cli._link_command(self.prefix, '"%s" --url=%%L -x' % IDMGR, "a://b"),
                         (exe, ["--url=a://b", "-x"]))
        self.assertEqual(self.cli._link_command(self.prefix, '%s "%%1"' % IDMGR, "a://b"), (exe, ["a://b"]))
        self.assertIsNone(self.cli._link_command(self.prefix, r'"C:\gone\x.exe" "%1"', "a://b"))


if __name__ == "__main__":
    unittest.main()
