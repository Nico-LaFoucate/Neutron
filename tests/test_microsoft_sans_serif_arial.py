#!/usr/bin/env python3
"""Microsoft Sans Serif's stand-in is Arial: Windows' dialog widths (2026-11-20, AutoCAD 2027 Select File).

What he saw: AutoCAD 2027's Select File dialog cut off "Files of type:" (its second line clipped) at 168 dpi. The dialog
template (anavRes.dll) asks for "Microsoft Sans Serif" 8 pt with a 42x8 DLU label. Dialogs are laid out in units of the
font's average a-z/A-Z width (the dialog base unit), so the stand-in decides how wide every control is. The CLI mapped
Microsoft Sans Serif to Tahoma (Adobe Clean first in Adobe prefixes):

  8 pt, 216 dpi (24 px)      average   base unit   42-DLU label   "Files of type:"
  Windows Microsoft Sans Serif 13.96      14          147 px          136 px  fits    (his run, round 46)
  Arial (core fonts / Wine)    13.92      14          147 px          136 px  fits    (lab, msmet.exe)
  Tahoma                       13.15      13          137 px          139 px  WRAPS
  Selawik                      13.28      13          137 px          135 px  fits, but base 13 and 32 px tall
  Adobe Clean                  12.28      12          126 px          123 px  fits, every control 14 % narrower
  168 dpi (19 px): Arial 11.36 -> 11, label 116 px, text 109; Tahoma 10.38 -> 10, label 105 px, text 107 = AutoCAD's clip.

So the stand-in is Arial: the Microsoft core-fonts arial.ttf provision installs, else Wine's own arial.ttf in the runtime
(the same widths, lab). Tahoma stays as the fallback; Adobe Clean is no longer first. Both the Wine replacement (GDI,
DirectWrite) and the FontSubstitute (Microsoft's GDI+: family "Arial", status Ok, lab) name it. What stays imperfect:
Arial's line height is 27 px at 216 dpi where Windows' Microsoft Sans Serif is 29, so dialogs are ~7 % shorter.

Not changed: "MS Shell Dlg" (Windows: Microsoft Sans Serif; Wine: Tahoma). Wine's dialogs do not switch a DS_SHELLFONT
template to "MS Shell Dlg 2" as Windows does, so pointing it at Arial would move those dialogs (Tahoma on Windows) and every
Wine dialog too; and GDI+ does not follow "MS Shell Dlg"="Microsoft Sans Serif" into a second substitute (FontFamilyNotFound).

Kill switch: NEUTRON_MSSANS_ARIAL=0 (environment, else the prefix's neutron-env.conf) writes ("Adobe Clean", "Tahoma").

Nothing here starts wine: reg_set is recorded, the prefix and the runtime's fonts dir are synthetic.

Run:  python3 tests/test_microsoft_sans_serif_arial.py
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
        "neutron_cli_mssans", importlib.machinery.SourceFileLoader("neutron_cli_mssans", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()
SUBST = r"HKLM\Software\Microsoft\Windows NT\CurrentVersion\FontSubstitutes"
MSS = "Microsoft Sans Serif"
TTF = b"\x00\x01\x00\x00" + b"\x00" * 12


class MicrosoftSansSerifArial(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neutron-mssans-")
        self.prefix = os.path.join(self.tmp, "Prefix")
        self.fonts = os.path.join(self.prefix, "drive_c", "windows", "Fonts")
        os.makedirs(self.fonts)
        rt = os.path.join(self.tmp, "rt")
        os.makedirs(os.path.join(rt, "bin"))
        self.wfd = os.path.join(rt, "share", "wine", "fonts")
        os.makedirs(self.wfd)
        self.wine = os.path.join(rt, "bin", "wine")
        open(self.wine, "w").close()
        self.put(self.wfd, "tahoma.ttf")
        self.writes = []
        for name, kw in (("reg_set", {"side_effect": lambda w, p, k, n, t, d: self.writes.append((k, n, t, d))}),
                         ("_adobe_clean_in_fonts_dir", {"return_value": []})):
            p = mock.patch.object(N, name, **kw)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.tmp)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("NEUTRON_MSSANS_ARIAL", None)

    def put(self, folder, name, data=TTF):
        with open(os.path.join(folder, name), "wb") as f:
            f.write(data)

    def substitutes(self, prefix=None):
        r = N.ensure_ui_font_substitutes(self.wine, self.prefix, N.expected_font_replacements(None, prefix))
        return r["written"]

    def test_the_map_names_arial_then_tahoma(self):                    # KNOWN-BAD before: ("Adobe Clean", "Tahoma")
        self.assertEqual(N.PROVISION_FONT_REPLACEMENTS[MSS], ("Arial", "Tahoma"))
        self.assertEqual(N.expected_font_replacements(None)[MSS], ("Arial", "Tahoma"))
        self.assertNotIn("Adobe Clean", N._replacement_choices(N.expected_font_replacements(None)[MSS]))

    def test_core_fonts_arial_is_the_stand_in(self):                   # KNOWN-BAD before: "Tahoma" (base unit 13)
        """Every provisioned prefix has the Microsoft core fonts (arial.ttf in windows/Fonts)."""
        self.put(self.fonts, "arial.ttf")
        self.assertEqual(N._installed_replacement_target(self.wine, self.prefix, N.PROVISION_FONT_REPLACEMENTS[MSS]), "Arial")
        self.assertEqual(self.substitutes()[MSS], "Arial")
        self.assertIn((SUBST, MSS, "REG_SZ", "Arial"), self.writes)

    def test_wines_own_arial_is_enough(self):
        """A prefix whose core-fonts fetch failed still has the runtime's arial.ttf (Wine's, the same widths)."""
        self.put(self.wfd, "arial.ttf")
        self.assertEqual(N._arial_files(self.wine, self.prefix), [os.path.join(self.wfd, "arial.ttf")])
        self.assertEqual(self.substitutes()[MSS], "Arial")

    def test_an_adobe_prefix_gets_arial_too(self):                     # KNOWN-BAD before: Adobe Clean (base unit 12)
        """Adobe Clean is narrower than Microsoft Sans Serif (12.28 vs 13.96 px at 24 px): not the stand-in, even where it
        is installed. Segoe UI keeps Adobe Clean."""
        self.put(self.fonts, "arial.ttf")
        self.put(self.fonts, "AdobeClean-Regular.ttf")
        with mock.patch.object(N, "_adobe_clean_in_fonts_dir", return_value=["AdobeClean-Regular.ttf"]):
            self.assertEqual(N._installed_replacement_target(self.wine, self.prefix, N.PROVISION_FONT_REPLACEMENTS[MSS]),
                             "Arial")
            w = self.substitutes()
        self.assertEqual(w, {"Segoe UI": "Adobe Clean", MSS: "Arial"})

    def test_no_arial_falls_back_to_tahoma(self):
        self.assertEqual(N._arial_files(self.wine, self.prefix), [])
        self.assertEqual(self.substitutes()[MSS], "Tahoma")

    def test_an_arial_that_is_not_truetype_is_not_a_gdiplus_alias(self):
        """The FontSubstitute must name a family GDI+ can read (TrueType outlines); the replacement may still use it."""
        self.put(self.fonts, "arial.ttf", b"OTTO" + b"\x00" * 12)
        self.assertEqual(N._installed_replacement_target(self.wine, self.prefix, ("Arial", "Tahoma")), "Arial")
        self.assertEqual(N._installed_replacement_target(self.wine, self.prefix, ("Arial", "Tahoma"), truetype=True), "Tahoma")

    def test_kill_switch_environment(self):
        os.environ["NEUTRON_MSSANS_ARIAL"] = "0"
        self.put(self.fonts, "arial.ttf")
        self.assertEqual(N.expected_font_replacements(None)[MSS], ("Adobe Clean", "Tahoma"))
        self.assertEqual(self.substitutes()[MSS], "Tahoma")
        os.environ["NEUTRON_MSSANS_ARIAL"] = "1"
        self.assertEqual(N.expected_font_replacements(None)[MSS], ("Arial", "Tahoma"))

    def test_kill_switch_in_neutron_env_conf(self):
        """`neutron update` re-provisions every prefix: a choice in neutron-env.conf survives it; the environment wins."""
        with open(os.path.join(self.prefix, "neutron-env.conf"), "w") as f:
            f.write("# lab\nNEUTRON_MSSANS_ARIAL=0\n")
        self.assertEqual(N.expected_font_replacements(None, self.prefix)[MSS], ("Adobe Clean", "Tahoma"))
        self.assertEqual(N.expected_font_replacements(None)[MSS], ("Arial", "Tahoma"))
        os.environ["NEUTRON_MSSANS_ARIAL"] = "1"
        self.assertEqual(N.expected_font_replacements(None, self.prefix)[MSS], ("Arial", "Tahoma"))

    def test_kill_switch_leaves_a_runtime_map_alone(self):
        """A runtime fonts.json with its own value is not rewritten by the switch."""
        rt = os.path.join(self.tmp, "rt")
        with open(os.path.join(rt, "fonts.json"), "w") as f:
            f.write('{"Microsoft Sans Serif": ["Liberation Sans", "Tahoma"]}')
        os.environ["NEUTRON_MSSANS_ARIAL"] = "0"
        self.assertEqual(N.expected_font_replacements(rt)[MSS], ("Liberation Sans", "Tahoma"))

    def test_ms_shell_dlg_is_not_substituted(self):
        """On a runtime without the DS_SHELLFONT user32 (this synthetic one) "MS Shell Dlg" stays Wine's Tahoma; the
        runtime that has it: tests/test_mssans_shell_dlg.py."""
        self.put(self.fonts, "arial.ttf")
        self.substitutes()
        self.assertNotIn("MS Shell Dlg", [w[1] for w in self.writes])
        self.assertNotIn("MS Shell Dlg", N.PROVISION_FONT_REPLACEMENTS)
        self.assertEqual(N.UI_FONT_SUBSTITUTES, ("Segoe UI", MSS))

    def test_every_writer_and_the_check_pass_the_prefix(self):
        """provision, `fonts check` and `fonts repair` read the map with the prefix, so neutron-env.conf reaches all three."""
        with open(_CLI) as f:
            src = f.read()
        self.assertEqual(src.count("expected_font_replacements(resolve_runtime(), prefix)"), 2)
        self.assertEqual(src.count("fonts = expected_font_replacements(runtime, prefix)"), 1)
        self.assertEqual(src.count("expected_font_replacements(resolve_runtime())"), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
