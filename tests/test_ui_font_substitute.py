#!/usr/bin/env python3
"""Segoe UI is also a Windows font substitute, so Microsoft's GDI+ finds it (2026-11-18, VEGAS Pro 2027).

What broke: after any `prefix provision` on CLI 72c4e56 or later (11-17: "Segoe UI" falls back to Tahoma), VEGAS Pro 2027
stopped at start with "An error occurred starting Vegas Pro. An invalid argument was specified." Its VideoEffectsUI log:
"System.ArgumentException: Only TrueType fonts are supported. This is not a TrueType font. at System.Drawing.Font.FromLogFont
... Font.FromHfont ... Controller.InitializeSkinMode()". Wine's Replacements make "Segoe UI" a family GDI and DirectWrite
know, but Microsoft's GDI+ (the prefix's gdiplus.dll) lists fonts by their FILES' names (Tahoma, Adobe Clean), so it had
no "Segoe UI" and returned NotTrueTypeFont. Any active Segoe UI replacement does it (lab: Arial too); before 11-17 a
prefix without Adobe Clean had none. GDI+ resolves Windows' own alias mechanism, HKLM FontSubstitutes: with "Segoe UI"
= the family the replacement resolves to, the same provisioned prefix starts (lab 2/2; vprov/NOTES.md).

What the first version (a625891) broke, found on test build 11.10-216 the same day: InDesign's, Animate's and
Illustrator's menu bars read "Hkng Gfkv Nc{qwv" for "File Edit Layout". The lab's Adobe prefixes hold Adobe Clean as .ttf
AND .otf; GDI+ takes glyph numbers from the .ttf and draws them through GDI by family name; GDI took the .otf (first in
windows/Fonts by file name), whose glyphs are numbered two places apart. Windows resolves two files of one face the same
way (first added wins; lfOutPrecision does not steer it: his ttprecis run), so this is not a Wine fault to patch: the alias
may name Adobe Clean only when the prefix has it as TrueType and nothing else; otherwise Tahoma (fontrev/NOTES.md).

The invariants checked here:
- provision and `fonts repair` write FontSubstitutes "Segoe UI" = the family Wine's replacement picks: Adobe Clean when
  windows/Fonts has it, else the runtime's Tahoma; nothing when neither is there;
- Segoe UI and Microsoft Sans Serif only: the CJK UI names are FontLink\\SystemLink keys, and Wine ignores the links of a
  substituted name (Microsoft Sans Serif is one too, but Wine gives it Tahoma's links and adds both as fallbacks);
- Microsoft Sans Serif (2026-11-18, AutoCAD 2027: "Font 'Microsoft Sans Serif' cannot be found" at every start, GDI+
  FontFamilyNotFound in a prefix without Adobe Clean; lab: FontSubstitutes "Microsoft Sans Serif"="Tahoma" -> Ok) falls
  back to Tahoma like Segoe UI, so it names an installed family in every prefix;
- the substitute follows the replacement map (its first installed family), so the two cannot disagree.

Nothing here starts wine: reg_set is recorded, the prefix and the runtime's fonts dir are synthetic.

Run:  python3 tests/test_ui_font_substitute.py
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
        "neutron_cli_uifontsub", importlib.machinery.SourceFileLoader("neutron_cli_uifontsub", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()
SUBST = r"HKLM\Software\Microsoft\Windows NT\CurrentVersion\FontSubstitutes"


class UiFontSubstitute(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neutron-uifontsub-")
        self.prefix = os.path.join(self.tmp, "Prefix")
        os.makedirs(os.path.join(self.prefix, "drive_c", "windows", "Fonts"))
        rt = os.path.join(self.tmp, "rt")
        os.makedirs(os.path.join(rt, "bin"))
        os.makedirs(os.path.join(rt, "share", "wine", "fonts"))
        self.wine = os.path.join(rt, "bin", "wine")
        open(self.wine, "w").close()
        self.tahoma = os.path.join(rt, "share", "wine", "fonts", "tahoma.ttf")
        open(self.tahoma, "w").close()
        self.writes = []
        p = mock.patch.object(N, "reg_set", side_effect=lambda w, pfx, key, name, t, d: self.writes.append((key, name, t, d)))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.tmp)
        self.map = {**N.expected_font_replacements(None), **N.CJK_FONT_REPLACEMENTS}

    def adobe_clean(self, present, formats=("ttf",)):
        """Adobe Clean in windows/Fonts in the given formats: "ttf" = TrueType outlines (Lightroom Classic's files),
        "otf" = PostScript outlines (the Creative Cloud components' files). Real first bytes, the names mocked."""
        names = []
        for fmt in (formats if present else ()):
            name = "AdobeClean-Regular." + fmt
            with open(os.path.join(self.prefix, "drive_c", "windows", "Fonts", name), "wb") as f:
                f.write((b"\x00\x01\x00\x00" if fmt == "ttf" else b"OTTO") + b"\x00" * 12)
            names.append(name)
        return mock.patch.object(N, "_adobe_clean_in_fonts_dir", return_value=names)

    def test_without_adobe_clean_segoe_ui_is_tahoma(self):          # KNOWN-BAD: nothing written (VEGAS stops)
        with self.adobe_clean(False):
            r = N.ensure_ui_font_substitutes(self.wine, self.prefix, self.map)
        self.assertEqual(self.writes, [(SUBST, "Segoe UI", "REG_SZ", "Tahoma"),
                                       (SUBST, "Microsoft Sans Serif", "REG_SZ", "Tahoma")])
        self.assertEqual(r["written"], {"Segoe UI": "Tahoma", "Microsoft Sans Serif": "Tahoma"})

    def test_an_adobe_prefix_gets_adobe_clean(self):
        """Segoe UI only: Microsoft Sans Serif's stand-in is Arial, else Tahoma (2026-11-20, test_microsoft_sans_serif_arial)."""
        with self.adobe_clean(True):
            N.ensure_ui_font_substitutes(self.wine, self.prefix, self.map)
        self.assertEqual(self.writes, [(SUBST, "Segoe UI", "REG_SZ", "Adobe Clean"),
                                       (SUBST, "Microsoft Sans Serif", "REG_SZ", "Tahoma")])

    def test_adobe_clean_only_as_otf_is_not_a_gdiplus_family(self):     # KNOWN-BAD on a625891: "Adobe Clean" written
        """Microsoft's GDI+ reads TrueType outlines only: an alias to a family that is there only as .otf names nothing
        it has (the program fails as before the alias). The next family with a TrueType file is Tahoma."""
        with self.adobe_clean(True, formats=("otf",)):
            r = N.ensure_ui_font_substitutes(self.wine, self.prefix, self.map)
            self.assertEqual(N._installed_replacement_target(self.wine, self.prefix, self.map["Segoe UI"]), "Adobe Clean")
        self.assertEqual(r["written"], {"Segoe UI": "Tahoma", "Microsoft Sans Serif": "Tahoma"})

    def test_both_formats_is_not_one_file_for_gdi_and_gdiplus(self):          # KNOWN-BAD on a625891: "Adobe Clean"
        """Adobe Clean as .ttf AND .otf (the lab's Adobe prefixes): GDI+ numbers glyphs by the .ttf and draws through GDI,
        which takes the file that comes first (the .otf) -> InDesign's, Animate's and Illustrator's menu bars read
        "Hkng Gfkv Nc{qwv" (test build 216). Windows also takes the first of two files of one face. The alias is Tahoma."""
        with self.adobe_clean(True, formats=("ttf", "otf")):
            r = N.ensure_ui_font_substitutes(self.wine, self.prefix, self.map)
            self.assertEqual(N._installed_replacement_target(self.wine, self.prefix, self.map["Segoe UI"]), "Adobe Clean")
        self.assertEqual(r["written"], {"Segoe UI": "Tahoma", "Microsoft Sans Serif": "Tahoma"})

    def test_adobe_clean_only_as_ttf_is_the_alias(self):
        """One file per style: GDI and GDI+ cannot pick different files."""
        with self.adobe_clean(True, formats=("ttf",)):
            r = N.ensure_ui_font_substitutes(self.wine, self.prefix, self.map)
        self.assertEqual(r["written"], {"Segoe UI": "Adobe Clean", "Microsoft Sans Serif": "Tahoma"})

    def test_truetype_outlines_by_the_first_bytes(self):
        fd = os.path.join(self.prefix, "drive_c", "windows", "Fonts")
        for magic, want in ((b"\x00\x01\x00\x00", True), (b"true", True), (b"ttcf", True), (b"OTTO", False), (b"", False)):
            with open(os.path.join(fd, "x.bin"), "wb") as f:
                f.write(magic)
            self.assertEqual(N._font_file_has_truetype_outlines(os.path.join(fd, "x.bin")), want, magic)
        self.assertFalse(N._font_file_has_truetype_outlines(os.path.join(fd, "missing.ttf")))

    def test_nothing_installed_nothing_written(self):
        """No replacement is active then (Wine skips a replacement whose families are all absent), so no alias either."""
        os.remove(self.tahoma)
        with self.adobe_clean(False):
            r = N.ensure_ui_font_substitutes(self.wine, self.prefix, self.map)
        self.assertEqual(self.writes, [])
        self.assertEqual(r["skipped"], ["Segoe UI", "Microsoft Sans Serif"])

    def test_only_the_ui_names(self):
        """The CJK names are SystemLink keys (FontLink\\SystemLink in every prefix); a substitute would drop their links."""
        with self.adobe_clean(True):
            N.ensure_ui_font_substitutes(self.wine, self.prefix, self.map)
        self.assertEqual([w[1] for w in self.writes], ["Segoe UI", "Microsoft Sans Serif"])
        self.assertEqual(N.UI_FONT_SUBSTITUTES, ("Segoe UI", "Microsoft Sans Serif"))
        for name in N.CJK_FONT_REPLACEMENTS:
            self.assertNotIn(name, N.UI_FONT_SUBSTITUTES)

    def test_microsoft_sans_serif_names_an_installed_family(self):     # KNOWN-BAD before: "Adobe Clean" only
        """AutoCAD's prefix has no Adobe Clean: the old one-name replacement resolved to nothing, so no substitute.
        (This synthetic runtime has no arial.ttf, so the Arial stand-in of 2026-11-20 falls back to Tahoma here.)"""
        self.assertEqual(N._replacement_choices(self.map["Microsoft Sans Serif"]), ["Arial", "Tahoma"])
        with self.adobe_clean(False):
            self.assertEqual(N._installed_replacement_target(self.wine, self.prefix, self.map["Microsoft Sans Serif"]),
                             "Tahoma")
            self.assertIsNone(N._installed_replacement_target(self.wine, self.prefix, "Adobe Clean"))

    def test_the_substitute_follows_the_replacement_map(self):
        """The substitute is the replacement's first installed family, in the map's own order."""
        self.assertEqual(N._replacement_choices(self.map["Segoe UI"]), ["Adobe Clean", "Selawik", "Tahoma"])
        with self.adobe_clean(False):
            self.assertEqual(N._installed_replacement_target(self.wine, self.prefix, ("Tahoma", "Adobe Clean")), "Tahoma")
            self.assertIsNone(N._installed_replacement_target(self.wine, self.prefix, "Adobe Clean"))   # pre-11-17 map
        with self.adobe_clean(True):
            self.assertEqual(N._installed_replacement_target(self.wine, self.prefix, ("Tahoma", "Adobe Clean")), "Tahoma")

    def test_provision_and_fonts_repair_write_it(self):
        """Both writers of the replacement map also write the substitute, right after registering the fonts."""
        with open(_CLI) as f:
            src = f.read()
        prov = src[src.index("def cmd_prefix_provision("):]
        prov = prov[:prov.index("\ndef ", 1)]
        self.assertIn('steps.append({"step": "ui_font_substitutes", **ensure_ui_font_substitutes(wine, prefix, fonts)})', prov)
        self.assertLess(prov.index('"step": "font_register"'), prov.index('"step": "ui_font_substitutes"'))
        self.assertIn('steps.append({"step": "ui_font_substitutes", **ensure_ui_font_substitutes(wine, prefix, expected)})', src)
        self.assertEqual(src.count("**ensure_ui_font_substitutes(wine, prefix,"), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
