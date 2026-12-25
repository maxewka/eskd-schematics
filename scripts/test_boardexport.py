"""Simulate KiCad I/O. Tests are independent of any installed CAD or user libraries."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from boardexport import export

UID = "/01234567-0000-0000-0000-0123456789ab"


class BoardExportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        src = self.root / "example input"
        src.mkdir()
        self.board = src / "sample test.kicad_pcb"
        self.board.write_text("(kicad_pcb)", encoding="utf-8")
        self.sch = self.board.with_suffix(".kicad_sch")
        self.sch.write_text('(kicad_sch (sheet (property "Sheetfile" "pages/p.kicad_sch")))', encoding="utf-8")
        (src / "pages").mkdir()
        (src / "pages/p.kicad_sch").write_text("(kicad_sch)", encoding="utf-8")
        (src / "unused.html").write_text("private", encoding="utf-8")
        self.dest = self.root / "checked"
        self.pro = self.board.with_suffix(".kicad_pro")
        self.version = "10.0.1"
        self.calls = []
        self.levels = []
        self.wrong_file = False
        self.sheet_count = 2
        self.ignored = []
        self.level_filter = ["warning", "error", "exclusion"]
        self.rules_seen = []
        self.required = []
        self.on_gerbers = None
        self.bad_paste = None
        for target, options in [
            ("boardexport.shutil.which", dict(return_value=str(self.root / "cli mock"))),
            ("boardexport.subprocess.run", dict(side_effect=self.fake)),
        ]:
            p = patch(target, **options)
            p.start()
            self.addCleanup(p.stop)

    def fake(self, cmd, cwd, shell, **kwargs):
        self.assertFalse(shell)
        self.assertIsInstance(cmd, list)
        self.assertNotEqual(cwd, self.board.parent)
        self.assertFalse((cwd / "unused.html").exists())
        self.calls.append(cmd[1:])
        if cmd[1] == "version":
            return subprocess.CompletedProcess(cmd, 0, stdout=self.version)
        if "--help" in cmd:
            old = self.version.startswith("9")
            return subprocess.CompletedProcess(cmd, int(old), stdout="" if old else "--refill-zones")
        src = Path(cmd[-1])
        self.assertNotEqual(src, self.board)
        self.assertTrue(src.is_file())
        for path in self.required:
            self.assertTrue((cwd / path).is_file(), path)
        out = Path(cmd[cmd.index("-o") + 1])
        if "gerbers" in cmd:
            if self.on_gerbers:
                self.on_gerbers()
            out.mkdir(exist_ok=True)
            for s, attr in (("F", "Top"), ("B", "Bot")):
                p = out / f"{src.stem}-{s}_Paste.gbr"
                p.write_text(self.bad_paste or f"%TF.FileFunction,Paste,{attr}*%\nM02*\n", encoding="utf-8")
        else:
            kind = cmd[2]
            data = {"source": "other.kicad_pcb" if self.wrong_file else src.name,
                    "$schema": f"https://schemas.kicad.org/{kind}.v1.json",
                    "date": "2026-02-01T10:00:00", "kicad_version": self.version, "coordinate_units": "mm"}
            if kind == "erc":
                self.assertTrue((cwd / "pages/p.kicad_sch").is_file())
                data.update(sheets=[dict(path="/" if not i else f"/child{i}/",
                                         uuid_path=UID if not i else UID + UID[:-1] + str(i), violations=[])
                                     for i in range(self.sheet_count)])
            else:
                data.update(violations=[], unconnected_items=[], schematic_parity=[])
            pro = src.with_suffix(".kicad_pro")
            rules = {}
            if pro.exists():
                parsed = json.loads(pro.read_bytes())
                branch = (parsed.get("board", {}).get("design_settings", {}) if kind == "drc"
                          else parsed.get("erc", {}))
                rules = branch.get("rule_severities", {})
                if "a" in rules:
                    self.levels.append((kind, rules["a"]))
                    self.assertEqual(rules["b"], "error")
                    self.assertEqual(parsed["other"], "ignore")
            self.rules_seen.append((kind, rules))
            if self.version.startswith("10"):
                data.update(included_severities=self.level_filter, ignored_checks=[
                    dict(key=k, description="test") for k in self.ignored if rules.get(k) != "warning"])
            out.write_text(json.dumps(data), encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="")

    def test_paired_diagnostic_isolation(self):
        rules = dict(rule_severities=dict(a="ignore", b="error"))
        self.pro.write_text(json.dumps(dict(board=dict(design_settings=rules), erc=rules, other="ignore")),
                            encoding="utf-8")
        before = self.pro.read_bytes()
        result = export(self.board, self.sch, self.dest, diagnostic=True)
        self.assertEqual(self.levels, [("drc", "ignore"), ("erc", "ignore"),
                                       ("drc", "warning"), ("erc", "warning")])
        self.assertEqual(before, self.pro.read_bytes())
        self.assertTrue(result["parity"] and result["refill"])
        self.assertEqual(result["limitations"], [])
        self.assertEqual({p.name for p in self.dest.iterdir()},
                         {"drc.json", "erc.json", "diagnostic-erc.json", "diagnostic-drc.json",
                          "F_Paste.gbr", "B_Paste.gbr"})
        for cmd in self.calls:
            if "drc" in cmd and "--help" not in cmd:
                self.assertTrue({"--all-track-errors", "--severity-all", "--refill-zones",
                                 "--schematic-parity"} <= set(cmd))
                self.assertNotIn("--save-board", cmd)
            if "gerbers" in cmd:
                self.assertIn("F.Paste,B.Paste", cmd)
                self.assertNotIn("--no-x2", cmd)

    def test_no_project_no_schematic_and_v9(self):
        self.version = "9.0.2"
        result = export(self.board, None, self.dest, diagnostic=True)
        self.assertFalse(result["parity"] or result["refill"])
        self.assertIsNone(result["diagnostic_drc"])
        self.assertIsNone(result["erc"])
        self.assertEqual(len(result["paste"]), 2)
        self.assertTrue(result["limitations"])
        for cmd in self.calls:
            self.assertNotIn("--refill-zones", cmd)
            self.assertNotIn("--schematic-parity", cmd)

    def test_differing_names_skip_parity(self):
        sch = self.sch.rename(self.sch.with_name("other.kicad_sch"))
        result = export(self.board, sch, self.dest)
        self.assertTrue(result["erc"].exists())
        self.assertTrue(result["limitations"])
        self.assertFalse(any("--schematic-parity" in cmd for cmd in self.calls))

    def test_no_overwrite(self):
        self.dest.mkdir()
        with self.assertRaises(ValueError):
            export(self.board, None, self.dest)
        self.assertFalse(self.calls)

    def test_invalid_export_not_published(self):
        self.wrong_file = True
        with self.assertRaises(ValueError):
            export(self.board, None, self.dest)
        self.assertFalse(self.dest.exists())

    def test_version_cli_guard(self):
        self.version = "8.0.1"
        with self.assertRaises(ValueError):
            export(self.board, None, self.dest)
        self.assertFalse(self.dest.exists())
        with patch("boardexport.shutil.which", return_value=None), patch.dict(os.environ, {"KICAD_CLI": "bad"}):
            with self.assertRaises(ValueError):
                export(self.board, None, self.dest)

    def test_inherited_ignore_not_explicit_in_project(self):
        self.ignored = ["hidden_default"]
        self.pro.write_text("{}", encoding="utf-8")
        result = export(self.board, self.sch, self.dest, diagnostic=True)
        self.assertEqual(self.rules_seen, [("drc", {}), ("erc", {}),
                                           ("drc", {"hidden_default": "warning"}),
                                           ("erc", {"hidden_default": "warning"})])
        self.assertEqual(result["limitations"], [])
        self.assertEqual(self.pro.read_text(encoding="utf-8"), "{}")

    def test_keep_explicit_error_and_report_ignored(self):
        self.pro.write_text(json.dumps(dict(erc=dict(rule_severities=dict(keep="error")))), encoding="utf-8")
        self.ignored = ["keep"]
        result = export(self.board, self.sch, self.dest, diagnostic=True)
        self.assertEqual(self.rules_seen[-1][1]["keep"], "error")
        self.assertTrue(any("keep" in line for line in result["limitations"]))

    def test_incomplete_filter_rejected(self):
        self.level_filter = ["error"]
        with self.assertRaisesRegex(ValueError, "уровней"):
            export(self.board, self.sch, self.dest)
        self.assertFalse(self.dest.exists())

    def test_erc_missing_page_rejected(self):
        self.sheet_count = 1
        with self.assertRaisesRegex(ValueError, "листов"):
            export(self.board, self.sch, self.dest)
        self.assertFalse(self.dest.exists())

    def test_reused_sheets_and_project_files(self):
        part = '(sheet (property "Sheet file" "pages/p.kicad_sch"))'
        self.sch.write_text(f'(kicad_sch {part} {part})', encoding="utf-8")
        leaf = self.sch.parent / "pages/p.kicad_sch"
        leaf.write_text('(kicad_sch (sheet (property "Sheetfile" "leaf.kicad_sch")))', encoding="utf-8")
        leaf.with_name("leaf.kicad_sch").write_text("(kicad_sch)", encoding="utf-8")
        self.sheet_count = 5
        self.pro.write_text(json.dumps(dict(schematic=dict(page_layout_descr_file="${KIPRJMOD}/pages/p.kicad_wks"))),
                            encoding="utf-8")
        leaf.with_suffix(".kicad_wks").write_text("(kicad_wks)", encoding="utf-8")
        self.pro.with_suffix(".kicad_dru").write_text("(version 1)", encoding="utf-8")
        self.required = ["pages/leaf.kicad_sch", "pages/p.kicad_wks", "sample test.kicad_dru"]
        export(self.board, self.sch, self.dest)

    def test_bad_project_configuration(self):
        for cfg in ('{"erc": {}, "erc": {}}', '{"pcbnew":{"page_layout_descr_file":"missing.kicad_wks"}}'):
            self.pro.write_text(cfg, encoding="utf-8")
            with self.subTest(cfg=cfg), self.assertRaises(ValueError):
                export(self.board, self.sch, self.dest)
        self.assertFalse(self.dest.exists())

    def test_cyclic_sheets(self):
        leaf = self.sch.parent / "pages/p.kicad_sch"
        leaf.write_text('(kicad_sch (sheet (property "Sheetfile" "../sample test.kicad_sch")))', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Циклическая"):
            export(self.board, self.sch, self.dest)

    def test_relative_file_digests(self):
        self.pro.write_text("{}", encoding="utf-8")
        files = [self.sch, self.board, self.pro, self.sch.parent / "pages/p.kicad_sch"]
        expected = {p.relative_to(self.board.parent).as_posix(): sha256(p.read_bytes()).hexdigest() for p in files}
        result = export(self.board, self.sch, self.dest, diagnostic=True)
        self.assertEqual(result["input_sha256"], {"pcb": expected, "sch": {}})
        renamed = self.sch.rename(self.sch.with_name("second.kicad_sch"))
        result = export(self.board, renamed, self.root / "other")
        self.assertEqual(sorted(result["input_sha256"]["pcb"]), sorted([self.board.name, self.pro.name]))
        self.assertEqual(sorted(result["input_sha256"]["sch"]), ["pages/p.kicad_sch", renamed.name])

    def test_detect_changed_hierarchy_before_publication(self):
        leaf = self.sch.parent / "pages/p.kicad_sch"
        self.on_gerbers = lambda: leaf.write_text("(kicad_sch (paper A3))", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "pages/p.kicad_sch"):
            export(self.board, self.sch, self.dest)
        self.assertFalse(self.dest.exists())

    def test_detect_appeared_or_removed_project_settings(self):
        self.on_gerbers = lambda: self.pro.write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "появился"):
            export(self.board, self.sch, self.dest)
        self.assertFalse(self.dest.exists())
        self.on_gerbers = self.pro.unlink
        with self.assertRaisesRegex(ValueError, "изменился"):
            export(self.board, self.sch, self.dest)
        self.assertFalse(self.dest.exists())

    def test_local_library_membership_changed(self):
        lib = self.board.parent / "unit.pretty"
        lib.mkdir()
        (self.board.parent / "fp-lib-table").write_text(
            '(fp_lib_table (lib (type "KiCad")(uri "${KIPRJMOD}/unit.pretty")))', encoding="utf-8")
        self.on_gerbers = lambda: (lib / "new.kicad_mod").write_text("(footprint)", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "состав библиотеки"):
            export(self.board, self.sch, self.dest)
        self.assertFalse(self.dest.exists())

    def test_broken_paste_outputs_not_published(self):
        top = "%TF.FileFunction,Paste,Top*%"
        bottom = "%TF.FileFunction,Paste,Bot*%"
        for content in (top, top + "M02*X0Y0D03*", top + bottom + "M02*", "G04 " + top + "M02*"):
            self.bad_paste = content
            with self.subTest(content=content), self.assertRaises(ValueError):
                export(self.board, None, self.dest)
            self.assertFalse(self.dest.exists())

    def test_external_sheet_rejected(self):
        for ref in ("../foreign.kicad_sch", "/a.kicad_sch", "C:/file.kicad_sch"):
            self.sch.write_text(f'(kicad_sch (sheet (property "Sheetfile" "{ref}")))', encoding="utf-8")
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                export(self.board, self.sch, self.dest)

    def test_link_in_library(self):
        ref = self.board.parent / "part.kicad_sym"
        try:
            ref.symlink_to(self.root / "external.kicad_sym")
        except OSError as exc:
            self.skipTest(str(exc))
        (ref.parent / "sym-lib-table").write_text(
            '(sym_lib_table (lib (type "KiCad")(uri "${KIPRJMOD}/part.kicad_sym")))', encoding="utf-8")
        with self.assertRaises(ValueError):
            export(self.board, self.sch, self.dest)
        self.assertFalse(self.dest.exists())


if __name__ == "__main__":
    unittest.main()
