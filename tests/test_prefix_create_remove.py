"""A prefix for other programs: `prefix create`, `prefix winecfg` / `prefix regedit`, `prefix remove` (2026-12-06).

A tester with no Adobe prefix found no way to a prefix for other Windows programs: Collider's first run offered only Mud
Hut (Adobe apps), so they faked an Adobe install (an empty drive_c/Program Files/Adobe) to get the Programs section.
They asked for an empty prefix without Adobe, a way to open winecfg and the registry editor in it, and a way to delete
it. Checked here:
  * `prefix create` picks ~/Neutron-Prefixes/Programs (then Programs-2, ...), refuses a non-empty folder or a set-up
    prefix, and hands a new drive_c to `prefix provision` (the one provisioning recipe);
  * `prefix info` says which Adobe apps a prefix holds, and `kind: programs` when it holds none;
  * `prefix winecfg` / `prefix regedit` start Wine's own exe from the prefix through `launch`, marked as a tool;
  * `prefix remove` moves the prefix to the freedesktop.org trash (a .trashinfo beside it, never a delete), removes
    the menu entries that open it and the icons only they used, takes it out of `prefix list`, and refuses while
    anything in it is open or when it is not one of Neutron's prefixes; one whose folder is missing only leaves
    Neutron's list, after a question (2026-12-26).
Run:  python3 tests/test_prefix_create_remove.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import argparse
import errno
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli(env):
    with mock.patch.dict(os.environ, env):
        os.environ.pop("NEUTRON_WINE_VERSION", None)
        os.environ.pop("NEUTRON_WINE", None)
        spec = importlib.util.spec_from_loader(
            "neutron_cli_progpfx", importlib.machinery.SourceFileLoader("neutron_cli_progpfx", _CLI))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod


class Base(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="neutron-progpfx-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.env = {"HOME": self.home, "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
                    "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
                    "XDG_CACHE_HOME": os.path.join(self.home, ".cache")}
        self.cli = _load_cli(self.env)
        for name, value in (("mudhut_busy", None), ("_prefix_procs", [])):
            p = mock.patch.object(self.cli, name, lambda _p, v=value: v)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(self.cli, "refresh_desktop_caches", lambda _d: {})
        p.start()
        self.addCleanup(p.stop)

    def run_cmd(self, fn, **kw):
        ns = argparse.Namespace(json=True, progress=False, **kw)
        buf = io.StringIO()
        code = None
        with redirect_stdout(buf):
            try:
                code = fn(ns)
            except SystemExit as e:
                code = e.code
        lines = [l for l in buf.getvalue().splitlines() if l.strip()]
        return code, (json.loads(lines[-1]) if lines else None), ns

    def prefix(self, name, record=True, users=True):
        p = os.path.join(self.home, "Neutron-Prefixes", name)
        os.makedirs(os.path.join(p, "drive_c", "users", "tester") if users else os.path.join(p, "drive_c"))
        open(os.path.join(p, "system.reg"), "w").close()
        if record:
            self.cli.remember_prefix(p)
        return os.path.realpath(p)

    def entry(self, fname, prefix, icon):
        os.makedirs(self.cli.APPS_DIR, exist_ok=True)
        path = os.path.join(self.cli.APPS_DIR, fname)
        with open(path, "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=X\nExec=env NEUTRON_WINE_VERSION=11.10-241 neutron "
                    "programs launch x --prefix %s\nIcon=%s\n" % (self.cli.desktop_exec_arg(prefix), icon))
        d = os.path.join(self.cli.DATA_HOME, "icons", "hicolor", "256x256", "apps")
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, icon + ".png"), "w").close()
        return path


class Create(Base):
    def test_default_path_and_next_free_name(self):
        code, out, _ = self.run_cmd(self.cli.cmd_prefix_create, path=None, dry_run=True)
        self.assertEqual(code, 0)
        self.assertEqual(out["prefix"], os.path.join(self.home, "Neutron-Prefixes", "Programs"))
        os.makedirs(os.path.join(self.home, "Neutron-Prefixes", "Programs"))
        _, out, _ = self.run_cmd(self.cli.cmd_prefix_create, path=None, dry_run=True)
        self.assertEqual(out["prefix"], os.path.join(self.home, "Neutron-Prefixes", "Programs-2"))

    def test_refuses_a_set_up_prefix_and_a_non_empty_folder(self):
        p = self.prefix("Adobe")
        code, out, _ = self.run_cmd(self.cli.cmd_prefix_create, path=p, dry_run=False)
        self.assertEqual(code, self.cli.EX_FAIL)
        self.assertIn("already a wine prefix", out["reason"])
        busy = os.path.join(self.home, "stuff")
        os.makedirs(busy)
        open(os.path.join(busy, "a.txt"), "w").close()
        code, out, _ = self.run_cmd(self.cli.cmd_prefix_create, path=busy, dry_run=False)
        self.assertEqual(code, self.cli.EX_FAIL)
        self.assertIn("not empty", out["reason"])
        self.assertFalse(os.path.exists(os.path.join(busy, "drive_c")))

    def test_hands_a_new_drive_c_to_provision(self):
        seen = {}

        def provision(args):
            seen["path"], seen["microsoft_only"] = args.path, args.microsoft_only
            seen["drive_c"] = os.path.isdir(os.path.join(args.path, "drive_c"))
            return 0
        target = os.path.join(self.home, "My Programs")
        with mock.patch.object(self.cli, "resolve_wine", lambda: ("/rt/bin/wine", True)), \
                mock.patch.object(self.cli, "cmd_prefix_provision", provision):
            code, _out, _ = self.run_cmd(self.cli.cmd_prefix_create, path=target, dry_run=False)
        self.assertEqual(code, 0)
        self.assertEqual(seen, {"path": target, "microsoft_only": False, "drive_c": True})
        self.assertFalse(os.path.exists(os.path.join(target, "drive_c", "Program Files", "Adobe")))

    def test_no_runtime_leaves_nothing_behind(self):
        target = os.path.join(self.home, "P")
        with mock.patch.object(self.cli, "resolve_wine", lambda: (None, False)):
            code, out, _ = self.run_cmd(self.cli.cmd_prefix_create, path=target, dry_run=False)
        self.assertEqual(code, self.cli.EX_DEP)
        self.assertFalse(os.path.exists(target))


class Info(Base):
    def test_kind_programs_without_adobe_apps(self):
        p = self.prefix("Programs")
        code, out, _ = self.run_cmd(self.cli.cmd_prefix_info, path=p)
        self.assertEqual(code, 0)
        self.assertEqual((out["kind"], out["adobe_apps"]), ("programs", []))

    def test_kind_adobe_with_an_adobe_app(self):
        p = self.prefix("Adobe")
        exe = self.cli._resolve_app_exe(p, self.cli.APP_PROFILES["photoshop"]["exe"])
        os.makedirs(os.path.dirname(exe))
        open(exe, "w").close()
        _code, out, _ = self.run_cmd(self.cli.cmd_prefix_info, path=p)
        self.assertEqual((out["kind"], out["adobe_apps"]), ("adobe", ["photoshop"]))


class Tools(Base):
    def test_winecfg_and_regedit_go_through_launch(self):
        p = self.prefix("Programs")
        for rel in (("windows", "system32", "winecfg.exe"), ("windows", "regedit.exe")):
            os.makedirs(os.path.join(p, "drive_c", *rel[:-1]), exist_ok=True)
            open(os.path.join(p, "drive_c", *rel), "w").close()
        got = []
        with mock.patch.object(self.cli, "cmd_launch", lambda a: got.append(a) or 0):
            for tool in ("winecfg", "regedit"):
                code, _o, _ = self.run_cmd(self.cli.cmd_prefix_tool, subcmd=tool, path=p)
                self.assertEqual(code, 0)
        self.assertEqual([a.app for a in got], ["wine-winecfg", "wine-regedit"])
        self.assertEqual([a.program_profile["exe"] for a in got],
                         [os.path.join(p, "drive_c", "windows", "system32", "winecfg.exe"),
                          os.path.join(p, "drive_c", "windows", "regedit.exe")])
        self.assertTrue(all(a.program_profile["tool"] and a.prefix == p for a in got))
        # The programs' launch settings (their DLL overrides), as `programs launch` uses.
        self.assertEqual(got[0].program_profile["overrides"], self.cli.PROGRAMS_DLL_OVERRIDES)

    def test_missing_exe_says_provision(self):
        p = self.prefix("Programs")
        code, out, _ = self.run_cmd(self.cli.cmd_prefix_tool, subcmd="winecfg", path=p)
        self.assertEqual(code, self.cli.EX_FAIL)
        self.assertIn("prefix provision", out["reason"])


class Remove(Base):
    def test_moves_to_the_trash_with_entries_icons_and_record(self):
        p = self.prefix("Programs")
        other = self.prefix("Adobe")
        e1 = self.entry("neutron-program-a-programs.desktop", p, "neutron-program-a-programs")
        e2 = self.entry("neutron-links-programs.desktop", p, "neutron-shared-icon")
        e3 = self.entry("neutron-photoshop-adobe.desktop", other, "neutron-shared-icon")
        code, out, _ = self.run_cmd(self.cli.cmd_prefix_remove, path=p, yes=False)
        self.assertEqual(code, 0, out)
        trash = os.path.join(self.cli.DATA_HOME, "Trash")
        self.assertEqual(out["trash"], os.path.join(trash, "files", "Programs"))
        self.assertFalse(os.path.exists(p))
        self.assertTrue(os.path.isdir(os.path.join(trash, "files", "Programs", "drive_c")))
        with open(os.path.join(trash, "info", "Programs.trashinfo")) as f:
            info = f.read().splitlines()
        self.assertEqual(info[0], "[Trash Info]")
        self.assertEqual(info[1], "Path=" + p)
        self.assertRegex(info[2], r"^DeletionDate=\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$")
        self.assertFalse(os.path.exists(e1) or os.path.exists(e2))
        self.assertTrue(os.path.exists(e3))
        icons = os.path.join(self.cli.DATA_HOME, "icons", "hicolor", "256x256", "apps")
        self.assertFalse(os.path.exists(os.path.join(icons, "neutron-program-a-programs.png")))
        self.assertTrue(os.path.exists(os.path.join(icons, "neutron-shared-icon.png")))   # the Adobe entry uses it
        self.assertEqual(sorted(out["entries_removed"]), sorted(map(os.path.basename, (e1, e2))))
        self.assertEqual(self.cli._recorded_prefixes(), [other])
        _c, listed, _ = self.run_cmd(self.cli.cmd_prefix_list)
        self.assertEqual([e["path"] for e in listed["prefixes"]], [other])

    def test_a_second_prefix_of_the_same_name_gets_its_own_trash_name(self):
        a = self.prefix("Programs")
        self.run_cmd(self.cli.cmd_prefix_remove, path=a, yes=False)
        b = self.prefix("Programs")
        code, out, _ = self.run_cmd(self.cli.cmd_prefix_remove, path=b, yes=False)
        self.assertEqual(code, 0)
        self.assertEqual(os.path.basename(out["trash"]), "Programs.2")
        self.assertTrue(os.path.isfile(os.path.join(self.cli.DATA_HOME, "Trash", "info", "Programs.2.trashinfo")))

    def test_path_with_a_space_is_percent_encoded(self):
        p = self.prefix("My Programs")
        self.run_cmd(self.cli.cmd_prefix_remove, path=p, yes=False)
        with open(os.path.join(self.cli.DATA_HOME, "Trash", "info", "My Programs.trashinfo")) as f:
            self.assertIn("Path=" + p.replace(" ", "%20") + "\n", f.read())

    def test_refuses_while_something_in_it_is_open(self):
        p = self.prefix("Programs")
        with mock.patch.object(self.cli, "_prefix_procs", lambda _p: [(4242, "winecfg.exe", True)]), \
                mock.patch.object(self.cli, "_proc_win_exe", lambda _pid: "c:/windows/system32/winecfg.exe"):
            code, out, _ = self.run_cmd(self.cli.cmd_prefix_remove, path=p, yes=False)
        self.assertEqual(code, self.cli.EX_RUNNING)
        self.assertIn("winecfg.exe", out["reason"])
        self.assertTrue(os.path.isdir(os.path.join(p, "drive_c")))
        self.assertEqual(self.cli._recorded_prefixes(), [p])

    def test_refuses_while_mud_hut_works_in_it(self):
        p = self.prefix("Adobe")
        with mock.patch.object(self.cli, "mudhut_busy", lambda _p: {"command": "install", "apps": ["photoshop"]}):
            code, _out, _ = self.run_cmd(self.cli.cmd_prefix_remove, path=p, yes=False)
        self.assertEqual(code, self.cli.EX_RUNNING)
        self.assertTrue(os.path.isdir(p))

    def test_refuses_a_prefix_that_is_not_neutrons(self):
        p = self.prefix("wine-games", record=False)
        code, out, _ = self.run_cmd(self.cli.cmd_prefix_remove, path=p, yes=False)
        self.assertEqual(code, self.cli.EX_FAIL)
        self.assertIn("not one of Neutron's prefixes", out["reason"])
        self.assertTrue(os.path.isdir(p))
        self.assertFalse(os.path.exists(os.path.join(self.cli.DATA_HOME, "Trash")))

    def test_failed_move_changes_nothing(self):
        p = self.prefix("Programs")
        e = self.entry("neutron-program-a-programs.desktop", p, "neutron-program-a-programs")
        with mock.patch.object(self.cli.os, "rename", side_effect=OSError(18, "Invalid cross-device link")):
            code, out, _ = self.run_cmd(self.cli.cmd_prefix_remove, path=p, yes=False)
        self.assertEqual(code, self.cli.EX_FAIL)
        self.assertIn("Nothing was changed", out["reason"])
        self.assertTrue(os.path.isdir(p) and os.path.exists(e))
        self.assertEqual(os.listdir(os.path.join(self.cli.DATA_HOME, "Trash", "info")), [])
        self.assertEqual(self.cli._recorded_prefixes(), [p])


class RemoveMissing(Base):
    """A recorded prefix whose folder is missing: only Neutron's record and menu entries go, and only after a yes."""

    def setUp(self):
        super().setUp()
        self.p, self.other = self.prefix("Adobe"), self.prefix("Programs")
        self.e = self.entry("neutron-photoshop-adobe.desktop", self.p, "neutron-photoshop-adobe")
        self.kept = self.entry("neutron-program-a-programs.desktop", self.other, "neutron-program-a-programs")
        self.beside = os.path.join(self.home, "Neutron-Prefixes", "notes.txt")
        open(self.beside, "w").close()
        self.away = self.p + "-unplugged"
        os.rename(self.p, self.away)

    def remove(self, answer=None, yes=False, json_=False, path=None, if_missing=False):
        """(exit code, output); `answer`: what is typed in a terminal, None without one."""
        argv = [*(["--json"] if json_ else []), "prefix", "remove", path or self.p, *(["--yes"] if yes else []),
                *(["--if-missing"] if if_missing else [])]
        buf, self.question = io.StringIO(), None

        def ask(q):
            self.question = q
            return answer
        with redirect_stdout(buf), redirect_stderr(buf), mock.patch.object(self.cli.sys, "stdin") as stdin, \
                mock.patch("builtins.input", ask):
            stdin.isatty.return_value = answer is not None
            try:
                code = self.cli.main(argv)
            except SystemExit as e:
                code = e.code
        return code, buf.getvalue()

    def assertUnchanged(self):
        self.assertEqual(self.cli._recorded_prefixes(), [self.p, self.other])
        self.assertTrue(os.path.exists(self.e))

    def assertForgotten(self):
        self.assertEqual(self.cli._recorded_prefixes(), [self.other])
        self.assertEqual(self.cli._prefixes_not_there(), [])
        self.assertFalse(os.path.exists(self.e))
        self.assertTrue(os.path.exists(self.kept) and os.path.exists(self.beside))
        self.assertTrue(os.path.isdir(os.path.join(self.away, "drive_c")))
        self.assertFalse(os.path.exists(os.path.join(self.cli.DATA_HOME, "Trash")))

    def test_asked_and_declined(self):
        for answer in ("", "n"):
            code, out = self.remove(answer)
            self.assertEqual(code, self.cli.EX_OK)
            self.assertIn("a drive that is not plugged in", out)
            self.assertIn("[y/N]", self.question)
            self.assertIn("Nothing changed", out)
            self.assertUnchanged()

    def test_asked_and_accepted(self):
        code, out = self.remove("y")
        self.assertEqual(code, 0, out)
        self.assertIn("neutron prefix provision " + self.p, out)
        self.assertForgotten()

    def test_without_a_terminal_it_needs_yes(self):
        for json_ in (False, True):
            code, out = self.remove(json_=json_)
            self.assertEqual(code, self.cli.EX_BADPREFIX)
            self.assertIn("--yes", out)
            self.assertUnchanged()
        code, out = self.remove("y", json_=True)                # a program reads the answer: nobody to ask
        self.assertEqual((code, self.question), (self.cli.EX_BADPREFIX, None))
        self.assertUnchanged()

    def test_the_yes_option_answers_it(self):
        code, out = self.remove(yes=True, json_=True)
        out = json.loads(out)
        self.assertEqual((code, out["ok"], out["missing"], out["trash"], out["record_removed"]), (0, True, True, None, True))
        self.assertIsNone(self.question)
        self.assertForgotten()

    def test_an_unknown_path_stays_an_error(self):
        code, out = self.remove("y", yes=True, path=os.path.join(self.home, "Neutron-Prefixes", "Adboe"))
        self.assertEqual((code, self.question), (self.cli.EX_BADPREFIX, None))
        self.assertIn("there is no folder", out)
        self.assertUnchanged()

    def test_only_a_menu_entry_names_it(self):
        self.cli.forget_prefix(self.p)
        self.assertEqual(self.remove(yes=True)[0], 0)
        self.assertForgotten()

    def test_a_folder_that_cannot_be_read_or_reached_is_not_missing(self):
        real = os.stat
        for err, word in ((errno.EACCES, "Permission denied"), (errno.ENOTCONN, "not connected"), (errno.ESTALE, "Stale")):
            def stat(path, *a, _e=err, **k):
                if str(path).startswith(self.p) and not str(path).startswith(self.away):
                    raise OSError(_e, os.strerror(_e))
                return real(path, *a, **k)
            with self.subTest(err=word), mock.patch.object(self.cli.os, "stat", stat):
                code, out = self.remove("y", yes=True)
            self.assertEqual(code, self.cli.EX_BADPREFIX)
            self.assertIn(word, out)
            self.assertUnchanged()

    def test_a_folder_that_lost_its_drive_c_is_not_missing(self):
        os.makedirs(self.p)                                     # a mount point without its drive looks like this too
        code, out = self.remove("y", yes=True)
        self.assertEqual(code, self.cli.EX_BADPREFIX)
        self.assertIn("no drive_c", out)
        self.assertUnchanged()

    def test_plugged_in_while_it_asks(self):
        with mock.patch.object(self.cli, "_why_not_missing", side_effect=[None, "the folder is there again"]):
            code, out = self.remove("y")
        self.assertEqual(code, self.cli.EX_BADPREFIX)
        self.assertUnchanged()

    def test_if_missing_forgets_a_missing_one(self):
        code, out = self.remove(yes=True, json_=True, if_missing=True)
        self.assertEqual((code, json.loads(out)["record_removed"]), (0, True))
        self.assertForgotten()

    def test_if_missing_still_asks(self):
        self.assertEqual(self.remove(json_=True, if_missing=True)[0], self.cli.EX_BADPREFIX)
        self.assertUnchanged()

    def test_if_missing_never_moves_a_prefix_that_is_there(self):
        """Collider's Forget, with the drive plugged in again since its page was drawn."""
        os.rename(self.away, self.p)
        code, out = self.remove(yes=True, json_=True, if_missing=True)
        self.assertEqual((code, json.loads(out)["missing"]), (self.cli.EX_BADPREFIX, False))
        self.assertTrue(os.path.isdir(os.path.join(self.p, "drive_c")))
        self.assertFalse(os.path.exists(os.path.join(self.cli.DATA_HOME, "Trash")))
        self.assertUnchanged()

    def test_if_missing_with_a_path_neutron_does_not_know(self):
        code, out = self.remove(yes=True, json_=True, if_missing=True, path=self.p + "-other")
        self.assertEqual((code, json.loads(out)["record_removed"]), (0, False))
        self.assertUnchanged()

    def test_refuses_while_programs_from_it_still_run(self):
        with mock.patch.object(self.cli, "_prefix_procs", lambda _p: [(4242, "Photoshop.exe", True)]):
            self.assertEqual(self.remove(yes=True)[0], self.cli.EX_RUNNING)
        self.assertUnchanged()

    def test_the_runtime_it_named_is_then_unused(self):
        for v in ("11.10-256", "11.10-250"):
            os.makedirs(os.path.join(self.cli.NEUTRON_RUNTIMES_DIR, "neutron-wine-" + v, "bin"))
            open(os.path.join(self.cli.NEUTRON_RUNTIMES_DIR, "neutron-wine-" + v, "bin", "wine"), "w").close()
        with open(self.e, "a") as f:
            f.write("Exec=env NEUTRON_WINE_VERSION=11.10-250 neutron launch photoshop --prefix %s\n" % self.p)
        used = lambda: {r["version"]: bool(r["used_by"]) for r in self.cli.runtime_usage()}
        self.assertEqual(used(), {"11.10-256": True, "11.10-250": True})
        self.remove(yes=True)
        self.assertEqual(used(), {"11.10-256": True, "11.10-250": False})
        self.assertTrue(os.path.isdir(os.path.join(self.cli.NEUTRON_RUNTIMES_DIR, "neutron-wine-11.10-250")))


class TrashPlacement(Base):
    def test_other_file_system_uses_the_top_directory_trash(self):
        """A prefix on another file system than the home trash goes to $topdir/.Trash-$uid with a relative Path."""
        p = self.prefix("Programs")
        real_stat = os.stat
        top = os.path.join(self.home, "Neutron-Prefixes")

        class St:
            def __init__(self, st, dev):
                self.st_dev, self.st_mode = dev, st.st_mode

        def fake_stat(path, *a, **k):
            st = real_stat(path, *a, **k)
            ap = os.path.abspath(path)
            on_other = ap == top or ap.startswith(top + "/")
            return St(st, 2 if on_other else 1)
        with mock.patch.object(self.cli.os, "stat", fake_stat):
            tdir, rel = self.cli._trash_dir_for(p)
        self.assertEqual(tdir, os.path.join(top, ".Trash-%d" % os.getuid()))
        self.assertEqual(rel, "Programs")


if __name__ == "__main__":
    unittest.main()
