#!/usr/bin/env python3
"""A program's menu category comes from what its installer declares about it (2026-12-04, beta.45).

Lab p2fna (12-03): Figma Desktop 126.12.8 and Native Access 3.26 got Categories=Utility. Windows' Start menu has no
categories an installer can write, so the rule (bin/neutron, _PROGRAM_CATEGORIES_KNOWN's comment) reads what the
installer declared, in order: the programs named before this rule; the kind of the file types it registered for the exe
(the extension's PerceivedType, else its Content Type, else the desktop's shared-mime-info; image -> Graphics, audio ->
Audio, video -> Video, model -> 3DGraphics, most types win, a tie goes to video, audio, 3D, image); the words of its
shortcut's description, name, exe and Start-menu folder; else the neutral Utility. Never a table of exe names.

Figma and Native Access declare no file type and no word that says what they do (Figma's nuspec and package.json say
"Figma Desktop"; Native Access's shortcut says it is a hub for product installation), so they keep Utility: checked
here with what their installers registered on 12-03.

Run:  python3 tests/test_program_categories.py
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_programs as tp          # noqa: E402

Q = r"C:\Program Files\Q Corp\Q\q.exe"


def reg(*sections):
    """A Wine registry file holding these Software\\Classes sections: (key under Classes, {name: value}), "" = default."""
    out = ["WINE REGISTRY Version 2", ""]
    for key, vals in sections:
        out.append("[Software\\\\Classes\\\\%s] 1700000000" % key.replace("\\", "\\\\"))
        for name, value in vals.items():
            v = value.replace("\\", "\\\\").replace('"', '\\"')
            out.append('@="%s"' % v if name == "" else '"%s"="%s"' % (name, v))
        out.append("")
    return "\n".join(out) + "\n"


def opens(progid, exe=Q):
    return (progid + "\\shell\\open\\command", {"": '"%s" "%%1"' % exe})


class ProgramCategories(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="neutron-test-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.cli = tp._load_cli({"HOME": self.home, "XDG_DATA_HOME": os.path.join(self.home, ".local", "share")})
        self.prefix = os.path.join(self.home, "pfx")
        os.makedirs(os.path.join(self.prefix, "drive_c"))
        self.mime = mock.patch.object(self.cli, "_shared_mime_ext_types", return_value={})
        self.mime.start()
        self.addCleanup(self.mime.stop)

    def write(self, *sections, name="system.reg"):
        with open(os.path.join(self.prefix, name), "w") as f:
            f.write(reg(*sections))

    def cat(self, **kw):
        prog = dict({"name": "Q", "exe": Q, "description": "",
                     "shortcut": r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Q.lnk"}, **kw)
        return self.cli._program_categories(self.prefix, prog)

    def test_its_file_types_decide(self):
        self.write((".qimg", {"": "Q.Image", "Content Type": "image/x-q-image"}), opens("Q.Image"),
                   (".png", {"": "Q.Png", "PerceivedType": "image"}), opens("Q.Png"))
        self.assertEqual(self.cat(), "Graphics;")

    def test_most_types_win_and_a_tie_goes_to_video(self):
        self.write((".qa", {"": "Q.A", "PerceivedType": "audio"}), opens("Q.A"),
                   (".qb", {"": "Q.B", "Content Type": "audio/x-qb"}), opens("Q.B"),
                   (".qc", {"": "Q.C", "PerceivedType": "image"}), opens("Q.C"))
        self.assertEqual(self.cat(), "AudioVideo;Audio;")
        self.write((".qv", {"": "Q.V", "PerceivedType": "video"}), opens("Q.V"),
                   (".qc", {"": "Q.C", "PerceivedType": "image"}), opens("Q.C"))
        self.assertEqual(self.cat(), "AudioVideo;Video;")
        self.write((".qm", {"": "Q.M", "Content Type": "model/gltf-binary"}), opens("Q.M"))
        self.assertEqual(self.cat(), "Graphics;3DGraphics;")

    def test_open_with_progids_and_supported_types_count_another_programs_types_do_not(self):
        other = r"C:\Program Files\Other\other.exe"
        self.write((".png", {"": "Other.Png", "PerceivedType": "image"}), opens("Other.Png", other),
                   (".mp4", {"": "Other.Mp4", "PerceivedType": "video"}), opens("Other.Mp4", other),
                   (".wav", {"PerceivedType": "audio"}), (".wav\\OpenWithProgids", {"Q.Wav": ""}), opens("Q.Wav"))
        self.assertEqual(self.cli._program_file_types(self.cli._reg_classes(self.prefix), Q), ["wav"])
        self.assertEqual(self.cat(), "AudioVideo;Audio;")
        self.write(("Applications\\q.exe\\SupportedTypes", {".flac": "", ".ogg": ""}), name="user.reg")
        self.mime.stop()
        with mock.patch.object(self.cli, "_shared_mime_ext_types",
                               return_value={"flac": "audio/flac", "ogg": "audio/ogg"}):
            self.assertEqual(self.cli._program_file_types(self.cli._reg_classes(self.prefix), Q),
                             ["flac", "ogg", "wav"])
            self.assertEqual(self.cat(name="Q Video Thing"), "AudioVideo;Audio;")   # file types before words
        self.mime.start()

    def test_an_unquoted_command_with_spaces_starts_the_exe(self):
        self.write((".qimg", {"": "Q.Image", "PerceivedType": "image"}),
                   ("Q.Image\\shell\\open\\command", {"": Q + " %1"}))
        self.assertEqual(self.cat(), "Graphics;")

    def test_its_start_menu_folder_counts_as_its_words(self):
        self.write()
        sc = r"C:\users\artist\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Q Audio Tools\Q.lnk"
        self.assertEqual(self.cat(shortcut=sc), "AudioVideo;Audio;")
        self.assertEqual(self.cli._start_menu_folder(sc), "Q Audio Tools")
        self.assertEqual(self.cli._start_menu_folder(r"C:\users\Public\Desktop\Q.lnk"), "")

    def test_nothing_declared_is_the_neutral_default(self):
        """Figma and Native Access as their installers left them on 12-03 (lab p2fna): only a URL scheme."""
        fig = r"C:\users\artist\AppData\Local\Figma\app-126.12.8\Figma.exe"
        na = r"C:\Program Files\Native Instruments\Native Access\Native Access.exe"
        self.write(("figma", {"": "URL:figma", "URL Protocol": ""}), opens("figma", fig),
                   ("native-access", {"": "URL:native-access", "URL Protocol": ""}), opens("native-access", na),
                   name="user.reg")
        self.assertEqual(self.cat(name="Figma", exe=fig, description="",
                                  shortcut=r"C:\users\artist\AppData\Roaming\Microsoft\Windows\Start Menu\Programs"
                                           r"\Figma.lnk"), "Utility;")
        self.assertEqual(self.cat(name="Native Access", exe=na,
                                  description="Native Access is your one-stop hub for easy product installation, "
                                              "registration, and updates.",
                                  shortcut=r"C:\users\artist\AppData\Roaming\Microsoft\Windows\Start Menu\Programs"
                                           r"\Native Access.lnk"), "Utility;")

    def test_kill_switch(self):
        self.write((".png", {"": "Q.Png", "PerceivedType": "image"}), opens("Q.Png"))
        with mock.patch.dict(os.environ, {"NEUTRON_PROGRAM_FILE_TYPE_CATEGORY": "0"}):
            self.assertEqual(self.cat(), "Utility;")

    def test_the_menu_entry_carries_it(self):
        t = tp.Programs("test_install_records_programs_and_makes_menu_entries")
        t.setUp()
        self.addCleanup(shutil.rmtree, t.home, True)
        exe = r"C:\Program Files\Q Corp\Q\q.exe"
        t.file(exe[3:])

        def writes():
            t.shortcut(t.start, "Q", exe)
            with open(os.path.join(t.prefix, "system.reg"), "w") as f:
                f.write(reg((".qimg", {"": "Q.Image", "PerceivedType": "image"}), opens("Q.Image", exe)))
        with mock.patch.object(t.cli, "_shared_mime_ext_types", return_value={}):
            rc, out = t.install(writes=writes)
        self.assertEqual(rc, t.cli.EX_OK, out)
        self.assertIn("Categories=Graphics;\n", t.entry("q"))


if __name__ == "__main__":
    unittest.main()
