#!/usr/bin/env python3
"""Packaged mode (packaging plan phase 0, his "Yes" 2026-12-11).

A distro package installs the CLI, Mud Hut and Collider system-wide with a marker file next to the CLI,
<folder of the CLI>/../share/neutron/packaged.json. With it, setup/update leave the CLI, Mud Hut and Collider to the
package manager (no copies into the home folder, no ~/.local/bin links, no Collider menu entry, never a password
prompt) and keep installing runtimes, Microsoft's files and ACCCx; menu entries start the packaged `neutron`; an
earlier per-user install is moved aside (never deleted); a runtime manifest's min_cli keeps a lagging CLI on the
runtime it has; uninstall names the package manager's remove command. Without the marker nothing changes.

Known-bad: NEUTRON_CLI_UNDER_TEST=<the beta.50 CLI> fails (no PACKAGED, no menu_path, no min_cli).

Run:  python3 tests/test_packaged_mode.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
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

MARKER = {"channel": "aur", "package": "neutron-collider-bin", "update_command": "paru -Syu",
          "remove_command": "sudo pacman -Rns neutron-collider-bin",
          "provides": {"cli": True, "mudhut": "/usr/bin/mudhut", "collider": "/usr/bin/neutron-collider",
                       "ntsync_autoload": True, "system_dependencies": True},
          "versions": {"mudhut": "0.3.14", "collider": "0.1.21"}}


class Died(Exception):
    pass


def _exe(path, body="#!/bin/sh\nexit 0\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(body)
    os.chmod(path, 0o755)
    return path


class Layout:
    """A fake package under <tmp>/root/usr: bin/{neutron,mudhut,neutron-collider} + share/neutron/packaged.json."""
    def __init__(self, tmp, marker=None):
        self.usr = os.path.join(tmp, "root", "usr")
        self.cli = _exe(os.path.join(self.usr, "bin", "neutron"))
        self.mudhut = _exe(os.path.join(self.usr, "bin", "mudhut"),
                           "#!/bin/sh\n[ \"$1\" = --version ] && echo 'mudhut 0.3.14'\nexit 0\n")
        self.collider = _exe(os.path.join(self.usr, "bin", "neutron-collider"))
        m = dict(MARKER if marker is None else marker)
        if "provides" in m:
            m["provides"] = dict(m["provides"], mudhut=self.mudhut, collider=self.collider)
        self.marker = os.path.join(self.usr, "share", "neutron", "packaged.json")
        os.makedirs(os.path.dirname(self.marker))
        with open(self.marker, "w") as f:
            json.dump(m, f)

    def packaged(self):
        with mock.patch.object(N, "__file__", self.cli):
            return N._find_packaged_marker()


class Detection(unittest.TestCase):
    def test_marker_beside_the_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            lay = Layout(tmp)
            p = lay.packaged()
            self.assertEqual(p["channel"], "aur")
            self.assertEqual(p["cli"], lay.cli)
            self.assertEqual(p["marker"], lay.marker)

    def test_link_into_a_store_folder_finds_the_stores_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            lay = Layout(tmp)
            link = os.path.join(tmp, "profile", "bin", "neutron")      # ~/.nix-profile/bin/neutron -> store
            os.makedirs(os.path.dirname(link))
            os.symlink(lay.cli, link)
            with mock.patch.object(N, "__file__", link):
                p = N._find_packaged_marker()
            self.assertEqual(p["marker"], lay.marker)

    def test_no_marker_is_not_packaged(self):
        with tempfile.TemporaryDirectory() as tmp:
            cli = _exe(os.path.join(tmp, "usr", "bin", "neutron"))
            with mock.patch.object(N, "__file__", cli):
                self.assertIsNone(N._find_packaged_marker())
        self.assertIsNone(N.PACKAGED)          # the suite's own CLI (bin/neutron of a checkout)

    def test_switch_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            lay = Layout(tmp)
            with mock.patch.dict(os.environ, {"NEUTRON_PACKAGED": "0"}):
                self.assertIsNone(lay.packaged())

    def test_never_the_users_own_data_folder(self):
        # ~/.local/bin/neutron -> ../share/neutron/packaged.json is the CLI's own data folder: never a package's.
        with tempfile.TemporaryDirectory() as tmp:
            data = os.path.join(tmp, "share", "neutron")
            os.makedirs(data)
            with open(os.path.join(data, "packaged.json"), "w") as f:
                json.dump(MARKER, f)
            cli = _exe(os.path.join(tmp, "bin", "neutron"))
            with mock.patch.object(N, "NEUTRON_DATA_DIR", data), mock.patch.object(N, "__file__", cli):
                self.assertIsNone(N._find_packaged_marker())

    def test_package_name_is_one_constant(self):
        self.assertEqual(N.PACKAGE_NAME, "neutron-collider")
        with mock.patch.object(N, "PACKAGED", {"channel": "nix-flake", "cli": "/x/bin/neutron"}):
            self.assertIn("(neutron-collider)", N.packaged_label())
            self.assertEqual(N.packaged_command("update"), "your package manager")


class MenuPath(unittest.TestCase):
    def test_unpackaged_is_unchanged(self):
        self.assertEqual(N.menu_path("%s/.local/bin" % N.HOME),
                         "%s/.local/bin:/usr/local/bin:/usr/bin:/bin" % N.HOME)

    def test_packaged_puts_the_packages_folder_first(self):
        with mock.patch.object(N, "PACKAGED", dict(MARKER, cli="/opt/x/usr/bin/neutron")):
            self.assertEqual(N.menu_path("/h/.local/bin"),
                             "/opt/x/usr/bin:/h/.local/bin:/usr/local/bin:/usr/bin:/bin")
        with mock.patch.object(N, "PACKAGED", dict(MARKER, cli="/usr/bin/neutron")):
            self.assertEqual(N.menu_path("/h/.local/bin"), "/usr/bin:/h/.local/bin:/usr/local/bin:/bin")

    def test_marker_menu_path_for_nixos(self):
        m = dict(MARKER, cli="/usr/bin/neutron",
                 menu_path=["/run/current-system/sw/bin", "~/.nix-profile/bin", "relative/ignored"])
        with mock.patch.object(N, "PACKAGED", m):
            self.assertEqual(N.menu_path("/h/.local/bin").split(":")[:2],
                             ["/run/current-system/sw/bin", os.path.join(N.HOME, ".nix-profile", "bin")])

    def test_every_menu_writer_uses_it(self):
        with open(_CLI, encoding="utf-8") as f:
            src = f.read()
        # The per-user PATH is spelled only where adopt recognizes the entries an earlier CLI wrote.
        self.assertEqual(src.count('"PATH=%s/.local/bin:/usr/local/bin:/usr/bin:/bin" % HOME'), 2)
        self.assertEqual(src.count('desktop_exec_arg("PATH=" + menu_path("%s/.local/bin" % HOME))'), 5)
        self.assertIn("path = menu_path(LOCAL_BIN)", src)


class MenuWriter(unittest.TestCase):
    """A real menu writer (the prefix's link entry) in both modes."""
    def _entry(self, packaged):
        with tempfile.TemporaryDirectory() as tmp:
            apps = os.path.join(tmp, "applications")
            st = contextlib.ExitStack()
            with st:
                if packaged:
                    st.enter_context(mock.patch.object(N, "PACKAGED", dict(MARKER, cli="/opt/pkg/bin/neutron")))
                st.enter_context(mock.patch.object(N, "APPS_DIR", apps))
                st.enter_context(mock.patch.object(N, "_prefix_link_entry_schemes_wanted", return_value=["foo"]))
                for k in ("refresh_desktop_caches", "_set_default_scheme_handlers", "xdg_mime_default"):
                    if hasattr(N, k):
                        st.enter_context(mock.patch.object(N, k, lambda *a, **kw: None))
                st.enter_context(mock.patch.object(N.subprocess, "run"))
                N.register_prefix_link_entry(os.path.join(tmp, "P"), "11.10-247")
                path = N._link_entry_path(os.path.join(tmp, "P"))
                with open(path) as f:
                    return next(l for l in f.read().splitlines() if l.startswith("Exec="))

    def test_paths(self):
        self.assertTrue(self._entry(False).startswith(
            "Exec=env PATH=%s/.local/bin:/usr/local/bin:/usr/bin:/bin " % N.HOME))
        self.assertTrue(self._entry(True).startswith(
            "Exec=env PATH=/opt/pkg/bin:%s/.local/bin:/usr/local/bin:/usr/bin:/bin " % N.HOME))


class VersionAndDoctor(unittest.TestCase):
    def test_version_names_the_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            lay = Layout(tmp)
            with mock.patch.object(N, "PACKAGED", lay.packaged()):
                out = N.version_info()
                text = N.version_text(out)
        self.assertEqual(out["mudhut"], "0.3.14")
        self.assertEqual(out["collider"], "0.1.21")
        self.assertEqual(out["installed_by"]["channel"], "aur")
        self.assertIn("Installed by   the aur package (neutron-collider-bin); update it with: paru -Syu", text)

    def test_unpackaged_version_has_no_such_line(self):
        out = N.version_info()
        self.assertNotIn("installed_by", out)
        self.assertEqual(len(N.version_text(out).splitlines()), 4)

    def test_doctor_header(self):
        checks = [{"name": "x", "ok": True}]
        self.assertNotIn("installed by", N.doctor_text(checks))
        with mock.patch.object(N, "PACKAGED", dict(MARKER, cli="/usr/bin/neutron")):
            self.assertIn("  installed by the aur package (neutron-collider-bin)", N.doctor_text(checks))

    def test_doctor_warns_about_a_shadowing_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            lay = Layout(tmp)
            home = PerUser(tmp)
            with home.patched(), mock.patch.object(N, "PACKAGED", lay.packaged()), \
                    mock.patch.object(N.shutil, "which", side_effect=lambda n, path=None: os.path.join(home.local_bin, n)):
                c = N._packaged_doctor_check()
        self.assertTrue(c["ok"])
        self.assertTrue(c["warning"])
        self.assertIn("is %s, not the package's" % os.path.join(home.local_bin, "neutron"), c["detail"])
        self.assertIn("moves it aside", c["detail"])


class NixFhs(unittest.TestCase):
    """The Nix package runs the CLI inside its FHS environment as /usr/bin/neutron, a folder users never see (NixOS:
    /usr/bin holds only `env`), with PATH = <its /usr/bin> + the user's PATH. Found in the NixOS 26.11 VM (pkgnix,
    12-11): the adopt hint said `/usr/bin/neutron setup --yes`, a command that does not exist there."""
    def _nix(self, tmp):
        lay = Layout(tmp)
        profile = os.path.join(tmp, "run", "current-system", "sw", "bin")
        for n in ("neutron", "mudhut"):
            _exe(os.path.join(profile, n))
        m = dict(lay.packaged(), menu_path=[profile, "~/.nix-profile/bin"])
        return lay, profile, m

    def test_hints_name_the_command_users_have(self):
        with tempfile.TemporaryDirectory() as tmp:
            lay, profile, m = self._nix(tmp)
            u = PerUser(tmp)
            with u.patched(), mock.patch.object(N, "PACKAGED", m):
                self.assertEqual(N.packaged_command_path(), os.path.join(profile, "neutron"))
                step = N._adopt_per_user_install(SimpleNamespace(json=True, yes=False))
                c = N._packaged_doctor_check()
        want = "`%s setup" % os.path.join(profile, "neutron")
        self.assertIn(want, step["detail"])
        self.assertIn(want, c["detail"])
        self.assertNotIn(lay.cli, step["detail"] + c["detail"])

    def test_without_menu_path_the_hint_is_the_packages_own_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            lay = Layout(tmp)
            with mock.patch.object(N, "PACKAGED", lay.packaged()):
                self.assertEqual(N.packaged_command_path(), lay.cli)
                self.assertIsNone(N._packaged_private_dir())

    def test_shadow_check_looks_past_the_private_usr_bin(self):
        with tempfile.TemporaryDirectory() as tmp:
            lay, profile, m = self._nix(tmp)
            u = PerUser(tmp)
            usr_bin = os.path.dirname(lay.cli)
            with u.patched(), mock.patch.object(N, "PACKAGED", m):
                self.assertEqual(N._packaged_private_dir(), usr_bin)
                with mock.patch.dict(os.environ, {"PATH": os.pathsep.join([usr_bin, u.local_bin, profile])}):
                    shadow = N._shadowing_commands()
                with mock.patch.dict(os.environ, {"PATH": os.pathsep.join([usr_bin, profile, u.local_bin])}):
                    clean = N._shadowing_commands()
        self.assertEqual(shadow, [("neutron", os.path.join(u.local_bin, "neutron"))])
        self.assertEqual(clean, [])


class PerUser:
    """An earlier per-user install in a fake home: links, copies, the AppImage, its menu entry, an app entry."""
    def __init__(self, tmp, collider_name="Neutron Collider"):   # the entry's name up to 1.0.0-beta.65
        self.home = os.path.join(tmp, "home")
        self.data = os.path.join(self.home, ".local", "share", "neutron")
        self.local_bin = os.path.join(self.home, ".local", "bin")
        self.bin = os.path.join(self.data, "bin")
        self.collider = os.path.join(self.data, "collider")
        self.apps = os.path.join(self.home, ".local", "share", "applications")
        self.aside = os.path.join(self.data, "replaced-by-package")
        for n in ("neutron", "mudhut"):
            _exe(os.path.join(self.bin, n))
        _exe(os.path.join(self.collider, "Collider.AppImage"))
        os.makedirs(self.local_bin)
        os.symlink(os.path.join(self.bin, "neutron"), os.path.join(self.local_bin, "neutron"))
        os.makedirs(self.apps)
        self.old_path = "PATH=%s/.local/bin:/usr/local/bin:/usr/bin:/bin" % N.HOME
        with open(os.path.join(self.apps, "neutron-collider.desktop"), "w") as f:   # as _collider_desktop_entry
            f.write("[Desktop Entry]\nName=%s\nExec=env %s %s\n"
                    % (collider_name, N.desktop_exec_arg(self.old_path), os.path.join(self.collider, "Collider.AppImage")))
        self.entry = os.path.join(self.apps, "neutron-photoshop.desktop")
        self.entry_text = ("[Desktop Entry]\nName=Photoshop\nExec=env %s NEUTRON_WINE_VERSION=11.10-247 neutron "
                           "launch photoshop --prefix /p\nIcon=x\n" % N.desktop_exec_arg(self.old_path))
        with open(self.entry, "w") as f:
            f.write(self.entry_text)
        self.runtime = os.path.join(self.data, "runtimes", "neutron-wine-11.10-247", "bin", "wine")
        _exe(self.runtime)

    def patched(self):
        st = contextlib.ExitStack()
        for k, v in (("NEUTRON_DATA_DIR", self.data), ("LOCAL_BIN", self.local_bin), ("NEUTRON_BIN_DIR", self.bin),
                     ("NEUTRON_COLLIDER_DIR", self.collider), ("APPS_DIR", self.apps),
                     ("PACKAGED_ASIDE_DIR", self.aside)):
            st.enter_context(mock.patch.object(N, k, v))
        st.enter_context(mock.patch.object(N, "refresh_desktop_caches", lambda *a: None))
        return st


class Adopt(unittest.TestCase):
    def test_moves_the_menu_entry_under_both_names(self):
        """Left behind, it would hide the package's entry (same file name) and start an AppImage that is gone."""
        for name in ("Neutron Collider", "Collider"):
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                lay = Layout(tmp)
                u = PerUser(tmp, name)
                entry = os.path.join(u.apps, "neutron-collider.desktop")
                with u.patched(), mock.patch.object(N, "PACKAGED", lay.packaged()):
                    step = N._adopt_per_user_install(SimpleNamespace(json=True, yes=True))
                self.assertIn(entry, step["moved"])
                self.assertFalse(os.path.lexists(entry))

    def test_recognizes_the_entry_setup_writes(self):
        """The name setup writes and the name the check knows can't drift apart."""
        with tempfile.TemporaryDirectory() as tmp:
            u = PerUser(tmp)
            entry = os.path.join(u.apps, "neutron-collider.desktop")
            os.unlink(entry)
            with u.patched():
                N._collider_desktop_entry(os.path.join(u.collider, "Collider.AppImage"))
                self.assertTrue(N._ours_collider_entry(entry))

    def test_leaves_an_entry_of_the_users_own(self):
        with tempfile.TemporaryDirectory() as tmp:
            u = PerUser(tmp, "Collider")
            entry = os.path.join(u.apps, "neutron-collider.desktop")
            for text in ("[Desktop Entry]\nName=Collider\nExec=/opt/mine/collider\n",
                         "[Desktop Entry]\nName=My Collider\nExec=%s/Collider.AppImage\n" % u.collider):
                with open(entry, "w") as f:
                    f.write(text)
                with u.patched():
                    self.assertFalse(N._ours_collider_entry(entry), text)

    def test_moves_aside_never_deletes(self):
        with tempfile.TemporaryDirectory() as tmp:
            lay = Layout(tmp)
            u = PerUser(tmp)
            own = _exe(os.path.join(u.local_bin, "mudhut"), "#!/bin/sh\n# the user's own wrapper\n")
            with u.patched(), mock.patch.object(N, "PACKAGED", lay.packaged()):
                found = N._per_user_copies()
                step = N._adopt_per_user_install(SimpleNamespace(json=True, yes=True))
            self.assertNotIn(own, found)                       # a file of the user's own is never ours
            self.assertTrue(os.path.isfile(own))
            self.assertEqual(step["status"], "adopted", step)
            self.assertTrue(step["ok"])
            self.assertEqual(len(step["moved"]), 5)            # link, CLI, mudhut, AppImage, Collider entry
            for src, dest in step["moved"].items():
                self.assertFalse(os.path.lexists(src))
                self.assertTrue(os.path.lexists(dest))
                self.assertTrue(dest.startswith(u.aside + os.sep))
            with open(os.path.join(os.path.dirname(next(iter(step["moved"].values()))), "moved.json")) as f:
                self.assertEqual(json.load(f)["moved"], step["moved"])
            self.assertTrue(os.path.isfile(u.runtime))         # runtimes stay
            with open(u.entry) as f:
                text = f.read()
            # Only the PATH in Exec changed.
            self.assertEqual(text, u.entry_text.replace(
                N.desktop_exec_arg(u.old_path), N.desktop_exec_arg("PATH=" + lay.usr + "/bin:"
                                                                   + u.old_path[len("PATH="):])))
            self.assertEqual(step["rewritten"], [u.entry])
            with u.patched(), mock.patch.object(N, "PACKAGED", lay.packaged()):
                self.assertIsNone(N._adopt_per_user_install(SimpleNamespace(json=True, yes=True)))   # done once

    def test_without_yes_only_says_what_it_would_do(self):
        with tempfile.TemporaryDirectory() as tmp:
            lay = Layout(tmp)
            u = PerUser(tmp)
            with u.patched(), mock.patch.object(N, "PACKAGED", lay.packaged()):
                step = N._adopt_per_user_install(SimpleNamespace(json=True, yes=False))
            self.assertEqual(step["status"], "waiting")
            self.assertIn("setup --yes", step["detail"])
            self.assertTrue(os.path.islink(os.path.join(u.local_bin, "neutron")))
            self.assertFalse(os.path.exists(u.aside))
            with open(u.entry) as f:
                self.assertEqual(f.read(), u.entry_text)

    def test_terminal_no_keeps_everything(self):
        with tempfile.TemporaryDirectory() as tmp:
            lay = Layout(tmp)
            u = PerUser(tmp)
            with u.patched(), mock.patch.object(N, "PACKAGED", lay.packaged()), \
                    mock.patch.object(N.sys.stdin, "isatty", return_value=True), \
                    mock.patch("builtins.input", return_value="n"), contextlib.redirect_stderr(io.StringIO()):
                step = N._adopt_per_user_install(SimpleNamespace(json=False, yes=False))
            self.assertEqual(step["status"], "kept")
            self.assertTrue(os.path.isfile(os.path.join(u.bin, "neutron")))


def _setup_mocks(stack, **over):
    """Everything cmd_setup touches outside the steps under test, faked; returns the mocks by name."""
    forbidden = AssertionError("must not run in packaged mode")
    m = {}
    patches = dict(
        _setup_checks=mock.Mock(return_value=([], [])),
        prereq_plan=mock.Mock(return_value={"missing": [], "packages": [], "command": None, "can_install": False,
                                            "how": None}),
        install_prereqs=mock.Mock(side_effect=forbidden), _enable_ntsync=mock.Mock(side_effect=forbidden),
        _install_cli=mock.Mock(side_effect=forbidden), _link_on_path=mock.Mock(side_effect=forbidden),
        _fetch_piece=mock.Mock(side_effect=forbidden), _collider_desktop_entry=mock.Mock(side_effect=forbidden),
        _gh_latest=mock.Mock(side_effect=forbidden),
        _install_runtime=mock.Mock(return_value=("11.10-247", "installed")),
        ms_fetch=mock.Mock(return_value={"ok": True, "fetched": [], "present": [1], "failed": {}}),
        ntsync_status=mock.Mock(return_value="available"), _kwin_home_rule_remove=mock.Mock(return_value=False),
        _record_start_menu_programs_everywhere=mock.Mock(return_value={}),
        _reprovision_prefixes=mock.Mock(return_value={"step": "prefixes", "ok": True, "moved": []}),
        _restore_kept_prefixes=mock.Mock(return_value=None), post_update_work=mock.Mock(return_value=None),
        neutron_prefixes=mock.Mock(return_value=[]), _prefixes_behind=mock.Mock(return_value=[]),
        _installed=mock.Mock(return_value={}), _save_installed=mock.Mock(), event=mock.Mock())
    patches.update(over)
    for k, v in patches.items():
        m[k] = stack.enter_context(mock.patch.object(N, k, v))
    stack.enter_context(mock.patch.object(N.subprocess, "run", wraps=N.subprocess.run))
    return m


def _args(**kw):
    return SimpleNamespace(**dict(dict(json=True, progress=False, from_dir=None, runtime_version=None,
                                       no_collider=False, no_mudhut=False, no_ntsync=False, yes=False,
                                       install_prereqs=False), **kw))


class PackagedSetup(unittest.TestCase):
    def _run(self, lay, updating=False, args=None, **over):
        out = io.StringIO()
        with contextlib.ExitStack() as st:
            st.enter_context(mock.patch.object(N, "PACKAGED", lay.packaged()))
            m = _setup_mocks(st, **over)
            st.enter_context(contextlib.redirect_stdout(out))
            st.enter_context(contextlib.redirect_stderr(io.StringIO()))
            rc = N.cmd_setup(args or _args(), updating=updating)
            calls = [c.args[0] for c in N.subprocess.run.call_args_list]
        return rc, json.loads(out.getvalue().strip().splitlines()[-1]), m, calls

    def test_setup_leaves_cli_mudhut_collider_to_the_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            lay = Layout(tmp)
            rc, res, m, calls = self._run(lay)
        self.assertEqual(rc, N.EX_OK, res)
        steps = {s["step"]: s for s in res["steps"]}
        self.assertEqual(steps["cli"]["status"], "package")
        self.assertIn("paru -Syu", steps["cli"]["note"])
        self.assertEqual(steps["mudhut"]["path"], lay.mudhut)
        self.assertEqual(steps["mudhut"]["accc"], "ready")
        self.assertEqual(steps["collider"]["path"], lay.collider)
        self.assertEqual(steps["neutron-wine"]["version"], "11.10-247")
        self.assertIn("next start", steps["ntsync"]["detail"])
        self.assertEqual(res["installed_by"]["package"], "neutron-collider-bin")
        self.assertEqual(calls, [[lay.mudhut, "accc"]])            # the package's Mud Hut; no sudo, no pkexec
        m["_install_runtime"].assert_called_once()
        m["ms_fetch"].assert_called_once()

    def test_update_moves_prefixes_and_never_fetches_the_programs(self):
        with tempfile.TemporaryDirectory() as tmp:
            lay = Layout(tmp)
            rc, res, m, calls = self._run(lay, updating=True, args=_args(from_dir=tmp))
        self.assertEqual(rc, N.EX_OK, res)
        m["_reprovision_prefixes"].assert_called_once()
        self.assertTrue(all(c[0] not in ("sudo", "pkexec") for c in calls))

    def test_missing_system_packages_are_reported_never_installed(self):
        plan = {"missing": ["the 32-bit C library"], "packages": ["lib32-glibc"],
                "command": "pacman -S --needed --noconfirm lib32-glibc", "can_install": True, "how": None}
        with tempfile.TemporaryDirectory() as tmp:
            lay = Layout(tmp)
            with contextlib.ExitStack() as st:
                st.enter_context(mock.patch.object(N, "PACKAGED", lay.packaged()))
                died = st.enter_context(mock.patch.object(N, "die", side_effect=Died))
                _setup_mocks(st, _setup_checks=mock.Mock(return_value=(["the 32-bit C library is missing"], [])),
                             prereq_plan=mock.Mock(return_value=dict(plan)))
                with self.assertRaises(Died):
                    N.cmd_setup(_args(install_prereqs=True, yes=True))
        payload = died.call_args.args[0]
        self.assertIsNone(payload["prereqs"]["command"])           # Collider would run it through pkexec
        self.assertFalse(payload["prereqs"]["can_install"])
        self.assertIn("neutron-collider-bin", payload["reason"])

    def test_min_cli_keeps_the_runtime_it_has(self):
        res = {"ok": False, "reason": "neutron-wine 11.10-260 needs Neutron CLI 1.0.0 or newer (this is x)",
               "min_cli": "1.0.0", "hint": "Update the Neutron package first, then run `neutron update` "
                                           "again. To update the package: paru -Syu"}
        with tempfile.TemporaryDirectory() as tmp:
            lay = Layout(tmp)
            rc, out, m, _ = self._run(lay, updating=True, args=_args(from_dir=tmp),
                                      _install_runtime=mock.Mock(side_effect=N.RuntimeNeedsNewerCli(res)),
                                      _installed=mock.Mock(return_value={"neutron_wine": "11.10-247"}),
                                      _installed_runtime_versions=mock.Mock(return_value=["11.10-247"]))
        self.assertEqual(rc, N.EX_OK, out)
        rt = next(s for s in out["steps"] if s["step"] == "neutron-wine")
        self.assertEqual((rt["version"], rt["status"]), ("11.10-247", "kept"))
        self.assertIn("paru -Syu", rt["note"])
        self.assertEqual(out["needs_newer_cli"]["min_cli"], "1.0.0")
        self.assertEqual(m["_reprovision_prefixes"].call_args.args[0], "11.10-247")


class MinCli(unittest.TestCase):
    def test_rule(self):
        self.assertIsNone(N._min_cli_problem({"version": "11.10-250"}))                  # absent: no constraint
        self.assertIsNone(N._min_cli_problem({"version": "11.10-250", "min_cli": N.CLI_VERSION}))
        self.assertIsNone(N._min_cli_problem({"version": "11.10-250", "min_cli": "1.0.0-beta.9"}))
        p = N._min_cli_problem({"version": "11.10-250", "min_cli": "v9.0.0"})
        self.assertEqual(p["min_cli"], "9.0.0")
        self.assertIn("neutron update", p["hint"])
        with mock.patch.object(N, "PACKAGED", dict(MARKER, cli="/usr/bin/neutron")):
            self.assertIn("To update the package: paru -Syu",
                          N._min_cli_problem({"version": "11.10-250", "min_cli": "9.0.0"})["hint"])

    def test_runtime_install_refuses_and_installs_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            man = os.path.join(tmp, "m.json")
            with open(man, "w") as f:
                json.dump({"version": "11.10-999", "sha256": "0" * 64, "min_cli": "9.0.0",
                           "url": "file://" + os.path.join(tmp, "nothing.tar.xz")}, f)
            rts = os.path.join(tmp, "runtimes")
            out = io.StringIO()
            with mock.patch.object(N, "NEUTRON_RUNTIMES_DIR", rts), contextlib.redirect_stdout(out), \
                    self.assertRaises(SystemExit):
                N.cmd_runtime_install(SimpleNamespace(version="11.10-999", repo=None, manifest=man, force=False,
                                                      json=True, show_progress=False, origin=None))
            res = json.loads(out.getvalue().strip().splitlines()[-1])
            self.assertEqual(res["min_cli"], "9.0.0")
            self.assertFalse(os.path.exists(os.path.join(rts, "neutron-wine-11.10-999")))


class Uninstall(unittest.TestCase):
    def _run(self, packaged):
        out = io.StringIO()
        with contextlib.ExitStack() as st:
            if packaged:
                st.enter_context(mock.patch.object(N, "PACKAGED", dict(MARKER, cli="/usr/bin/neutron")))
            for k in ("neutron_prefixes", "discover_prefixes"):
                st.enter_context(mock.patch.object(N, k, return_value=[]))
            st.enter_context(mock.patch.object(N, "_kwin_home_rule_remove", return_value=False))
            st.enter_context(mock.patch.object(N, "_is_kde", return_value=False))
            st.enter_context(mock.patch.object(N, "have", return_value=False))
            st.enter_context(contextlib.redirect_stdout(out))
            N.cmd_uninstall(SimpleNamespace(json=False, yes=True, delete_prefixes=False))
        return out.getvalue()

    def test_packaged_names_the_remove_command(self):
        self.assertIn("remove it with your package manager: sudo pacman -Rns neutron-collider-bin",
                      self._run(True))
        self.assertNotIn("package manager", self._run(False))


if __name__ == "__main__":
    unittest.main()
