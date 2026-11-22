#!/usr/bin/env python3
"""Segoe UI's stand-in is Selawik when the runtime ships it (2026-11-19, Toon Boom License Wizard).

What he saw: letters touching in Toon Boom's License Wizard ("Or", "LICENSE"). Windows' UI font is Segoe UI; Neutron
answered that name with Tahoma, which is wider, and whose small sizes are bitmaps with their own advances. Measured with
the same probe on both systems (glyphfit, 1-bit ink of "ACTIVATE LICENSE KEYS Or Subscription" at h=-16): Windows Segoe UI
2 touching pairs, Tahoma 8 (design advances); Selawik under Wine 2.

Selawik is Microsoft's open-licensed (SIL OFL 1.1) fallback for Segoe UI: same vertical metrics, TrueType outlines only,
one file per style, the families Selawik / Selawik Light / Selawik Semibold / Selawik Semilight. The runtime carries the
five files in share/wine/fonts next to Tahoma, unmodified and under their own names (the license reserves the name
Selawik for the original files; nothing is renamed to "Segoe UI"). Only the alias changes:

- Replacements "Segoe UI" = Adobe Clean, else Selawik, else Tahoma. Wine takes the first family that is installed, so an
  Adobe prefix keeps Adobe Clean (Photoshop, Premiere, After Effects and Lightroom draw their own UI text with it), a
  runtime without Selawik keeps Tahoma, and nothing has to be gated on a version number;
- FontSubstitutes "Segoe UI" (what Microsoft's GDI+ resolves, VEGAS Pro's start) follows: the first of those families
  that is TrueType only -- Selawik instead of Tahoma in a prefix whose Adobe Clean is there in both formats;
- Microsoft Sans Serif is not touched: Windows' own micross.ttf is Tahoma-like, and AutoCAD's fix (11-18) stays as it is.

Nothing here starts wine: reg_set is recorded, the prefix and the runtime's fonts dir are synthetic.

Run:  python3 tests/test_segoe_ui_selawik.py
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
        "neutron_cli_selawik", importlib.machinery.SourceFileLoader("neutron_cli_selawik", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()
SUBST = r"HKLM\Software\Microsoft\Windows NT\CurrentVersion\FontSubstitutes"
REPL = r"HKCU\Software\Wine\Fonts\Replacements"


class SegoeUiSelawik(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neutron-selawik-")
        self.prefix = os.path.join(self.tmp, "Prefix")
        os.makedirs(os.path.join(self.prefix, "drive_c", "windows", "Fonts"))
        rt = os.path.join(self.tmp, "rt")
        os.makedirs(os.path.join(rt, "bin"))
        self.fonts = os.path.join(rt, "share", "wine", "fonts")
        os.makedirs(self.fonts)
        self.wine = os.path.join(rt, "bin", "wine")
        open(self.wine, "w").close()
        open(os.path.join(self.fonts, "tahoma.ttf"), "w").close()
        self.writes = []
        p = mock.patch.object(N, "reg_set", side_effect=lambda w, pfx, key, name, t, d: self.writes.append((key, name, t, d)))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.tmp)
        self.map = N.expected_font_replacements(None)

    def ship_selawik(self):
        for name in ("selawk.ttf", "selawkb.ttf", "selawkl.ttf", "selawksb.ttf", "selawksl.ttf"):
            with open(os.path.join(self.fonts, name), "wb") as f:
                f.write(b"\x00\x01\x00\x00" + b"\x00" * 12)

    def adobe_clean(self, formats=()):
        names = []
        for fmt in formats:
            name = "AdobeClean-Regular." + fmt
            with open(os.path.join(self.prefix, "drive_c", "windows", "Fonts", name), "wb") as f:
                f.write((b"\x00\x01\x00\x00" if fmt == "ttf" else b"OTTO") + b"\x00" * 12)
            names.append(name)
        return mock.patch.object(N, "_adobe_clean_in_fonts_dir", return_value=names)

    def substitutes(self, formats=()):
        with self.adobe_clean(formats):
            return N.ensure_ui_font_substitutes(self.wine, self.prefix, self.map)["written"]

    def test_the_map_names_selawik_between_adobe_clean_and_tahoma(self):          # KNOWN-BAD before: no Selawik
        self.assertEqual(self.map["Segoe UI"], ("Adobe Clean", "Selawik", "Tahoma"))
        self.assertEqual(N.SELAWIK, "Selawik")

    def test_it_is_written_as_a_list_wine_reads_in_order(self):
        N.write_font_replacement(self.wine, self.prefix, "Segoe UI", self.map["Segoe UI"])
        self.assertEqual(self.writes, [(REPL, "Segoe UI", "REG_MULTI_SZ", "Adobe Clean\\0Selawik\\0Tahoma")])

    def test_a_program_prefix_on_a_runtime_with_selawik(self):                   # KNOWN-BAD before: "Tahoma"
        """Toon Boom, VEGAS, Pro Tools: no Adobe Clean. GDI, DirectWrite and Microsoft's GDI+ all get Selawik."""
        self.ship_selawik()
        with self.adobe_clean():
            self.assertEqual(N._installed_replacement_target(self.wine, self.prefix, self.map["Segoe UI"]), "Selawik")
        self.assertEqual(self.substitutes()["Segoe UI"], "Selawik")

    def test_a_runtime_without_selawik_keeps_tahoma(self):
        """11.10-217 and older ship no Selawik: Wine skips the family, and the alias must not name it either (an alias to
        a family GDI+ does not have is VEGAS's start error again)."""
        self.assertFalse(N._runtime_ships_selawik(self.wine))
        with self.adobe_clean():
            self.assertEqual(N._installed_replacement_target(self.wine, self.prefix, self.map["Segoe UI"]), "Tahoma")
        self.assertEqual(self.substitutes(), {"Segoe UI": "Tahoma", "Microsoft Sans Serif": "Tahoma"})

    def test_an_adobe_prefix_keeps_adobe_clean_for_gdi_and_directwrite(self):
        """Photoshop's, Premiere's, After Effects' and Lightroom's own UI text asks DirectWrite for Segoe UI and has
        always been drawn in Adobe Clean: the replacement's first installed family does not change."""
        self.ship_selawik()
        for formats in (("ttf",), ("otf",), ("ttf", "otf")):
            with self.adobe_clean(formats):
                self.assertEqual(N._installed_replacement_target(self.wine, self.prefix, self.map["Segoe UI"]),
                                 "Adobe Clean", formats)

    def test_gdiplus_alias_in_a_two_format_adobe_prefix_is_selawik(self):        # KNOWN-BAD before: "Tahoma"
        """Adobe Clean as .ttf and .otf cannot be the GDI+ alias (InDesign's garbled menu bar, test build 216); the next
        TrueType-only family is now Selawik, not Tahoma."""
        self.ship_selawik()
        self.assertEqual(self.substitutes(("ttf", "otf"))["Segoe UI"], "Selawik")
        self.writes.clear()
        self.assertEqual(self.substitutes(("otf",))["Segoe UI"], "Selawik")

    def test_gdiplus_alias_in_a_truetype_only_adobe_prefix_stays_adobe_clean(self):
        self.ship_selawik()
        self.assertEqual(self.substitutes(("ttf",))["Segoe UI"], "Adobe Clean")

    def test_microsoft_sans_serif_is_not_touched(self):
        """Windows' Microsoft Sans Serif is its own font, not Segoe UI: never Selawik. (Its stand-in is Arial since
        2026-11-20; this synthetic runtime has no arial.ttf, so Tahoma.)"""
        self.ship_selawik()
        self.assertEqual(self.map["Microsoft Sans Serif"], ("Arial", "Tahoma"))
        self.assertEqual(self.substitutes()["Microsoft Sans Serif"], "Tahoma")
        self.writes.clear()
        self.assertEqual(self.substitutes(("ttf", "otf"))["Microsoft Sans Serif"], "Tahoma")

    def test_only_segoe_ui_names_selawik(self):
        for name, value in {**self.map, **N.CJK_FONT_REPLACEMENTS, **N.ICON_FONT_REPLACEMENTS}.items():
            if name != "Segoe UI":
                self.assertNotIn("Selawik", N._replacement_choices(value), name)

    def test_selawik_counts_only_from_the_runtime_of_this_wine(self):
        """The check looks where Wine itself loads its fonts from (beside tahoma.ttf), so a prefix moved to an older
        runtime gets Tahoma again at its next provision."""
        self.assertFalse(N._runtime_ships_selawik(None))
        self.assertFalse(N._runtime_ships_selawik(self.wine))
        self.ship_selawik()
        self.assertTrue(N._runtime_ships_selawik(self.wine))
        os.remove(os.path.join(self.fonts, "selawk.ttf"))          # the Regular file is the one the alias needs
        self.assertFalse(N._runtime_ships_selawik(self.wine))

    def test_the_files_are_never_renamed(self):
        """OFL 1.1 reserves the name Selawik for the unmodified files and "Segoe" is Microsoft's trademark: the CLI must
        not write, copy or edit a font file for this -- only the two registry aliases."""
        with open(_CLI) as f:
            src = f.read()
        self.assertEqual(src.count("SELAWIK_FILE"), 2)             # its definition + the one existence check
        self.assertNotIn('"Segoe UI (TrueType)"', src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
