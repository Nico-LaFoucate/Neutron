"""A prefix `neutron uninstall` keeps is still whole, and the next setup brings it back (vme2e2, 2026-11-29).

A prefix whose Adobe install brought no WebView2 gets Microsoft's, downloaded once into
~/.local/share/neutron/microsoft/webview2/<version> and LINKED into the prefix's EdgeWebView\\Application\\<version>.
Uninstall deleted that folder with the prefix kept, and setup did not touch kept prefixes, so after uninstall + setup
`neutron doctor` said PROBLEM webview2 (no registered WebView2 runtime: Adobe's sign-in window blank) on Ubuntu and
Fedora. Now:
  * uninstall keeping prefixes keeps what they link to (only that: the rest of microsoft/ goes) and the record that
    they are Neutron's (prefixes.json); deleting the prefixes deletes both as before;
  * setup and update provision again every prefix whose link dangles (an older uninstall, or the folder deleted by
    hand), found even with no record; and the first setup after an uninstall provisions the recorded prefixes again
    (their menu entries went with the uninstall).
Run:  python3 tests/test_uninstall_keeps_prefix_pieces.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
WV = "154.0.4258.62"


def _load_cli(env):
    with mock.patch.dict(os.environ, env):
        os.environ.pop("NEUTRON_WINE_VERSION", None)
        os.environ.pop("NEUTRON_WINE", None)
        spec = importlib.util.spec_from_loader(
            "neutron_cli_kept", importlib.machinery.SourceFileLoader("neutron_cli_kept", _CLI))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod


class Base(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="neutron-kept-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.env = {"HOME": self.home, "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
                    "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
                    "XDG_CACHE_HOME": os.path.join(self.home, ".cache")}
        self.cli = _load_cli(self.env)
        for name in ("_running_app_ids", "_running_program_ids", "_third_party_names"):
            p = mock.patch.object(self.cli, name, lambda _p: [])
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(self.cli, "mudhut_busy", lambda _p: None)
        p.start()
        self.addCleanup(p.stop)

    def shared_webview2(self):
        d = os.path.join(self.cli.MICROSOFT_DIR, "webview2", WV)
        os.makedirs(d)
        open(os.path.join(d, "msedgewebview2.exe"), "w").close()
        files = os.path.join(self.cli.MICROSOFT_DIR, "files")
        os.makedirs(files)
        open(os.path.join(files, "0" * 64), "w").close()
        return d

    def prefix(self, name, record=True, link_to=None):
        p = os.path.join(self.home, "Neutron-Prefixes", name)
        app = os.path.join(p, "drive_c", "Program Files (x86)", "Microsoft", "EdgeWebView", "Application")
        os.makedirs(app)
        if link_to:
            os.symlink(link_to, os.path.join(app, WV))          # what register_webview2 writes
        if record:
            self.cli.remember_prefix(p)
        return os.path.realpath(p)

    def webview2_of(self, p):
        return self.cli._webview2_version(os.path.join(p, "drive_c", "Program Files (x86)", "Microsoft",
                                                       "EdgeWebView", "Application"))

    def call(self, *argv):
        args = self.cli.build_parser().parse_args(list(argv))
        buf = io.StringIO()
        with mock.patch.dict(os.environ, self.env), redirect_stdout(buf):
            os.environ.pop("NEUTRON_WINE_VERSION", None)
            try:
                rc = args.func(args)
            except SystemExit as e:
                rc = e.code
        return rc, buf.getvalue()


class Uninstall(Base):
    def test_a_kept_prefix_keeps_its_webview2(self):
        shared = self.shared_webview2()
        p = self.prefix("Adobe", link_to=shared)
        self.assertEqual(self.webview2_of(p), WV)
        rc, text = self.call("--json", "uninstall", "--yes")
        self.assertEqual(rc, 0, text)
        out = json.loads(text)
        self.assertTrue(os.path.isdir(shared), "the shared WebView2 a kept prefix links to was deleted")
        self.assertEqual(self.webview2_of(p), WV)
        self.assertIn(shared, out["kept_for_your_prefixes"])
        # only what the prefix links to: the Microsoft downloads go
        self.assertFalse(os.path.exists(os.path.join(self.cli.MICROSOFT_DIR, "files")))
        # the record stays with the prefix, so the next setup finds it
        self.assertEqual(self.cli.neutron_prefixes(), [p])

    def test_deleting_the_prefixes_deletes_their_pieces(self):
        shared = self.shared_webview2()
        p = self.prefix("Adobe", link_to=shared)
        rc, text = self.call("--json", "uninstall", "--yes", "--delete-prefixes")
        self.assertEqual(rc, 0, text)
        self.assertFalse(os.path.exists(p))
        self.assertFalse(os.path.exists(self.cli.MICROSOFT_DIR))
        self.assertFalse(os.path.exists(self.cli.NEUTRON_PREFIXES_JSON))

    def test_a_prefix_whose_drive_is_away_keeps_its_pieces(self):
        # N10: the drive is not connected during the uninstall.
        for delete in ([], ["--delete-prefixes"]):
            with self.subTest(delete=delete):
                self.setUp()
                shared = self.shared_webview2()
                p = self.prefix("Adobe", link_to=shared)
                here = self.prefix("Here")
                away = os.path.join(self.home, "a", "b", "away")
                shutil.move(p, away)
                rc, text = self.call("--json", "uninstall", *delete)
                plan = json.loads(text)
                self.assertEqual(plan["prefixes_not_there"], [p])
                self.assertIn(os.path.dirname(shared), plan["kept_for_your_prefixes"])
                self.assertNotIn(self.cli.MICROSOFT_DIR, plan["remove"])
                rc, text = self.call("--json", "uninstall", "--yes", *delete)
                self.assertEqual(rc, 0, text)
                self.assertEqual(json.loads(text)["prefixes_not_there"], [p])
                self.assertTrue(os.path.isdir(shared))
                self.assertFalse(os.path.exists(os.path.join(self.cli.MICROSOFT_DIR, "files")))
                self.assertEqual(os.path.exists(here), not delete)
                self.assertEqual(self.cli._recorded_prefixes(), [p] if delete else [p, here])
                shutil.move(away, p)                                   # connected again: whole, and still Neutron's
                self.assertEqual(self.webview2_of(p), WV)
                self.assertIn(p, self.cli.neutron_prefixes())

    def test_a_prefix_only_its_menu_entry_names_is_recorded_when_its_drive_is_away(self):
        os.makedirs(self.cli.APPS_DIR)
        gone = os.path.join(self.home, "disk", "Adobe")
        entry = os.path.join(self.cli.APPS_DIR, "neutron-photoshop-adobe.desktop")
        with open(entry, "w") as f:
            f.write("[Desktop Entry]\nExec=neutron launch photoshop --prefix %s\n" % gone)
        rc, text = self.call("--json", "uninstall", "--yes")
        self.assertEqual(rc, 0, text)
        self.assertFalse(os.path.exists(entry))
        self.assertEqual(self.cli._recorded_prefixes(), [gone])

    def test_the_users_own_neutron_named_entry_and_icon_stay(self):
        # Uninstall globbed neutron-*.desktop / neutron-*.png with no
        # ownership check, so a user's own launcher/icon was deleted too.
        os.makedirs(self.cli.APPS_DIR)
        own = os.path.join(self.cli.APPS_DIR, "neutron-my-own-app.desktop")
        with open(own, "w") as f:
            f.write("[Desktop Entry]\nExec=/bin/true\nIcon=neutron-my-own\n")
        icon_dir = os.path.join(self.cli.DATA_HOME, "icons", "hicolor", "48x48", "apps")
        os.makedirs(icon_dir)
        icon = os.path.join(icon_dir, "neutron-my-own.png")
        open(icon, "w").close()
        rc, text = self.call("--json", "uninstall")
        self.assertNotIn(own, text)
        self.assertNotIn(icon, text)
        rc, text = self.call("--json", "uninstall", "--yes")
        self.assertEqual(rc, 0, text)
        self.assertTrue(os.path.exists(own))
        self.assertTrue(os.path.exists(icon))

    def test_neutrons_own_unnamed_icons_go_but_the_users_stays(self):
        # Older versions wrote neutron-<app>.png (and neutron-collider.png)
        # icons no menu entry names anymore: still Neutron's to remove,
        # while a user's own neutron-my-own.png stays.
        icon_dir = os.path.join(self.cli.DATA_HOME, "icons", "hicolor", "48x48", "apps")
        os.makedirs(icon_dir)
        icons = {}
        for name in ("neutron-photoshop.png", "neutron-collider.png", "neutron-my-own.png"):
            icons[name] = os.path.join(icon_dir, name)
            open(icons[name], "w").close()
        rc, text = self.call("--json", "uninstall")
        self.assertIn(icons["neutron-photoshop.png"], text)
        self.assertIn(icons["neutron-collider.png"], text)
        self.assertNotIn(icons["neutron-my-own.png"], text)
        rc, text = self.call("--json", "uninstall", "--yes")
        self.assertEqual(rc, 0, text)
        self.assertFalse(os.path.exists(icons["neutron-photoshop.png"]))
        self.assertFalse(os.path.exists(icons["neutron-collider.png"]))
        self.assertTrue(os.path.exists(icons["neutron-my-own.png"]))

    def test_no_prefix_no_leftovers(self):
        self.shared_webview2()
        rc, text = self.call("--json", "uninstall", "--yes")
        self.assertEqual(rc, 0, text)
        self.assertFalse(os.path.exists(self.cli.MICROSOFT_DIR))
        self.assertEqual(json.loads(text)["kept_for_your_prefixes"], [])

    def test_the_plan_names_what_stays(self):
        shared = self.shared_webview2()
        self.prefix("Adobe", link_to=shared)
        rc, text = self.call("--json", "uninstall")                 # no --yes: the plan, nothing removed
        plan = json.loads(text)
        self.assertNotIn(self.cli.MICROSOFT_DIR, plan["remove"])
        self.assertIn(os.path.join(self.cli.MICROSOFT_DIR, "files"), plan["remove"])
        self.assertIn(shared, plan["kept_for_your_prefixes"])


class Setup(Base):
    VER = "11.10-234"

    def run_setup(self, *extra, command="setup", runtime=None, failing=()):
        """`runtime` raises instead of the runtime install; provisioning a prefix in `failing` fails."""
        runs = []
        real_run = self.cli.subprocess.run

        def run(cmd, *a, **k):
            if "provision" in cmd:
                runs.append((cmd[-1], (k.get("env") or {}).get("NEUTRON_WINE_VERSION")))
                return mock.Mock(returncode=1 if cmd[-1] in failing else 0)
            return real_run(cmd, *a, **k)

        def install_runtime(_args, _src, _ver):
            if runtime:
                raise runtime
            w = os.path.join(self.cli.NEUTRON_RUNTIMES_DIR, f"neutron-wine-{self.VER}", "bin")
            os.makedirs(w, exist_ok=True)
            with open(os.path.join(w, "wine"), "w") as f:
                f.write("#!/bin/sh\n")
            return self.VER, "installed"

        with mock.patch.object(self.cli, "_setup_checks", lambda: ([], [])), \
                mock.patch.object(self.cli, "prereq_plan", lambda: {"missing": [], "can_install": False}), \
                mock.patch.object(self.cli, "_plan_with_ntsync", lambda plan, _a: plan), \
                mock.patch.object(self.cli, "_install_cli", lambda _j: ("/x/neutron", "test")), \
                mock.patch.object(self.cli, "_link_on_path", lambda *_a: "ok"), \
                mock.patch.object(self.cli, "_install_runtime", install_runtime), \
                mock.patch.object(self.cli, "_gh_latest", lambda _r: {"version": self.cli.CLI_VERSION, "assets": {}}), \
                mock.patch.object(self.cli, "ms_fetch", lambda *_a, **_k: {"ok": True, "fetched": [], "present": []}), \
                mock.patch.object(self.cli, "post_update_work", lambda **_k: None), \
                mock.patch.object(self.cli.subprocess, "run", run):
            rc, text = self.call("--json", command, "--no-mudhut", "--no-collider", "--no-ntsync", *extra)
        return rc, json.loads(text.strip().splitlines()[-1]), runs

    def test_a_prefix_whose_webview2_was_deleted_is_provisioned_again(self):
        # The vme2e2 state: an older uninstall deleted the shared copy AND the record; the prefix was kept.
        p = self.prefix("Adobe", record=False, link_to=os.path.join(self.cli.MICROSOFT_DIR, "webview2", WV))
        self.prefix("SomeoneElses", record=False)                 # a wine prefix Neutron never provisioned
        self.assertIsNone(self.webview2_of(p))
        rc, out, runs = self.run_setup()
        self.assertEqual(rc, 0, out)
        self.assertEqual(runs, [(p, self.VER)])
        step = [s for s in out["steps"] if s["step"] == "kept_prefixes"][0]
        self.assertEqual(step["restored"], [p])

    def test_the_first_setup_after_an_uninstall_restores_the_kept_prefixes(self):
        shared = self.shared_webview2()
        p = self.prefix("Adobe", link_to=shared)
        rc, text = self.call("--json", "uninstall", "--yes")
        self.assertEqual(rc, 0, text)
        rc, out, runs = self.run_setup()
        self.assertEqual(rc, 0, out)
        self.assertEqual(runs, [(p, self.VER)])                   # menu entries, file types: provision again

    def uninstalled(self, *names):
        ps = [self.prefix(n) for n in names]
        rc, text = self.call("--json", "uninstall", "--yes")
        self.assertEqual(rc, 0, text)
        return ps

    def test_the_restore_waits_for_a_setup_that_has_a_runtime(self):
        # N35: the first setup's runtime download fails; "Run `neutron setup` again" must still restore the prefixes.
        p, = self.uninstalled("Adobe")
        rc, _out, runs = self.run_setup(runtime=RuntimeError("download failed"))
        self.assertEqual((rc, runs), (1, []))
        rc, out, runs = self.run_setup()
        self.assertEqual((rc, runs), (0, [(p, self.VER)]), out)
        self.assertEqual(self.run_setup()[2], [], "restored once, not at every setup")

    def test_only_what_was_not_restored_is_tried_again(self):
        p, busy, bad = self.uninstalled("Adobe", "Busy", "Failing")
        with mock.patch.object(self.cli, "_running_app_ids", lambda q: ["photoshop"] if q == busy else []):
            _rc, _out, runs = self.run_setup(failing=[bad])
        self.assertEqual([r[0] for r in runs], [p, bad])
        _rc, _out, runs = self.run_setup(command="update")               # `update` does it as well
        self.assertEqual([r[0] for r in runs], [busy, bad])
        self.assertEqual(self.run_setup()[2], [])

    def test_a_prefix_whose_drive_was_away_is_restored_when_it_is_back(self):
        p, = self.uninstalled("Adobe")
        away = os.path.join(self.home, "a", "b", "away")
        shutil.move(p, away)
        self.assertEqual(self.run_setup()[2], [])
        shutil.move(away, p)
        self.assertEqual(self.run_setup()[2], [(p, self.VER)])

    def test_a_whole_prefix_is_left_alone(self):
        shared = self.shared_webview2()
        self.prefix("Adobe", link_to=shared)
        with open(self.cli.NEUTRON_INSTALLED_JSON, "w") as f:      # setup ran before; no uninstall since
            json.dump({"installed_at": "2026-11-01T00:00:00"}, f)
        rc, out, runs = self.run_setup()
        self.assertEqual(rc, 0, out)
        self.assertEqual(runs, [])
        self.assertFalse([s for s in out["steps"] if s["step"] == "kept_prefixes"])

    def test_update_restores_it_too(self):
        p = self.prefix("Adobe", record=False, link_to=os.path.join(self.cli.MICROSOFT_DIR, "webview2", WV))
        os.makedirs(self.cli.NEUTRON_DATA_DIR, exist_ok=True)
        with open(self.cli.NEUTRON_INSTALLED_JSON, "w") as f:
            json.dump({"installed_at": "2026-11-01T00:00:00", "neutron_wine": self.VER}, f)
        rc, out, runs = self.run_setup(command="update")
        self.assertEqual(rc, 0, out)
        self.assertEqual(runs, [(p, self.VER)])

    def test_a_running_app_postpones_it(self):
        p = self.prefix("Adobe", record=False, link_to=os.path.join(self.cli.MICROSOFT_DIR, "webview2", WV))
        with mock.patch.object(self.cli, "_running_app_ids", lambda _p: ["photoshop"]):
            rc, out, runs = self.run_setup()
        self.assertEqual(runs, [])
        step = [s for s in out["steps"] if s["step"] == "kept_prefixes"][0]
        self.assertEqual(step["skipped"], [{"prefix": p, "running": ["photoshop"]}])


class Links(Base):
    def test_only_links_into_the_data_folder_count(self):
        shared = self.shared_webview2()
        p = self.prefix("Adobe", link_to=shared)
        app = os.path.dirname(os.path.join(p, "drive_c", "Program Files (x86)", "Microsoft", "EdgeWebView",
                                           "Application", WV))
        os.symlink("../../../../Program Files/Common Files/Adobe/Microsoft/EdgeWebView", os.path.join(app, "1.2.3.4"))
        self.assertEqual(self.cli._prefix_shared_links(p), [(os.path.join(app, WV), os.path.realpath(shared))])
        self.assertEqual(self.cli._prefix_missing_shared(p), [])
        shutil.rmtree(os.path.join(self.cli.MICROSOFT_DIR, "webview2"))
        self.assertEqual(self.cli._prefix_missing_shared(p), [os.path.realpath(shared)])


class Register(Base):
    def test_a_dangling_link_is_replaced_by_the_copy_staged_now(self):
        # The shared copy was deleted and Microsoft now serves a newer version: provisioning links that one and drops
        # the dangling link, so the prefix is not found needing a restore at every setup.
        p = self.prefix("Adobe", link_to=os.path.join(self.cli.MICROSOFT_DIR, "webview2", WV))
        new = os.path.join(self.cli.MICROSOFT_DIR, "webview2", "154.0.4258.99")
        os.makedirs(new)
        open(os.path.join(new, "msedgewebview2.exe"), "w").close()
        imports = []
        with mock.patch.object(self.cli, "reg_import", lambda _w, _p, sections, tag: imports.append(sections)):
            version, source = self.cli.register_webview2("/x/wine", p)
        self.assertEqual((version, source), ("154.0.4258.99", "microsoft"))
        self.assertEqual(self.cli._prefix_missing_shared(p), [])
        self.assertEqual(self.webview2_of(p), "154.0.4258.99")
        self.assertEqual(len(imports), 1)


if __name__ == "__main__":
    unittest.main()
