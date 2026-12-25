"""Integrity checks on invented file inventories, without a real engineering project."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import release


class ManifestTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.manifest = self.root/release.MANIFEST
        for name in release.REQUIRED:
            self.place(name)

    def place(self, name):
        path = self.root/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text("{}",encoding="utf-8")

    def verify(self, **kw):
        cfg = dict(format=release.FORMAT, files=release.files(self.root), **kw)
        self.manifest.write_text(json.dumps(cfg),encoding="utf-8")
        return release.verify_release(self.root)

    def test_native_minimum(self):
        self.place("source/native.json")
        for stem in ("scheme.kicad_sch", "erc.json", "checks.json", "connections.xml",
                     "mapping.csv", "eskd-e3.kicad_wks"):
            self.place("KiCad/"+stem)
        for stem in ("ESKD_Local.kicad_sym","scheme.kicad_pro","sym-lib-table","native.pdf"):
            with self.assertRaisesRegex(ValueError,stem):
                self.verify(native=True)
            self.place("KiCad/"+stem)
        self.verify(native=True)
        with self.assertRaisesRegex(ValueError,"native"):
            self.verify(native=False)
        (self.root/"KiCad/eskd-e3.kicad_wks").unlink()
        with self.assertRaisesRegex(ValueError,"kicad_wks"):
            self.verify(native=True)
        self.place("KiCad/eskd-e3-electronic.kicad_wks")
        with self.assertRaisesRegex(ValueError,"версии"):
            self.verify(native=True)

    def test_flags_and_input_digest(self):
        self.verify()
        for flags in [dict(native="false"),dict(visual=1),dict(print_svg=True),
                      dict(cad=False),dict(cad={}),dict(reference={"name":"pins.csv","sha256":"X"})]:
            with self.subTest(flags=flags),self.assertRaises(ValueError):
                self.verify(**flags)
        self.place("E3-print.svg")
        with self.assertRaisesRegex(ValueError,"print_svg"):
            self.verify(print_svg=False)
        self.verify(print_svg=True,reference={"name":"pins.csv","sha256":"a"*64})

    def test_duplicate_keys(self):
        self.verify()
        data=self.manifest.read_text(encoding="utf-8")
        self.manifest.write_text('{"files": {},'+data[1:],encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"повторяется"):
            release.verify_release(self.root)

    def test_verify_legacy_partial_groups(self):
        for name in ("Review/review.pdf","Audit/trace.csv"):
            self.place(name)
            with self.assertRaisesRegex(ValueError,"описи"):
                self.verify()
            (self.root/name).unlink()


if __name__=="__main__":
    unittest.main()
