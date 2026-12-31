#!/usr/bin/env python3
"""An optional file positional after the options must parse.

Neutron's menu entries run `neutron launch <app> --prefix <prefix> %f` (and
`programs launch <name> --prefix <prefix> %u` for a program's scheme), so the
file/link arrives after `--prefix`. argparse cannot intermix an optional
positional (`nargs="?"`) with options on Python 3.12 -- Ubuntu 24.04, a
supported distribution, ships 3.12 -- and the launch died with
"unrecognized arguments" before anything started. The same applied to a
terminal user typing the options before the file, and to the `prefix`
subcommands that take an optional path.

Run:  python3 -m unittest test_launch_file_argument   (from tests/)
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import unittest

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
_spec = importlib.util.spec_from_loader("neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
N = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(N)


def parse(argv):
    return N._parse_args(N.build_parser(), argv)


class FileAfterOptions(unittest.TestCase):
    def test_launch_file_after_prefix(self):
        args = parse(["launch", "photoshop", "--prefix", "/tmp/pfx", "/tmp/a.psd"])
        self.assertEqual((args.app, args.prefix, args.project_file),
                         ("photoshop", "/tmp/pfx", "/tmp/a.psd"))

    def test_launch_options_before_the_app_name(self):
        # The file must stay the file: moved earlier in argv it would land
        # right after `--prefix` and become the prefix instead.
        args = parse(["launch", "--prefix", "P", "photoshop", "--log", "file.psd"])
        self.assertEqual((args.app, args.prefix, args.project_file),
                         ("photoshop", "P", "file.psd"))
        self.assertTrue(args.log)

    def test_launch_file_before_options_still_works(self):
        args = parse(["launch", "photoshop", "/tmp/a.psd", "--prefix", "/tmp/pfx"])
        self.assertEqual(args.project_file, "/tmp/a.psd")

    def test_launch_without_a_file(self):
        args = parse(["launch", "photoshop", "--prefix", "/tmp/pfx"])
        self.assertIsNone(args.project_file)

    def test_programs_launch_link_after_prefix(self):
        args = parse(["programs", "launch", "cavalry", "--prefix", "/tmp/pfx",
                      "cavalry://auth/callback?code=abc"])
        self.assertEqual((args.name, args.project_file),
                         ("cavalry", "cavalry://auth/callback?code=abc"))

    def test_prefix_path_after_options(self):
        args = parse(["prefix", "provision", "--microsoft-only", "/tmp/pfx"])
        self.assertEqual(args.path, "/tmp/pfx")
        self.assertTrue(args.microsoft_only)

    def test_global_flags_before_the_command(self):
        args = parse(["--json", "launch", "photoshop", "--prefix", "/tmp/pfx", "/tmp/a.psd"])
        self.assertTrue(args.json)
        self.assertEqual(args.project_file, "/tmp/a.psd")

    def test_two_files_are_still_an_error(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                parse(["launch", "photoshop", "--prefix", "/tmp/pfx", "/tmp/a.psd", "/tmp/b.psd"])

    def test_an_unknown_option_is_still_an_error(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                parse(["launch", "photoshop", "--no-such-option", "/tmp/a.psd"])

    def test_an_extra_for_another_command_is_still_an_error(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                parse(["doctor", "/tmp/pfx"])


if __name__ == "__main__":
    unittest.main()
