"""Integration tests with real KiCad, a repeated child, and a private offline work tree."""
from collections import Counter
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parent


class IssuedDraft(unittest.TestCase):
    def setUp(self):
        for program in ("kicad-cli", "inkscape"):
            if not shutil.which(program):
                self.skipTest(f"Нет {program}")
        from ensure_gost import ensure
        try:
            self.font = ensure(True)
            version = subprocess.check_output(["kicad-cli", "version"], text=True, timeout=15)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            self.skipTest(str(exc))
        if not re.match(r"^(?:9|10)\.", version.strip()):
            self.skipTest(f"Нужен KiCad 9 или 10, установлен {version.strip()}")
        from demo_issue import generate
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.before = generate(self.work/"original")
        self.after = self.work/"changed"/self.before.name
        shutil.copytree(self.before.parent, self.after.parent)
        self.out = self.work/"draft"

    def edit(self, path, replacements):
        text = path.read_text(encoding="utf-8")
        for old, new in replacements:
            self.assertIn(old, text, f"Изменился формат учебного файла {path.name}")
            text = text.replace(old, new)
        path.write_text(text, encoding="utf-8")

    def command(self, status, script, *args):
        run = subprocess.run([sys.executable, "-B", str(SCRIPTS/script), *map(str, args)],
                             cwd=self.work, text=True, capture_output=True, timeout=180)
        self.assertEqual(run.returncode, status, run.stdout + run.stderr)

    def issue(self, *args):
        self.command(1, "issue.py", self.after, self.out, "--baseline", self.before,
                     "--electronic", "--version", "1", "--organization", "Учебный пример",
                     "--code", "ПРИМЕР ПЭ3", "--font", self.font, "--strict",
                     "--store", self.work/"local", *args)
        self.command(0, "verifyissue.py", self.out, "--deep", "--font", self.font)
        def read(name):
            return json.loads((self.out/name).read_text(encoding="utf-8"))
        return read("checks.json"), read("CAD.json")

    def test_graphics_change_with_unchanged_xml(self):
        self.edit(self.after, [("Фильтр на листе 2", "Фильтр на листе 9"),
                               ("Фильтр на листе 3", "См. поз. R1 на листе 3"),
                               ("Учебный пример", "См. поз. R99")])
        # Use the same basename as the project template but override only the print.
        frame = self.work/"eskd-e3-electronic.kicad_wks"
        shutil.copyfile(self.after.parent/frame.name, frame)
        self.edit(frame, [("(rotate -180)", "(rotate 0)"),
                          ('"Разраб."', '"Пров."'), ('"Утв."', '"Пров."')])
        report, cad = self.issue("--frame", frame)
        diff = cad["comparison"]
        self.assertTrue(diff["ok"])
        self.assertEqual(cad["erc"]["summary"]["errors"], 0)
        self.assertIn("frame/"+frame.name, diff["graphics_changed"])
        counts = Counter(e["code"] for e in report["events"] if e["level"] == "review")
        for code, count in (("graphics", 1), ("stamp_role", 2), ("turn26", 3),
                            ("sheet_link", 1), ("position_link", 1), ("position_sheet", 1)):
            self.assertEqual(counts[code], count, (code, counts))
        html = (self.out/"CHECK.html").read_text(encoding="utf-8")
        self.assertIn("Фильтр на листе 9", html)
        self.assertIn("R99", html)
        self.assertIn("Разраб.", html)

    def test_renumbering_does_not_conceal_open_contacts(self):
        import issuecad
        import projectaudit

        child = self.after.parent/"filter.kicad_sch"
        self.edit(child, [('"R1"', '"R11"'), ('"R2"', '"R12"')])
        mapping = self.work/"refs.csv"
        mapping.write_text("old,new\nR1,R11\nR2,R12\n", encoding="utf-8")
        control = issuecad.assembly(self.after, projectaudit.audit(self.after),
                                    baseline=self.before, mapping=mapping)
        self.assertTrue(control["comparison"]["ok"])
        self.assertEqual(control["comparison"]["renamed"], 2)
        self.assertEqual(control["erc"]["summary"]["errors"], 0)

        # Cut one wire short by one 2.54 mm grid step on the shared child.
        self.edit(child, [("(xy 67.31 111.76)(xy 78.74 111.76)",
                           "(xy 67.31 111.76)(xy 76.20 111.76)")])
        report, cad = self.issue("--mapping", mapping)
        diff = cad["comparison"]
        self.assertFalse(diff["ok"])
        self.assertEqual(diff["renamed"], 2)
        for ref, socket in (("R11", "XS1"), ("R12", "XS3")):
            self.assertTrue(any(ref in item and socket in item for item in diff["errors"]))
        self.assertGreater(cad["erc"]["summary"]["errors"], 0)
        self.assertTrue(diff["erc_delta"]["added"])
        events = {(e["level"], e["code"]) for e in report["events"]}
        self.assertIn(("conflict", "baseline"), events)
        self.assertIn(("conflict", "erc_errors"), events)
        self.assertIn(("review", "erc_changed"), events)
        self.assertFalse({"turn26", "stamp_role", "sheet_link"} & {code for _,code in events})


if __name__ == "__main__":
    unittest.main()
