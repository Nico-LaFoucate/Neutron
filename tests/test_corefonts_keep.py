#!/usr/bin/env python3
"""Microsoft fonts the user put in windows/Fonts stay (2026-12-23).

Provision and `fonts repair` copied the pinned 2000-era core fonts over any file with another checksum, so the current
Arial, Times New Roman or Verdana someone had copied in from Windows was replaced without a word; and the copy was
written THROUGH a symlink, so a font linked in from elsewhere was overwritten where it lives.

The cache holds generated fonts, wine and downloads are stubbed. Run:  python3 tests/test_corefonts_keep.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import hashlib
import os
import shutil
import struct
import tempfile
import unittest
from unittest import mock

import test_fonts

N = test_fonts.N
make_ttf = test_fonts.make_ttf
FONT_KEYS = [k for k in N.MS_FILES if k.startswith("corefonts/")]


class CoreFonts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neutron-corefonts-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.prefix = os.path.join(self.tmp, "Adobe")
        self.win = os.path.join(self.prefix, "drive_c", "windows")
        self.fonts = os.path.join(self.win, "Fonts")
        for d in ("system32", "syswow64", "temp", "Fonts"):
            os.makedirs(os.path.join(self.win, d))
        self.cache = os.path.join(self.tmp, "cache")
        os.makedirs(self.cache)
        # the pinned files, each with a PostScript name of its own; MS_FILES names them by their real checksums
        self.files = dict(N.MS_FILES)
        ps = {"arial.ttf": "ArialMT", "times.ttf": "TimesNewRomanPSMT", "cour.ttf": "CourierNewPSMT"}
        for k, (dl, m, _sha, d, n) in N.MS_FILES.items():
            data = (make_ttf(ps.get(n, "Pinned-" + n), mac_record=True) if k in FONT_KEYS else b"pinned " + k.encode())
            sha = hashlib.sha256(data).hexdigest()
            self.files[k] = (dl, m, sha, d, n)
            with open(os.path.join(self.cache, sha), "wb") as f:
                f.write(data)
        self.newer = make_ttf("ArialMT", family="Arial")           # genuine, another build
        self.logged = []
        for name, value in (("MS_FILES", self.files),
                            ("_ms_cached", lambda sha: os.path.join(self.cache, sha)),
                            ("ms_fetch", lambda *a, **k: {"ok": True, "fetched": [], "failed": {}}),
                            ("vc14_missing", lambda p: []),
                            ("register_prefix_fonts", mock.Mock(return_value=1)),
                            ("_host_font_files", lambda: []),
                            ("reg_import", mock.Mock(return_value=True)),
                            ("lib32_problem", lambda *a: None),
                            ("log", self.logged.append)):
            p = mock.patch.object(N, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.wine = os.path.join(self.tmp, "rt", "bin", "wine")

    def put(self, name, data, link=False):
        path = os.path.join(self.fonts, name)
        if link:
            outside = os.path.join(self.tmp, "outside-" + name)
            with open(outside, "wb") as f:
                f.write(data)
            os.symlink(outside, path)
            return outside
        with open(path, "wb") as f:
            f.write(data)
        return path

    def read(self, path):
        with open(path, "rb") as f:
            return f.read()

    def pinned(self, name):
        return self.read(os.path.join(self.cache, self.files["corefonts/" + name][2]))

    def both(self):
        """The two installers of the core fonts, each on a fresh windows/Fonts."""
        for run in (lambda: N.install_microsoft(self.wine, self.prefix), lambda: N.install_corefonts(self.wine, self.prefix)):
            yield run
            for f in os.listdir(self.fonts):
                os.remove(os.path.join(self.fonts, f))

    def test_a_genuine_font_of_another_build_stays_and_is_named(self):
        for run in self.both():
            self.put("arial.ttf", self.newer)
            r = run()
            self.assertEqual(self.read(os.path.join(self.fonts, "arial.ttf")), self.newer)
            self.assertEqual(self.read(os.path.join(self.fonts, "times.ttf")), self.pinned("times.ttf"))
            if isinstance(r, dict):
                self.assertEqual(r["kept_existing"], ["Fonts/arial.ttf"])
            else:
                self.assertTrue(r)
                self.assertIn("arial.ttf", "\n".join(self.logged))

    def test_a_symlink_to_a_genuine_font_stays(self):
        for run in self.both():
            outside = self.put("arial.ttf", self.newer, link=True)
            run()
            self.assertEqual(self.read(outside), self.newer)
            self.assertTrue(os.path.islink(os.path.join(self.fonts, "arial.ttf")))

    def test_never_writes_through_a_symlink(self):
        """A linked font that is not Microsoft's: the prefix gets the real one, the linked file keeps its bytes."""
        other = make_ttf("LiberationSans", family="Liberation Sans")
        for run in self.both():
            outside = self.put("arial.ttf", other, link=True)
            run()
            self.assertEqual(self.read(outside), other)
            self.assertFalse(os.path.islink(os.path.join(self.fonts, "arial.ttf")))
            self.assertEqual(self.read(os.path.join(self.fonts, "arial.ttf")), self.pinned("arial.ttf"))
            self.assertEqual(sorted(f for f in os.listdir(self.fonts) if "neutron" in f), [])

    def test_the_roman_repair_does_not_write_through_a_symlink_either(self):
        fakes = {n: self.put(n, make_ttf("Wine" + n), link=True) for n in ("times.ttf", "arial.ttf", "cour.ttf")}
        self.put("Arial Windows.ttf", self.newer)                  # the source: a genuine face under another name
        N._repair_roman_defaults(self.wine, self.prefix)
        for n, outside in fakes.items():
            self.assertEqual(self.read(outside), make_ttf("Wine" + n))
        self.assertEqual(self.read(os.path.join(self.fonts, "arial.ttf")), self.newer)

    def test_wines_substitutes_and_damaged_files_are_replaced(self):
        for run in self.both():
            self.put("arial.ttf", make_ttf("WineArial", family="Arial"))
            self.put("times.ttf", b"\0\1\0\0 cut off")
            run()
            self.assertEqual(self.read(os.path.join(self.fonts, "arial.ttf")), self.pinned("arial.ttf"))
            self.assertEqual(self.read(os.path.join(self.fonts, "times.ttf")), self.pinned("times.ttf"))

    def test_a_genuine_font_whose_end_is_missing_is_replaced(self):
        """An interrupted copy can still hold the name table; the font does not work."""
        n = struct.unpack(">H", self.newer[4:6])[0]
        end = 12 + 16 * n
        moved = bytearray(self.newer[:4] + struct.pack(">H", n + 1) + self.newer[6:end])
        for i in range(n):                                      # one more table in the directory: the others move on
            off = struct.unpack(">I", moved[12 + 16 * i + 8:12 + 16 * i + 12])[0]
            moved[12 + 16 * i + 8:12 + 16 * i + 12] = struct.pack(">I", off + 16)
        body = self.newer[end:]
        whole = bytes(moved) + b"post" + struct.pack(">III", 0, end + 16 + len(body), 64) + body + b"p" * 64
        cut = whole[:-32]
        for run in self.both():
            for data, kept in ((whole, True), (cut, False)):
                self.put("arial.ttf", data)
                self.assertIn("ArialMT", N.font_postscript_names(os.path.join(self.fonts, "arial.ttf")))
                run()
                self.assertEqual(self.read(os.path.join(self.fonts, "arial.ttf")),
                                 data if kept else self.pinned("arial.ttf"))

    def doctor(self):
        return next(c for c in N.doctor_checks(self.prefix) if c["name"] == "microsoft-components")

    def test_doctor_counts_a_genuine_font_of_another_build(self):
        N.install_microsoft(self.wine, self.prefix)
        self.put("arial.ttf", self.newer)
        c = self.doctor()
        self.assertTrue(c["ok"], c["detail"])
        self.put("arial.ttf", make_ttf("WineArial"))
        c = self.doctor()
        self.assertFalse(c["ok"])
        self.assertIn("Fonts/arial.ttf", c["detail"])


if __name__ == "__main__":
    unittest.main()
