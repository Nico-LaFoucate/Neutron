#!/usr/bin/env python3
"""A prefix the caller names is used or refused, never replaced by another one (2026-12-22).

`neutron launch premiere --prefix X` with an X that does not exist opened Premiere in the prefix selected in Collider;
`plugins` and `programs` did the same, and `--prefix ""` (an unset variable in a script) was read as no --prefix by
every command, `teardown` included. Every command that takes a prefix is run here with one that is not there, a folder
that is no prefix, a file and an empty string, in a home whose Collider has a working prefix selected: each must exit 2
with {ok: false, reason} (doctor: its failed `prefix` check, exit 1), start nothing and leave the selected prefix as it
was. The spellings that do name a prefix (relative, ~, trailing slash, symlink) reach that prefix.
The command list is checked against the parser, so a new command that takes a prefix has to be added here.

Run (from tests/):  python3 test_given_prefix.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import argparse
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import test_programs as tp

P = "<prefix>"      # where the prefix goes
FILE = "<file>"     # an installer that exists
# Each command: its argument list, and the key its JSON says "it did not work" with.
COMMANDS = {
    ("launch",): (["launch", "premiere", "--prefix", P], "launched"),
    ("launch", "program"): (["launch", "program-tool", "--prefix", P], "launched"),
    ("apps",): (["apps", "--prefix", P], "ok"),
    ("teardown",): (["teardown", "--prefix", P], "ok"),
    ("teardown", "app"): (["teardown", "--app", "premiere", "--prefix", P], "ok"),
    ("prefix", "info"): (["prefix", "info", P], "valid"),
    ("prefix", "apply-display-fix"): (["prefix", "apply-display-fix", P], "changed"),
    ("prefix", "provision"): (["prefix", "provision", P], "ok"),
    ("prefix", "winecfg"): (["prefix", "winecfg", P], "launched"),
    ("prefix", "regedit"): (["prefix", "regedit", P], "launched"),
    ("prefix", "remove"): (["prefix", "remove", P, "--yes"], "ok"),
    ("theme", "apply"): (["theme", "apply", "--prefix", P], "ok"),
    ("theme", "icons"): (["theme", "icons", "--off", "--prefix", P], "ok"),
    ("fonts", "check"): (["fonts", "check", "--prefix", P], "ok"),
    ("fonts", "repair"): (["fonts", "repair", "--prefix", P], "ok"),
    ("plugins", "install"): (["plugins", "install", FILE, "--prefix", P], "ok"),
    ("plugins", "list"): (["plugins", "list", "--prefix", P], "ok"),
    ("plugins", "remove"): (["plugins", "remove", "x.aex", "--prefix", P], "ok"),
    ("plugins", "folder"): (["plugins", "folder", "--prefix", P], "ok"),
    ("programs", "install"): (["programs", "install", FILE, "--prefix", P], "ok"),
    ("programs", "list"): (["programs", "list", "--prefix", P], "ok"),
    ("programs", "launch"): (["programs", "launch", "tool", "--prefix", P], "launched"),
    ("programs", "open-link"): (["programs", "open-link", "tool://x", "--prefix", P], "launched"),
    ("programs", "remove"): (["programs", "remove", "tool", "--yes", "--prefix", P], "ok"),
    ("programs", "dotnet"): (["programs", "dotnet", "--prefix", P], "ok"),
    ("report",): (["report", "--prefix", P], "ok"),
    ("runtime", "which"): (["runtime", "which", "--prefix", P], "ok"),
}
ELSEWHERE = {("doctor",), ("prefix", "create")}     # their own tests below


class Started(Exception):
    """The command tried to start a process."""


class GivenPrefix(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="neutron-test-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.env = {"HOME": self.home, "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
                    "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
                    "XDG_CACHE_HOME": os.path.join(self.home, ".cache")}
        self.cli = tp._load_cli(self.env)
        self.selected = self.make_prefix("Neutron-Prefixes", "Selected")
        self.other = self.make_prefix("Neutron-Prefixes", "Other")
        with open(self.cli.NEUTRON_PREFIXES_JSON, "w") as f:
            json.dump({"prefixes": [self.selected]}, f)
        conf = os.path.join(self.home, ".config", "collider")
        os.makedirs(conf)
        with open(os.path.join(conf, "config.json"), "w") as f:
            json.dump({"selected_prefix": self.selected}, f)
        self.exe = os.path.join(self.home, "setup.exe")
        open(self.exe, "w").close()
        self.plain = os.path.join(self.home, "Pictures of cats")     # a folder, no prefix
        os.makedirs(self.plain)
        self.started = []

    def make_prefix(self, *parts):
        """A prefix with Premiere and one recorded program, `tool`, in it."""
        p = os.path.join(self.home, *parts)
        for rel in ("Program Files/Adobe/Adobe Premiere Pro 2025/Adobe Premiere Pro.exe", "Program Files/Tool/Tool.exe",
                    "windows/regedit.exe", "windows/system32/winecfg.exe", "users/me/x"):
            f = os.path.join(p, "drive_c", *rel.split("/"))
            os.makedirs(os.path.dirname(f), exist_ok=True)
            open(f, "w").close()
        with open(os.path.join(p, "neutron-programs.json"), "w") as f:
            json.dump({"programs": [{"id": "tool", "name": "Tool", "exe": "C:\\Program Files\\Tool\\Tool.exe",
                                     "args": "", "workdir": ""}]}, f)
        os.makedirs(self.cli.NEUTRON_DATA_DIR, exist_ok=True)
        return p

    def run_cli(self, argv, cwd=None):
        def start(cmd, *a, **kw):
            self.started.append(cmd)
            raise Started(str(cmd))
        out, old = io.StringIO(), os.getcwd()
        os.chdir(cwd or self.home)
        try:
            with mock.patch.dict(os.environ, self.env), \
                 mock.patch.object(self.cli, "resolve_wine", return_value=("/rt/neutron-wine-1/bin/wine", True)), \
                 mock.patch.object(self.cli.subprocess, "run", side_effect=start), \
                 mock.patch.object(self.cli.subprocess, "Popen", side_effect=start), \
                 mock.patch.object(self.cli, "_http_get", side_effect=start), \
                 redirect_stdout(out), redirect_stderr(io.StringIO()):
                try:
                    rc = self.cli.main(["--json", *argv])
                except SystemExit as e:
                    rc = e.code
        finally:
            os.chdir(old)
        return rc, json.loads(out.getvalue())

    def tree(self, root):
        return sorted((os.path.join(d, n), os.lstat(os.path.join(d, n)).st_mtime_ns)
                      for d, dirs, files in os.walk(root) for n in dirs + files)

    def bad(self):
        return {"missing": os.path.join(self.home, "Neutron-Prefixes", "Typo"), "folder": self.plain, "file": self.exe,
                "tilde": "~/Neutron-Prefixes/Typo", "relative": "Typo", "empty": ""}

    def test_every_command_that_takes_a_prefix_is_covered(self):
        found = set()

        def walk(parser, path):
            for a in parser._actions:
                if isinstance(a, argparse._SubParsersAction):
                    for name, sub in a.choices.items():
                        walk(sub, path + (name,))
                elif "--prefix" in a.option_strings or a.dest == "path":
                    found.add(path)
        walk(self.cli.build_parser(), ())
        self.assertEqual(found, {k if k[0] not in ("launch", "teardown") else k[:1] for k in COMMANDS} | ELSEWHERE)

    def test_a_prefix_that_is_not_one_is_refused(self):
        before = self.tree(self.selected)
        for name, (argv, key) in COMMANDS.items():
            for what, given in self.bad().items():
                with self.subTest(command=" ".join(name), given=what):
                    self.started.clear()
                    rc, out = self.run_cli([{P: given, FILE: self.exe}.get(a, a) for a in argv])
                    self.assertEqual((rc, out.get(key), out.get("ok"), out.get("error_code")), (2, False, False, 2), out)
                    self.assertIn(given or "empty", out["reason"])
                    self.assertIn("neutron prefix list", out["hint"])
                    self.assertEqual(self.started, [])
        self.assertEqual(self.tree(self.selected), before)

    def test_doctor_fails_its_prefix_check(self):
        for what, given in self.bad().items():
            with self.subTest(given=what), mock.patch.object(self.cli, "gpu_checks", return_value=[]):
                rc, out = self.run_cli(["doctor", "--prefix", given])
                self.assertEqual((rc, out["healthy"]), (1, False))
                check = [c for c in out["checks"] if c["name"] == "prefix"]
                self.assertEqual([c["ok"] for c in check], [False])
                self.assertIn(given or "empty", check[0]["detail"])
                self.assertNotIn(self.selected, json.dumps(out))

    def test_create_and_remove_do_not_take_an_empty_path_for_the_current_folder(self):
        for argv in (["prefix", "create", ""], ["prefix", "create", "", "--dry-run"], ["prefix", "remove", "", "--yes"]):
            with self.subTest(argv=argv):
                rc, out = self.run_cli(argv, cwd=self.selected)
                self.assertEqual((rc, out["ok"]), (2, False), out)
                self.assertTrue(os.path.isdir(os.path.join(self.selected, "drive_c")))
        self.assertFalse(os.path.exists(os.path.join(self.home, "Neutron-Prefixes", "Programs")))

    def test_other_spellings_of_a_prefix_reach_it(self):
        link = os.path.join(self.home, "link")
        os.symlink(self.other, link)
        for given, want in ((self.other, self.other), (self.other + "/", self.other), ("~/Neutron-Prefixes/Other", self.other),
                            ("Neutron-Prefixes/Other", self.other), ("./Neutron-Prefixes/../Neutron-Prefixes/Other/", self.other),
                            (link, link), (link + "/", link)):
            for argv in (["programs", "list"], ["plugins", "folder"], ["plugins", "list"], ["apps"]):
                with self.subTest(given=given, command=argv):
                    rc, out = self.run_cli(argv + ["--prefix", given])
                    self.assertEqual((rc, out["prefix"]), (0, want), out)

    def test_launch_starts_from_the_prefix_given(self):
        seen = []

        def busy(prefix):
            seen.append(prefix)                        # the first thing launch does with the prefix it settled on
            return {"command": "update"}
        for argv in (["launch", "premiere"], ["launch", "program-tool"], ["programs", "launch", "tool"]):
            for given, want in ((["--prefix", "~/Neutron-Prefixes/Other/"], self.other), ([], self.selected)):
                with self.subTest(argv=argv, given=given), mock.patch.object(self.cli, "mudhut_busy", side_effect=busy):
                    seen.clear()
                    rc, _out = self.run_cli(argv + given)
                    self.assertEqual((rc, seen), (3, [want]))

    def test_no_prefix_given_is_as_before(self):
        for argv in (["programs", "list"], ["plugins", "folder"], ["apps"]):
            rc, out = self.run_cli(argv)
            self.assertEqual((rc, out["prefix"]), (0, self.selected), argv)
        os.remove(os.path.join(self.home, ".config", "collider", "config.json"))     # two prefixes, none selected
        rc, out = self.run_cli(["launch", "premiere"])
        self.assertEqual((rc, out["tried"]), (2, []))
        self.assertIn("no usable prefix (no drive_c). Tried: <none>", out["reason"])
        rc, out = self.run_cli(["apps"])                                 # Collider's Apps view needs the list
        self.assertEqual((rc, out["ok"], out["prefix"]), (0, True, None))
        self.assertIn("refusing to guess", out["reason"])
        self.assertTrue(out["apps"])


if __name__ == "__main__":
    unittest.main()
