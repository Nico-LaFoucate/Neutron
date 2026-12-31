#!/usr/bin/env python3
"""`launch --console` / `--debug` (2026-12-15, a tester's request of 12-13).

"With the CLI, I expected this to behave like Wine, e. g. wine someapp.exe, to not only run it, but also display log
output." `--console` keeps the launch in the terminal until the program ends and shows everything it prints; nothing is
written to disk unless `--log` is given. `--debug CHANNELS` adds Wine debug channels after the caller's WINEDEBUG.
With --json the output comes as NDJSON events Collider reads (launched, output, result). Ctrl+C stops showing the
output and leaves the program running.

Run:  python3 -m unittest test_launch_console   (from tests/)
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
_spec = importlib.util.spec_from_loader("neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
N = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(N)


class Out(io.BytesIO):
    """stdout's binary buffer, kept readable after the code under test flushes it."""


def spawn(script):
    p = subprocess.Popen(["sh", "-c", script], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         start_new_session=True)
    return p


def kill_group(p):
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except OSError:
        pass
    p.wait()


class WinedebugMerge(unittest.TestCase):
    def test_merge(self):
        self.assertEqual(N.merge_winedebug("", "+tooltips,+listview"), "+tooltips,+listview")
        self.assertEqual(N.merge_winedebug("+seh", "+tooltips"), "+seh,+tooltips")
        self.assertEqual(N.merge_winedebug("+seh,", " +tooltips , ,warn+all"), "+seh,+tooltips,warn+all")
        self.assertEqual(N.merge_winedebug("-all", ""), "-all")

    def test_channel_syntax(self):
        for ok in ("+tooltips,+listview", "warn+all", "trace-all", "+relay,-d3d", "+d3d11"):
            self.assertTrue(N._WINEDEBUG_CHANNELS.match(ok), ok)
        for bad in ("+seh;rm -rf ~", "$(id)", "+a b", ""):
            self.assertFalse(N._WINEDEBUG_CHANNELS.match(bad), bad)


class ConsoleStream(unittest.TestCase):
    def test_terminal_gets_the_bytes_as_they_come_and_the_exit_code(self):
        p = spawn(r"echo one; printf 'two \377\n'; echo three >&2; exit 3")
        out, logf = Out(), Out()
        self.assertEqual(N.console_stream(p, False, out=out, log_fh=logf), ("exited", 3))
        self.assertEqual(out.getvalue(), b"one\ntwo \xff\nthree\n")
        self.assertEqual(logf.getvalue(), out.getvalue())

    def test_json_is_ndjson_output_batches(self):
        p = spawn(r"for i in 1 2 3; do echo line $i; done; printf 'bad \377\n'; exit 0")
        out = Out()
        self.assertEqual(N.console_stream(p, True, out=out), ("exited", 0))
        events = [json.loads(x) for x in out.getvalue().decode().splitlines()]
        self.assertTrue(all(e["event"] == "output" for e in events))
        self.assertEqual([x for e in events for x in e["lines"]],
                         ["line 1", "line 2", "line 3", "bad �"])

    def test_a_helper_holding_the_pipe_does_not_keep_it_waiting(self):
        # wineserver and the services a program starts inherit its output and can hold it open after it ends.
        p = spawn("(sleep 20 &) ; echo done; exit 0")
        self.addCleanup(kill_group, p)
        t = time.monotonic()
        self.assertEqual(N.console_stream(p, False, out=Out()), ("exited", 0))
        self.assertLess(time.monotonic() - t, 3 * N.CONSOLE_DRAIN_SECONDS + 1)

    def test_ctrl_c_stops_showing_and_leaves_the_program_running(self):
        # A shell starts background jobs with SIGINT ignored, and Python then keeps it ignored: give this test the
        # handler a terminal's foreground process has, so it does not depend on how the suite was started.
        self.addCleanup(signal.signal, signal.SIGINT, signal.signal(signal.SIGINT, signal.default_int_handler))
        p = spawn("echo up; sleep 20")
        self.addCleanup(kill_group, p)
        threading.Timer(0.5, os.kill, (os.getpid(), signal.SIGINT)).start()
        out = Out()
        self.assertEqual(N.console_stream(p, False, out=out), ("detached", None))
        self.assertIsNone(p.poll())
        self.assertEqual(out.getvalue(), b"up\n")

    def test_a_launcher_that_hands_over_is_followed(self):
        helper = subprocess.Popen(["sleep", "1.5"])
        self.addCleanup(helper.wait)
        p = spawn("echo launcher; exit 0")
        t = time.monotonic()
        with mock.patch.object(N, "log"):
            self.assertEqual(N.console_stream(p, False, out=Out(), handoff=lambda: helper.pid), ("exited", None))
        self.assertGreater(time.monotonic() - t, 1.0)

    def test_no_handoff_after_a_failure(self):
        asked = []
        p = spawn("exit 2")
        self.assertEqual(N.console_stream(p, False, out=Out(), handoff=lambda: asked.append(1)), ("exited", 2))
        self.assertEqual(asked, [])


class LaunchConsole(unittest.TestCase):
    """cmd_launch end to end with a fake wine: the program's own launch steps replaced, the stream real."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neutron-console-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.prefix = os.path.join(self.tmp, "pfx")
        os.makedirs(os.path.join(self.prefix, "drive_c", "users"))
        self.exe = os.path.join(self.prefix, "drive_c", "tool.exe")
        open(self.exe, "wb").close()
        self.wine = os.path.join(self.tmp, "wine")
        with open(self.wine, "w") as f:
            f.write("#!/bin/sh\necho \"args: $*\"\necho \"WINEDEBUG=$WINEDEBUG\"\nprintf 'err:x \\377\\n' >&2\nexit 7\n")
        os.chmod(self.wine, 0o755)
        self.logs = os.path.join(self.tmp, "logs")

    def run_launch(self, *argv, env=None):
        quiet = [n for n in ("stamp_mismatch", "apply_session_display", "ensure_dxvk_gpl", "_ensure_programs_dxvk_conf",
                             "_display_fix_before_launch", "post_update_before_launch",
                             "ensure_indesign_menu_win10", "ensure_photoshop_caption", "ensure_lightroom_system_dpi",
                             "ensure_upi_system_db", "write_appenv_conf", "_start_program_scheme_watch")]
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
            st.enter_context(mock.patch.object(N, "log"))
            st.enter_context(mock.patch.dict(os.environ, env or {}))
            st.enter_context(mock.patch("sys.stdout", stdout))
            parser = N.build_parser()
            args = N._parse_args(parser, list(argv))   # as main() parses: a file may follow the options
            args.program_profile = {**N._program_profile(self.prefix), "name": "Tool", "exe": self.exe, "args": ["/x"],
                                    "cwd": None, "tool": True}
            try:
                rc = args.func(args)
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue()

    def test_terminal(self):
        rc, out = self.run_launch("launch", "wine-tool", "--prefix", self.prefix, "--console", "--debug", "+tooltips",
                                  env={"WINEDEBUG": "+seh"})
        self.assertEqual(rc, 7)                                        # the program's exit code, as `wine app.exe`
        self.assertIn(b"args: " + self.exe.encode() + b" /x\n", out)
        self.assertIn(b"WINEDEBUG=fixme-all,+seh,+tooltips\n", out)
        self.assertIn(b"err:x \xff\n", out)
        on_disk = os.listdir(self.logs) if os.path.isdir(self.logs) else []
        self.assertEqual([n for n in on_disk if not n.startswith(".last-launch-")], [])   # no log without --log

    def test_json_events_and_log_on_request(self):
        rc, out = self.run_launch("--json", "launch", "wine-tool", "--prefix", self.prefix, "--console", "--log",
                                  "--debug", "+listview")
        self.assertEqual(rc, 0)
        events = [json.loads(x) for x in out.decode().splitlines()]
        self.assertEqual(events[0]["event"], "launched")
        self.assertEqual(events[0]["winedebug"], "fixme-all,+listview")
        self.assertEqual(events[-1]["event"], "result")
        self.assertEqual(events[-1]["exit_code"], 7)
        self.assertTrue(events[-1]["exited"])
        lines = [x for e in events if e["event"] == "output" for x in e["lines"]]
        self.assertIn("err:x �", lines)
        with open(events[-1]["log"], "rb") as f:
            body = f.read()
        self.assertIn(b"=== everything below this line is the application's own output", body)
        self.assertIn(b"err:x \xff\n", body)

    def test_bad_channels_are_refused_before_anything_starts(self):
        rc, out = self.run_launch("--json", "launch", "wine-tool", "--prefix", self.prefix, "--console",
                                  "--debug", "+seh; touch x")
        self.assertEqual(rc, N.EX_FAIL)
        self.assertIn("--debug takes Wine debug channels", json.loads(out)["reason"])

    def test_programs_launch_and_prefix_tools_take_the_flags(self):
        p = N.build_parser()
        for argv in (["programs", "launch", "x", "--console", "--debug", "+seh"],
                     ["prefix", "regedit", "/p", "--console", "--debug", "+seh"]):
            a = p.parse_args(argv)
            self.assertTrue(a.console)
            self.assertEqual(a.debug, "+seh")


if __name__ == "__main__":
    unittest.main()
