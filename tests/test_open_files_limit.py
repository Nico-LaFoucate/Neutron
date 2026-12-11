#!/usr/bin/env python3
"""doctor's open-files check and the launch log's nofile line (GitHub Neutron Discussion #73, 2026-12-11).

Reporter's words: "Crash after a while: 'Too many open files' with ~5600 ntsync descriptors. The login session ceiling
was 16384 (set by /etc/security/limits.d/90-samba.conf)." Under Wine with ntsync every Windows event, mutex and
semaphore is an open file, and wineserver holds one for each of them in every program of the prefix (17,041 at peak in
one 15-minute Premiere session in the lab). Wine raises its soft limit to the hard one, never past it.

The invariants tested here:
  * a hard limit below 65536 is a PROBLEM; 65536 and up, or unlimited, is ok;
  * the advice names the file and line that set the low value when pam_limits has one, recommends 524288 through
    /etc/security/limits.d/99-neutron.conf ("* soft nofile 524288" / "* hard nofile 524288") and a new login;
  * a user/group line, or a file PAM reads after 99-neutron.conf, is named as the line to change instead;
  * with 99-neutron.conf already in place the advice is only to log out and back in;
  * on NixOS (/etc/NIXOS) the advice names security.pam.loginLimits, since /etc is built from the configuration;
  * doctor never runs a program for this (no sudo, no pkexec): advice only, also in packaged mode;
  * a real process under `prlimit --nofile=16384` reads 16384.

Known-bad: NEUTRON_CLI_UNDER_TEST=<the nix-flake branch's bin/neutron> fails (no open-files check).

Run:  python3 tests/test_open_files_limit.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

_CLI = os.environ.get("NEUTRON_CLI_UNDER_TEST") or \
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli():
    spec = importlib.util.spec_from_loader(
        "neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()
DROPIN = "/etc/security/limits.d/99-neutron.conf"


class Limits(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="neutron-limits-")
        self.addCleanup(shutil.rmtree, self.base, True)
        p = mock.patch.object(N, "NIXOS_MARKER", os.path.join(self.base, "no-such-NIXOS"))
        p.start()
        self.addCleanup(p.stop)
        os.makedirs(os.path.join(self.base, "limits.d"))
        with open(os.path.join(self.base, "limits.conf"), "w") as f:
            f.write("# /etc/security/limits.conf\n#*  hard  nofile  1024\n*  soft  core  0\n")

    def write(self, name, text):
        path = os.path.join(self.base, "limits.d", name)
        with open(path, "w") as f:
            f.write(text)
        return path

    def problem(self, hard):
        return N.nofile_problem(hard=hard, base=self.base)

    def test_threshold(self):
        self.assertIsNone(self.problem(524288))
        self.assertIsNone(self.problem(1048576))
        self.assertIsNone(self.problem(65536))
        self.assertIsNone(self.problem(None))            # unlimited
        self.assertIsNotNone(self.problem(65535))
        self.assertIsNotNone(self.problem(16384))
        self.assertIsNotNone(self.problem(4096))
        self.assertEqual((N.NOFILE_MIN, N.NOFILE_WANTED, N.NOFILE_DROPIN), (65536, 524288, DROPIN))

    def test_the_reporters_samba_file(self):
        path = self.write("90-samba.conf", "# samba\n*               -       nofile          16384\n")
        text = self.problem(16384)
        self.assertIn("at most 16384 files", text)
        self.assertIn('set by %s: "* - nofile 16384"' % path, text)
        self.assertIn("Too many open files", text)
        self.assertIn('create %s with the two lines "* soft nofile 524288" and "* hard nofile 524288"' % DROPIN, text)
        self.assertIn("log out and back in", text)
        self.assertIn("needs your password", text)

    def test_the_line_with_the_current_value_is_named(self):
        self.write("10-a.conf", "* hard nofile 8192\n")
        b = self.write("20-b.conf", "* hard nofile 16384\n")
        self.write("30-c.conf", "* soft nofile 4096\n")                  # soft only: Wine raises soft to hard
        self.assertIn('set by %s: "* hard nofile 16384"' % b, self.problem(16384))

    def test_a_user_or_group_line_must_be_changed_itself(self):
        for dom in ("artist", "@users"):
            with self.subTest(dom):
                p = self.write("50-site.conf", "%s hard nofile 16384\n" % dom)
                text = self.problem(16384)
                self.assertIn('set by %s: "%s hard nofile 16384"' % (p, dom), text)
                self.assertIn("change the value on that line to 524288", text)
                self.assertNotIn("create %s" % DROPIN, text)

    def test_a_file_read_after_ours_must_be_changed_itself(self):
        self.write("99-neutron.conf", "* soft nofile 524288\n* hard nofile 524288\n")
        p = self.write("99-zz-site.conf", "* hard nofile 16384\n")
        text = self.problem(16384)
        self.assertIn(p, text)
        self.assertIn("change the value on that line", text)

    def test_ours_in_place_means_log_out(self):
        self.write("90-samba.conf", "* - nofile 16384\n")
        self.write("99-neutron.conf", "* soft nofile 524288\n* hard nofile 524288\n")
        text = self.problem(16384)
        self.assertIn("%s already raises it: log out and back in" % DROPIN, text)
        self.assertNotIn("create ", text)

    def test_no_pam_line(self):
        text = self.problem(16384)
        self.assertIn("DefaultLimitNOFILE", text)
        self.assertIn("create %s" % DROPIN, text)

    def test_nixos_gets_its_own_way(self):
        # /etc is built from the NixOS configuration there; the advice names the option, not a file to create.
        marker = os.path.join(self.base, "NIXOS")
        open(marker, "w").close()
        with mock.patch.object(N, "NIXOS_MARKER", marker):
            text = self.problem(16384)
        self.assertIn('security.pam.loginLimits = [ { domain = "*"; type = "-"; item = "nofile"; value = "524288"; } ];',
                      text)
        self.assertIn("rebuild, then log out and back in", text)
        self.assertNotIn("create ", text)

    def test_not_nixos_here_unless_marked(self):
        with mock.patch.object(N, "NIXOS_MARKER", os.path.join(self.base, "no-such-file")):
            self.assertNotIn("NixOS", self.problem(16384))

    def test_sources_parse(self):
        self.write("90-samba.conf", "*  -  nofile  16384   # trailing comment\n")
        self.write("91-x.conf", "@audio hard nofile unlimited\n* hard nproc 100\n# * hard nofile 10\n")
        got = N.nofile_limit_sources(self.base)
        self.assertEqual([(d, v, line) for _, d, v, line in got],
                         [("*", 16384, "* - nofile 16384"), ("@audio", None, "@audio hard nofile unlimited")])

    def test_never_runs_a_program(self):
        self.write("90-samba.conf", "* - nofile 16384\n")

        def no_run(*a, **k):
            raise AssertionError("ran %r" % (a,))
        with mock.patch.object(subprocess, "run", no_run), mock.patch.object(subprocess, "Popen", no_run), \
                mock.patch.object(subprocess, "call", no_run), mock.patch.object(subprocess, "check_call", no_run), \
                mock.patch.object(os, "system", no_run):
            self.assertIn("16384", self.problem(16384))
            N.nofile_problem()
            N.nofile_summary()


class DoctorCheck(unittest.TestCase):
    def check_for(self, hard):
        import resource
        with mock.patch.object(resource, "getrlimit", lambda what: (1024, hard)):
            checks = N.doctor_checks(None)
        got = [c for c in checks if c["name"] == "open-files"]
        self.assertEqual(len(got), 1)
        return got[0], checks

    def test_low_limit_is_a_problem(self):
        c, checks = self.check_for(16384)
        self.assertFalse(c["ok"])
        self.assertIn("16384", c["detail"])
        self.assertIn("99-neutron.conf", c["detail"])
        self.assertIn("PROBLEM  open-files", N.doctor_text(checks))
        self.assertFalse(N.doctor_healthy(checks))

    def test_high_limit_is_ok(self):
        c, checks = self.check_for(524288)
        self.assertTrue(c["ok"])
        self.assertEqual(c["detail"], "a program may open up to 524288 files")
        self.assertNotIn("open-files", [n for n in N.DOCTOR_OPTIONAL])

    def test_launch_log_summary(self):
        import resource
        with mock.patch.object(resource, "getrlimit", lambda what: (1024, 16384)):
            self.assertIn("WARNING: below 65536", N.nofile_summary())
            self.assertTrue(N.nofile_summary().startswith("16384 (hard limit)"))
        with mock.patch.object(resource, "getrlimit", lambda what: (1024, 524288)):
            self.assertEqual(N.nofile_summary(), "524288 (hard limit)")


@unittest.skipUnless(shutil.which("prlimit"), "prlimit not installed")
class RealProcess(unittest.TestCase):
    def test_prlimit_16384_reads_back(self):
        code = ("import importlib.machinery as m, importlib.util as u, sys\n"
                "s = u.spec_from_loader('n', m.SourceFileLoader('n', sys.argv[1])); n = u.module_from_spec(s)\n"
                "s.loader.exec_module(n); print(n.nofile_hard_limit(), n.nofile_problem() is not None)\n")
        out = subprocess.run(["prlimit", "--nofile=16384:16384", sys.executable, "-c", code, _CLI],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.split(), ["16384", "True"], out.stderr)


if __name__ == "__main__":
    unittest.main()
