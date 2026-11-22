#!/usr/bin/env python3
""""MS Shell Dlg" follows Microsoft Sans Serif's stand-in (Arial) on a runtime whose user32 switches DS_SHELLFONT (2026-11-21).

Windows (his Windows 11): "MS Shell Dlg" IS Microsoft Sans Serif (msmet round 48: face "Microsoft Sans Serif", base units
6,13 / 11,24 / 14,29 at 96 / 168 / 216 dpi), and a DIALOGEX template with DS_SHELLFONT and "MS Shell Dlg" gets
"MS Shell Dlg 2" = Tahoma (dlu round 46: base 13,29 at 216 dpi). Wine had "MS Shell Dlg" = Tahoma and no DS_SHELLFONT switch,
so a plain "MS Shell Dlg" dialog was laid out in Tahoma units (base 13 where Windows has 14) and its labels wrapped.

The runtime patch (user32 dialog.c, kill switch NEUTRON_DLG_SHELLFONT2=0) makes the DS_SHELLFONT switch; its kill-switch name
is the marker. With it in BOTH user32.dll (x86_64-windows and i386-windows), the CLI writes FontSubstitutes "MS Shell Dlg" =
the family Microsoft Sans Serif's substitute resolved to (Arial; GDI+ does not chain two substitutes). Only over Wine's
Western value "Tahoma" or our own earlier value: a Japanese, Chinese or Korean prefix keeps MS UI Gothic / SimSun / Gulim /
PMingLiU, as Windows does (and Wine's default CJK font links key on that value). Without the marker, with the legacy
Microsoft Sans Serif stand-in, or with NEUTRON_MSSANS_SHELLDLG=0 (environment, else neutron-env.conf), "Tahoma" goes back
where the value is ours.

Nothing here starts wine: reg_set is recorded, the prefix and the runtime are synthetic.

Run:  python3 tests/test_mssans_shell_dlg.py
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
        "neutron_cli_shelldlg", importlib.machinery.SourceFileLoader("neutron_cli_shelldlg", _CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


N = _load_cli()
SUBST = r"HKLM\Software\Microsoft\Windows NT\CurrentVersion\FontSubstitutes"
MSD = "MS Shell Dlg"
TTF = b"\x00\x01\x00\x00" + b"\x00" * 12
SYSTEM_REG = ('WINE REGISTRY Version 2\n\n'
              '[Software\\\\Microsoft\\\\Windows NT\\\\CurrentVersion\\\\FontSubstitutes] 1\n'
              '"Arial Baltic,186"="Arial,186"\n'
              '"MS Shell Dlg"="%s"\n'
              '"MS Shell Dlg 2"="Tahoma"\n')


class ShellDlgSubstitute(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neutron-shelldlg-")
        self.addCleanup(shutil.rmtree, self.tmp)
        self.prefix = os.path.join(self.tmp, "Prefix")
        fonts = os.path.join(self.prefix, "drive_c", "windows", "Fonts")
        os.makedirs(fonts)
        with open(os.path.join(fonts, "arial.ttf"), "wb") as f:
            f.write(TTF)
        self.rt = os.path.join(self.tmp, "rt")
        os.makedirs(os.path.join(self.rt, "bin"))
        wfd = os.path.join(self.rt, "share", "wine", "fonts")
        os.makedirs(wfd)
        with open(os.path.join(wfd, "tahoma.ttf"), "wb") as f:
            f.write(TTF)
        self.wine = os.path.join(self.rt, "bin", "wine")
        open(self.wine, "w").close()
        self.user32(b"NEUTRON_DLG_SHELLFONT2", b"NEUTRON_DLG_SHELLFONT2")
        self.shell("Tahoma")
        self.writes = []
        for name, kw in (("reg_set", {"side_effect": lambda w, p, k, n, t, d: self.writes.append((k, n, t, d))}),
                         ("_adobe_clean_in_fonts_dir", {"return_value": []})):
            p = mock.patch.object(N, name, **kw)
            p.start()
            self.addCleanup(p.stop)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for k in ("NEUTRON_MSSANS_ARIAL", "NEUTRON_MSSANS_SHELLDLG"):
            os.environ.pop(k, None)

    def user32(self, x64, x86):
        """Synthetic user32.dll files; None = the file is absent (x86: the runtime has no i386-windows)."""
        for arch, mark in (("x86_64-windows", x64), ("i386-windows", x86)):
            d = os.path.join(self.rt, "lib", "wine", arch)
            if mark is None:
                shutil.rmtree(d, ignore_errors=True)
                continue
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "user32.dll"), "wb") as f:
                f.write(b"MZ" + b"\x00" * 64 + mark + b"\x00" * 16)

    def shell(self, value):
        with open(os.path.join(self.prefix, "system.reg"), "w") as f:
            f.write(SYSTEM_REG % value)

    def run_step(self):
        r = N.ensure_ui_font_substitutes(self.wine, self.prefix, N.expected_font_replacements(None, self.prefix))
        return r

    def shell_writes(self):
        return [w[3] for w in self.writes if w[0] == SUBST and w[1] == MSD]

    def test_marker_in_both_user32_writes_arial(self):                 # KNOWN-BAD before: "MS Shell Dlg" stayed Tahoma
        self.assertTrue(N._runtime_dialog_shellfont2(self.wine))
        r = self.run_step()
        self.assertEqual(r["written"]["Microsoft Sans Serif"], "Arial")
        self.assertEqual(self.shell_writes(), ["Arial"])
        self.assertEqual(r["shell_dlg"], {"value": "Arial", "was": "Tahoma", "written": True})

    def test_already_arial_is_not_rewritten(self):
        self.shell("Arial")
        r = self.run_step()
        self.assertEqual(self.shell_writes(), [])
        self.assertEqual(r["shell_dlg"]["value"], "Arial")

    def test_runtime_without_the_marker_keeps_tahoma(self):
        self.user32(b"", b"")
        self.assertFalse(N._runtime_dialog_shellfont2(self.wine))
        r = self.run_step()
        self.assertEqual(self.shell_writes(), [])
        self.assertEqual(r["shell_dlg"]["value"], "Tahoma")

    def test_marker_missing_from_the_32_bit_user32(self):
        """32-bit programs' DS_SHELLFONT dialogs would move to Arial: both builds must have the switch."""
        self.user32(b"NEUTRON_DLG_SHELLFONT2", b"")
        self.assertFalse(N._runtime_dialog_shellfont2(self.wine))
        self.run_step()
        self.assertEqual(self.shell_writes(), [])

    def test_runtime_without_i386_needs_only_x86_64(self):
        self.user32(b"NEUTRON_DLG_SHELLFONT2", None)
        self.assertTrue(N._runtime_dialog_shellfont2(self.wine))

    def test_build_tree_or_missing_wine(self):
        self.assertFalse(N._runtime_dialog_shellfont2(None))
        self.assertFalse(N._runtime_dialog_shellfont2(os.path.join(self.tmp, "nowhere", "wine")))

    def test_cjk_code_page_value_is_kept(self):
        """A Japanese prefix: Wine writes MS UI Gothic for code page 932, as Windows has it."""
        for v in ("MS UI Gothic", "SimSun", "Gulim", "PMingLiU"):
            self.writes.clear()
            self.shell(v)
            r = self.run_step()
            self.assertEqual(self.shell_writes(), [], v)
            self.assertEqual(r["shell_dlg"]["value"], v)

    def test_kill_switch_environment_reverts_ours(self):
        self.shell("Arial")
        os.environ["NEUTRON_MSSANS_SHELLDLG"] = "0"
        r = self.run_step()
        self.assertEqual(self.shell_writes(), ["Tahoma"])
        self.assertEqual(r["shell_dlg"], {"value": "Tahoma", "was": "Arial", "written": True})

    def test_kill_switch_in_neutron_env_conf(self):
        with open(os.path.join(self.prefix, "neutron-env.conf"), "w") as f:
            f.write("NEUTRON_MSSANS_SHELLDLG=0\n")
        self.run_step()
        self.assertEqual(self.shell_writes(), [])               # Tahoma stays Tahoma
        os.environ["NEUTRON_MSSANS_SHELLDLG"] = "1"              # the environment wins
        self.run_step()
        self.assertEqual(self.shell_writes(), ["Arial"])

    def test_kill_switch_keeps_a_cjk_value(self):
        self.shell("MS UI Gothic")
        os.environ["NEUTRON_MSSANS_SHELLDLG"] = "0"
        self.run_step()
        self.assertEqual(self.shell_writes(), [])

    def test_legacy_mss_stand_in_reverts(self):
        """NEUTRON_MSSANS_ARIAL=0: Microsoft Sans Serif's substitute is Tahoma again, and so is "MS Shell Dlg"."""
        self.shell("Arial")
        os.environ["NEUTRON_MSSANS_ARIAL"] = "0"
        r = self.run_step()
        self.assertEqual(r["written"]["Microsoft Sans Serif"], "Tahoma")
        self.assertEqual(self.shell_writes(), ["Tahoma"])

    def test_runtime_rolled_back_reverts_ours(self):
        """`neutron update` onto a runtime without the user32 switch puts Wine's value back."""
        self.shell("Arial")
        self.user32(b"", b"")
        self.run_step()
        self.assertEqual(self.shell_writes(), ["Tahoma"])

    def test_no_value_on_disk_is_left_alone(self):
        os.remove(os.path.join(self.prefix, "system.reg"))
        r = self.run_step()
        self.assertEqual(self.shell_writes(), [])
        self.assertIsNone(r["shell_dlg"]["value"])

    def test_shell_dlg_2_is_never_written(self):
        self.run_step()
        self.assertNotIn("MS Shell Dlg 2", [w[1] for w in self.writes])


if __name__ == "__main__":
    unittest.main(verbosity=2)
