"""Synthetic KiCad hierarchies. No CAD, third-party packages or project data."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import projectpick


def link(ref, uid="a"):
    return f'(sheet (uuid "{uid}") (property "Sheetfile" {json.dumps(ref, ensure_ascii=False)}))'


def sheet(uid, body="", rev="A"):
    return (f'(kicad_sch (uuid "{uid}") (version 20250114)'
            f'(title_block (title "Учебный узел") (rev "{rev}")'
            f'(date "2025-01-02") (comment 1 "ПРИМЕР Э3")) {body})')


def codes(doc, group="issues"):
    return {entry["code"] for entry in doc[group]}


class ProjectPickTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.base = Path(work.name).resolve() / "Проекты"
        self.base.mkdir()

    def put(self, name, data):
        path = self.base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding="utf-8")
        return path

    def cli(self, folder, status):
        result = subprocess.run([sys.executable, "-B", projectpick.__file__, folder],
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, status, result.stderr)
        if status == 2:
            self.assertNotIn("Traceback", result.stderr)
            self.assertFalse(result.stdout)
            return
        self.assertFalse(result.stderr)
        self.assertNotIn(str(self.base), result.stdout)
        return json.loads(result.stdout)

    def test_repeated_instances_use_full_paths_and_leave_files_unchanged(self):
        self.put("unit.kicad_sch", sheet("u", link("a/leaf.kicad_sch") +
                                        link("a/leaf.kicad_sch", "b") + link("b/leaf.kicad_sch", "c")))
        self.put("a/leaf.kicad_sch", sheet("x", link("../part.kicad_sch")))
        self.put("b/leaf.kicad_sch", sheet("y"))
        self.put("part.kicad_sch", sheet("z"))
        self.put("unit.kicad_pro", "{}")

        def snapshot():
            return {f: (f.stat().st_mtime_ns, f.read_bytes()) for f in self.base.rglob("*") if f.is_file()}

        before = snapshot()
        doc = self.cli(self.base, 0)
        self.assertEqual(before, snapshot())
        self.assertEqual(doc["roots"], ["unit.kicad_sch"])
        self.assertFalse(doc["incomplete"])
        root = doc["sheets"]["unit.kicad_sch"]
        self.assertEqual(root["comments"], [["1", "ПРИМЕР Э3"]])
        self.assertEqual([(e["uuid"], e["file"]) for e in root["links"]],
                         [("a", "a/leaf.kicad_sch"), ("b", "a/leaf.kicad_sch"), ("c", "b/leaf.kicad_sch")])

    def test_revisions_and_neighbours_are_never_selected_by_name_or_time(self):
        for folder, rev in [("Архив", "A"), ("Работа", "B")]:
            path = self.put(folder + "/unit.kicad_sch", sheet("same", rev=rev))
            if rev == "B":
                os.utime(path, (1, 1))
            self.put(folder + "/unit.kicad_pro", "{}")
            self.put(folder + "/unit.kicad_pcb", '(kicad_pcb (title_block (rev "Z")))')
            self.put(folder + "/BOM.CSV", "IGNORED")
        self.put("Работа/other.xlsx", "IGNORED")
        doc = self.cli(self.base, 1)
        self.assertEqual(doc["roots"], ["Архив/unit.kicad_sch", "Работа/unit.kicad_sch"])
        self.assertEqual([doc["sheets"][name]["rev"] for name in doc["roots"]], ["A", "B"])
        self.assertEqual(codes(doc, "review"), {"same_uuid", "possible_backup", "namesake_revision_differs"})
        self.assertFalse(doc["incomplete"])
        self.assertEqual(doc["boards"]["Работа/unit.kicad_pcb"]["rev"], "Z")
        self.assertEqual(doc["tables"], ["Архив/BOM.CSV", "Работа/BOM.CSV", "Работа/other.xlsx"])
        self.assertNotIn("IGNORED", json.dumps(doc))
        self.assertTrue({"root", "board", "bom", "selected"}.isdisjoint(doc))

    def test_one_root_with_different_board_revision(self):
        self.put("unit.kicad_sch", sheet("s", rev="B"))
        self.put("unit.kicad_pcb", '(kicad_pcb (title_block (rev "A")))')
        self.put("a/unit.kicad_pcb", '(kicad_pcb (title_block (rev "C")))')
        doc = self.cli(self.base, 1)
        self.assertEqual(doc["review"], [dict(code="namesake_revision_differs",
                                             files=["unit.kicad_sch", "unit.kicad_pcb"])])
        self.assertFalse(doc["incomplete"])

    def test_backup_child_is_reported_once_even_when_reused(self):
        copies = ["Архив/leaf.kicad_sch", "backup/v1/leaf.kicad_sch", "_autosave-leaf.kicad_sch"]
        normal = "work/leaf.kicad_sch"
        self.put(normal, sheet("work", rev="A"))
        self.put("main.kicad_sch", sheet("root", link(normal), rev="B"))
        # A different revision on a sub-sheet does not by itself indicate a backup.
        self.assertFalse(self.cli(self.base, 0)["review"])
        for i, path in enumerate(copies):
            self.put(path, sheet(f"leaf{i}", rev="A"))
        refs = [normal, *copies, copies[0]]
        self.put("main.kicad_sch", sheet("root", "".join(link(p, str(i)) for i, p in enumerate(refs)),
                                         rev="B"))
        doc = self.cli(self.base, 1)
        self.assertEqual(doc["roots"], ["main.kicad_sch"])
        self.assertFalse(doc["incomplete"])
        self.assertCountEqual(doc["review"], [dict(code="possible_backup", file=p) for p in copies])

    def test_disconnected_cycles_and_their_descendants(self):
        self.put("main.kicad_sch", sheet("m"))
        self.put("a.kicad_sch", sheet("a", link("b.kicad_sch")))
        self.put("b.kicad_sch", sheet("b", link("a.kicad_sch") + link("c.kicad_sch", "c")))
        self.put("c.kicad_sch", sheet("c"))
        doc = self.cli(self.base, 1)
        self.assertEqual(doc["roots"], ["main.kicad_sch"])
        self.assertTrue(doc["incomplete"])
        self.assertEqual(doc["issues"], [dict(code="cycle_or_downstream",
                                             files=["a.kicad_sch", "b.kicad_sch", "c.kicad_sch"])])
        self.put("main.kicad_sch", sheet("m", link("main.kicad_sch")))
        self.assertIn("no_roots", codes(projectpick.scan(self.base)))

    def test_cross_project_reference_does_not_hide_neighbour(self):
        self.put("a/main.kicad_sch", sheet("a", link("../b/main.kicad_sch")))
        self.put("b/main.kicad_sch", sheet("b"))
        doc = projectpick.scan(self.base)
        self.assertEqual(doc["roots"], ["a/main.kicad_sch", "b/main.kicad_sch"])
        self.assertEqual(codes(doc), {"outside_root"})

    def test_external_missing_and_ambiguous_sheet_references(self):
        outside = self.put("../outside.kicad_sch", sheet("secret"))
        refs = ["../outside.kicad_sch", str(outside), r"C:\test\item.kicad_sch", "//share/item.kicad_sch",
                "$" + "{KIPRJMOD}/leaf.kicad_sch", "file:///test.kicad_sch", "leaf.sch",
                "gone/../leaf.kicad_sch", "Leaf.kicad_sch"]
        bad = '(sheet (property "Sheetfile" "leaf.kicad_sch")(property "Sheetfile" "other.kicad_sch"))'
        self.put("main.kicad_sch", sheet("m", bad + "".join(link(r, str(n)) for n, r in enumerate(refs))))
        self.put("leaf.kicad_sch", sheet("l"))
        doc = self.cli(self.base, 1)
        self.assertEqual(codes(doc), {"invalid_sheet", "external", "missing", "unsupported"})
        self.assertFalse(doc["sheets"]["main.kicad_sch"]["links"])
        self.assertNotIn("secret", json.dumps(doc))

    def test_partial_read_and_missing_revision(self):
        self.put("bad.kicad_sch", "(kicad_sch")
        self.put("board.kicad_pcb", "(kicad_pcb (title_block (rev A) (rev B)))")
        self.put("old.kicad_pro", "{}")
        self.put("main.kicad_sch", sheet("m", link("leaf.kicad_sch") * 2, rev=""))
        self.put("leaf.kicad_sch", sheet("l"))
        doc = self.cli(self.base, 1)
        self.assertTrue(doc["incomplete"])
        self.assertIsNone(doc["sheets"]["bad.kicad_sch"])
        self.assertEqual(codes(doc), {"unreadable", "instance_uuid"})
        self.assertEqual(codes(doc, "review"), {"check_revision", "no_matching_root"})

    def test_bad_stamp_does_not_override_good_neighbour(self):
        self.put("bad.kicad_sch", '(kicad_sch (uuid bad) (title_block (rev "B)))')
        self.put("good.kicad_sch", sheet("g", rev=r'B \"test\" \\'))
        self.put("blank.kicad_sch", '(kicad_sch (title_block (rev "C")))')
        doc = self.cli(self.base, 1)
        self.assertIsNone(doc["sheets"]["bad.kicad_sch"])
        self.assertEqual(doc["sheets"]["good.kicad_sch"]["rev"], 'B "test" \\')
        self.assertEqual(codes(doc, "review"), {"missing_uuid"})

    def test_multiple_roots_alone_trigger_review_status(self):
        self.put("a.kicad_sch", sheet("a"))
        self.put("b.kicad_sch", sheet("b"))
        doc = self.cli(self.base, 1)
        self.assertFalse(doc["incomplete"] or doc["review"])
        self.assertEqual(doc["roots"], ["a.kicad_sch", "b.kicad_sch"])

    def test_symlinks_are_never_followed(self):
        outside = self.put("../other/hidden.kicad_sch", sheet("secret"))
        try:
            (self.base / "alias").symlink_to(outside.parent, target_is_directory=True)
            (self.base / "link.kicad_sch").symlink_to(outside)
        except OSError:
            self.skipTest("Символические ссылки недоступны")
        self.put("main.kicad_sch", sheet("m", link("alias/../main.kicad_sch")))
        doc = self.cli(self.base, 1)
        self.assertEqual(codes(doc), {"link", "missing"})
        self.assertNotIn("secret", json.dumps(doc))
        self.cli(self.base / "alias", 2)

    def test_empty_and_invalid_input(self):
        self.assertEqual(codes(self.cli(self.base, 1)), {"no_roots"})
        self.cli(self.base / "absent", 2)
        self.cli(self.put("file.kicad_sch", "(kicad_sch)"), 2)


if __name__ == "__main__":
    unittest.main()
