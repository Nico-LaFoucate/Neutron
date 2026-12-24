#!/usr/bin/env python3
"""A URL scheme a program registers while it runs reaches its menu entry (2026-11-06, Mister Horse Product Manager 3.7.7);
and every program gets DirectComposition swap chains (the same day, same program).

Product Manager's installer registers no scheme. The program writes HKCU\\Software\\Classes\\misterhorsepm the moment
"Log in with browser" is clicked, then opens misterhorse.com's sign-in, which ends on misterhorsepm://oauth2redirect?...
Windows' browser finds the handler in the live registry. The desktop asks the program's menu entry, which only
`programs install` and `prefix provision` wrote, so the link had no handler and the sign-in could not come back (lab,
PgH-b: no handler after the click, the handler after a second provision). While a program `launch` started runs, a
detached watch now re-makes the program entries when the registry on disk gives a program schemes its entry does not
list, and once more after the program exits. The lab run (PgH2-*, 11.10-183m) proved it in the running program.

Product Manager (JUCE 8) draws only through a composition swap chain. The programs' DXVK config gave those to WebView2
alone, because DXVK's never completed a frame (external/patches/dxvk 0007 fixes that); it now gives them to every
program, as Windows does, CEF excepted as in the Adobe confs. NEUTRON_PROGRAMS_COMPOSITION=0: WebView2's alone again.

Run (from tests/):  python3 test_program_scheme_watch.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import configparser
import json
import os
import time
from unittest import mock
import unittest

import test_programs as tp

PM = r"C:\Program Files\Mister Horse Product Manager\ProductManager.exe"

# What Product Manager 3.7.7 writes at the "Log in with browser" click (lab, PgH-a/user.reg): the command is unquoted.
PM_SCHEME_REG = r'''
[Software\\Classes\\misterhorsepm] 1793980324
#time=1dd6e06c52fa06c
@="URL:Mister Horse Product Manager"
"URL Protocol"=hex(1):

[Software\\Classes\\misterhorsepm\\shell\\open\\command] 1793980324
#time=1dd6e06c52fa2c4
@="C:\\Program Files\\Mister Horse Product Manager\\ProductManager.exe \"%1\""
'''

USER_REG = "WINE REGISTRY Version 2\n;; All keys relative to \\\\User\\\\S-1-5-21-0-0-0-1000\n\n#arch=win64\n"


class ProgramSchemeWatch(unittest.TestCase):
    setUp, file, shortcut, fl_studio, install, entry, launch_program = (
        tp.Programs.setUp, tp.Programs.file, tp.Programs.shortcut, tp.Programs.fl_studio, tp.Programs.install,
        tp.Programs.entry, tp.Programs.launch_program)

    def product_manager(self):
        """What the MSI leaves (lab, 11-06): the exe, a per-user Start-menu shortcut, no URL scheme."""
        self.file(PM[3:])
        self.shortcut(os.path.join(self.dc, "users", "artist", "AppData", "Roaming", "Microsoft", "Windows",
                                   "Start Menu", "Programs", "Mister Horse"), "Mister Horse Product Manager", PM)
        self.write_user_reg(USER_REG)

    def write_user_reg(self, text):
        p = os.path.join(self.prefix, "user.reg")
        with open(p, "w") as f:
            f.write(text)
        st = os.stat(p)                                  # a new mtime even within one clock tick
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000 * (1 + getattr(self, "_writes", 0))))
        self._writes = getattr(self, "_writes", 0) + 1

    def click_log_in(self):
        """The program registers its scheme (the registry on disk after wineserver's next save)."""
        self.write_user_reg(USER_REG + PM_SCHEME_REG)

    def default(self, mime):
        cp = configparser.RawConfigParser()
        cp.optionxform = str
        cp.read(os.path.join(self.cli.CONFIG_HOME, "mimeapps.list"))
        return cp.get("Default Applications", mime, fallback=None)

    def watch(self, alive_polls, on_poll=None, pids=None, after_exit=45):
        """watch_program_schemes for Product Manager (pid 4242): it runs for `alive_polls` polls; on_poll(n) runs at
        poll n (1-based); pids: what _program_pids answers once 4242 is gone. Returns how many polls it took."""
        polls = []
        clock = [1000.0]

        def sleep(_s):
            polls.append(1)
            clock[0] += 2.0
            if on_poll:
                on_poll(len(polls))
            if len(polls) > 200:
                raise AssertionError("the watch never ended")

        def start_time(pid):
            if pid == 4242:
                return "77" if len(polls) < alive_polls else None
            return "88" if pids and pid in pids.values() and len(polls) < 2 * alive_polls else None
        with mock.patch.object(self.cli.time, "sleep", side_effect=sleep), \
             mock.patch.object(self.cli.time, "monotonic", side_effect=lambda: clock[0]), \
             mock.patch.object(self.cli, "_proc_start_time", side_effect=start_time), \
             mock.patch.object(self.cli, "_program_pids", side_effect=lambda prefix: dict(pids or {})), \
             mock.patch.object(self.cli, "refresh_desktop_caches", return_value={}):
            self.cli.watch_program_schemes(self.prefix, "mister-horse-product-manager", 4242, poll=2.0,
                                           after_exit=after_exit)
        return len(polls)

    # --- the scheme ---------------------------------------------------------------------------------------------

    def test_install_gives_product_manager_no_scheme(self):
        rc, out = self.install(writes=self.product_manager)
        self.assertEqual(rc, self.cli.EX_OK)
        self.assertNotIn("MimeType=", self.entry("mister-horse-product-manager"))

    def test_a_scheme_registered_while_the_program_runs_reaches_its_entry(self):
        self.install(writes=self.product_manager)
        before = self.entry("mister-horse-product-manager")
        polls = self.watch(alive_polls=6, on_poll=lambda n: n == 3 and self.click_log_in())
        body = self.entry("mister-horse-product-manager")
        self.assertIn("MimeType=x-scheme-handler/misterhorsepm;\n", body)
        exec_line = next(l for l in body.splitlines() if l.startswith("Exec="))
        toks = self.cli.desktop_exec_args(exec_line[5:])
        self.assertEqual(toks[-1], "%u")
        # the runtime stays the one the entry pinned
        self.assertIn("NEUTRON_WINE_VERSION=11.10-172", toks)
        self.assertEqual(before.replace("--prefix %s\n" % self.prefix, ""), body.replace(
            "--prefix %s %%u\n" % self.prefix, "").replace("MimeType=x-scheme-handler/misterhorsepm;\n", ""))
        self.assertEqual(self.default("x-scheme-handler/misterhorsepm"),
                         "neutron-program-mister-horse-product-manager-adobe2026.desktop")
        self.assertGreater(polls, 6)                      # it kept watching while the program ran

    def test_the_registry_is_read_again_after_the_program_exits(self):
        """The program exits before wineserver's next save: the watch waits for that save."""
        self.install(writes=self.product_manager)
        polls = self.watch(alive_polls=2, on_poll=lambda n: n == 9 and self.click_log_in())
        self.assertIn("MimeType=x-scheme-handler/misterhorsepm;\n", self.entry("mister-horse-product-manager"))
        self.assertEqual(polls, 9)                        # and ends with that save

    def test_the_watch_ends_after_the_program_when_nothing_changes(self):
        self.install(writes=self.product_manager)
        polls = self.watch(alive_polls=3, after_exit=10)
        self.assertLessEqual(polls, 3 + 7)
        self.assertNotIn("MimeType=", self.entry("mister-horse-product-manager"))

    def test_the_watch_follows_the_copy_a_launcher_handed_over_to(self):
        self.install(writes=self.product_manager)
        polls = self.watch(alive_polls=2, pids={"mister-horse-product-manager": 5151},
                           on_poll=lambda n: n == 3 and self.click_log_in())
        self.assertIn("MimeType=x-scheme-handler/misterhorsepm;\n", self.entry("mister-horse-product-manager"))
        self.assertGreaterEqual(polls, 4)

    def test_an_unchanged_registry_is_not_read_and_entries_are_not_rewritten(self):
        self.install(writes=self.product_manager)
        with mock.patch.object(self.cli, "_reg_classes", wraps=self.cli._reg_classes) as reads, \
             mock.patch.object(self.cli, "register_program_desktop_entries") as remake:
            self.watch(alive_polls=8, after_exit=4)
        self.assertEqual(reads.call_count, 2)             # at the start and once after the exit, never per poll
        remake.assert_not_called()

    def test_a_scheme_already_on_the_entry_changes_nothing(self):
        self.install(writes=lambda: (self.product_manager(), self.click_log_in()))
        self.assertIn("MimeType=x-scheme-handler/misterhorsepm;\n", self.entry("mister-horse-product-manager"))
        self.assertEqual(self.cli.refresh_program_schemes(self.prefix, "mister-horse-product-manager"), [])

    def test_a_launch_starts_the_watch_for_its_program(self):
        self.install()
        rc, _, _ = self.launch_program()
        self.assertEqual(rc, self.cli.EX_OK)
        self.scheme_watch.assert_called_once_with(self.prefix, "fl-studio-2026", 4242)
        with mock.patch.dict(os.environ, {"NEUTRON_PROGRAM_SCHEME_WATCH": "0"}):
            rc, _, _ = self.launch_program()
        self.assertEqual(rc, self.cli.EX_OK)
        self.scheme_watch.assert_not_called()

    def test_the_watch_holds_nothing_the_launch_had_open(self):
        """`programs launch --console` reads the program through a pipe. The watch used to inherit its reading end, so
        after Ctrl+C the pipe filled up with nobody reading and the program hung (N27)."""
        out = os.path.join(self.home, "watch-fds")
        rd, wr = os.pipe()
        self.addCleanup(os.close, wr)

        def watch(*_a):
            fds = {}
            for n in os.listdir("/proc/self/fd"):
                try:
                    fds[int(n)] = os.readlink("/proc/self/fd/" + n)
                except OSError:                              # the listing's own
                    pass
            with open(out + ".part", "w") as f:
                json.dump(fds, f)
            os.rename(out + ".part", out)
        with mock.patch.object(self.cli, "watch_program_schemes", watch):
            self.cli._start_program_scheme_watch(self.prefix, "fl-studio-2026", os.getpid())
        os.close(rd)
        for _ in range(200):
            if os.path.exists(out):
                break
            time.sleep(0.05)
        with open(out) as f:
            fds = {int(k): v for k, v in json.load(f).items()}
        self.assertEqual({fds.pop(i) for i in (0, 1, 2)}, {os.devnull})
        self.assertEqual([v for v in fds.values() if "scheme-watch-" not in v], [], fds)
        self.assertEqual(len(fds), 1, fds)                   # its lock

    def test_no_watch_without_a_live_program(self):
        with mock.patch.object(self.cli.os, "fork") as fork:
            self.cli._start_program_scheme_watch(self.prefix, "fl-studio-2026", 2 ** 22 + 1)
        fork.assert_not_called()

    # --- programs a running program installs (VEGAS Pro from Boris FX Hub, 2026-11-17) ---------------------------

    VEGAS = r"C:\Program Files\VEGAS\VEGAS Pro 23.0\vegas230.exe"

    def install_vegas(self):
        """What VEGAS Pro's installer, started by the Hub, leaves: its exe and a Start-menu shortcut, and the registry
        written (the shortcut alone does not wake the watch; the installer's registry writes do)."""
        self.file(self.VEGAS[3:])
        self.shortcut(os.path.join(self.start, "VEGAS"), "VEGAS Pro 23.0", self.VEGAS)
        self.write_user_reg(USER_REG)

    def test_a_program_installed_while_a_program_runs_gets_a_record_and_a_menu_entry(self):
        self.install(writes=self.product_manager)
        self.watch(alive_polls=6, on_poll=lambda n: n == 3 and self.install_vegas())
        progs = {p["id"]: p for p in self.cli._load_programs(self.prefix)}
        self.assertIn("vegas-pro-23-0", progs)
        self.assertEqual(progs["vegas-pro-23-0"]["exe"], self.VEGAS)
        body = self.entry("vegas-pro-23-0")
        # the runtime is the one the installing program's entry pins
        self.assertIn("NEUTRON_WINE_VERSION=11.10-172", body)
        self.entry("mister-horse-product-manager")        # the installing program keeps its own

    def test_a_program_installed_after_the_program_exited_is_found_by_the_last_look(self):
        """The Hub closed while VEGAS' installer finished: the watch's look after the exit still finds it."""
        self.install(writes=self.product_manager)
        self.watch(alive_polls=2, on_poll=lambda n: n == 5 and self.install_vegas())
        self.assertIn("vegas-pro-23-0", {p["id"] for p in self.cli._load_programs(self.prefix)})

    def test_shortcuts_from_before_the_watch_and_to_adobe_apps_are_not_programs(self):
        """A shortcut that was there before the program started is not its install, and an Adobe app (Mud Hut
        installing one meanwhile) has its own entry, never a program's."""
        self.install(writes=self.product_manager)
        self.file(r"Program Files\Other\other.exe")
        self.shortcut(os.path.join(self.start, "Other"), "Other", r"C:\Program Files\Other\other.exe")
        ps = r"C:\Program Files\Adobe\Adobe Photoshop 2026\Photoshop.exe"

        def mud_hut_installs_photoshop(n):
            if n == 3:
                self.file(ps[3:])
                self.shortcut(self.start, "Adobe Photoshop 2026", ps)
                self.write_user_reg(USER_REG)
        self.watch(alive_polls=6, on_poll=mud_hut_installs_photoshop)
        self.assertEqual([p["id"] for p in self.cli._load_programs(self.prefix)], ["mister-horse-product-manager"])

    def test_a_program_its_installer_left_running_is_watched(self):
        def started(prefix, pid_of=None):
            return {"mister-horse-product-manager": 6161}
        with mock.patch.object(self.cli, "_program_pids", side_effect=started), \
             mock.patch.object(self.cli, "_start_program_scheme_watch") as self.scheme_watch_started:
            self.install(writes=self.product_manager)
        self.scheme_watch_started.assert_called_once_with(self.prefix, "mister-horse-product-manager", 6161)

    # --- composition swap chains --------------------------------------------------------------------------------

    def global_lines(self, conf):
        lines = conf.splitlines()
        return lines[:next((i for i, l in enumerate(lines) if l.startswith("[")), len(lines))]

    def test_every_program_gets_composition_swap_chains(self):
        self.install()
        rc, seen, _ = self.launch_program()
        self.assertEqual(rc, self.cli.EX_OK)
        with open(os.path.join(self.prefix, "neutron-programs-dxvk.conf")) as f:
            conf = f.read()
        self.assertIn("dxgi.enableDummyCompositionSwapchain = True", self.global_lines(conf))
        self.assertIn("[CEPHtmlEngine.exe]\ndxgi.enableDummyCompositionSwapchain = False\n", conf)
        self.assertNotIn("DXVK_CONFIG", seen["env"])

    def test_a_conf_from_11_10_183_gets_the_key_among_its_global_lines(self):
        self.install()
        conf_path = os.path.join(self.prefix, "neutron-programs-dxvk.conf")
        with open(conf_path, "w") as f:                  # what 11.10-183's CLI wrote
            f.write(self.cli.DXVK_GPL_LINE + "\ndxgi.hideNvidiaGpu = False\n\n" + self.cli.PROGRAMS_DXVK_WEBVIEW2)
        for _ in range(2):
            self.launch_program()
        with open(conf_path) as f:
            self.assertEqual(f.read(), self.cli.PROGRAMS_DXVK_CONF_BODY)

    def test_a_users_own_composition_setting_stays(self):
        self.install()
        conf_path = os.path.join(self.prefix, "neutron-programs-dxvk.conf")
        with open(conf_path, "w") as f:
            f.write(self.cli.DXVK_GPL_LINE + "\ndxgi.enableDummyCompositionSwapchain = False\n")
        self.launch_program()
        with open(conf_path) as f:
            conf = f.read()
        self.assertEqual([l for l in self.global_lines(conf) if "Composition" in l],
                         ["dxgi.enableDummyCompositionSwapchain = False"])

    def test_the_kill_switch_gives_them_to_webview2_alone(self):
        self.install()
        with mock.patch.dict(os.environ, {"NEUTRON_PROGRAMS_COMPOSITION": "0"}):
            rc, seen, _ = self.launch_program()
        self.assertEqual(rc, self.cli.EX_OK)
        # DXVK reads DXVK_CONFIG after the file, line by line (';'), a [section] line included.
        self.assertEqual(seen["env"]["DXVK_CONFIG"].split(";"), [
            "dxgi.enableDummyCompositionSwapchain = False", "[msedgewebview2.exe]",
            "dxgi.enableDummyCompositionSwapchain = True"])
        with mock.patch.dict(os.environ, {"NEUTRON_PROGRAMS_COMPOSITION": "0", "DXVK_CONFIG": "dxgi.syncInterval = 1"}):
            rc, seen, _ = self.launch_program()
        self.assertTrue(seen["env"]["DXVK_CONFIG"].startswith("dxgi.syncInterval = 1;dxgi.enableDummy"))


if __name__ == "__main__":
    unittest.main()
