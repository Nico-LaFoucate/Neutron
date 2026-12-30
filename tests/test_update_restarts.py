#!/usr/bin/env python3
"""`neutron update` goes on with the new Neutron once it has installed it (2026-12-30, cli65).

Update replaced the CLI and finished with the old one's code: prefixes were moved by the previous release, and what the
new release adds or fixes waited for the next command. It now starts the new file in its own place (same process, same
arguments), once. Here two copies of the real CLI, 1.0.0-beta.1 and 1.0.0-beta.2, with the pieces that download or
start wine replaced, run as real processes.

Run (from tests/):  python3 test_update_restarts.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

_CLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
OLD, NEW = "1.0.0-beta.1", "1.0.0-beta.2"

# Put before the last lines of each copy. RELEASE (a folder) holds the "published" CLI and its version.
FAKES = r'''
def _fake_fetch(piece, dest, as_json, src_dir=None):
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    shutil.copyfile(os.path.join(os.environ["RELEASE"], "neutron"), dest + ".part")
    os.chmod(dest + ".part", 0o755)
    os.replace(dest + ".part", dest)

def _fake_runtime(*_a):
    with open(os.path.join(os.environ["RELEASE"], "ran"), "a") as f:
        f.write(json.dumps({"cli": CLI_VERSION, "pid": os.getpid(), "argv": sys.argv[1:],
                            "note_left": UPDATE_RESTARTED in os.environ,
                            "locked": os.path.realpath(NEUTRON_DATA_DIR) in _HELD_LOCKS}) + "\n")
    return "11.10-278", "already-installed"

_setup_checks = lambda: ([], [])
prereq_plan = lambda root="/": {}
_plan_with_ntsync = lambda plan, args: {}
_gh_latest = lambda repo: {"version": open(os.path.join(os.environ["RELEASE"], "version")).read(), "assets": {}}
_fetch_piece = _fake_fetch
_install_runtime = _fake_runtime
ms_fetch = lambda *a, **k: {"ok": True, "fetched": [], "present": []}
_kwin_home_rule_remove = lambda: False
'''


class UpdateRestarts(unittest.TestCase):
    def setUp(self):
        self.t = os.path.realpath(tempfile.mkdtemp(prefix="neutron-restart-"))
        self.addCleanup(shutil.rmtree, self.t, True)
        self.release = os.path.join(self.t, "release")
        os.makedirs(self.release)
        self.cli = os.path.join(self.t, "home", ".local", "share", "neutron", "bin", "neutron")
        os.makedirs(os.path.dirname(self.cli))
        self.write(self.cli, OLD)
        self.publish(NEW)

    def write(self, path, version, extra=""):
        with open(_CLI) as f:
            text = f.read()
        text, n = re.subn(r'(?m)^CLI_VERSION = ".*"$', 'CLI_VERSION = "%s"' % version, text)
        self.assertEqual(n, 1)
        head, tail = text.rsplit('\nif __name__ == "__main__":', 1)
        with open(path, "w") as f:
            f.write(head + "\n" + FAKES + extra + '\nif __name__ == "__main__":' + tail)
        os.chmod(path, 0o755)

    def publish(self, tag, version=None, extra=""):
        self.write(os.path.join(self.release, "neutron"), version or tag, extra)
        with open(os.path.join(self.release, "version"), "w") as f:
            f.write(tag)

    def update(self, *argv):
        home = os.path.join(self.t, "home")
        env = dict(os.environ, HOME=home, XDG_DATA_HOME=os.path.join(home, ".local", "share"),
                   XDG_CONFIG_HOME=os.path.join(home, ".config"), XDG_CACHE_HOME=os.path.join(home, ".cache"),
                   RELEASE=self.release, NEUTRON_POST_UPDATE="0")
        self.argv = [*argv, "update", "--no-mudhut", "--no-collider", "--no-ntsync"]
        p = subprocess.Popen([sys.executable, self.cli, *self.argv], env=env, text=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        out, err = p.communicate(timeout=120)
        self.assertEqual(p.returncode, 0, out + err)
        with open(os.path.join(self.release, "ran")) as f:
            return p.pid, [json.loads(line) for line in f], out, err

    def test_the_new_one_does_the_rest_in_the_same_process(self):
        pid, ran, out, _err = self.update("--json", "--progress")
        self.assertEqual(ran, [{"cli": NEW, "pid": pid, "argv": self.argv, "note_left": False, "locked": True}])
        events = [json.loads(line) for line in out.splitlines()]
        self.assertEqual([e["event"] for e in events].count("result"), 1)
        result = events[-1]
        self.assertTrue(result["ok"])
        cli = [s for s in result["steps"] if s["step"] == "cli"]
        self.assertEqual([(s["version"], s["note"]) for s in cli], [(NEW, "updated from " + OLD)])
        with open(os.path.join(self.t, "home", ".local", "share", "neutron", "installed.json")) as f:
            self.assertEqual(json.load(f)["cli"], NEW)

    def test_in_a_terminal_it_says_so_once(self):
        _pid, ran, out, err = self.update()
        self.assertEqual([r["cli"] for r in ran], [NEW])
        self.assertEqual((out + err).count("updated itself to " + NEW), 1, out + err)
        self.assertIn("updated from " + OLD, out)

    def test_never_a_second_time(self):
        # another release comes out in the same minute: installed, and used from the next command on
        self.publish(NEW, extra='''
_gh_latest = lambda repo: {"version": "1.0.0-beta.3", "assets": {}}
''')
        _pid, ran, out, _err = self.update("--json")
        self.assertEqual([r["cli"] for r in ran], [NEW])
        self.assertIn("finishes with the old version", next(
            s for s in json.loads(out.splitlines()[-1])["steps"] if s["step"] == "cli")["note"])

    def test_a_new_one_that_does_not_start_or_is_another_version_is_not_used(self):
        for publish in (lambda: self.publish(NEW, extra="\nraise SystemExit('broken')\n"),
                        lambda: self.publish(NEW, version="1.0.0-beta.9")):
            self.write(self.cli, OLD)
            publish()
            if os.path.exists(os.path.join(self.release, "ran")):
                os.remove(os.path.join(self.release, "ran"))
            _pid, ran, out, _err = self.update("--json")
            self.assertEqual([r["cli"] for r in ran], [OLD])
            self.assertIn("finishes with the old version", next(
                s for s in json.loads(out.splitlines()[-1])["steps"] if s["step"] == "cli")["note"])

    def test_nothing_new_nothing_restarts(self):
        self.publish(OLD)
        _pid, ran, out, _err = self.update("--json")
        self.assertEqual([r["cli"] for r in ran], [OLD])
        self.assertNotIn("note", next(s for s in json.loads(out.splitlines()[-1])["steps"] if s["step"] == "cli"))


if __name__ == "__main__":
    unittest.main()
