#!/usr/bin/env python3
"""Malformed neutron-programs.json records degrade instead of crashing.

A record without a name KeyError'd `programs list`; duplicate ids made
`programs remove` refuse with "say which one by its id" for the id
already given, so neither could be removed.

Run:  python3 -m unittest test_program_records   (from tests/)
"""
import isolated_home  # noqa: F401  (FIRST: HOME and the XDG folders -> a throwaway folder; see isolated_home.py)
import importlib.machinery
import importlib.util
import json
import os
import tempfile
import unittest

_CLI = os.environ.get("NEUTRON_TEST_CLI") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "neutron")
_spec = importlib.util.spec_from_loader("neutron_cli", importlib.machinery.SourceFileLoader("neutron_cli", _CLI))
N = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(N)


class ProgramRecords(unittest.TestCase):
    def load(self, programs):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, N.PROGRAMS_JSON), "w") as f:
                json.dump({"programs": programs}, f)
            return N._load_programs(tmp)

    def test_missing_name_defaults_to_id_and_duplicates_drop(self):
        got = self.load([{"id": "noname", "exe": r"C:\Apps\A.exe"},
                         {"id": "dup", "name": "Same", "exe": r"C:\Apps\B.exe"},
                         {"id": "dup", "name": "Same", "exe": r"C:\Apps\C.exe"},
                         {"id": 7, "exe": r"C:\Apps\D.exe"},
                         "junk", {"exe": r"C:\Apps\E.exe"}])
        self.assertEqual([(p["id"], p["name"]) for p in got],
                         [("noname", "noname"), ("dup", "Same")])


if __name__ == "__main__":
    unittest.main()
