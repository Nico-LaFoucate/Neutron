#!/usr/bin/env python3
"""`neutron report` replaces the sign-in secrets it says it replaces (2026-12-23).

The text tells people sign-in tokens are replaced before they post it on GitHub, but only an https:// query, a Bearer
token, a whole JWT and double-quoted JSON were. A program's own callback link (cavalry://auth/callback?code=...), JSON
logged inside a string, single quotes, `Authorization: Basic`, cookies and a token cut at the end of a long log line
came out unchanged. A launch from a browser link also wrote the whole link, with its one-time code, to the journal.

Run:  python3 tests/test_report_redaction.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import contextlib
import io
import os
import time
import unittest
from unittest import mock

import test_report_and_menu_quoting as tr
import test_launch_console as tl

IDENT = (["/home/jdoe"], "jdoe", ["Jane Doe"], "janes-laptop")
JWT = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJTRUNSRVQifQ." + "SECRETsig" * 60


class Redact(tr.FakeHome):
    def test_no_form_of_a_secret_comes_through(self):
        for raw in (
                "open cavalry://auth/callback?code=SECRET&state=xyz",
                "adobe+ppro://oauth?code=SECRET",
                "adobe+ppro://?code=SECRET",
                "https://host/cb#code=SECRET",
                r'"https:\/\/host\/cb?code=SECRET"',
                "https://host/cb?t=" + JWT + "&code=SECRET",
                "GET /cb?code=SECRET&state=SECRET HTTP/1.1",
                "https://host/cb#access_token=SECRET&x=1",
                "https://host/cb?a=1#SECRET",
                r'"{\"access_token\":\"SECRET\",\"expires_in\":\"1\"}"',
                r'"{\\\"refresh_token\\\":\\\"SECRET\\\"}"',
                "{ 'access_token': 'SECRET' }",
                '{"accessToken": "SECRET"}',
                '{"token":"SECRET"}',
                r'{"access_token":"abc\/SECRET"}',
                "token=SECRET",
                "X-Csrf-Token: SECRET",
                "clientSecret=SECRET",
                '"password": "two SECRET words"',
                "Authorization: Basic SECRET==",
                "authorization: Digest username=\"x\", response=\"SECRET\"",
                '"Authorization":"Basic SECRET=="',
                "Proxy-Authorization: Negotiate SECRET",
                "Cookie: name=SECRET; other=SECRET",
                "Set-Cookie: ims_sid=SECRET; Path=/; Secure",
                "'set-cookie': [ 'a=SECRET; Path=/', 'b=SECRET' ]",
                '"code":"4f0cSECRETa1b2c3d4e5f6"',
                "auth_code=4f0cSECRETa1b2c3d4e5f6",
                "Bearer SECRET.abc",
                "access_token => 'SECRET'",
                JWT, "got " + JWT[:60] + " and", "x " + JWT[:30]):
            out = self.cli.redact(raw, IDENT)
            self.assertNotIn("SECRET", out, raw)
            self.assertNotIn("eyJzdWIi", out, raw)
            self.assertEqual(self.cli.redact(out, IDENT), out, "a second pass changes nothing")

    def test_links_with_a_password_and_more_keys(self):
        for raw in ("https://user:SECRET@host/path", "proxy http://SECRET@github.com/x", r'"https:\/\/user:SECRET@host\/x"',
                    "https://user:SECRET@host:8080/a?b=1", "secret=SECRET", '"secret_key": "SECRET"', "private_key=SECRET",
                    "session=SECRET123", "sid: SECRET_abc", "auth=SECRET.abc", "otp=SECRET", "OTP: SECRET",
                    "-----BEGIN RSA PRIVATE KEY-----\nSECRET\nSECRET\n-----END RSA PRIVATE KEY-----",
                    "-----BEGIN PRIVATE KEY-----\nSECRET"):
            out = self.cli.redact(raw, IDENT)
            self.assertNotIn("SECRET", out, raw)
            self.assertEqual(self.cli.redact(out, IDENT), out, "a second pass changes nothing")
        self.assertEqual(self.cli.redact("otp=123456", IDENT), "otp=<redacted>")

    def test_user_name_on_its_own_and_other_folders(self):
        for raw, want in (("logged in as jdoe", "logged in as <user>"), ("uid=1000(jdoe)", "uid=1000(<user>)"),
                          ("/home/jdoe/file", "~/file"), ("/home/jdoe", "~"), ("HOME=/home/jdoe.", "HOME=~."),
                          ("/home/jdoe2/file", "/home/<user>2/file"), ("/home/jdoe-old/x", "/home/<user>-old/x"),
                          ("jdoefoo stays", "jdoefoo stays")):
            self.assertEqual(self.cli.redact(raw, IDENT), want)
        line = "wine: the wine prefix of C:\\\\users\\\\wine\\\\x"
        self.assertEqual(self.cli.redact(line, (["/home/wine"], "wine", [], "pc")),
                         "wine: the wine prefix of C:\\\\users\\\\<user>\\\\x")

    def test_what_a_bug_report_needs_stays(self):
        for line in ("Session: wayland (KDE)", "XDG_SESSION_TYPE=wayland", "session: 1", "neutron-session: 0x000a01b2 restored", "auth: Negotiate", "sid = 7",
                     "author: someone.else1", "secretary=busy", "session=interactive",
                     "process exited with exit code: 1", "error code=0xc0000005 status code = 404",
                     '"code":"ERR_CONNECTION_REFUSED"', '"code": "ENOENT", "path": "x"', "Exception code: c0000005",
                     '"code":"ERR_HTTP2_PROTOCOL_ERROR"', "code=STATUS_STACK_BUFFER_OVERRUN_0XC0000409",
                     "mscorlib, Version=4.0.0.0, Culture=neutral, PublicKeyToken=b77a5c561934e089",
                     "loading https://example.org/a/b.js", "err:ole:x CLSID {00021401-0000-0000-c000-000000000046}",
                     "fixme:ntdll:NtQuerySystemInformation info_class 5", "runtime 11.10-256 (stamp 1700000256)"):
            self.assertEqual(self.cli.redact(line, IDENT), line)

    def test_links_keep_the_part_that_says_where_they_go(self):
        self.assertEqual(self.cli.redact("open cavalry://auth/callback?code=SECRET now", IDENT),
                         "open cavalry://auth/callback?<query removed> now")

    def test_other_values_on_the_line_stay(self):
        self.assertEqual(self.cli.redact(r'{\"access_token\":\"SECRET\",\"expires_in\":\"86399\"}', IDENT),
                         r'{\"access_token\":\"<redacted>\",\"expires_in\":\"86399\"}')

    def test_long_words_do_not_hang_it(self):
        t = time.monotonic()
        for word in ("a" * 2000, "a." * 1000, "ab-" * 700, "\\" * 2000, "token" * 400, '"' * 2000):
            self.cli.redact(word, IDENT)
        self.assertLess(time.monotonic() - t, 5)


class ReportLog(tr.FakeHome):
    run_report = tr.Report.run_report

    def test_a_secret_across_the_line_cut_is_replaced_first(self):
        prefix = self.fake_prefix("Pfx")
        os.makedirs(self.cli.NEUTRON_LOGS_DIR)
        with open(os.path.join(self.cli.NEUTRON_LOGS_DIR, "photoshop-pfx-20261109-120000.log"), "w") as f:
            f.write("x " * 235 + JWT + "\n" + "y " * 240 + "see " + self.home + "/Documents/job\n" + "z" * 900 + "\n")
        rc, text = self.run_report("--prefix", prefix, "--app", "photoshop")
        self.assertEqual(rc, 0)
        self.assertNotIn("eyJ", text)
        self.assertNotIn(self.home[:12], text.partition("== Log")[2])
        self.assertIn("z" * 500 + " …", text)                         # a long line is still cut
        self.assertNotIn("z" * 501, text)


class LaunchLine(unittest.TestCase):
    setUp, run_launch = tl.LaunchConsole.setUp, tl.LaunchConsole.run_launch

    def said(self, *what):
        said = []
        real = mock.patch.object

        def patch(target, name, *a, **k):          # run_launch silences log(); keep what it is given
            return real(target, name, side_effect=said.append) if name == "log" else real(target, name, *a, **k)
        with mock.patch.object(tl.mock.patch, "object", patch):
            self.run_launch("launch", "wine-tool", "--prefix", self.prefix, "--console", *what)
        return "\n".join(said)

    def test_a_link_is_named_by_its_scheme_only(self):
        said = self.said("cavalry://auth/callback?code=SECRET&state=1")
        self.assertIn("launching: Tool", said)
        self.assertIn("cavalry: link", said)
        self.assertNotIn("SECRET", said)

    def test_a_file_is_still_named(self):
        self.assertIn(r"C:\work\a.prproj", self.said("--project", r"C:\work\a.prproj"))


if __name__ == "__main__":
    unittest.main()
