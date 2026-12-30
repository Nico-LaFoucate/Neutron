#!/usr/bin/env python3
"""`neutron update` and `neutron setup` keep a Mud Hut or Collider newer than the latest release (2026-12-30, cli65).

Someone puts a test version of Mud Hut or Collider in place by hand; installed.json still names the one before. Update
compared only that record with the latest release and replaced the newer file with the older release, without a word.
It now asks the file for its version (`--version`, which both have always answered) and keeps a newer one, as it does
for the CLI itself.

Run (from tests/):  python3 test_update_keeps_newer_pieces.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import contextlib
import io
import json
import os
import shutil
import tempfile
import types
import unittest
from unittest import mock

import test_programs as tp

LATEST = {"Mud-Hut": "0.3.17", "Collider": "0.1.27"}


class NewerPieces(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="neutron-pieces-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.env = {"HOME": self.home, "XDG_DATA_HOME": os.path.join(self.home, ".local", "share"),
                    "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
                    "XDG_CACHE_HOME": os.path.join(self.home, ".cache"),
                    "WAYLAND_DISPLAY": "wayland-test", "DISPLAY": ":99"}
        self.cli = tp._load_cli(self.env)
        self.mudhut = os.path.join(self.cli.NEUTRON_BIN_DIR, "mudhut")
        self.collider = os.path.join(self.cli.NEUTRON_COLLIDER_DIR, "Collider.AppImage")

    def put(self, path, says, code=0):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write('#!/bin/sh\n[ "$1" = --version ] || exit 0\n'
                    '[ -z "$WAYLAND_DISPLAY$DISPLAY" ] || echo "opened a window"\n'
                    "echo '%s'\nexit %d\n" % (says, code))
        os.chmod(path, 0o755)

    def run_setup(self, inst, updating=True, latest=LATEST, from_dir=None):
        """cmd_setup with Mud Hut and Collider only; returns {step: its result}, and the pieces it downloaded."""
        args = types.SimpleNamespace(json=True, install_prereqs=False, yes=False, from_dir=from_dir, no_ntsync=True,
                                     no_mudhut=False, no_collider=False, runtime_version=None, progress=False)
        fetched, self.saved, out = [], {}, io.StringIO()

        def fetch(piece, dest, _json, src=None):
            fetched.append(piece)
            v = None if src else latest[{"mudhut": "Mud-Hut", "collider": "Collider"}[piece]]
            self.put(dest, {"mudhut": "mudhut ", "collider": "Collider "}[piece] + (v or "0.0.1"))
            return v
        with contextlib.ExitStack() as st, contextlib.redirect_stdout(out):
            st.enter_context(mock.patch.dict(os.environ, {**self.env, "NEUTRON_POST_UPDATE": "0"}))
            for name, new in {
                    "_setup_checks": lambda: ([], []), "prereq_plan": lambda *_a: {}, "_plan_with_ntsync": lambda *_a: {},
                    "_installed": lambda: dict(inst), "_save_installed": self.saved.update,
                    "_gh_latest": lambda r: {"version": latest.get(r, self.cli.CLI_VERSION), "assets": {}},
                    "_fetch_piece": fetch, "_install_cli": lambda _j: ("/x/neutron", self.cli.CLI_VERSION),
                    "_install_runtime": lambda *_a: ("11.10-278", "already-installed"),
                    "ms_fetch": lambda *_a, **_k: {"ok": True, "fetched": [], "present": []},
                    "_kwin_home_rule_remove": lambda: False, "refresh_desktop_caches": lambda *_a: {}}.items():
                st.enter_context(mock.patch.object(self.cli, name, new))
            self.cli.cmd_setup(args, updating=updating)
        steps = json.loads(out.getvalue())["steps"]
        return {s["step"]: s for s in steps}, fetched

    def test_a_newer_one_put_there_by_hand_is_kept_and_named(self):
        self.put(self.mudhut, "mudhut 0.3.18 build 1445b64 (2026-12-29 22:36)")
        self.put(self.collider, "Collider 0.1.28")
        for updating in (True, False):
            for recorded in ({"mudhut": "0.3.16", "collider": "0.1.26"}, {"mudhut": "0.3.17", "collider": "0.1.27"}, {}):
                steps, fetched = self.run_setup(recorded, updating)
                self.assertEqual(fetched, [], "a newer version was replaced by the latest release")
                self.assertEqual((steps["mudhut"]["version"], steps["collider"]["version"]), ("0.3.18", "0.1.28"))
                self.assertEqual(steps["mudhut"]["note"], "kept: newer than the latest release (0.3.17)")
                self.assertEqual(steps["collider"]["note"], "kept: newer than the latest release (0.1.27)")
                self.assertEqual((self.saved["mudhut"], self.saved["collider"]), ("0.3.18", "0.1.28"))

    def test_an_older_one_is_updated(self):
        self.put(self.mudhut, "mudhut 0.3.16")
        self.put(self.collider, "Collider 0.1.26")
        for recorded in ({"mudhut": "0.3.16", "collider": "0.1.26"}, {"mudhut": "0.3.18", "collider": "0.1.28"}):
            steps, fetched = self.run_setup(recorded)
            self.assertEqual(fetched, ["mudhut", "collider"])
            self.assertEqual((steps["mudhut"]["version"], steps["collider"]["version"]), ("0.3.17", "0.1.27"))
            self.assertNotIn("note", steps["mudhut"])

    def test_the_latest_one_is_not_downloaded_again(self):
        self.put(self.mudhut, "mudhut 0.3.17 build 1445b64 (2026-12-29 22:36)")
        self.put(self.collider, "Collider 0.1.27")
        _steps, fetched = self.run_setup({"mudhut": "0.3.17", "collider": "0.1.27"})
        self.assertEqual(fetched, [])
        # a test build of the version that has come out since (the record is older): the release replaces it
        _steps, fetched = self.run_setup({"mudhut": "0.3.16", "collider": "0.1.26"})
        self.assertEqual(fetched, ["mudhut", "collider"])

    def test_one_that_gives_no_version_goes_by_the_record(self):
        for says, code in (("Collider 0.1.99", 1), ("no version here", 0), ("libfoo.so.1.2.3 is missing", 0)):
            self.put(self.mudhut, says, code)
            self.put(self.collider, says, code)
            self.assertEqual(self.run_setup({"mudhut": "0.3.17", "collider": "0.1.27"})[1], [])
            self.put(self.mudhut, says, code)
            self.put(self.collider, says, code)
            self.assertEqual(self.run_setup({"mudhut": "0.3.16", "collider": "0.1.26"})[1], ["mudhut", "collider"])

    def test_missing_ones_are_installed(self):
        self.assertEqual(self.run_setup({"mudhut": "0.3.17", "collider": "0.1.27"})[1], ["mudhut", "collider"])

    def test_a_folder_named_by_hand_wins(self):
        self.put(self.mudhut, "mudhut 0.3.18")
        self.put(self.collider, "Collider 0.1.28")
        self.assertEqual(self.run_setup({}, from_dir=self.home)[1], ["mudhut", "collider"])


if __name__ == "__main__":
    unittest.main()
