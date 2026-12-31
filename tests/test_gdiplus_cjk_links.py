#!/usr/bin/env python3
"""Japanese, Chinese and Korean text drawn by Microsoft's GDI+ in the UI fonts (2026-11-29, InDesign in Japanese).

What was seen: InDesign 2027 installed in Japanese (Mud Hut 0.3.13, runtime 11.10-234) showed its menu bar as
"□□□□(F) □□(E) □□□□□(L) ..." while every drop-down menu under it was Japanese. InDesign draws the bar with Microsoft's
GDI+ (with Wine's builtin GDI+ the same bar is Japanese). GDI+ takes characters a font lacks from the font's links,
HKLM ...\\FontLink\\SystemLink, looked up under the family it RESOLVED ("Segoe UI" is the FontSubstitutes alias of
Selawik, so the key is "Selawik"), and a link counts only when it names a family GDI+ lists: a TrueType file's own
family name. Wine's Replacements (MS UI Gothic -> Noto Sans CJK JP) do not exist for it, and Noto Sans CJK has
PostScript outlines. Lab (lang/probe/gdip-cjk.exe, Microsoft's GDI+, runtime 234): no link, a link under "Segoe UI",
FontSubstitutes "MS UI Gothic": nothing drawn; "Selawik" = Windows' list + the runtime's msyh.ttf family: kana, kanji,
hanzi, hangul drawn; the same entry appended to "Tahoma": drawn there too; the file part of an entry does not matter.

The invariants checked here:
- every family GDI+ resolves a UI font to (the FontSubstitutes targets, Selawik's style families, Tahoma) gets the
  runtime's TrueType CJK family as its LAST links (one per name of the font: in a Chinese prefix GDI+ knows the
  family by its Chinese name; lab zh_CN: the Latin name alone left InDesign's Chinese menu bar as boxes), after the prefix's own "Tahoma" list (so Wine's GDI linking, which
  honors the Replacements, still reaches Noto Sans CJK first, in the code page's order);
- Tahoma's own value is only extended: while the prefix has none on disk it is left to Wine;
- a second run writes nothing; NEUTRON_GDIPLUS_CJK_LINKS=0 takes the entry out; a runtime without the font, or with
  it in PostScript outlines, writes nothing;
- provision and `fonts repair` run it right after the font substitutes.

Nothing here starts wine: reg_set is recorded, the prefix's system.reg and the runtime's fonts dir are synthetic.

Run:  python3 tests/test_gdiplus_cjk_links.py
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
        "neutron_cli_gdipcjk", importlib.machinery.SourceFileLoader("neutron_cli_gdipcjk", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()
LINK = r"HKLM\Software\Microsoft\Windows NT\CurrentVersion\FontLink\SystemLink"
OURS = ["MSYH.TTF,Microsoft Yahei", "MSYH.TTF,\u6587\u6cc9\u9a5b\u5fae\u7c73\u9ed1", "MSYH.TTF,\u6587\u6cc9\u9a7f\u5fae\u7c73\u9ed1"]
WESTERN = ["MSGOTHIC.TTC,MS UI Gothic", "MINGLIU.TTC,PMingLiU", "SIMSUN.TTC,SimSun", "GULIM.TTC,Gulim"]
JAPANESE = ["MSGOTHIC.TTC,MS UI Gothic", "MINGLIU.TTC,PMingLiU", "SIMSUN.TTC,SimSun", "GULIM.TTC,Gulim",
            "YUGOTHM.TTC,Yu Gothic UI"]
# What font_family_names returns for the runtime's msyh.ttf: both decodings of every name record. KNOWN-BAD: the first
# version took the 'M\x00i\x00c...' one and reg.exe wrote nothing (lab, Lg-ja, 2026-11-29).
RUNTIME_FONT_NAMES = ["\u6587\u6cc9\u9a5b\u5fae\u7c73\u9ed1", "\u6587\u6cc9\u9a7f\u5fae\u7c73\u9ed1", "e\x87l\xc9\x9a\x7f_\xae|s\x9e\xd1", "e\x87l\xc9\x9a[_\xae|s\x9e\xd1",
                      "M\x00i\x00c\x00r\x00o\x00s\x00o\x00f\x00t\x00 \x00Y\x00a\x00h\x00e\x00i", "Microsoft Yahei"]
SUBS = {"Segoe UI": "Selawik", "Microsoft Sans Serif": "Arial"}
FAMILIES = ["Selawik", "Selawik Light", "Selawik Semibold", "Selawik Semilight", "Arial", "Tahoma"]


class GdiplusCjkLinks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neutron-gdipcjk-")
        self.prefix = os.path.join(self.tmp, "Prefix")
        os.makedirs(self.prefix)
        rt = os.path.join(self.tmp, "rt")
        os.makedirs(os.path.join(rt, "bin"))
        self.fonts = os.path.join(rt, "share", "wine", "fonts")
        os.makedirs(self.fonts)
        self.wine = os.path.join(rt, "bin", "wine")
        open(self.wine, "w").close()
        open(os.path.join(self.fonts, "tahoma.ttf"), "w").close()
        self.cjk_font(b"\x00\x01\x00\x00")
        self.writes = {}
        for p in (mock.patch.object(N, "reg_set", side_effect=self.reg_set),
                  mock.patch.object(N, "font_family_names", return_value=frozenset(RUNTIME_FONT_NAMES)),
                  mock.patch.dict(os.environ)):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("NEUTRON_GDIPLUS_CJK_LINKS", None)
        self.addCleanup(shutil.rmtree, self.tmp)

    def reg_set(self, wine, prefix, key, name, vtype, data):
        self.assertEqual((key, vtype), (LINK, "REG_MULTI_SZ"))
        self.writes[name] = data.split("\\0")

    def cjk_font(self, first_bytes):
        path = os.path.join(self.fonts, "msyh.ttf")
        if first_bytes is None:
            if os.path.exists(path):
                os.remove(path)
            return
        with open(path, "wb") as f:
            f.write(first_bytes + b"\x00" * 12)

    def links(self, values):
        """The prefix's system.reg with these SystemLink values, as Wine writes REG_MULTI_SZ."""
        with open(os.path.join(self.prefix, "system.reg"), "w") as f:
            f.write("WINE REGISTRY Version 2\n\n"
                    "[Software\\\\Microsoft\\\\Windows NT\\\\CurrentVersion\\\\FontLink\\\\SystemLink] 1795963694\n")
            for name, entries in values.items():
                f.write('"%s"=str(7):"%s"\n' % (name, "".join(e + "\\0" for e in entries)))

    def test_every_gdiplus_ui_family_gets_the_cjk_font_last(self):      # KNOWN-BAD before: no "Selawik" key at all
        self.links({"Tahoma": WESTERN})
        r = N.ensure_gdiplus_cjk_links(self.wine, self.prefix, SUBS)
        self.assertEqual(r["family"], "Microsoft Yahei")
        self.assertEqual(sorted(r["written"]), sorted(FAMILIES))
        for fam in FAMILIES:
            self.assertEqual(self.writes[fam], WESTERN + OURS, fam)

    def test_a_japanese_prefix_keeps_its_link_order(self):
        self.links({"Tahoma": JAPANESE})
        N.ensure_gdiplus_cjk_links(self.wine, self.prefix, SUBS)
        self.assertEqual(self.writes["Selawik"], JAPANESE + OURS)
        self.assertEqual(self.writes["Tahoma"], JAPANESE + OURS)

    def test_a_second_run_writes_nothing(self):
        self.links({fam: WESTERN + OURS for fam in FAMILIES})
        r = N.ensure_gdiplus_cjk_links(self.wine, self.prefix, SUBS)
        self.assertEqual((r["written"], self.writes), ([], {}))
        self.assertEqual(sorted(r["kept"]), sorted(FAMILIES))

    def test_a_second_run_reads_wines_escapes(self):        # KNOWN-BAD: rewritten at every provision (lab, Lg-zh)
        """Wine writes the font's Chinese names as \\xNNNN in system.reg."""
        esc = [e.encode("ascii", "backslashreplace").decode().replace("\\u", "\\x") for e in OURS]
        self.assertIn("\\x6587", esc[1])
        self.links({fam: WESTERN + esc for fam in FAMILIES})
        r = N.ensure_gdiplus_cjk_links(self.wine, self.prefix, SUBS)
        self.assertEqual((r["written"], self.writes), ([], {}))

    def test_tahoma_is_left_to_wine_until_it_is_on_disk(self):
        self.links({})
        r = N.ensure_gdiplus_cjk_links(self.wine, self.prefix, SUBS)
        self.assertNotIn("Tahoma", self.writes)
        self.assertIn("Tahoma", r["kept"])
        self.assertEqual(self.writes["Selawik"], list(N.SYSTEM_LINK_WINDOWS_DEFAULT) + OURS)

    def test_the_other_families_follow_tahoma_when_it_changes(self):
        """Written from Windows' Western list on a first provision, then Wine's Japanese list appears."""
        self.links({"Tahoma": JAPANESE, "Selawik": list(N.SYSTEM_LINK_WINDOWS_DEFAULT) + OURS})
        N.ensure_gdiplus_cjk_links(self.wine, self.prefix, SUBS)
        self.assertEqual(self.writes["Selawik"], JAPANESE + OURS)

    def test_the_kill_switch_takes_the_entry_out(self):
        self.links({fam: WESTERN + OURS for fam in FAMILIES})
        os.environ["NEUTRON_GDIPLUS_CJK_LINKS"] = "0"
        r = N.ensure_gdiplus_cjk_links(self.wine, self.prefix, SUBS)
        self.assertIsNone(r["family"])
        for fam in FAMILIES:
            self.assertEqual(self.writes[fam], WESTERN, fam)

    def test_the_kill_switch_in_the_prefix_conf_writes_nothing_new(self):
        self.links({"Tahoma": WESTERN})
        with open(os.path.join(self.prefix, "neutron-env.conf"), "w") as f:
            f.write("NEUTRON_GDIPLUS_CJK_LINKS=0\n")
        r = N.ensure_gdiplus_cjk_links(self.wine, self.prefix, SUBS)
        self.assertEqual((r["written"], self.writes), ([], {}))

    def test_a_runtime_without_the_font_writes_nothing(self):
        self.links({"Tahoma": WESTERN})
        self.cjk_font(None)
        r = N.ensure_gdiplus_cjk_links(self.wine, self.prefix, SUBS)
        self.assertEqual((r["family"], r["written"], self.writes), (None, [], {}))

    def test_postscript_outlines_are_not_a_gdiplus_font(self):
        self.links({"Tahoma": WESTERN})
        self.cjk_font(b"OTTO")
        self.assertEqual(N.runtime_cjk_truetype_family(self.wine), [])
        self.assertEqual(N.ensure_gdiplus_cjk_links(self.wine, self.prefix, SUBS)["written"], [])

    def test_every_name_of_the_font_latin_first(self):      # KNOWN-BAD: Latin name only = boxes in a Chinese prefix
        self.assertEqual(N.runtime_cjk_truetype_family(self.wine),
                         ["Microsoft Yahei", "\u6587\u6cc9\u9a5b\u5fae\u7c73\u9ed1", "\u6587\u6cc9\u9a7f\u5fae\u7c73\u9ed1"])

    def test_the_families_are_the_substitute_targets_and_tahoma(self):
        self.assertEqual(N.gdiplus_link_families(SUBS), FAMILIES)
        self.assertEqual(N.gdiplus_link_families({"Segoe UI": "Tahoma", "Microsoft Sans Serif": "Tahoma"}), ["Tahoma"])
        self.assertEqual(N.gdiplus_link_families({"Segoe UI": "Adobe Clean"}), ["Adobe Clean", "Tahoma"])
        self.assertEqual(N.gdiplus_link_families(None), ["Tahoma"])

    def reg(self, links, subs=(("Segoe UI", "Selawik"), ("Microsoft Sans Serif", "Arial"))):
        self.links(links)
        with open(os.path.join(self.prefix, "system.reg"), "a") as f:
            f.write("\n[Software\\\\Microsoft\\\\Windows NT\\\\CurrentVersion\\\\FontSubstitutes] 1795963694\n")
            for name, fam in subs:
                f.write('"%s"="%s"\n' % (name, fam))

    def test_the_check_names_the_families_without_the_link(self):      # KNOWN-BAD: #48's prefix read "all mapped"
        """Photoshop's layer names (Neutron #48): GDI+ in Tahoma, and Tahoma's own list names only absent fonts."""
        self.reg({"Tahoma": WESTERN})
        self.assertEqual(N.missing_gdiplus_cjk_links(self.wine, self.prefix), FAMILIES)
        self.reg({**{fam: WESTERN + OURS for fam in FAMILIES}, "Tahoma": WESTERN})
        self.assertEqual(N.missing_gdiplus_cjk_links(self.wine, self.prefix), ["Tahoma"])

    def test_the_check_is_quiet_after_provision_or_repair(self):
        self.reg({"Tahoma": WESTERN})
        N.ensure_gdiplus_cjk_links(self.wine, self.prefix, SUBS)
        self.reg(self.writes)
        self.assertEqual(N.missing_gdiplus_cjk_links(self.wine, self.prefix), [])

    def test_the_check_is_quiet_where_nothing_would_be_written(self):
        self.reg({"Tahoma": WESTERN})
        with mock.patch.dict(os.environ, {"NEUTRON_GDIPLUS_CJK_LINKS": "0"}):
            self.assertEqual(N.missing_gdiplus_cjk_links(self.wine, self.prefix), [])
        self.cjk_font(None)                                             # a runtime without the font
        self.assertEqual(N.missing_gdiplus_cjk_links(self.wine, self.prefix), [])

    def test_provision_and_fonts_repair_run_it_after_the_substitutes(self):
        with open(_CLI) as f:
            src = f.read()
        call = ('steps.append({"step": "gdiplus_cjk_links", '
                '**ensure_gdiplus_cjk_links(wine, prefix, steps[-1].get("written"))})')
        self.assertEqual(src.count(call), 2)
        prov = src[src.index("def cmd_prefix_provision("):]
        prov = prov[:prov.index("\ndef ", 1)]
        self.assertIn(call, prov)
        for chunk in src.split(call)[:2]:
            tail = [ln for ln in chunk.rstrip().splitlines() if not ln.strip().startswith("#")][-1]
            self.assertIn('"step": "ui_font_substitutes"', tail)


if __name__ == "__main__":
    unittest.main(verbosity=2)
