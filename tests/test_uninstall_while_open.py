#!/usr/bin/env python3
"""`neutron uninstall` and `prefix remove` leave what is in use alone (2026-12-23).

  * uninstall that keeps the prefixes (the default) deleted the Wine runtime under open apps: only --delete-prefixes
    looked for them. Now both refuse while an app is open, close Adobe's leftover helpers first, and refuse while
    anything still runs from Neutron's runtimes.
  * a Mud Hut job holds `.mudhut/job.lock` for its whole length and `.mudhut/lock` only while it changes the prefix.
    Both commands looked at the second one, so they deleted a running job's downloads, or its prefix.

The "processes" are copies of `sleep`; nothing starts wine.

Run:  python3 tests/test_uninstall_while_open.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import fcntl
import json
import os
import shutil
import subprocess
import unittest

import test_runtime_prune_and_uninstall as base

PHOTOSHOP = "C:\\Program Files\\Adobe\\Adobe Photoshop 2026\\Photoshop.exe"
IPCBROKER = "C:\\Program Files (x86)\\Common Files\\Adobe\\Adobe Desktop Common\\IPCBox\\AdobeIPCBroker.exe"

HELPERS = (IPCBROKER, "C:\\Program Files (x86)\\Microsoft\\EdgeUpdate\\MicrosoftEdgeUpdate.exe",
           "C:\\Program Files (x86)\\Adobe\\Adobe Sync\\CoreSync\\CoreSync.exe",
           "C:\\Program Files\\Adobe\\Adobe Photoshop 2026\\Required\\CEPHtmlEngine.exe",
           "C:\\users\\artist\\AppData\\Local\\Wondershare\\Wondershare NativePush\\WsNativePushService.exe",
           "C:\\users\\artist\\AppData\\Local\\Wondershare\\Wondershare NativePush\\WsToastNotification.exe")


class Case(base.FakeHome):
    def setUp(self):
        super().setUp()
        self.wine = os.path.join(self.runtime("neutron-wine-11.10-256", 4000), "bin")
        self.adobe = self.prefix("Adobe", 4000)
        exe = os.path.join(self.adobe, "drive_c", *PHOTOSHOP[3:].split("\\"))
        os.makedirs(os.path.dirname(exe))
        open(exe, "wb").close()

    def run_from_runtime(self, argv0, prefix=None):
        """A process running from the runtime's loader, as every Wine process does."""
        loader = os.path.join(self.wine, "wine-preloader")
        if not os.path.exists(loader):
            shutil.copy("/usr/bin/sleep", loader)
        p = subprocess.Popen([argv0, "60"], executable=loader, env=dict(os.environ, WINEPREFIX=prefix or self.adobe))
        self.procs.append(p)
        return p

    def refused(self, *argv):
        rc, text = self.call("--json", *argv)
        self.assertEqual(rc, self.cli.EX_RUNNING, text)
        self.assertTrue(os.path.isdir(self.rt), "the runtime was deleted")
        self.assertTrue(os.path.isdir(self.adobe), "the prefix was removed")
        return json.loads(text)


class OpenApps(Case):
    def test_refused_while_an_app_is_open(self):
        app = self.run_from_runtime(PHOTOSHOP)
        for extra in ((), ("--delete-prefixes",)):
            out = self.refused("uninstall", "--yes", *extra)
            self.assertEqual(out["running"], ["photoshop"])
            self.assertIn("Photoshop in " + self.adobe, out["reason"])
        self.assertIsNone(app.poll())

    def test_leftover_helpers_are_closed_first(self):
        helper = self.run_from_runtime(IPCBROKER)
        rc, text = self.call("--json", "uninstall", "--yes")
        self.assertEqual(rc, 0, text)
        self.assertIsNotNone(helper.wait(timeout=5))
        self.assertFalse(os.path.exists(self.rt))
        self.assertTrue(os.path.isdir(self.adobe))

    def helpers_do_not_refuse(self, *argv):
        """Collider's uninstall moves each prefix to the trash with `prefix remove` first. Nobody can close these."""
        helpers = [self.run_from_runtime(e) for e in HELPERS]
        rc, text = self.call("--json", *argv)
        self.assertEqual(rc, 0, text)
        for h in helpers:
            self.assertIsNotNone(h.wait(timeout=5))

    def test_helpers_without_a_window_do_not_refuse_the_removal(self):
        self.helpers_do_not_refuse("prefix", "remove", self.adobe, "--yes")
        self.assertFalse(os.path.isdir(self.adobe))

    def test_helpers_without_a_window_do_not_refuse_the_uninstall(self):
        self.helpers_do_not_refuse("uninstall", "--yes")
        self.assertTrue(os.path.isdir(self.adobe))

    def test_what_the_user_can_have_open_refuses_the_removal(self):
        for exe in (PHOTOSHOP, "C:\\Program Files\\Adobe\\Adobe Creative Cloud\\ACC\\Creative Cloud.exe",
                    "C:\\Program Files (x86)\\Adobe\\Acrobat Reader DC\\Reader\\AcroRd32.exe", "C:\\Tool\\tool.exe",
                    "C:\\windows\\system32\\winecfg.exe"):
            app = self.run_from_runtime(exe)
            out = self.refused("prefix", "remove", self.adobe, "--yes")
            self.assertEqual(out["running"], [exe.rsplit("\\", 1)[-1]])
            self.assertIn("neutron teardown --prefix " + self.adobe, out["reason"])
            self.assertIsNone(app.poll())
            app.kill()
            app.wait()

    def test_a_refusal_says_how_to_close_what_has_no_window(self):
        self.run_from_runtime("C:\\Program Files\\Maker\\Service\\MakerService.exe")
        self.assertIn("If it has no window, `neutron teardown --prefix " + self.adobe,
                      self.refused("uninstall", "--yes")["reason"])

    def test_refused_while_another_prefix_runs_on_the_runtime(self):
        """A prefix Neutron did not record: nothing in it is closed, and its Wine is not deleted."""
        by_hand = os.path.join(self.home, "by-hand")
        app = self.run_from_runtime("C:\\Tool\\tool.exe", prefix=by_hand)
        out = self.refused("uninstall", "--yes")
        self.assertEqual(out["running"], ["tool.exe"])
        self.assertIn("neutron teardown --prefix " + by_hand, out["reason"])
        self.assertIsNone(app.poll())

    def test_the_plan_is_shown_with_an_app_open(self):
        self.run_from_runtime(PHOTOSHOP)
        rc, text = self.call("--json", "uninstall")
        self.assertEqual(rc, self.cli.EX_FAIL)
        self.assertIn(self.rt, json.loads(text)["remove"])


class MudHutDownloading(Case):
    """Mud Hut is downloading: it holds job.lock, not lock, and the apps may be used meanwhile."""

    def hold(self, prefix, exe="/usr/bin/sleep"):
        d = os.path.join(prefix, ".mudhut")
        os.makedirs(d)
        with open(os.path.join(d, "state.json"), "w") as f:
            json.dump({"in_progress": {"pid": 1, "command": "install", "apps": ["photoshop"],
                                       "prefix_held": False}}, f)
        open(os.path.join(d, "lock"), "w").close()                     # as an earlier job left it
        with open(os.path.join(d, "job.lock"), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.procs.append(subprocess.Popen([exe, "60"], pass_fds=[lock.fileno()],
                                               env=dict(os.environ, **self.env)))

    def test_uninstall_refuses(self):
        cache = os.path.join(self.env["XDG_CACHE_HOME"], "mudhut", "PHSP-27.0-win64")
        os.makedirs(cache)
        self.hold(self.adobe)
        out = self.refused("uninstall", "--yes")
        self.assertIn("Mud Hut is working", out["reason"])
        self.assertEqual(out["mudhut"][0]["apps"], ["photoshop"])
        self.assertTrue(os.path.isdir(cache))

    def test_prefix_remove_refuses(self):
        self.hold(self.adobe)
        out = self.refused("prefix", "remove", self.adobe, "--yes")
        self.assertIn("being installed", out["reason"])
        self.assertTrue(out["reason"].endswith("then remove the prefix."), out["reason"])

    def test_the_apps_can_still_be_opened(self):
        self.hold(self.adobe)
        self.assertIsNone(self.cli.mudhut_busy(self.adobe))

    def test_an_ended_job_does_not_count(self):
        self.hold(self.adobe)
        self.stop_procs()
        self.procs.clear()
        rc, text = self.call("--json", "uninstall", "--yes")
        self.assertEqual(rc, 0, text)

    def test_a_first_install_into_a_prefix_not_recorded_yet(self):
        mudhut = os.path.join(self.cli.NEUTRON_DATA_DIR, "bin", "mudhut")
        os.makedirs(os.path.dirname(mudhut), exist_ok=True)
        shutil.copy("/usr/bin/sleep", mudhut)
        self.hold(os.path.join(self.home, "Neutron-Prefixes", "New"), exe=mudhut)
        out = self.refused("uninstall", "--yes")
        self.assertIn("Mud Hut is working", out["reason"])

    def test_a_packaged_mud_hut_between_two_downloads(self):
        mudhut = os.path.join(self.home, "usr", "bin", "mudhut")
        os.makedirs(os.path.dirname(mudhut))
        shutil.copy("/usr/bin/sleep", mudhut)
        self.hold(os.path.join(self.home, "Neutron-Prefixes", "New"), exe=mudhut)
        self.assertIn("Mud Hut is working", self.refused("uninstall", "--yes")["reason"])

    def test_a_mud_hut_with_another_cache_folder_is_not_ours(self):
        mudhut = os.path.join(self.home, "usr", "bin", "mudhut")
        os.makedirs(os.path.dirname(mudhut))
        shutil.copy("/usr/bin/sleep", mudhut)
        self.env = dict(self.env, XDG_CACHE_HOME=os.path.join(self.home, "elsewhere"))
        self.hold(os.path.join(self.home, "Other"), exe=mudhut)
        self.assertFalse(self.cli._mudhut_at_work())

    def test_a_download_with_a_packaged_mud_hut(self):
        """/usr/bin/mudhut: known by the download it has open."""
        cache = os.path.join(self.env["XDG_CACHE_HOME"], "mudhut", "PHSP-27.0-win64")
        os.makedirs(cache)
        with open(os.path.join(cache, "package.zip.part"), "w") as f:
            self.procs.append(subprocess.Popen(["/usr/bin/sleep", "60"], stdout=f))
        self.assertIn("Mud Hut is working", self.refused("uninstall", "--yes")["reason"])


if __name__ == "__main__":
    unittest.main()
