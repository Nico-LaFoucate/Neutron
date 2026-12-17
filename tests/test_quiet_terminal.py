#!/usr/bin/env python3
"""A terminal launch shows only the app's errors; the log file keeps everything (GitHub Neutron#78, 2026-12-17).

The reporter: "it just started spamming nonsense about Wayland and main window didn't open for a long time". A
terminal launch handed Wine the terminal: every diagnostic line of the session (in their log 289 of 335 were our own
neutron-* gate and placement lines) scrolled through the shell after the prompt came back, and no file was kept. Now
Wine writes the session log as for a menu launch, and a detached follower copies only the lines that matter
(terminal_line_matters) to the terminal: crashes, DLLs that do not load, graphics and display connection failures.
--verbose / NEUTRON_LOG_TERMINAL=all shows everything, NEUTRON_LOG_TERMINAL=off nothing, --no-log keeps the old way.
Collider (--json), menu entries (no tty) and --console are unchanged.

Run:  python3 -m unittest test_quiet_terminal   (from tests/)
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import warnings
from unittest import mock

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
_spec = importlib.util.spec_from_loader("neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
N = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(N)

# The kinds of line in the #78 reporter's log (their paths replaced), and in the owner's own session logs.
HIDDEN = [
    b"0000:err:server:neutron_fd_high neutron-fdhigh: gate NEUTRON_FD_HIGH resolved to 1 (floor 1024)",
    b"0128:err:seh:dispatch_exception neutron-cxx: gate NEUTRON_CXX_THROW_COUNT resolved to 1",   # ours, on seh
    b"07dc:err:waylanddrv:neutron_gate neutron-gateresolved: NEUTRON_DRAG_OUT = 1 (default)",
    b"07dc:err:waylanddrv:wayland_init_process_name neutron-appid: using launcher-supplied Wayland app_id \"x\"",
    b"07dc:err:waylanddrv:wayland_configure neutron-cfg: hwnd=0x2005a serial=12 size=1280x720",
    b"07dc:err:waylanddrv:neutron_restack_apply NT-EV restack toplevel=0x2005a t=39187243 zlist=2 applied=1",
    b"07dc:err:waylanddrv:wayland_client_surface_update NEUTRON-UPD hwnd=0x40146 toplevel=0x40146 visible=0",
    b"07dc:err:waylanddrv:wayland_process_init Wayland compositor doesn't support xdg_toplevel_icon_manager_v1 "
    b"(window icons will not be supported)",
    b"021c:err:ole:com_get_class_object apartment not initialised",
    b"0124:err:trackbar:TRACKBAR_WindowProc unknown msg 2001, wp 0, lp 0",
    b"0124:fixme:wineusb:query_id Unhandled ID query type 5.",
    b"0124:err:ntdll:NtQueryInformationToken Unhandled token information class TokenSecurityAttributes",
    b"0d44:err:vkd3d-proton:dxgi_vk_swap_chain_present_iteration: vkd3d-presentlog: QUEUEPRESENT user_hwnd=0x1",
    b"12.345:0020:0024:err:vkd3d-proton:dxgi_vk_swap_chain_init: NEUTRON-SC-CREATE created=1 destroyed=0 live=1",
    b"warn:  CreateDXGIFactory2: Ignoring flags",
    b"info:  Found device: Intel(R) UHD Graphics 630 (Intel open-source Mesa driver 26.3.1)",
    b"info:    Skipping: Device filter",
    b"info:  OpenVR: Failed to locate module",
    b"err:   readMonitorEdidFromKey: Failed to get EDID reg key size",
    b"err:   DXGI: Failed to parse display metadata + colorimetry info, using blank.",
    b"err:   DxgiFactory::CreateSwapChainForComposition: Not implemented",
    b"err:   dcomp-hook PresentBase m_window=0x1 is_d3d11=1",
    b"warn:  neutron-gdi-stats: presents=1 totalBlitMs=1",
    b"Failed to create DXGI factory.",
    b"",
]
SHOWN = [
    b"wine: Unhandled page fault on read access to 0000000000000000 at address 00006FFFFBD2C8F0 (thread 0124), "
    b"starting debugger...",
    b"wine: Unhandled exception 0xe06d7363 in thread 1a8 at address 00006FFFFF8A0E1C (thread 01a8), starting debugger...",
    b"wine: Call from 00006FFFFF8A0E1C to unimplemented function KERNEL32.dll.ReadDirectoryChangesExW, aborting",
    b"0124:err:seh:NtRaiseException Unhandled exception code c0000005 flags 0 addr 0x6ffffbd2c8f0",
    b"0124:err:module:import_dll Library Qt5Core.dll (which is needed by L\"C:\\\\x\\\\plugin.dll\") not found",
    b"warn:  DXVK: No adapters found. Please check your device filter settings",
    b"err:   Failed to initialize DXVK.",
    b"err:   DxvkDevice: VK_ERROR_DEVICE_LOST",
    b"wl_display#1: error 1: invalid arguments for wp_viewport#40.set_source",
    b"xdg_wm_base@3: error 4: wrong configure serial",
    b"Error 71 (Protocol error) dispatching to Wayland display.",
    b"X Error of failed request:  BadWindow (invalid Window parameter)",
    b"Segmentation fault (core dumped)",
    b"terminate called after throwing an instance of 'std::runtime_error'",
    b"[1217/020846.123:FATAL:gpu_init.cc(201)] Check failed.",
]


class LineFilter(unittest.TestCase):
    def test_diagnostics_and_routine_noise_stay_in_the_log(self):
        for line in HIDDEN:
            self.assertFalse(N.terminal_line_matters(line), line)

    def test_crashes_missing_dlls_graphics_and_display_failures_reach_the_terminal(self):
        for line in SHOWN:
            self.assertTrue(N.terminal_line_matters(line), line)

    def test_the_same_message_from_another_thread_or_address_is_one_key(self):
        a = b"0124:err:module:import_dll Library Qt5Core.dll (which is needed by L\"x\") not found"
        b = b"01a8:err:module:import_dll Library Qt5Core.dll (which is needed by L\"x\") not found"
        self.assertEqual(N._terminal_line_key(a), N._terminal_line_key(b))
        c = SHOWN[0].replace(b"0124", b"0200").replace(b"6FFFFBD2C8F0", b"6FFFFAAAAAAA")
        self.assertEqual(N._terminal_line_key(SHOWN[0]), N._terminal_line_key(c))
        self.assertNotEqual(N._terminal_line_key(a), N._terminal_line_key(SHOWN[0]))

    def test_mode(self):
        p = N.build_parser()
        self.assertEqual(N.terminal_log_mode(p.parse_args(["launch", "premiere"]), {}), "errors")
        self.assertEqual(N.terminal_log_mode(p.parse_args(["launch", "premiere", "--verbose"]), {}), "all")
        self.assertEqual(N.terminal_log_mode(p.parse_args(["launch", "premiere"]), {"NEUTRON_LOG_TERMINAL": "all"}), "all")
        self.assertEqual(N.terminal_log_mode(p.parse_args(["launch", "premiere"]), {"NEUTRON_LOG_TERMINAL": "OFF"}), "off")
        self.assertEqual(N.terminal_log_mode(p.parse_args(["launch", "premiere"]), {"NEUTRON_LOG_TERMINAL": "x"}), "errors")
        for argv in (["programs", "launch", "x", "--verbose"], ["prefix", "winecfg", "/p", "--verbose"]):
            self.assertTrue(p.parse_args(argv).verbose)


def body(lines):
    return b"".join(line + b"\n" for line in lines)


class Follow(unittest.TestCase):
    """follow_log_to_terminal on a file another thread writes, with a fake list of writers."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neutron-follow-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, "app.log")
        self.header = b"=== neutron runtime test\n=== everything below this line is the application's own output\n\n"
        with open(self.path, "wb") as f:
            f.write(self.header)
        self.r, self.w = os.pipe()
        self.addCleanup(lambda: [self._close(fd) for fd in (self.r, self.w)])

    @staticmethod
    def _close(fd):
        try:
            os.close(fd)
        except OSError:
            pass

    def run_follow(self, chunks, mode="errors", **kw):
        """Write `chunks` to the log in another thread (a pause between them, a line split across two), then say no
        process writes it any more. Returns (what the terminal got, the number of lines follow reported)."""
        done = threading.Event()

        def writer():
            with open(self.path, "ab", buffering=0) as f:
                for c in chunks:
                    f.write(c)
                    time.sleep(0.05)
            done.set()
        threading.Thread(target=writer, daemon=True).start()
        with mock.patch.object(N, "TERMINAL_FOLLOW_POLL", 0.01), mock.patch.object(N, "TERMINAL_FOLLOW_IDLE", 0.05):
            n = N.follow_log_to_terminal(self.path, len(self.header), self.w, mode, pids=(1,),
                                         writers=lambda pids: set() if done.is_set() else {1}, **kw)
        os.close(self.w)
        with os.fdopen(self.r, "rb") as f:
            out = f.read()
        self.r = self.w = -1
        return out, n

    def test_only_what_matters_each_once_and_the_file_untouched(self):
        stream = body(HIDDEN[:-1] + SHOWN[:3] + HIDDEN[:-1] + [SHOWN[0].replace(b"0124", b"0200")] + SHOWN[3:])
        split = len(stream) // 2
        out, n = self.run_follow([stream[:split], stream[split:]])
        self.assertEqual(out, body(SHOWN))
        self.assertEqual(n, len(SHOWN))
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), self.header + stream)        # the log has every byte, in order

    def test_verbose_shows_everything(self):
        stream = body(HIDDEN + SHOWN + SHOWN)
        out, _ = self.run_follow([stream], mode="all")
        self.assertEqual(out, stream)

    def test_a_last_line_without_newline_is_shown_at_the_end(self):
        out, _ = self.run_follow([body(HIDDEN[:3]) + SHOWN[1]])
        self.assertEqual(out, SHOWN[1] + b"\n")

    def test_a_flood_of_distinct_errors_stops_at_the_cap(self):
        lines = [b"wine: Unhandled exception in module %s.dll" % bytes([103 + i % 20, 103 + i // 20]) for i in range(60)]
        out, n = self.run_follow([body(lines)], max_lines=10)
        shown = out.splitlines()
        self.assertEqual(shown[:10], lines[:10])
        self.assertEqual(len(shown), 11)
        self.assertIn(b"more errors follow in the log", shown[10])
        self.assertEqual(n, 10)

    def test_a_closed_terminal_ends_it_quietly(self):
        os.close(self.r)
        self.r = -1
        with mock.patch.object(N, "TERMINAL_FOLLOW_POLL", 0.01), mock.patch.object(N, "TERMINAL_FOLLOW_IDLE", 0.05):
            with open(self.path, "ab") as f:
                f.write(body(SHOWN))
            t0 = time.monotonic()
            N.follow_log_to_terminal(self.path, len(self.header), self.w, pids=(1,), writers=lambda p: {1})
        self.assertLess(time.monotonic() - t0, 2)                   # returned (EPIPE); never waited for the writer

    def test_writers_are_processes_holding_it_for_writing_not_readers(self):
        w = subprocess.Popen(["sh", "-c", "exec sleep 30"], stdout=open(self.path, "ab"))
        r = subprocess.Popen(["sh", "-c", "exec sleep 30"], stdin=open(self.path, "rb"))
        h = subprocess.Popen(["sh", "-c", 'exec 5>>"$0"; exec sleep 30', self.path])     # a handle, not stdout
        self.addCleanup(lambda: (h.kill(), h.wait()))
        try:
            time.sleep(0.2)
            self.assertEqual(N._log_writers(self.path, [w.pid, r.pid, h.pid]), {w.pid, h.pid})
            self.assertIn(w.pid, N._log_writers(self.path))
            self.assertNotIn(r.pid, N._log_writers(self.path))
        finally:
            for p in (w, r):
                p.kill()
                p.wait()
        self.assertEqual(N._log_writers(self.path, [w.pid]), set())


class Out(io.BytesIO):
    """stdout's binary buffer, kept readable after the code under test flushes it."""


class TerminalLaunch(unittest.TestCase):
    """cmd_launch end to end with a fake wine that prints the #78 mix and stays up a moment: what the log file gets and
    what the terminal gets, by launch surface."""

    def setUp(self):
        warnings.simplefilter("ignore", ResourceWarning)           # the fake wine is detached, as a real launch's
        self.tmp = tempfile.mkdtemp(prefix="neutron-quiet-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.prefix = os.path.join(self.tmp, "pfx")
        os.makedirs(os.path.join(self.prefix, "drive_c", "users"))
        self.exe = os.path.join(self.prefix, "drive_c", "tool.exe")
        open(self.exe, "wb").close()
        self.stream = body(HIDDEN[:-1] + SHOWN[:2] + HIDDEN[:-1] + SHOWN[2:]) + b"\xff\xfe not utf-8\n"
        with open(os.path.join(self.tmp, "stream.bin"), "wb") as f:
            f.write(self.stream)
        self.wine = os.path.join(self.tmp, "wine")
        with open(self.wine, "w") as f:      # half to stdout, half to stderr, as Wine and the app do; then stays up
            f.write("#!/bin/sh\nhead -c %d '%s'\ntail -c +%d '%s' >&2\nsleep 1.2\n"
                    % (len(self.stream) // 2, os.path.join(self.tmp, "stream.bin"),
                       len(self.stream) // 2 + 1, os.path.join(self.tmp, "stream.bin")))
        os.chmod(self.wine, 0o755)
        self.logs = os.path.join(self.tmp, "logs")

    def run_launch(self, *argv, tty=True, env=None):
        quiet = [n for n in ("stamp_mismatch", "apply_session_display", "ensure_dxvk_gpl", "_ensure_programs_dxvk_conf",
                             "_display_fix_before_launch", "post_update_before_launch",
                             "ensure_indesign_menu_win10", "ensure_photoshop_caption", "ensure_lightroom_system_dpi",
                             "ensure_upi_system_db", "write_appenv_conf", "_start_program_scheme_watch")]
        r, w = os.pipe()
        threads, follows, said = [], [], []

        def follow(path, offset, mode, pid):          # the detached child, as a thread writing to the fake terminal
            follows.append((path, offset, mode, pid))
            t = threading.Thread(target=N.follow_log_to_terminal, args=(path, offset, w, mode), kwargs={"pids": (pid,)})
            t.start()
            threads.append(t)
        out = Out()
        stdout = io.TextIOWrapper(out, write_through=True)
        with contextlib.ExitStack() as st:
            for n in quiet:
                st.enter_context(mock.patch.object(N, n, return_value=None))
            for n in ("uxp_migrate_to_user_folder", "ensure_photoshop_wintab"):
                st.enter_context(mock.patch.object(N, n, return_value=[]))
            st.enter_context(mock.patch.object(N, "resolve_wine", return_value=(self.wine, True)))
            st.enter_context(mock.patch.object(N, "session_display", return_value="wayland"))
            st.enter_context(mock.patch.object(N, "apply_launch_dpi", return_value=(1.0, "test", 96)))
            st.enter_context(mock.patch.object(N, "gst_registry_refresh", return_value={"status": "off"}))
            st.enter_context(mock.patch.object(N, "NEUTRON_LOGS_DIR", self.logs))
            st.enter_context(mock.patch.object(N, "log", side_effect=said.append))
            st.enter_context(mock.patch.object(N, "_start_terminal_follow", side_effect=follow))
            st.enter_context(mock.patch.object(N.sys.stderr, "isatty", return_value=tty))
            st.enter_context(mock.patch.dict(os.environ, env or {}))
            st.enter_context(mock.patch("sys.stdout", stdout))
            args = N.build_parser().parse_args(list(argv))
            args.program_profile = {**N._program_profile(self.prefix), "name": "Tool", "exe": self.exe, "args": [],
                                    "cwd": None, "tool": True}
            try:
                rc = args.func(args)
            except SystemExit as e:
                rc = e.code
        for t in threads:
            t.join(15)
        os.close(w)
        with os.fdopen(r, "rb") as f:
            terminal = f.read()
        logs = [os.path.join(self.logs, n) for n in os.listdir(self.logs) if n.endswith(".log")] \
            if os.path.isdir(self.logs) else []
        return rc, terminal, logs, follows, said

    def log_body(self, path):
        with open(path, "rb") as f:
            data = f.read()
        marker = b"=== everything below this line is the application's own output\n\n"
        self.assertIn(marker, data)
        return data.split(marker, 1)[1]

    def test_terminal_gets_the_errors_the_file_gets_every_byte(self):
        rc, terminal, logs, follows, said = self.run_launch("launch", "wine-tool", "--prefix", self.prefix)
        self.assertEqual(rc, 0)
        self.assertEqual(len(logs), 1)
        self.assertEqual(self.log_body(logs[0]), self.stream)       # byte-identical to the unfiltered stream
        self.assertEqual(terminal, body(SHOWN))                     # each crash/failure line, nothing else
        self.assertEqual(follows[0][2], "errors")
        self.assertTrue(any(m.startswith("full log: %s" % logs[0]) and "--verbose" in m for m in said), said)

    def test_verbose_shows_the_whole_stream_and_still_keeps_the_file(self):
        rc, terminal, logs, _, _ = self.run_launch("launch", "wine-tool", "--prefix", self.prefix, "--verbose")
        self.assertEqual(rc, 0)
        self.assertEqual(terminal, self.stream)
        self.assertEqual(self.log_body(logs[0]), self.stream)

    def test_env_all_and_off(self):
        _, terminal, logs, _, _ = self.run_launch("launch", "wine-tool", "--prefix", self.prefix,
                                                   env={"NEUTRON_LOG_TERMINAL": "all"})
        self.assertEqual(terminal, self.stream)
        _, terminal, logs2, follows, said = self.run_launch("launch", "wine-tool", "--prefix", self.prefix,
                                                            env={"NEUTRON_LOG_TERMINAL": "off"})
        self.assertEqual((terminal, follows), (b"", []))
        self.assertTrue(any("NEUTRON_LOG_TERMINAL=off" in m for m in said))

    def test_no_log_keeps_the_old_terminal_launch(self):
        rc, _, logs, follows, _ = self.run_launch("launch", "wine-tool", "--prefix", self.prefix, "--no-log")
        self.assertEqual((rc, logs, follows), (0, [], []))         # Wine has the terminal itself, no file, no follower

    def test_no_tty_and_json_are_unchanged(self):
        for argv, tty in ((["launch", "wine-tool", "--prefix", self.prefix], False),
                          (["--json", "launch", "wine-tool", "--prefix", self.prefix], True)):
            rc, terminal, logs, follows, _ = self.run_launch(*argv, tty=tty)
            self.assertEqual((rc, terminal, follows), (0, b"", []))
            self.assertEqual(self.log_body(logs[-1]), self.stream)
            shutil.rmtree(self.logs)


if __name__ == "__main__":
    unittest.main()
