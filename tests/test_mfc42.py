#!/usr/bin/env python3
"""Tests for MFC 4.2 in every prefix (2026-12-07, Construct Classic r2 in a programs prefix).

The tester's Construct Classic logged at every start: Error loading "C:\\Program Files (x86)\\Scirra\\Construct
Classic\\Plugins\\ID3.csx" (126): the plugin imports MFC42.DLL, which every Windows ships in SysWOW64 and Wine does not
have. The Microsoft step now takes mfc42.dll and mfc42u.dll from Microsoft's Visual C++ 6.0 SP4 redistributable (the
file winetricks' vcrun6/mfc42 verbs use), pinned by sha256 like every other Microsoft file, and puts them in syswow64
only where the file is missing: VC6-era installers bring their own build, and that one stays. NEUTRON_MFC42=0 leaves
MFC 4.2 out (no download, no copy, no doctor check).

Everything runs on a fake prefix in a temp directory; no wine is started and nothing is downloaded.

Run:  python3 tests/test_mfc42.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
import shutil
import tempfile
import unittest
from unittest import mock

_CLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli():
    spec = importlib.util.spec_from_loader(
        "neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()

KEYS = ("mfc42/x86/mfc42.dll", "mfc42/x86/mfc42u.dll")
WINE_STUB = b"MZ" + b"\0" * 62 + b"Wine builtin DLL"


class Pins(unittest.TestCase):
    def test_from_microsofts_vc6_redistributable(self):
        dl = N.MS_DOWNLOADS["vc6redist"]
        self.assertTrue(dl["url"].startswith("https://download.microsoft.com/"), dl["url"])
        self.assertEqual(dl["sha256"], "c2eb91d9c4448d50e46a32fecbcc3b418706d002beab9b5f4981de552098cee7")
        self.assertEqual(dl["size"], 1837888)

    def test_both_dlls_go_to_syswow64_only(self):
        for k, name in zip(KEYS, ("mfc42.dll", "mfc42u.dll")):
            dl, members, sha, pdir, dst = N.MS_FILES[k]
            self.assertEqual((dl, members, pdir, dst), ("vc6redist", ["vcredist.exe", name], "syswow64", name))
            self.assertRegex(sha, r"^[0-9a-f]{64}$")
        self.assertFalse([k for k, v in N.MS_FILES.items() if v[4] and v[4].startswith("mfc42") and v[3] != "syswow64"])
        self.assertEqual(N.MS_IF_MISSING, frozenset(KEYS))
        self.assertEqual(N.MFC42_KEYS, frozenset(KEYS))

    def test_no_override(self):
        """Wine has no mfc42 of its own, so the native loads without one."""
        self.assertFalse([k for k in N.MS_OVERRIDES if "mfc42" in k])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neutron-mfc42-")
        self.prefix = os.path.join(self.tmp, "Programs")
        self.win = os.path.join(self.prefix, "drive_c", "windows")
        for d in ("system32", "syswow64", "temp", "Fonts"):
            os.makedirs(os.path.join(self.win, d))
        # the cache: one file per sha256, its content = the sha (so a copy is recognizable)
        self.cache = os.path.join(self.tmp, "cache")
        os.makedirs(self.cache)
        for _dl, _m, sha, _d, _n in N.MS_FILES.values():
            with open(os.path.join(self.cache, sha), "w") as f:
                f.write(sha)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("NEUTRON_MFC42", None)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def sha_of(self, path):
        try:
            with open(path) as f:
                s = f.read()
        except (OSError, UnicodeDecodeError):
            return None
        return s if len(s) == 64 else "other"

    def put(self, name, data):
        with open(os.path.join(self.win, "syswow64", name), "wb") as f:
            f.write(data)

    def read(self, name):
        p = os.path.join(self.win, "syswow64", name)
        if not os.path.exists(p):
            return None
        with open(p, "rb") as f:
            return f.read()

    def install(self):
        with mock.patch.object(N, "ms_fetch", return_value={"ok": True, "fetched": []}), \
             mock.patch.object(N, "_ms_cached", side_effect=lambda sha: os.path.join(self.cache, sha)), \
             mock.patch.object(N, "_sha256_file", side_effect=self.sha_of), \
             mock.patch.object(N, "vc14_missing", return_value=[]), \
             mock.patch.object(N, "_run_ms_installer", side_effect=AssertionError("no installer")), \
             mock.patch.object(N, "register_prefix_fonts"), \
             mock.patch.object(N, "reg_import") as reg:
            st = N.install_microsoft(os.path.join(self.tmp, "rt", "bin", "wine"), self.prefix)
        self.overrides = reg.call_args[0][2][r"HKEY_CURRENT_USER\Software\Wine\DllOverrides"]
        return st

    def doctor_ms(self):
        with mock.patch.object(N, "_sha256_file", side_effect=self.sha_of), \
             mock.patch.object(N, "vc14_missing", return_value=[]), \
             mock.patch.object(N, "lib32_problem", return_value=None):
            checks = N.doctor_checks(self.prefix)
        ms = [c for c in checks if c["name"] == "microsoft-components"]
        self.assertEqual(len(ms), 1, [c["name"] for c in checks])
        return ms[0]


class Install(Base):
    def test_missing_mfc42_is_added_to_syswow64(self):
        st = self.install()
        self.assertTrue(st["ok"])
        self.assertEqual(self.read("mfc42.dll").decode(), N.MS_FILES[KEYS[0]][2])
        self.assertEqual(self.read("mfc42u.dll").decode(), N.MS_FILES[KEYS[1]][2])
        self.assertFalse(os.path.exists(os.path.join(self.win, "system32", "mfc42.dll")))
        self.assertNotIn("kept_existing", st)
        self.assertFalse([k for k in self.overrides if "mfc42" in k])

    def test_a_programs_own_build_stays(self):
        self.put("mfc42.dll", b"MZ an app's newer mfc42")
        st = self.install()
        self.assertEqual(self.read("mfc42.dll"), b"MZ an app's newer mfc42")
        self.assertEqual(self.read("mfc42u.dll").decode(), N.MS_FILES[KEYS[1]][2])
        self.assertEqual(st["kept_existing"], ["syswow64/mfc42.dll"])

    def test_a_wine_builtin_is_replaced(self):
        self.put("mfc42.dll", WINE_STUB)
        st = self.install()
        self.assertEqual(self.read("mfc42.dll").decode(), N.MS_FILES[KEYS[0]][2])
        self.assertNotIn("kept_existing", st)

    def test_other_pinned_files_are_still_replaced_when_different(self):
        """Only MS_IF_MISSING keeps an existing file; the VC++ 2022 DLLs are still pinned to our build."""
        name = N.MS_FILES["vc2022/x86/msvcp140.dll"][4]
        self.put(name, b"MZ different")
        self.install()
        self.assertEqual(self.read(name).decode(), N.MS_FILES["vc2022/x86/msvcp140.dll"][2])

    def test_second_run_changes_nothing(self):
        self.install()
        st = self.install()
        self.assertEqual(st["copied"], 0)

    def test_switch_off(self):
        os.environ["NEUTRON_MFC42"] = "0"
        st = self.install()
        self.assertTrue(st["ok"])
        self.assertIsNone(self.read("mfc42.dll"))
        self.assertIsNone(self.read("mfc42u.dll"))


class Fetch(Base):
    def fetch(self, missing):
        """ms_fetch with every file but `missing` cached; a download raises unless it is the VC6 package."""
        urls = []

        def get(url, dest, as_json=True, ranges=None, size=None):
            urls.append(url)
            with open(dest, "wb") as f:
                f.write(b"package")
            return True

        def take(container, spec, tmp):
            sha = spec[2]
            with open(os.path.join(self.cache, sha), "w") as f:
                f.write(sha)
        have = {v[2] for k, v in N.MS_FILES.items() if k not in missing}
        with mock.patch.object(N, "MICROSOFT_DIR", os.path.join(self.tmp, "ms")), \
             mock.patch.object(N, "_ms_have", side_effect=lambda sha: sha in have), \
             mock.patch.object(N, "have", return_value=True), \
             mock.patch.object(N, "_http_get", side_effect=get), \
             mock.patch.object(N, "_sha256_file", return_value=N.MS_DOWNLOADS["vc6redist"]["sha256"]), \
             mock.patch.object(N, "_ms_take", side_effect=take):
            return N.ms_fetch(True), urls

    def test_downloads_the_vc6_package_once_for_both(self):
        r, urls = self.fetch(KEYS)
        self.assertTrue(r["ok"], r)
        self.assertEqual(urls, [N.MS_DOWNLOADS["vc6redist"]["url"]])
        self.assertEqual(sorted(r["fetched"]), sorted(KEYS))

    def test_switch_off_downloads_nothing(self):
        os.environ["NEUTRON_MFC42"] = "0"
        r, urls = self.fetch(KEYS)
        self.assertTrue(r["ok"], r)
        self.assertEqual(urls, [])
        self.assertEqual(r["fetched"], [])
        self.assertFalse(set(KEYS) & set(r["present"]))


class Doctor(Base):
    def setUp(self):
        super().setUp()
        for k, (_dl, _m, sha, d, n) in N.MS_FILES.items():
            if d:
                with open(os.path.join(self.win, d, n), "w") as f:
                    f.write(sha)

    def test_all_in_place(self):
        self.assertTrue(self.doctor_ms()["ok"])

    def test_any_build_of_mfc42_counts(self):
        self.put("mfc42.dll", b"MZ an app's newer mfc42")
        self.assertTrue(self.doctor_ms()["ok"])

    def test_missing_mfc42_is_reported(self):
        os.remove(os.path.join(self.win, "syswow64", "mfc42u.dll"))
        c = self.doctor_ms()
        self.assertFalse(c["ok"])
        self.assertIn("syswow64/mfc42u.dll", c["detail"])
        self.assertIn("neutron prefix provision", c["detail"])

    def test_switch_off_does_not_ask_for_it(self):
        os.environ["NEUTRON_MFC42"] = "0"
        os.remove(os.path.join(self.win, "syswow64", "mfc42.dll"))
        self.assertTrue(self.doctor_ms()["ok"])


if __name__ == "__main__":
    unittest.main()
