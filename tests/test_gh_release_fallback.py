#!/usr/bin/env python3
"""#76 (12-15): GitHub's anonymous API limit blocked setup's release lookups.

Without a sign-in GitHub's REST API allows 60 requests an hour per network address, shared by everyone behind it
(CGNAT, a university or company network, a VPN). Setup found the latest runtime, Mud Hut and Collider (and update
the latest CLI) only through api.github.com/repos/<owner>/<repo>/releases/latest, twice per piece. Now:
  - each release is looked up once per run;
  - when the API refuses (rate limit), the same release is found through github.com/<owner>/<repo>/releases/latest,
    which redirects to .../releases/tag/<tag> and is not counted by the API's limit, and the files are taken from
    the same .../releases/download/<tag>/<name> URLs the API lists (names from the release's SHA256SUMS; the
    runtime's manifest is named after its version);
  - after one refusal the run does not ask the API again;
  - a token in GH_TOKEN / GITHUB_TOKEN goes to the API (only);
  - when every path fails, the rate-limit sentence is kept.

Run:  python3 -m unittest test_gh_release_fallback   (from tests/)
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import contextlib
import email.message
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from types import SimpleNamespace
from unittest import mock

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli():
    spec = importlib.util.spec_from_loader(
        "neutron_cli_ghfallback", importlib.machinery.SourceFileLoader("neutron_cli_ghfallback", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()
OWNER = N.GITHUB_OWNER
WINE = N.NEUTRON_WINE_REPO.split("/", 1)[1]

# Each repo's Latest release as GitHub has it (asset names as in the real releases, 12-15; GitHub lists them sorted).
RELEASES = {
    "neutron": ("v9.0.0", {"neutron": b"#!/usr/bin/env python3\n# cli\n"}),
    "Mud-Hut": ("v0.3.14", {"mudhut": b"\x7fELF mudhut"}),
    "Collider": ("v0.1.21", {"Collider-x86_64.AppImage": b"appimage", "Collider_0.1.21_amd64.AppImage": b"appimage"}),
    WINE: ("v11.10-247", {"neutron-wine-11.10-247-source.tar.xz": b"src",
                          "neutron-wine-11.10-247.manifest.json": b"{}",
                          "neutron-wine-11.10-247.tar.xz": b"tar",
                          "neutron-wine-11.10-247.tar.xz.sha256": b"sha"}),
}


def _download_dir(repo):
    return f"https://github.com/{OWNER}/{repo}/releases/download/{RELEASES[repo][0]}"


def _files():
    """URL -> bytes of every release file, SHA256SUMS included for the three that publish one."""
    out = {}
    for repo, (tag, assets) in RELEASES.items():
        for n, b in assets.items():
            out[f"{_download_dir(repo)}/{n}"] = b
        if repo != WINE:
            out[f"{_download_dir(repo)}/SHA256SUMS"] = "".join(
                f"{hashlib.sha256(b).hexdigest()}  {n}\n" for n, b in sorted(assets.items())).encode()
    return out


def _limited():
    h = email.message.Message()
    h["X-RateLimit-Remaining"] = "0"
    h["X-RateLimit-Reset"] = str(int(time.time()) + 20 * 60)
    return urllib.error.HTTPError("https://api.github.com/x", 403, "rate limit exceeded", h, None)


class _Page(io.BytesIO):
    def __init__(self, url):
        super().__init__(b"")
        self.url = url

    def geturl(self):
        return self.url


class FakeGitHub:
    """urlopen for api.github.com and github.com's release pages; _download for the release files.
    api: "ok" | "limited" | "down" (no route to api.github.com); page: "ok" | "no-tag" | "404"."""

    def __init__(self, api="ok", page="ok"):
        self.api, self.page = api, page
        self.asked = []          # (method, url, Authorization or None) for every urlopen
        self.downloads = []      # URLs _download fetched
        self.files = _files()

    def urlopen(self, req, timeout=None):
        url = req.full_url
        self.asked.append((req.get_method(), url, req.get_header("Authorization")))
        if url.startswith("https://api.github.com/"):
            if self.api == "limited":
                raise _limited()
            if self.api == "down":
                raise urllib.error.URLError(OSError("Network is unreachable"))
            repo = url.split("/repos/", 1)[1].split("/")[1]
            tag, assets = RELEASES[repo]
            names = sorted(assets) + ([] if repo == WINE else ["SHA256SUMS"])
            return io.BytesIO(json.dumps({"tag_name": tag, "assets": [
                {"name": n, "browser_download_url": f"{_download_dir(repo)}/{n}"} for n in names]}).encode())
        prefix = f"https://github.com/{OWNER}/"
        if url.startswith(prefix) and url.endswith("/releases/latest"):
            repo = url[len(prefix):].split("/")[0]
            if self.page == "404":
                raise urllib.error.HTTPError(url, 404, "Not Found", email.message.Message(), None)
            if self.page == "no-tag":                   # a repo without a release: GitHub shows the releases list
                return _Page(f"{prefix}{repo}/releases")
            return _Page(f"{prefix}{repo}/releases/tag/{RELEASES[repo][0]}")
        if url.startswith(prefix) and "/releases/download/" in url:     # _gh_runtime_release_exists' HEAD
            if url in self.files:
                return _Page(url)
            raise urllib.error.HTTPError(url, 404, "Not Found", email.message.Message(), None)
        raise AssertionError("unexpected request " + url)

    def download(self, src, dest, as_json, *a, **kw):
        self.downloads.append(src)
        if src not in self.files:
            raise urllib.error.HTTPError(src, 404, "Not Found", email.message.Message(), None)
        with open(dest, "wb") as f:
            f.write(self.files[src])

    def api_calls(self):
        return [u for _, u, _ in self.asked if u.startswith("https://api.github.com/")]

    def page_calls(self):
        return [u for _, u, _ in self.asked if u.endswith("/releases/latest") and "api.github.com" not in u]

    @contextlib.contextmanager
    def patched(self):
        with mock.patch.object(urllib.request, "urlopen", self.urlopen), \
                mock.patch.object(N, "_download", self.download), \
                mock.patch.object(N, "DOWNLOAD_RETRY_DELAYS", (0, 0, 0)), \
                contextlib.redirect_stderr(io.StringIO()):
            yield


class Base(unittest.TestCase):
    def setUp(self):
        N._gh_run_reset()
        N._gh_runtime_release_exists.cache_clear()
        N._GH_RELEASE_CHECK_FAILED.clear()
        env = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)


class Lookup(Base):
    def test_api_ok_is_unchanged_and_asked_once_per_run(self):
        gh = FakeGitHub()
        with gh.patched():
            rel = N._gh_latest("Collider")
            again = N._gh_latest("Collider")
        self.assertIs(rel, again)
        self.assertEqual(gh.api_calls(), [f"https://api.github.com/repos/{OWNER}/Collider/releases/latest"])
        self.assertEqual(gh.page_calls(), [], "the API answered: no release page")
        self.assertEqual(rel, {"version": "0.1.21", "assets": {
            n: f"{_download_dir('Collider')}/{n}"
            for n in ("Collider-x86_64.AppImage", "Collider_0.1.21_amd64.AppImage", "SHA256SUMS")}})

    def test_rate_limit_finds_the_same_release_through_its_page(self):
        gh = FakeGitHub(api="limited")
        with gh.patched():
            for repo, (tag, _) in RELEASES.items():
                rel = N._gh_latest(repo)
                self.assertEqual(rel["version"], tag[1:])
                self.assertEqual(rel["download"], _download_dir(repo))
        self.assertEqual(len(gh.api_calls()), 1, "after the API refused, this run does not ask it again")
        self.assertEqual(len(gh.page_calls()), len(RELEASES))
        self.assertTrue(all(m == "HEAD" for m, u, _ in gh.asked if u in gh.page_calls()))

    def test_api_unreachable_falls_back_too(self):
        gh = FakeGitHub(api="down")
        with gh.patched():
            self.assertEqual(N._gh_latest("Mud-Hut")["version"], "0.3.14")
            N._gh_latest("Collider")
        # not a refusal (and not a failure another try can fix): the next lookup asks the API again
        self.assertEqual(len(gh.api_calls()), 2)
        self.assertEqual(len(gh.page_calls()), 2)

    def test_no_redirect_to_a_release_is_a_clear_error(self):
        for page in ("no-tag", "404"):
            N._gh_run_reset()
            gh = FakeGitHub(api="limited", page=page)
            with gh.patched(), self.assertRaises(RuntimeError) as cm:
                N._gh_latest("Collider")
            msg = str(cm.exception)
            self.assertIn("limit on requests from this network", msg, page)
            self.assertIn("in 20 minutes", msg, page)
            self.assertIn(f"github.com/{OWNER}/Collider/releases/latest names no release", msg, page)
            self.assertNotIn("Collider", N._GH_RUN["latest"], "a failure is not remembered")

    def test_both_unreachable_keeps_the_rate_limit_sentence(self):
        gh = FakeGitHub(api="limited")

        def urlopen(req, timeout=None):
            if "api.github.com" in req.full_url:
                return gh.urlopen(req, timeout)
            raise urllib.error.URLError(OSError("Connection refused"))
        with mock.patch.object(urllib.request, "urlopen", urlopen), \
                mock.patch.object(N, "DOWNLOAD_RETRY_DELAYS", (0, 0, 0)), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(RuntimeError) as cm:
            N._gh_latest("Mud-Hut")
        self.assertTrue(str(cm.exception).startswith("GitHub's limit on requests from this network is used up"))
        self.assertIn("60 requests an hour", str(cm.exception))

    def test_404_from_the_api_is_not_retried_on_the_page(self):
        def urlopen(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", email.message.Message(), None)
        with mock.patch.object(urllib.request, "urlopen", side_effect=urlopen) as m, \
                self.assertRaises(RuntimeError) as cm:
            N._gh_latest("Collider")
        self.assertEqual(m.call_count, 1)
        self.assertIn("has no published release yet", str(cm.exception))

    def test_token_goes_to_the_api_only(self):
        for var in ("GH_TOKEN", "GITHUB_TOKEN"):
            N._gh_run_reset()
            gh = FakeGitHub(api="limited")
            with mock.patch.dict(os.environ, {var: "tok-123"}), gh.patched():
                N._gh_latest("Mud-Hut")
            auth = {u: a for _, u, a in gh.asked}
            self.assertEqual(auth[f"https://api.github.com/repos/{OWNER}/Mud-Hut/releases/latest"], "Bearer tok-123")
            self.assertIsNone(auth[f"https://github.com/{OWNER}/Mud-Hut/releases/latest"], var)
        N._gh_run_reset()
        gh = FakeGitHub()
        with gh.patched():
            N._gh_latest("Mud-Hut")
        self.assertIsNone(gh.asked[0][2], "no token, no Authorization header")


class Pieces(Base):
    """_fetch_piece and the runtime's manifest: the same URLs whether the API or the release page found the release."""

    def _fetch_all(self, api):
        N._gh_run_reset()
        gh = FakeGitHub(api=api)
        got = {}
        with tempfile.TemporaryDirectory() as d, gh.patched():
            for piece in ("cli", "mudhut", "collider"):
                dest = os.path.join(d, piece)
                got[piece] = N._fetch_piece(piece, dest, True)
                with open(dest, "rb") as f:
                    got[piece + ":bytes"] = f.read()
            seen = []
            with mock.patch.object(N, "cmd_runtime_install",
                                   lambda ns: seen.append((ns.manifest, ns.version)) or print(json.dumps(
                                       {"ok": True, "version": ns.version, "status": "installed"}))):
                got["runtime"] = N._install_runtime(SimpleNamespace(json=True))
            got["manifest"] = seen
        return got, gh

    def test_rate_limited_downloads_are_the_api_downloads(self):
        ok, gh_ok = self._fetch_all("ok")
        limited, gh_lim = self._fetch_all("limited")
        self.assertEqual(ok, limited)
        self.assertEqual(gh_ok.downloads, gh_lim.downloads, "identical URLs, in the same order")
        self.assertIn(f"{_download_dir('Collider')}/Collider-x86_64.AppImage", gh_lim.downloads)
        self.assertEqual(limited["manifest"], [(f"{_download_dir(WINE)}/neutron-wine-11.10-247.manifest.json",
                                                "11.10-247")])
        self.assertEqual(limited["runtime"], ("11.10-247", "installed"))
        self.assertEqual((len(gh_ok.api_calls()), len(gh_lim.api_calls())), (4, 1))
        self.assertEqual(len(gh_lim.page_calls()), 4)

    def test_a_tampered_file_is_still_refused(self):
        gh = FakeGitHub(api="limited")
        gh.files[f"{_download_dir('Mud-Hut')}/mudhut"] = b"something else"
        with tempfile.TemporaryDirectory() as d, gh.patched(), self.assertRaises(RuntimeError) as cm:
            N._fetch_piece("mudhut", os.path.join(d, "mudhut"), True)
        self.assertIn("checksum mismatch", str(cm.exception))


class ReleaseExists(Base):
    def test_rate_limited_check_asks_for_the_manifest_instead(self):
        gh = FakeGitHub(api="limited")
        with gh.patched():
            self.assertTrue(N._gh_runtime_release_exists("11.10-247"))
            self.assertFalse(N._gh_runtime_release_exists("11.10-225"))
        self.assertEqual(len(gh.api_calls()), 1, "refused once: not asked again")
        self.assertEqual([u for _, u, _ in gh.asked if "/releases/download/" in u],
                         [f"{_download_dir(WINE)}/neutron-wine-11.10-247.manifest.json",
                          f"https://github.com/{N.NEUTRON_WINE_REPO}/releases/download/v11.10-225/"
                          "neutron-wine-11.10-225.manifest.json"])
        self.assertEqual(N._GH_RELEASE_CHECK_FAILED, {})

    def test_api_ok_asks_only_the_api(self):
        def urlopen(req, timeout=None):
            self.assertIn("api.github.com", req.full_url)
            return io.BytesIO(b"{}")
        with mock.patch.object(urllib.request, "urlopen", urlopen):
            self.assertTrue(N._gh_runtime_release_exists("11.10-247"))


class SetupRequestCount(Base):
    """A whole `neutron setup` / `neutron update` (per-user install): API requests before #76 were 5 for a setup
    (runtime 1, Mud Hut 2, Collider 2) and 7 for an update with everything new (CLI 2 more); now one per piece, and
    one in all once the API refuses."""

    def _run(self, gh, updating):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d, contextlib.ExitStack() as st:
            st.enter_context(gh.patched())
            patches = dict(
                PACKAGED=None, NEUTRON_REPO=d, NEUTRON_BIN_DIR=os.path.join(d, "bin"),
                NEUTRON_COLLIDER_DIR=os.path.join(d, "collider"),
                _setup_checks=mock.Mock(return_value=([], [])),
                prereq_plan=mock.Mock(return_value={"missing": [], "packages": [], "command": None,
                                                    "can_install": False, "how": None}),
                _enable_ntsync=mock.Mock(return_value=None), ntsync_status=mock.Mock(return_value="available"),
                _install_cli=mock.Mock(return_value=(os.path.join(d, "neutron"), N.CLI_VERSION)),
                _link_on_path=mock.Mock(return_value="linked"), _collider_desktop_entry=mock.Mock(return_value="ok"),
                cmd_runtime_install=lambda ns: print(json.dumps({"ok": True, "version": ns.version,
                                                                 "status": "installed"})),
                ms_fetch=mock.Mock(return_value={"ok": True, "fetched": [], "present": [1], "failed": {}}),
                _kwin_home_rule_remove=mock.Mock(return_value=False),
                _record_start_menu_programs_everywhere=mock.Mock(return_value={}),
                _reprovision_prefixes=mock.Mock(return_value={"step": "prefixes", "ok": True, "moved": []}),
                _restore_kept_prefixes=mock.Mock(return_value=None), post_update_work=mock.Mock(return_value=None),
                neutron_prefixes=mock.Mock(return_value=[]), _prefixes_behind=mock.Mock(return_value=[]),
                _installed=mock.Mock(return_value={}), _save_installed=mock.Mock(), event=mock.Mock())
            for k, v in patches.items():
                st.enter_context(mock.patch.object(N, k, v, create=True))
            st.enter_context(mock.patch.object(N.subprocess, "run",
                                               mock.Mock(return_value=SimpleNamespace(returncode=0, stderr=""))))
            st.enter_context(contextlib.redirect_stdout(out))
            args = SimpleNamespace(json=True, progress=False, from_dir=None, runtime_version=None, no_collider=False,
                                   no_mudhut=False, no_ntsync=False, yes=False, install_prereqs=False)
            N.cmd_setup(args, updating=updating)
        res = json.loads(out.getvalue().strip().splitlines()[-1])
        return {s["step"]: s for s in res["steps"]}

    def test_setup(self):
        for api, want_api, want_pages in (("ok", 3, 0), ("limited", 1, 3)):
            N._gh_run_reset()
            gh = FakeGitHub(api=api)
            steps = self._run(gh, updating=False)
            for name, ver in (("neutron-wine", "11.10-247"), ("mudhut", "0.3.14"), ("collider", "0.1.21")):
                self.assertTrue(steps[name]["ok"], (api, steps[name]))
                self.assertEqual(steps[name]["version"], ver, api)
            self.assertEqual((len(gh.api_calls()), len(gh.page_calls())), (want_api, want_pages), api)

    def test_update(self):
        for api, want_api, want_pages in (("ok", 4, 0), ("limited", 1, 4)):
            N._gh_run_reset()
            gh = FakeGitHub(api=api)
            steps = self._run(gh, updating=True)
            self.assertEqual(steps["cli"]["version"], "9.0.0", (api, steps["cli"]))
            self.assertIn(f"{_download_dir('neutron')}/neutron", gh.downloads)
            for name in ("neutron-wine", "mudhut", "collider"):
                self.assertTrue(steps[name]["ok"], (api, steps[name]))
            self.assertEqual((len(gh.api_calls()), len(gh.page_calls())), (want_api, want_pages), api)


if __name__ == "__main__":
    unittest.main()
