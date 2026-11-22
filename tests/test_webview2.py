"""register_webview2: what the WebView2 loader is told about the runtime in a prefix."""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)

import importlib.machinery
import importlib.util
import os
import shutil
import tempfile
import unittest
from unittest import mock

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli(env):
    with mock.patch.dict(os.environ, env):
        spec = importlib.util.spec_from_loader(
            "neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod


class RegisterWebView2Test(unittest.TestCase):
    VERSION = "154.0.4258.62"

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="neutron-wv2-")
        self.addCleanup(shutil.rmtree, self.home)
        self.cli = _load_cli({"HOME": self.home, "XDG_DATA_HOME": os.path.join(self.home, "share")})
        self.prefix = os.path.join(self.home, "prefix")
        exe_dir = os.path.join(self.prefix, "drive_c", "Program Files (x86)", "Microsoft", "EdgeWebView",
                               "Application", self.VERSION)
        os.makedirs(exe_dir)
        open(os.path.join(exe_dir, "msedgewebview2.exe"), "wb").close()

    def register(self):
        written = {}

        def reg_import(wine, prefix, sections, tag="neutron"):
            written.update(sections)
            return True
        with mock.patch.object(self.cli, "_adopt_adobe_webview2", return_value=None), \
             mock.patch.object(self.cli, "reg_import", side_effect=reg_import):
            version, source = self.cli.register_webview2("/rt/bin/wine", self.prefix, as_json=True)
        return version, source, written

    def test_registers_the_runtime_in_both_views(self):
        version, source, written = self.register()
        self.assertEqual((version, source), (self.VERSION, "prefix"))
        guid = self.cli.WEBVIEW2_CLIENT_GUID
        for root in (r"Software\Microsoft\EdgeUpdate", r"Software\Wow6432Node\Microsoft\EdgeUpdate"):
            self.assertEqual(written[rf"HKEY_LOCAL_MACHINE\{root}\Clients\{guid}"],
                             {"name": "Microsoft Edge WebView2 Runtime", "pv": self.VERSION})

    def test_client_state_names_the_runtime_folder(self):
        # Newer WebView2Loader.dll builds (FL Studio 2026's) find the runtime through ClientState "EBWebView".
        _, _, written = self.register()
        guid = self.cli.WEBVIEW2_CLIENT_GUID
        folder = rf"C:\Program Files (x86)\Microsoft\EdgeWebView\Application\{self.VERSION}"
        for root in (r"Software\Microsoft\EdgeUpdate", r"Software\Wow6432Node\Microsoft\EdgeUpdate"):
            self.assertEqual(written[rf"HKEY_LOCAL_MACHINE\{root}\ClientState\{guid}"], {"EBWebView": folder})


if __name__ == "__main__":
    unittest.main()


class AdoptAdobeWebView2Test(unittest.TestCase):
    """Adobe's flat in-prefix runtime: an update leaves the old build's manifest behind."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="neutron-wv2a-")
        self.addCleanup(shutil.rmtree, self.home)
        self.cli = _load_cli({"HOME": self.home, "XDG_DATA_HOME": os.path.join(self.home, "share")})
        self.prefix = os.path.join(self.home, "prefix")
        self.adobe = os.path.join(self.prefix, "drive_c", "Program Files", "Common Files", "Adobe",
                                  "Microsoft", "EdgeWebView")
        os.makedirs(self.adobe)
        open(os.path.join(self.adobe, "msedgewebview2.exe"), "wb").close()
        self.app_dir = os.path.join(self.prefix, "drive_c", "Program Files (x86)", "Microsoft",
                                    "EdgeWebView", "Application")

    def test_takes_the_newest_manifest_when_an_old_one_is_left_behind(self):
        for v in ("133.0.3065.51", "140.0.3485.94", "99.0.1.2"):
            open(os.path.join(self.adobe, v + ".manifest"), "w").close()
        self.assertEqual(self.cli._adopt_adobe_webview2(self.prefix, self.app_dir), "140.0.3485.94")
        self.assertTrue(os.path.islink(os.path.join(self.app_dir, "140.0.3485.94")))
        self.assertFalse(os.path.lexists(os.path.join(self.app_dir, "133.0.3065.51")))

    def test_ignores_manifests_that_are_not_versions(self):
        open(os.path.join(self.adobe, "140.0.3485.94.manifest"), "w").close()
        open(os.path.join(self.adobe, "1-notes.manifest"), "w").close()
        self.assertEqual(self.cli._adopt_adobe_webview2(self.prefix, self.app_dir), "140.0.3485.94")

    def test_no_manifest_adopts_nothing(self):
        self.assertIsNone(self.cli._adopt_adobe_webview2(self.prefix, self.app_dir))


class TestedMajorsTest(unittest.TestCase):
    def test_the_fixed_pin_is_a_tested_major(self):
        cli = _load_cli({})
        self.assertIn(int(cli.WEBVIEW2_FIXED_PIN[0].split(".")[0]), cli.WEBVIEW2_TESTED_MAJORS)
