#!/usr/bin/env python3
"""Tests for `neutron fonts check` (bin/neutron: fonts_verdict and the checks under it).

Every test here is validated against a KNOWN-BAD state as well as a good one. The reason is on
record: `doctor` once returned healthy on a build we knew was broken, and the first version of
the Roman-default check condemned the healthy dev-box prefix. A check that has never seen a
broken prefix is not a check (wiki INCIDENTS.md 2026-08-11 / 2026-08-25).

The prefixes are synthetic and hermetic: a minimal TrueType `name` table is generated in-process
with whatever PostScript name a test needs, so nothing here depends on the host's fonts, a
runtime, or wine. `fonts_verdict` never starts wine, which is what makes that possible.

Run:  python3 tests/test_fonts.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import os
import shutil
import struct
import sys
import tempfile
import unittest

_CLI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")


def _load_cli():
    spec = importlib.util.spec_from_loader(
        "neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()

# Wine's substitutes carry exactly these PostScript names (read from the 11.10-85 runtime's
# share/wine/fonts with font_postscript_names on 2026-09-13).
WINE_PS = {"times.ttf": "WineTimesNewRoman", "arial.ttf": "WineArial", "cour.ttf": "WineCourierNew"}


def make_ttf(ps_name, mac_record=False, family=None):
    """A minimal sfnt with only a `name` table: enough for the name-table readers.

    mac_record=True adds a Macintosh-platform nameID 6 record whose bytes are UTF-16 (the shape
    the genuine Microsoft core fonts have), so the parser's two-record handling is exercised.
    family adds a nameID 1 record -- what a replacement TARGET is verified by."""
    recs = []
    if mac_record:
        recs.append((1, 0, 0, 6, ps_name.encode("utf-16-be")))
    if family:
        recs.append((3, 1, 0x409, 1, family.encode("utf-16-be")))
    recs.append((3, 1, 0x409, 6, ps_name.encode("utf-16-be")))
    strings = b"".join(r[4] for r in recs)
    name = struct.pack(">HHH", 0, len(recs), 6 + 12 * len(recs))
    off = 0
    for pid, eid, lid, nid, raw in recs:
        name += struct.pack(">HHHHHH", pid, eid, lid, nid, len(raw), off)
        off += len(raw)
    name += strings
    header = struct.pack(">IHHHH", 0x00010000, 1, 16, 0, 0)
    table = b"name" + struct.pack(">III", 0, 12 + 16, len(name))
    return header + table + name


def cache_record(font_name, family, style, length=330412):
    return ("%BeginFont\nHandler:WinTTHandler\nFontType:TrueType\nFontName:{f}\nFamilyName:{fam}\n"
            "StyleName:{s}\nMenuName:{fam}\nWritingScript:Roman\nFileLength:{n}\n%EndFont\n"
            ).format(f=font_name, fam=family, s=style, n=length)


# The map a prefix on THIS machine is expected to carry (runtime fonts.json when present).
EXPECTED_MAP = N.expected_font_replacements(N.resolve_runtime())


class Prefix:
    """A throwaway synthetic prefix: windows/Fonts, a user dir, system.reg and user.reg."""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="neutron-fonts-test-")
        self.fonts = os.path.join(self.root, "drive_c", "windows", "Fonts")
        os.makedirs(self.fonts)
        self.cache_dir = os.path.join(self.root, "drive_c", "users", "tester", "AppData", "Local",
                                      "Temp", "Adobe", "After Effects", "25.3", "Typesupport")
        os.makedirs(self.cache_dir)
        self.registered = []
        self.replacements = {**EXPECTED_MAP, **N.CJK_FONT_REPLACEMENTS}   # what provision writes
        self.write_reg()

    def font(self, filename, ps_name, mac_record=False, register=True, family=None):
        with open(os.path.join(self.fonts, filename), "wb") as f:
            f.write(make_ttf(ps_name, mac_record, family))
        if register:
            self.registered.append(filename)
            self.write_reg()

    def write_reg(self):
        lines = ["WINE REGISTRY Version 2", ";; All keys relative to \\\\Machine", "",
                 "[Software\\\\Microsoft\\\\Windows NT\\\\CurrentVersion\\\\Fonts] 1789168449",
                 "#time=1dd42433fd724f6"]
        for fn in self.registered:
            stem = os.path.splitext(fn)[0]
            lines.append('"%s (TrueType)"="%s"' % (stem, fn))
        # a host font registered by full DOS path, as register_prefix_fonts() writes them
        lines.append('"@Noto Sans CJK HK (TrueType)"="Z:\\\\usr\\\\share\\\\fonts\\\\noto-cjk\\\\NotoSansCJK-Regular.ttc"')
        lines += ["", "[Software\\\\Wine\\\\Fonts] 1789168449", '"Something"="else"', ""]
        with open(os.path.join(self.root, "system.reg"), "w") as f:
            f.write("\n".join(lines))
        ulines = ["WINE REGISTRY Version 2", ";; All keys relative to \\\\User\\\\S-1-5-21-0-0-0-1000", "",
                  "[Software\\\\Wine\\\\Drivers] 1789168449", '"Graphics"="wayland"', ""]
        if self.replacements is not None:
            ulines += ["[Software\\\\Wine\\\\Fonts\\\\Replacements] 1789168449", "#time=1dd3be727dfa524"]
            ulines += [('"%s"=str(7):"%s\\0"' % (k, "\\0".join(v)) if isinstance(v, tuple) else '"%s"="%s"' % (k, v))
                       for k, v in self.replacements.items()]
            ulines.append("")
        ulines += ["[Software\\\\Wine\\\\Fonts] 1789168449", '"Unrelated"="value"', ""]
        with open(os.path.join(self.root, "user.reg"), "w") as f:
            f.write("\n".join(ulines))

    def cache(self, *records):
        with open(os.path.join(self.cache_dir, "AdobeFnt_OSFonts.lst"), "w") as f:
            f.write("%!Adobe-FontList 1.25\n%Locale:0x409\n\n" + "".join(records))

    def genuine_roman(self):
        self.font("times.ttf", "TimesNewRomanPSMT", mac_record=True)
        self.font("arial.ttf", "ArialMT", mac_record=True, family="Arial")   # Microsoft Sans Serif's stand-in (11-20)
        self.font("cour.ttf", "CourierNewPSMT", mac_record=True)

    def wine_roman(self):
        for fn, ps in WINE_PS.items():
            self.font(fn, ps)

    def core_six(self):
        for n in N._MS_CORE_FONTS:
            self.font(n + ".ttf", n.capitalize())

    def adobe_clean(self, register=True):
        self.font("AdobeClean-Regular.otf", "AdobeClean-Regular", register=register, family="Adobe Clean")

    def photoshop(self):
        """An installed Photoshop (its exe), so the prefix counts as an Adobe prefix."""
        exe = N._resolve_app_exe(self.root, N.APP_PROFILES["photoshop"]["exe"])
        os.makedirs(os.path.dirname(exe), exist_ok=True)
        open(exe, "w").close()

    def healthy(self):
        self.genuine_roman()
        self.core_six()
        self.adobe_clean()

    def cleanup(self):
        shutil.rmtree(self.root, ignore_errors=True)


def by_name(verdict):
    return {c["name"]: c for c in verdict["checks"]}


class FontsVerdict(unittest.TestCase):
    def setUp(self):
        self.p = Prefix()
        self.addCleanup(self.p.cleanup)

    # --- the synthetic font is a faithful stand-in ------------------------------------------
    def test_postscript_parser_reads_both_records(self):
        """Genuine MS fonts carry a Mac-platform nameID 6 whose bytes are UTF-16 and a Windows
        one; the first parser returned only the first record and condemned the healthy prefix."""
        self.p.font("times.ttf", "TimesNewRomanPSMT", mac_record=True)
        names = N.font_postscript_names(os.path.join(self.p.fonts, "times.ttf"))
        self.assertIn("TimesNewRomanPSMT", names)
        self.p.font("arial.ttf", "WineArial")
        self.assertIn("WineArial", N.font_postscript_names(os.path.join(self.p.fonts, "arial.ttf")))

    # --- healthy ---------------------------------------------------------------------------
    def test_healthy_prefix_is_good_with_nothing_to_repair(self):
        self.p.healthy()
        v = N.fonts_verdict(self.p.root)
        self.assertEqual(v["status"], "good", v)
        self.assertEqual(v["repair"], [])
        self.assertTrue(all(c["status"] == "good" for c in v["checks"]), v["checks"])
        self.assertIn("Fonts are good", v["summary"])

    # --- the After Effects fault: Roman defaults by PostScript name -------------------------
    def test_all_three_wine_substitutes_is_bad(self):
        """The files exist under the real Microsoft filenames. A presence check passes; this
        must not."""
        self.p.wine_roman()
        self.p.core_six()
        v = N.fonts_verdict(self.p.root)
        self.assertEqual(v["status"], "bad")
        self.assertEqual(by_name(v)["roman-default"]["status"], "bad")
        self.assertIn("After Effects will not start", v["summary"])
        self.assertIn("restore a genuine Times New Roman / Arial / Courier New", v["repair"])
        states = {f["file"]: f["state"] for f in by_name(v)["roman-default"]["files"]}
        self.assertEqual(states, {"times.ttf": "wine-substitute", "arial.ttf": "wine-substitute",
                                  "cour.ttf": "wine-substitute"})

    def test_missing_roman_files_is_bad(self):
        self.p.core_six()
        v = N.fonts_verdict(self.p.root)
        self.assertEqual(by_name(v)["roman-default"]["status"], "bad")
        self.assertEqual(v["status"], "bad")

    def test_one_genuine_face_is_enough(self):
        """CoolType falls back. An earlier version failed on any fake and told a user to delete
        a correct cache -- the false PASS, mirrored. Do not regress it.
        The genuine Arial carries its family name (nameID 1 "Arial") as Microsoft's file does: Arial is
        Microsoft Sans Serif's stand-in since 510d1f0, and a replacement target is verified by its family
        name, so a fake ArialMT without one read as "Tahoma absent" (the fixture, not the check, was wrong;
        genuine_roman() got the family in 510d1f0, this test did not)."""
        self.p.font("times.ttf", "WineTimesNewRoman")
        self.p.font("arial.ttf", "ArialMT", mac_record=True, family="Arial")
        self.p.font("cour.ttf", "WineCourierNew")
        self.p.core_six()
        self.p.adobe_clean()
        v = N.fonts_verdict(self.p.root)
        self.assertEqual(by_name(v)["roman-default"]["status"], "good", v)
        self.assertEqual(v["status"], "good", v)

    # --- the build tester's three days: genuine files, stale cache -------------------------
    def test_stale_cache_over_genuine_files_is_bad_and_invalidation_fixes_it(self):
        self.p.healthy()
        self.p.cache(cache_record("WineTimesNewRoman", "Times New Roman", "Regular", 147172),
                     cache_record("TimesNewRomanPS-BoldMT", "Times New Roman", "Bold"),
                     cache_record("WineArial", "Arial", "Regular", 134188),
                     cache_record("WineCourierNew", "Courier New", "Regular", 143264))
        v = N.fonts_verdict(self.p.root)
        self.assertEqual(v["status"], "bad", v)
        self.assertEqual(by_name(v)["roman-default"]["status"], "good")   # the files ARE fine
        self.assertEqual(by_name(v)["cooltype-cache"]["status"], "bad")
        self.assertIn("cache", v["summary"])
        self.assertIn("delete CoolType's stale font cache (Adobe rebuilds it)", v["repair"])
        # the repair primitive, then the same check must pass -- both directions
        self.assertEqual(N.invalidate_cooltype_caches(self.p.root), 1)
        v2 = N.fonts_verdict(self.p.root)
        self.assertEqual(v2["status"], "good", v2)

    def test_faithful_cache_is_good(self):
        self.p.healthy()
        self.p.cache(cache_record("TimesNewRomanPSMT", "Times New Roman", "Regular"),
                     cache_record("ArialMT", "Arial", "Regular"),
                     cache_record("CourierNewPSMT", "Courier New", "Regular"))
        v = N.fonts_verdict(self.p.root)
        self.assertEqual(by_name(v)["cooltype-cache"]["status"], "good", v)
        self.assertEqual(v["status"], "good")

    def test_cjk_wine_records_are_not_blamed(self):
        """Every real prefix carries WineYahei / WineTahoma / WineSymbol records. A lookup that
        searched the whole file for FontName:Wine* blamed a CJK face for the Roman default."""
        self.p.healthy()
        self.p.cache(cache_record("WineYahei", "Microsoft YaHei", "Regular"),
                     cache_record("WineTahoma", "Tahoma", "Regular"),
                     cache_record("TimesNewRomanPSMT", "Times New Roman", "Regular"),
                     cache_record("WineArial", "Arial", "Regular", 134188))
        v = N.fonts_verdict(self.p.root)
        self.assertEqual(by_name(v)["cooltype-cache"]["status"], "good", v)

    # --- the video trio: the six names Wine ships nothing under ----------------------------
    def test_missing_core_fonts_is_bad(self):
        self.p.genuine_roman()
        v = N.fonts_verdict(self.p.root)
        c = by_name(v)["ms-core-fonts"]
        self.assertEqual(c["status"], "bad")
        self.assertEqual(c["missing"], list(N._MS_CORE_FONTS))
        self.assertEqual(v["status"], "bad")
        self.assertIn("Premiere, After Effects and Media Encoder", v["summary"])
        self.assertIn("install the Microsoft core fonts", v["repair"])

    def test_partial_core_fonts_names_the_missing_ones(self):
        self.p.genuine_roman()
        self.p.core_six()
        os.remove(os.path.join(self.p.fonts, "comic.ttf"))
        c = by_name(N.fonts_verdict(self.p.root))["ms-core-fonts"]
        self.assertEqual(c["status"], "bad")
        self.assertEqual(c["missing"], ["comic"])
        self.assertIn("comic", c["detail"])

    def test_core_font_check_is_blind_to_faked_roman_by_design(self):
        """Documented limitation: 6/6 says nothing about times/arial/cour. The roman-default
        check must be the one that fails here, and the verdict as a whole must still be bad."""
        self.p.wine_roman()
        self.p.core_six()
        v = N.fonts_verdict(self.p.root)
        self.assertEqual(by_name(v)["ms-core-fonts"]["status"], "good")
        self.assertEqual(by_name(v)["roman-default"]["status"], "bad")
        self.assertEqual(v["status"], "bad")

    # --- registration: a font the prefix merely HAS is invisible to the apps ---------------
    def test_registered_values_are_read_by_basename_from_system_reg(self):
        self.p.healthy()
        names = N._registered_font_basenames(self.p.root)
        self.assertIn("times.ttf", names)
        self.assertIn("georgia.ttf", names)
        self.assertIn("notosanscjk-regular.ttc", names)     # full DOS path -> basename
        self.assertNotIn("something", names)                 # values outside the Fonts key

    def test_unregistered_hand_copied_font_is_warn_not_bad(self):
        """The user story: a font copied into windows/Fonts by hand and never registered.
        The apps start, so this is amber, and Repair is offered."""
        self.p.healthy()
        self.p.font("BebasNeue-Regular.ttf", "BebasNeue-Regular", register=False)
        v = N.fonts_verdict(self.p.root)
        self.assertEqual(v["status"], "warn", v)
        c = by_name(v)["registered"]
        self.assertEqual(c["status"], "warn")
        self.assertEqual(c["files"], ["BebasNeue-Regular.ttf"])
        self.assertIn("not registered", v["summary"])
        self.assertIn("register 1 font file with Wine", v["repair"])
        # registering it (what repair does) turns the same check green
        self.p.registered.append("BebasNeue-Regular.ttf")
        self.p.write_reg()
        self.assertEqual(N.fonts_verdict(self.p.root)["status"], "good")

    def test_unregistered_adobe_clean_is_bad(self):
        """Copied-but-unregistered Adobe Clean is the blank Photoshop menu bar."""
        self.p.genuine_roman(); self.p.core_six()
        self.p.font("AdobeClean-Regular.otf", "AdobeClean-Regular", register=False, family="Adobe Clean")
        v = N.fonts_verdict(self.p.root)
        self.assertEqual(v["status"], "bad")
        self.assertEqual(by_name(v)["registered"]["status"], "bad")
        # an unregistered target is ALSO a broken map: the redirect points at nothing dwrite has
        self.assertEqual(by_name(v)["replacements"]["status"], "bad")
        self.assertIn("Photoshop", v["summary"])

    def test_non_font_files_in_fonts_dir_are_ignored(self):
        self.p.healthy()
        with open(os.path.join(self.p.fonts, "desktop.ini"), "w") as f:
            f.write("x")
        self.assertEqual(N.fonts_verdict(self.p.root)["status"], "good")

    def test_unreadable_system_reg_is_warn_not_a_crash(self):
        self.p.healthy()
        os.remove(os.path.join(self.p.root, "system.reg"))
        v = N.fonts_verdict(self.p.root)
        self.assertEqual(by_name(v)["registered"]["status"], "warn")
        self.assertEqual(v["status"], "warn")

    # --- the replacement map: Segoe UI and friends -> Adobe Clean -----------------------------
    def test_replacement_map_intact_is_good(self):
        self.p.healthy()
        c = by_name(N.fonts_verdict(self.p.root))["replacements"]
        self.assertEqual(c["status"], "good", c)
        self.assertIn("Adobe Clean", c["detail"])
        self.assertIn("AdobeClean-Regular.otf", c["detail"])

    def test_missing_replacement_entries_is_bad(self):
        """The Photoshop startup deadlock: Adobe asks dwrite for Segoe UI, nothing answers."""
        self.p.healthy()
        for k in ("Segoe UI", "Calibri", "Noto Sans JP"):
            del self.p.replacements[k]
        self.p.write_reg()
        v = N.fonts_verdict(self.p.root)
        c = by_name(v)["replacements"]
        self.assertEqual(c["status"], "bad", c)
        self.assertEqual(sorted(c["missing"]), ["Calibri", "Noto Sans JP", "Segoe UI"])
        self.assertEqual(v["status"], "bad")
        self.assertIn("Photoshop will deadlock at startup", v["summary"])
        self.assertIn("missing 3 of %d" % len(EXPECTED_MAP), v["summary"])
        self.assertIn("restore 3 font replacement entries", v["repair"])
        # restoring them (what repair does) turns the same check green
        self.p.replacements = dict(EXPECTED_MAP); self.p.write_reg()
        self.assertEqual(by_name(N.fonts_verdict(self.p.root))["replacements"]["status"], "good")

    def test_no_replacement_key_at_all_is_bad(self):
        """A fresh wineboot prefix, or a wiped user.reg section: every entry missing."""
        self.p.healthy()
        self.p.replacements = None; self.p.write_reg()
        c = by_name(N.fonts_verdict(self.p.root))["replacements"]
        self.assertEqual(c["status"], "bad")
        self.assertEqual(len(c["missing"]), len(EXPECTED_MAP))

    def test_replacement_target_absent_is_bad(self):
        """Entries intact, but Adobe Clean is not in the prefix: the same failure, one step later."""
        self.p.photoshop()
        self.p.genuine_roman(); self.p.core_six()          # no Adobe Clean at all
        self.p.font("tahoma.ttf", "Tahoma", family="Tahoma")   # the runtime's Tahoma, registered in every prefix
        v = N.fonts_verdict(self.p.root)
        c = by_name(v)["replacements"]
        self.assertEqual(c["status"], "bad", c)
        self.assertEqual(c["missing"], [])
        self.assertEqual(c["absent_targets"], ["Adobe Clean"])
        self.assertIn("points at Adobe Clean, which is not in this prefix", v["summary"])
        # a registered file with the family name in nameID 16 only (a Black/Bold face) satisfies it
        self.p.font("AdobeCleanBlack.otf", "AdobeClean-Black", family=None)      # registers it
        with open(os.path.join(self.p.fonts, "AdobeCleanBlack.otf"), "wb") as f:  # nameID 16 only
            f.write(make_ttf("AdobeClean-Black", family="Adobe Clean")
                    .replace(struct.pack(">HHHH", 3, 1, 0x409, 1), struct.pack(">HHHH", 3, 1, 0x409, 16)))
        self.assertEqual(by_name(N.fonts_verdict(self.p.root))["replacements"]["status"], "good")

    def test_replacement_pointing_elsewhere_is_warn(self):
        """A customized redirect to a family that exists: the apps start, so amber."""
        self.p.healthy()
        self.p.font("MyriadPro-Regular.otf", "MyriadPro-Regular", family="Myriad Pro")
        self.p.replacements["Segoe UI"] = "Myriad Pro"; self.p.write_reg()
        v = N.fonts_verdict(self.p.root)
        c = by_name(v)["replacements"]
        self.assertEqual(c["status"], "warn", c)
        self.assertEqual(c["differ"], {"Segoe UI": "Myriad Pro"})
        self.assertEqual(v["status"], "warn")
        self.assertIn("restore 1 font replacement entries", v["repair"])

    def test_reg_section_reader_unescapes_and_scopes(self):
        self.p.healthy()
        vals = N._reg_section_values(os.path.join(self.p.root, "user.reg"), r"Software\Wine\Fonts\Replacements",
                                     multi=True)
        self.assertEqual(vals, {**EXPECTED_MAP, **N.CJK_FONT_REPLACEMENTS})
        self.assertEqual(N._reg_section_values(os.path.join(self.p.root, "user.reg"), r"Software\Wine\Fonts"),
                         {"Unrelated": "value"})
        self.assertEqual(N._reg_section_values(os.path.join(self.p.root, "user.reg"), r"Software\Nope"), {})
        self.assertIsNone(N._reg_section_values(os.path.join(self.p.root, "nope.reg"), "x"))
        self.assertEqual(N._reg_unescape(r'Z:\\usr\\share \"q\"'), r'Z:\usr\share "q"')

    def test_expected_map_is_the_provision_map(self):
        """One definition: whatever provision writes is what check verifies."""
        self.assertEqual(N.expected_font_replacements(None), N.PROVISION_FONT_REPLACEMENTS)
        self.assertGreaterEqual(len(EXPECTED_MAP), 16)
        self.assertTrue(all(v == "Adobe Clean" for k, v in EXPECTED_MAP.items() if isinstance(v, str)), EXPECTED_MAP)
        self.assertTrue(all(v[-1] == "Adobe Clean" for k, v in EXPECTED_MAP.items()
                            if isinstance(v, tuple) and k not in ("Segoe UI", "Microsoft Sans Serif")), EXPECTED_MAP)
        self.assertEqual(EXPECTED_MAP["Segoe UI"], ("Adobe Clean", "Selawik", "Tahoma"))
        # Windows' UI sans (AutoCAD 2027 asks for it at every start): Arial has its widths, Tahoma the fallback (11-20)
        self.assertEqual(EXPECTED_MAP["Microsoft Sans Serif"], ("Arial", "Tahoma"))
        self.assertEqual(EXPECTED_MAP["Segoe UI Symbol"][-1], "Adobe Clean")

    # --- Segoe UI Symbol: its stand-in must have its glyphs (Bridge's rating stars, 2026-11-07) --------
    # Windows 11 (starprobe): Segoe UI Symbol has U+2605/U+2606, DirectWrite maps the star to it and the font
    # links of Segoe UI and Tahoma end with it. Mapped to Adobe Clean (no star) Bridge's Label menu drew boxes.
    SYMBOLS = ("Noto Sans Symbols 2", "DejaVu Sans", "Adobe Clean")

    def test_segoe_ui_symbol_stand_in_has_the_symbols(self):           # KNOWN-BAD: the old map ("Adobe Clean")
        self.assertEqual(N.PROVISION_FONT_REPLACEMENTS["Segoe UI Symbol"], self.SYMBOLS)

    def test_multi_string_entry_reads_back_as_written(self):
        """Wine stores the REG_MULTI_SZ as str(7):"a\\0b\\0c\\0"; check must read it back as the same tuple."""
        self.p.healthy()
        self.p.replacements["Segoe UI Symbol"] = self.SYMBOLS; self.p.write_reg()
        self.assertEqual(N._prefix_font_replacements(self.p.root)["Segoe UI Symbol"], self.SYMBOLS)
        c = by_name(N.fonts_verdict(self.p.root))["replacements"]
        self.assertEqual(c["status"], "good", c)            # satisfied by Adobe Clean alone (no symbol font here)
        self.assertEqual(c["differ"], {})

    def test_old_single_symbol_entry_is_warn_and_repair_writes_multi_sz(self):   # KNOWN-BAD -> repaired
        from unittest import mock
        self.p.healthy()
        self.p.replacements["Segoe UI Symbol"] = "Adobe Clean"; self.p.write_reg()
        c = by_name(N.fonts_verdict(self.p.root))["replacements"]
        self.assertEqual(c["status"], "warn", c)
        self.assertEqual(c["differ"], {"Segoe UI Symbol": "Adobe Clean"})
        writes = []
        with mock.patch.object(N, "reg_set", side_effect=lambda *a: writes.append(a[2:])):
            N.write_font_replacement("wine", self.p.root, "Segoe UI Symbol", N.PROVISION_FONT_REPLACEMENTS["Segoe UI Symbol"])
            N.write_font_replacement("wine", self.p.root, "Segoe UI", N.PROVISION_FONT_REPLACEMENTS["Segoe UI"])
        self.assertEqual(writes, [
            (r"HKCU\Software\Wine\Fonts\Replacements", "Segoe UI Symbol", "REG_MULTI_SZ",
             "Noto Sans Symbols 2\\0DejaVu Sans\\0Adobe Clean"),
            (r"HKCU\Software\Wine\Fonts\Replacements", "Segoe UI", "REG_MULTI_SZ", "Adobe Clean\\0Selawik\\0Tahoma")])
        self.p.replacements["Segoe UI Symbol"] = self.SYMBOLS; self.p.write_reg()   # what the write puts on disk
        self.assertEqual(by_name(N.fonts_verdict(self.p.root))["replacements"]["status"], "good")

    # --- Segoe UI outside an Adobe prefix (Pro Tools counter cut off, 2026-11-17) --------------------------
    # Pro Tools asks DirectWrite for Segoe UI. With "Segoe UI"="Adobe Clean" and no Adobe app in the prefix the
    # name was missing; Pro Tools' DFW then took the collection's first family (Avid's AvidTechnologyNew, no
    # digits, ascent 717 + descent 122 of 1000) and the main counter's digits were cut off at the bottom.
    def test_segoe_ui_answers_in_a_prefix_without_adobe_clean(self):   # KNOWN-BAD: the old "Adobe Clean" entry
        self.p.genuine_roman(); self.p.core_six()
        self.p.font("tahoma.ttf", "Tahoma", family="Tahoma")   # the runtime's Tahoma, registered in every prefix
        answers = lambda v: [f for f in N._replacement_choices(v) if N._family_registered_files(self.p.root, f)]
        self.assertEqual(answers("Adobe Clean"), [])                                  # the old entry: nothing
        self.assertEqual(answers(N.PROVISION_FONT_REPLACEMENTS["Segoe UI"]), ["Tahoma"])
        # an Adobe prefix keeps Adobe Clean: Wine takes the first installed family of the list
        self.p.adobe_clean()
        self.assertEqual(answers(N.PROVISION_FONT_REPLACEMENTS["Segoe UI"]), ["Adobe Clean", "Tahoma"])

    # --- Japanese, Chinese and Korean (issue 48, 2026-11-08) -----------------------------------------
    # The CJK names used to map to Adobe Clean, which has no CJK glyphs: every CJK character Wine drew with
    # them (and with the Tahoma / MS Shell Dlg font links, which name MS UI Gothic, SimSun, Gulim, PMingLiU)
    # was a box. Windows 11's font links for Segoe UI and Tahoma (FontLink\SystemLink, Windows probe
    # 2026-11-07) name these families; each must reach a CJK family first and Adobe Clean last.
    WINDOWS_LINKED_CJK = ("MS UI Gothic", "Yu Gothic UI", "Meiryo UI", "Microsoft YaHei UI",
                          "Microsoft JhengHei UI", "Malgun Gothic", "SimSun", "PMingLiU", "Gulim")

    def test_cjk_names_reach_a_cjk_family(self):          # KNOWN-BAD: the old map ("Adobe Clean" only)
        for name, lang in (("MS UI Gothic", "JP"), ("MS Gothic", "JP"), ("BIZ UDGothic", "JP"),
                           ("Noto Sans JP", "JP"), ("Noto Sans SC", "SC"), ("Noto Sans TC", "TC"),
                           ("Noto Sans KR", "KR"), ("Noto Serif JP", "JP")):
            v = N.PROVISION_FONT_REPLACEMENTS[name]
            self.assertIsInstance(v, tuple, name)
            self.assertTrue(v[0].startswith("Noto S") and v[0].endswith("CJK " + lang), (name, v))
            self.assertEqual(v[-1], "Adobe Clean", name)

    def test_windows_linked_cjk_fonts_are_mapped(self):   # KNOWN-BAD: no CJK_FONT_REPLACEMENTS before
        full = {**N.PROVISION_FONT_REPLACEMENTS, **N.CJK_FONT_REPLACEMENTS}
        for name in self.WINDOWS_LINKED_CJK:
            self.assertIn(name, full)
            self.assertIn("CJK", full[name][0], (name, full[name]))
            self.assertEqual(full[name][-1], "Adobe Clean", name)
        self.assertFalse(set(N.CJK_FONT_REPLACEMENTS) & set(N.PROVISION_FONT_REPLACEMENTS))

    def test_prefix_without_cjk_map_is_warn_and_repair_maps_it(self):   # KNOWN-BAD -> repaired
        from unittest import mock
        self.p.healthy()
        for k in N.CJK_FONT_REPLACEMENTS:
            del self.p.replacements[k]
        self.p.write_reg()
        v = N.fonts_verdict(self.p.root)
        c = by_name(v)["cjk-fonts"]
        self.assertEqual(c["status"], "warn", c)        # boxes, never a failed start: not "bad"
        self.assertEqual(sorted(c["missing"]), sorted(N.CJK_FONT_REPLACEMENTS))
        self.assertEqual(v["status"], "warn", v["summary"])
        self.assertIn("Japanese, Chinese and Korean", v["summary"])
        writes = []
        with mock.patch.object(N, "reg_set", side_effect=lambda *a: writes.append(a[2:])):
            N.write_font_replacement("wine", self.p.root, "Yu Gothic UI", N.CJK_FONT_REPLACEMENTS["Yu Gothic UI"])
        self.assertEqual(writes, [(r"HKCU\Software\Wine\Fonts\Replacements", "Yu Gothic UI", "REG_MULTI_SZ",
                                   "Noto Sans CJK JP\\0Source Han Sans JP\\0Adobe Clean")])
        self.p.replacements.update(N.CJK_FONT_REPLACEMENTS); self.p.write_reg()   # what repair puts on disk
        self.assertEqual(by_name(N.fonts_verdict(self.p.root))["cjk-fonts"]["status"], "good")

    def test_adobe_clean_absent_without_an_adobe_app_is_pending(self):
        """A prefix for other programs (`prefix create`, 2026-12-06): no Adobe app, so no Adobe Clean yet and nothing
        that can deadlock on the map. Good (pending), as `doctor` reads it, not a red Fonts row that Repair cannot fix."""
        self.p.genuine_roman(); self.p.core_six()
        self.p.font("tahoma.ttf", "Tahoma", family="Tahoma")
        v = N.fonts_verdict(self.p.root)
        c = by_name(v)["replacements"]
        self.assertEqual((c["status"], c.get("pending"), c["absent_targets"]), ("good", True, ["Adobe Clean"]))
        self.assertNotIn("Photoshop", v["summary"])
        self.p.photoshop()                                   # the first Adobe app arrives without Adobe Clean: bad again
        self.assertEqual(by_name(N.fonts_verdict(self.p.root))["replacements"]["status"], "bad")

    def test_multi_entry_with_nothing_installed_names_its_fallback(self):
        """No family of the list registered (Adobe Clean absent too): bad, reported by the fallback family."""
        self.p.photoshop()
        self.p.genuine_roman(); self.p.core_six()
        self.p.font("tahoma.ttf", "Tahoma", family="Tahoma")   # the runtime's Tahoma, registered in every prefix
        self.p.replacements["Segoe UI Symbol"] = self.SYMBOLS; self.p.write_reg()
        c = by_name(N.fonts_verdict(self.p.root))["replacements"]
        self.assertEqual(c["status"], "bad", c)
        self.assertEqual(c["absent_targets"], ["Adobe Clean"])
        # a registered symbol font satisfies the list on its own, but Adobe Clean's single entries stay unmet
        self.p.font("DejaVuSans.ttf", "DejaVuSans", family="DejaVu Sans")
        self.assertEqual(by_name(N.fonts_verdict(self.p.root))["replacements"]["absent_targets"], ["Adobe Clean"])

    def test_bundled_fonts_json_lists_become_tuples(self):
        d = tempfile.mkdtemp(prefix="neutron-fontsjson-")
        try:
            with open(os.path.join(d, "fonts.json"), "w") as f:
                f.write('{"Segoe UI": "Adobe Clean", "Segoe UI Symbol": ["DejaVu Sans", "Adobe Clean"]}')
            self.assertEqual(N.expected_font_replacements(d),
                             {"Segoe UI": "Adobe Clean", "Segoe UI Symbol": ("DejaVu Sans", "Adobe Clean")})
        finally:
            shutil.rmtree(d, ignore_errors=True)

    # --- the summary leads with the startup failure, not the first check --------------------
    def test_summary_priority(self):
        self.p.wine_roman()                                   # bad
        self.p.font("Extra.ttf", "Extra", register=False)     # warn
        v = N.fonts_verdict(self.p.root)
        self.assertEqual(v["status"], "bad")
        self.assertIn("After Effects will not start", v["summary"])

    def test_verdict_shape_is_stable_for_collider(self):
        self.p.healthy()
        v = N.fonts_verdict(self.p.root)
        for key in ("status", "summary", "checks", "repair", "apps_running"):
            self.assertIn(key, v)
        self.assertEqual([c["name"] for c in v["checks"]],
                         ["roman-default", "cooltype-cache", "ms-core-fonts", "replacements", "icon-font", "cjk-fonts",
                          "registered"])
        for c in v["checks"]:
            self.assertIn(c["status"], ("good", "warn", "bad"))
            self.assertTrue(c["detail"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
