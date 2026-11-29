#!/usr/bin/env python3
"""ClearType and the Segoe UI 9 pt system fonts, as a Windows desktop has them (2026-11-19).

What he saw: Toon Boom's License Wizard with letters touching, then -- with Selawik as the system font -- thin gray
text whose "." nearly vanished. Two Windows settings were still in Wine's Windows 95 state in every prefix:

- font smoothing: Windows draws ClearType (FontSmoothingType 2); the prefix said 1 (grayscale), and a 1-px Selawik stem
  came out 70 % gray. Measured on a real window (rprobe, Selawik -12 px): total ink 322 -> 442, "." darkest luma
  140 -> 48;
- the system UI fonts: Windows has Segoe UI 9 pt in all six (his Windows probe: caption, small caption, menu, message,
  status, icon = Segoe UI, -12 px at 96 dpi); the prefix had Tahoma (caption 10 pt, the rest 8 pt). Qt takes its application font from the
  message font, so the License Wizard was laid out in Tahoma.

His decision (2026-11-20): Windows' default text settings are the Beta 2 prefix default. `prefix provision` and
`fonts repair` write both, and `neutron update` reaches existing prefixes by re-provisioning them onto the new runtime.
The system fonts say "Segoe UI" only when the runtime ships Selawik; otherwise a new Wine prefix's own six values go
back in byte for byte, so an older runtime looks exactly as before. NEUTRON_FONT_SMOOTHING=grayscale|bgr chooses
another smoothing mode, from the environment or the prefix's neutron-env.conf (so a re-provision keeps it). ClearType
only on a runtime whose Tahoma has no EBLC/EBDT strikes (11.10-220 on): with ClearType, Photoshop draws its 100 % panel
labels from those strikes as 1-bit text (psct); elsewhere Wine's own smoothing values stay. Nothing
beyond what his Windows has is written (probe rounds 42/43: FontSmoothingGamma 0 = Wine's default, no Avalon.Graphics).

Nothing here starts wine: reg_set is recorded, the runtime's fonts dir is synthetic.

Run:  python3 tests/test_system_text_settings.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
import shutil
import struct
import tempfile
import unittest
from unittest import mock

_CLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli():
    spec = importlib.util.spec_from_loader(
        "neutron_cli_systext", importlib.machinery.SourceFileLoader("neutron_cli_systext", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()


def _source():
    with open(_CLI) as f:
        return f.read()
DESK = r"HKCU\Control Panel\Desktop"
WM = DESK + r"\WindowMetrics"
SIX = ("CaptionFont", "SmCaptionFont", "MenuFont", "MessageFont", "StatusFont", "IconFont")
STRIKES = ("EBDT", "EBLC", "OS/2", "cmap", "glyf", "head", "hhea", "hmtx", "loca", "maxp", "name", "post")   # 218/219
NO_STRIKES = ("OS/2", "bdat", "bloc", "cmap", "glyf", "head", "hhea", "hmtx", "loca", "maxp", "name", "post")  # 220


def _sfnt(path, tags):
    """A TrueType file that is only its table directory (enough for the table-tag check)."""
    with open(path, "wb") as f:
        f.write(struct.pack(">IHHHH", 0x00010000, len(tags), 0, 0, 0))
        for t in tags:
            f.write(t.encode("latin1") + struct.pack(">III", 0, 0, 0))


class SystemTextSettings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neutron-systext-")
        self.prefix = os.path.join(self.tmp, "Prefix")
        os.makedirs(os.path.join(self.prefix, "drive_c", "windows", "Fonts"))
        rt = os.path.join(self.tmp, "rt")
        os.makedirs(os.path.join(rt, "bin"))
        self.fonts = os.path.join(rt, "share", "wine", "fonts")
        os.makedirs(self.fonts)
        self.wine = os.path.join(rt, "bin", "wine")
        open(self.wine, "w").close()
        self._tahoma(NO_STRIKES)          # a runtime with the Tahoma strike fix unless a test says otherwise
        self.writes = []
        self._p = [mock.patch.object(N, "reg_set", lambda w, p, k, n, t, d: self.writes.append((k, n, t, d))),
                   mock.patch.dict(os.environ, {}, clear=False)]
        for p in self._p:
            p.start()
        os.environ.pop("NEUTRON_FONT_SMOOTHING", None)

    def tearDown(self):
        for p in self._p:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _tahoma(self, tags, bold=None):
        _sfnt(os.path.join(self.fonts, "tahoma.ttf"), tags)
        if bold:
            _sfnt(os.path.join(self.fonts, "tahomabd.ttf"), bold)

    def _selawik(self):
        open(os.path.join(self.fonts, N.SELAWIK_FILE), "w").close()

    def _written(self, key):
        return {n: (t, d) for k, n, t, d in self.writes if k == key}

    # --- smoothing ---
    def test_cleartype_is_the_default(self):
        r = N.ensure_system_text_settings(self.wine, self.prefix)
        d = self._written(DESK)
        self.assertEqual(d["FontSmoothing"], ("REG_SZ", "2"))
        self.assertEqual(d["FontSmoothingType"], ("REG_DWORD", "2"))
        self.assertEqual(d["FontSmoothingOrientation"], ("REG_DWORD", "1"))
        self.assertEqual(r["smoothing"], "cleartype")
        self.assertTrue(r["ok"])

    def test_grayscale_and_bgr_by_environment(self):
        os.environ["NEUTRON_FONT_SMOOTHING"] = "grayscale"
        self.assertEqual(N.ensure_system_text_settings(self.wine, self.prefix)["smoothing"], "grayscale")
        self.assertEqual(self._written(DESK)["FontSmoothingType"], ("REG_DWORD", "1"))
        self.writes.clear()
        os.environ["NEUTRON_FONT_SMOOTHING"] = "BGR"
        self.assertEqual(N.ensure_system_text_settings(self.wine, self.prefix)["smoothing"], "bgr")
        d = self._written(DESK)
        self.assertEqual((d["FontSmoothingType"][1], d["FontSmoothingOrientation"][1]), ("2", "0"))

    def test_unknown_mode_is_cleartype(self):
        os.environ["NEUTRON_FONT_SMOOTHING"] = "sharp"
        self.assertEqual(N.font_smoothing_mode(), "cleartype")

    def test_grayscale_is_a_new_wine_prefix_s_values(self):
        # FontSmoothing "2", FontSmoothingType 1, FontSmoothingOrientation 1: what wineboot leaves in user.reg.
        self.assertEqual(N.FONT_SMOOTHING_MODES["grayscale"], ("2", 1, 1))

    def _env_conf(self, text):
        with open(os.path.join(self.prefix, "neutron-env.conf"), "w") as f:
            f.write(text)

    def test_mode_from_the_prefix_env_conf(self):
        # `neutron update` re-provisions every prefix without the user's shell environment: a choice made in the
        # prefix's neutron-env.conf must survive it.
        self._env_conf("# mine\nNEUTRON_FONT_SMOOTHING = grayscale\n")
        self.assertEqual(N.ensure_system_text_settings(self.wine, self.prefix)["smoothing"], "grayscale")
        self.assertEqual(self._written(DESK)["FontSmoothingType"], ("REG_DWORD", "1"))

    def test_environment_beats_the_env_conf(self):
        self._env_conf("NEUTRON_FONT_SMOOTHING=grayscale\n")
        os.environ["NEUTRON_FONT_SMOOTHING"] = "bgr"
        self.assertEqual(N.font_smoothing_mode(self.prefix), "bgr")

    def test_unknown_mode_in_env_conf_is_cleartype(self):
        self._env_conf("NEUTRON_FONT_SMOOTHING=subpixel\n")
        self.assertEqual(N.font_smoothing_mode(self.prefix), "cleartype")

    def test_nothing_beyond_what_windows_has(self):
        # His Windows 11: FontSmoothingGamma 0 (Wine's default already), no Avalon.Graphics values. Exactly three
        # Desktop values and the six WindowMetrics fonts are written, nothing else, in every mode.
        for mode in ("", "grayscale", "bgr"):
            self.writes.clear()
            os.environ["NEUTRON_FONT_SMOOTHING"] = mode
            N.ensure_system_text_settings(self.wine, self.prefix)
            self.assertEqual(sorted({k for k, _n, _t, _d in self.writes}), sorted({DESK, WM}), mode)
            self.assertEqual(sorted(self._written(DESK)),
                             ["FontSmoothing", "FontSmoothingOrientation", "FontSmoothingType"], mode)
            self.assertEqual(len(self.writes), 9, mode)

    # --- system UI fonts ---
    def test_logfont_layout(self):
        b = N.system_ui_logfont("Segoe UI", 9)
        self.assertEqual(len(b), 92)                                  # sizeof(LOGFONTW)
        h, w, esc, ori, weight = struct.unpack_from("<5i", b)
        self.assertEqual((h, w, esc, ori, weight), (9, 0, 0, 0, 400))  # positive height = point size in Wine
        self.assertEqual(b[23], 1)                                    # lfCharSet DEFAULT_CHARSET
        self.assertEqual(b[28:].decode("utf-16-le").rstrip("\0"), "Segoe UI")

    def test_segoe_ui_9pt_in_all_six_when_the_runtime_ships_selawik(self):
        self._selawik()
        r = N.ensure_system_text_settings(self.wine, self.prefix)
        w = self._written(WM)
        self.assertEqual(sorted(w), sorted(SIX))
        want = ("REG_BINARY", N.system_ui_logfont("Segoe UI", 9).hex())
        for name in SIX:
            self.assertEqual(w[name], want, name)
        self.assertEqual(r["ui_font"], "Segoe UI 9 pt")

    # A new Wine prefix's six values (first boot, from Wine's aero.msstyles), read from user.reg of a prefix the previous
    # CLI provisioned on runtime 11.10-218 (lab 2026-11-20): Tahoma, CaptionFont 10 pt, the other five 8 pt.
    WINE_FIRST_BOOT = {
        "CaptionFont": "0a000000000000000000000000000000900100000000000100000000" + "5400610068006f006d006100".ljust(128, "0"),
        **{n: "08000000000000000000000000000000900100000000000100000000" + "5400610068006f006d006100".ljust(128, "0")
           for n in SIX[1:]},
    }

    def test_wine_first_boot_values_go_back_on_a_runtime_without_selawik(self):
        r = N.ensure_system_text_settings(self.wine, self.prefix)
        w = self._written(WM)
        self.assertEqual(sorted(w), sorted(SIX))
        for name in SIX:
            self.assertEqual(w[name], ("REG_BINARY", self.WINE_FIRST_BOOT[name]), name)
        self.assertEqual(r["ui_font"], "Tahoma 10/8 pt")

    # --- the runtime gate: ClearType only where Tahoma has no bitmap strikes (Photoshop's 1-bit labels, psct) ---
    WINE_DESKTOP = {"FontSmoothing": ("REG_SZ", "2"), "FontSmoothingType": ("REG_DWORD", "1"),
                    "FontSmoothingOrientation": ("REG_DWORD", "1")}      # a new Wine prefix (B0, 11-20)

    def test_220_like_fix_and_selawik(self):
        self._selawik()
        r = N.ensure_system_text_settings(self.wine, self.prefix)
        d = self._written(DESK)
        self.assertEqual((d["FontSmoothingType"][1], d["FontSmoothingOrientation"][1]), ("2", "1"))
        self.assertEqual(self._written(WM)["MenuFont"], ("REG_BINARY", N.system_ui_logfont("Segoe UI", 9).hex()))
        self.assertEqual((r["smoothing"], r["ui_font"]), ("cleartype", "Segoe UI 9 pt"))

    def test_219_like_selawik_without_the_fix(self):
        self._selawik()
        self._tahoma(STRIKES)
        r = N.ensure_system_text_settings(self.wine, self.prefix)
        self.assertEqual(self._written(DESK), self.WINE_DESKTOP)
        self.assertEqual(self._written(WM)["MenuFont"], ("REG_BINARY", N.system_ui_logfont("Segoe UI", 9).hex()))
        self.assertEqual((r["smoothing"], r["ui_font"]), ("wine-default", "Segoe UI 9 pt"))

    def test_218_like_neither(self):
        self._tahoma(STRIKES)
        r = N.ensure_system_text_settings(self.wine, self.prefix)
        self.assertEqual(self._written(DESK), self.WINE_DESKTOP)
        for name in SIX:
            self.assertEqual(self._written(WM)[name], ("REG_BINARY", self.WINE_FIRST_BOOT[name]), name)
        self.assertEqual((r["smoothing"], r["ui_font"]), ("wine-default", "Tahoma 10/8 pt"))

    def test_without_the_fix_the_environment_does_not_turn_cleartype_on(self):
        self._tahoma(STRIKES)
        for mode in ("cleartype", "bgr"):
            self.writes.clear()
            os.environ["NEUTRON_FONT_SMOOTHING"] = mode
            N.ensure_system_text_settings(self.wine, self.prefix)
            self.assertEqual(self._written(DESK), self.WINE_DESKTOP, mode)

    def test_strikes_in_bold_tahoma_or_an_unreadable_tahoma_count_as_no_fix(self):
        self._tahoma(NO_STRIKES, bold=STRIKES)
        self.assertFalse(N._runtime_cleartype_ready(self.wine))
        self._tahoma(NO_STRIKES, bold=NO_STRIKES)
        self.assertTrue(N._runtime_cleartype_ready(self.wine))
        open(os.path.join(self.fonts, "tahoma.ttf"), "w").close()
        self.assertFalse(N._runtime_cleartype_ready(self.wine))
        os.remove(os.path.join(self.fonts, "tahoma.ttf"))
        self.assertFalse(N._runtime_cleartype_ready(self.wine))

    def test_idempotent(self):
        self._selawik()
        N.ensure_system_text_settings(self.wine, self.prefix)
        first = list(self.writes)
        self.writes.clear()
        N.ensure_system_text_settings(self.wine, self.prefix)
        self.assertEqual(first, self.writes)

    # --- wiring: provision and fonts repair both call it ---
    def _body(self, src, name):
        start = src.index("\ndef %s(" % name)
        end = src.index("\ndef ", start + 1)
        return src[start:end]

    def test_provision_and_repair_call_it(self):
        src = _source()
        call = '"step": "system_text_settings", **ensure_system_text_settings(wine, prefix)'
        self.assertEqual(src.count(call), 2)
        self.assertIn(call, self._body(src, "repair_prefix_fonts"))
        self.assertIn(call, self._body(src, "cmd_prefix_provision"))

    def test_update_reaches_existing_prefixes_through_provision(self):
        # `neutron update` moves every Neutron prefix onto the new runtime by running `prefix provision` in it, which is
        # how an existing prefix gets these settings without the user doing anything.
        src = _source()
        body = self._body(src, "_reprovision_prefixes")
        self.assertIn("_provision_quietly(p, version)", body)
        self.assertIn('"prefix",\n                        "provision", prefix]', self._body(src, "_provision_quietly"))
        self.assertIn("_reprovision_prefixes(", self._body(src, "cmd_setup"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
