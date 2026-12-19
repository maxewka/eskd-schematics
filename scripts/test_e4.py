"""Э4. Checks of the intermediate representation and of the printed conductors."""
import csv
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

import fitz
import e4
from wiring import HEADER, Wire, read_schedule


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
SOURCE, REFERENCE = EXAMPLES/"wiring.csv", EXAMPLES/"wiring-pins.csv"


def cable(n, cores):
    return [Wire("Кабель", "2", i, (f"NET{i}", f"XP1:{i}", f"XS1:{n+1-i}",
                                   f"МКШ {cores}×0,35", "")) for i in range(1, n+1)]


class WiringSheetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root/"out"

    def test_double_header(self):
        r=e4.generate(EXAMPLES/"wiring-compact.csv",self.folder,"Блок связи","ПРИМЕР Э4",
                      reference=REFERENCE,version="1",double_head=True)
        self.assertEqual([(t["width"],t["height"],t["header"]) for t in r["connectors"]],
                         [(25,24,"double")]*6)

    def test_examples(self):
        report = e4.generate(SOURCE, self.folder, "Блок связи", "ПРИМЕР Э4",
                             reference=REFERENCE, organization="Учебный пример", version="1", te4=True)
        self.assertTrue(report["reference_checked"])
        self.assertEqual((report["contacts"], report["sheets"], report["table_sheets"]), (12, 1, 1))
        self.assertEqual(set(report["sha256"]), {"E4-01.svg", "E4.pdf", "TE4.pdf"})
        for filename, digest in report["sha256"].items():
            self.assertEqual(sha256((self.folder/filename).read_bytes()).hexdigest(), digest)
        svg = ET.parse(self.folder/"E4-01.svg")
        self.assertEqual(len(svg.findall(".//{*}circle")), 2)
        connectors = svg.findall(".//*[@data-connector='compact']")
        self.assertEqual(len(connectors), 6)
        for group in connectors:
            self.assertIn("Примечание", [t.text for t in group.findall("{*}text")])
            self.assertEqual(float(group.find("{*}rect").get("height")), 24)
        pins = e4.read_pins(REFERENCE)
        rows = read_schedule(SOURCE, pins)
        self.assertEqual([(g.get("data-mark"), g.get("data-from"), g.get("data-to"))
                          for g in svg.findall(".//*[@data-mark]")], [w.values[:3] for w in rows])
        with fitz.open(self.folder/"TE4.pdf") as table:
            content = table[0].get_text()
            for row in rows:
                for address in row.values[1:3]:
                    self.assertIn(address, content)
        # Erase an unrelated piece of a wire while keeping labels and the stamp.
        sheet = e4.draw(e4.Lettering(), pins, e4.plan(rows)[0], 1, 1, "ПРИМЕР Э4",
                        "Блок связи", "1", "Учебный пример", "ПРИМЕР ТЭ4", {})
        with fitz.open(self.folder/"E4.pdf") as doc:
            page = doc[0]
            y = sheet.segments[0][0][1]
            page.draw_rect(fitz.Rect(160, y-1, 170, y+1)*(1/e4.MM), color=None, fill=(1, 1, 1))
            with self.assertRaisesRegex(ValueError, "Разрыв"):
                sheet.check_print(page)
        with self.assertRaises(FileExistsError):
            e4.generate(SOURCE, self.folder, "Блок", "ПРИМЕР Э4")

    def test_compact_tables_on_both_sides(self):
        source = self.root/"short.csv"
        with source.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(HEADER)
            for w in read_schedule(SOURCE):
                writer.writerow([w.kind, w.group, w.order, *w.values[:4], "  " if w.order == 1 else ""])
        e4.generate(source, self.folder, "Блок", "ПРИМЕР Э4", reference=REFERENCE)
        svg = ET.parse(self.folder/"E4-01.svg")
        groups = svg.findall(".//*[@data-connector='compact']")
        self.assertEqual(len(groups), 6)
        for i, group in enumerate(groups):
            box = group.find("{*}rect")
            x, y, width, height = (float(box.get(k)) for k in ("x", "y", "width", "height"))
            self.assertEqual((width, height), (25, 24))
            self.assertEqual(group.get("data-side"), "left" if i%2 else "right")
            titles = {t.text: t for t in group.findall("{*}text")}
            self.assertNotIn("Примечание", titles)
            self.assertLess(float(titles[group.get("data-ref")].get("y")), y)
            self.assertEqual(float(titles["Конт."].get("x")), x + (5 if i%2 else 20))
            self.assertEqual(float(titles["Цепь"].get("x")), x + (17.5 if i%2 else 7.5))
            for text in group.findall("{*}text"):
                if text.text != group.get("data-ref"):
                    self.assertAlmostEqual(float(text.get("font-size"))*1511/2048, 2.5, places=4)
        pins = e4.read_pins(REFERENCE)
        sheet = e4.draw(e4.Lettering(), pins, e4.plan(read_schedule(source, pins))[0],
                        1, 1, "ПРИМЕР Э4", "Блок", "", "", "", {})
        with fitz.open(self.folder/"E4.pdf") as doc:
            page = doc[0]
            paths = [path["rect"]*e4.MM for path in page.get_drawings()]
            boxes = [r for r in paths if abs(r.width-25) < .02 and abs(r.height-24) < .02]
            self.assertEqual(len(boxes), 6)
            for box in boxes:
                lines = [r for r in paths if abs(r.x0-box.x0) < .02 and abs(r.x1-box.x1) < .02
                         and box.y0 < r.y0 < box.y1 and r.height < .01]
                self.assertEqual(sorted(round(r.y0-box.y0, 1) for r in lines), [8, 16])
            # Covered text remains extractable. The raster probe must still reject it.
            x, y, width, _ = next(cell for cell in sheet.table_cells if cell[3] == "+5V")
            area = fitz.Rect(x-width/2+.5, y-3.5, x+width/2-.5, y+3.5)*(1/e4.MM)
            page.draw_rect(area, color=None, fill=(1, 1, 1))
            with self.assertRaisesRegex(ValueError, "не видно текста"):
                sheet.check_print(page)

    def test_table_widths_follow_real_values(self):
        first, second = cable(2, 2)
        long = "Канал управления"
        first = replace(first, values=(first.values[0], "XP1:LONG_PIN_1",
                                      *first.values[2:4], "Запасная линия управления"))
        pins = {("XP1", "LONG_PIN_1"): long, ("XP1", "2"): "TX",
                ("XS1", "2"): long, ("XS1", "1"): "TX"}
        sheet = e4.Sheet(e4.Lettering())
        sheet.route([first, second], pins, 30, 1, 1, 1, {})
        widths = [(name, w) for _, y, w, name in sheet.table_cells if y == 34]
        self.assertEqual([name for name, _ in widths], ["Конт.", "Цепь", "Примечание"]*2)
        self.assertGreater(widths[0][1], 10)
        self.assertEqual(widths[3][1], 10)
        self.assertGreater(widths[1][1], 15)
        self.assertGreater(widths[2][1], e4.column_width("Примечание", []))
        self.assertEqual(widths[1:3], widths[4:6])

    def test_pagination_and_spare_cores(self):
        source = self.root/"cable.csv"
        with source.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(HEADER)
            for w in cable(13, 16):
                writer.writerow([w.kind, w.group, w.order, *w.values])
        notes = ["1 Контрольный текст 1.", "2 Контрольный текст 2."]
        report = e4.generate(source, self.folder, "Блок", "ПРИМЕР Э4", version="B", instructions=notes)
        self.assertFalse(report["reference_checked"])
        self.assertEqual(report["occupied_in_partial_cables"], {"2": 13})
        self.assertEqual(report["sheets"], 2)
        self.assertFalse((self.folder/"TE4.pdf").exists())
        with fitz.open(self.folder/"E4.pdf") as doc:
            self.assertEqual(len(doc), 2)
            for i, page in enumerate(doc, 1):
                self.assertIn(f"({i}/2)", page.get_text())
                for note in notes:
                    self.assertEqual(note in page.get_text(), i == 1)
                self.assertIn("не выполнена", page.get_text())
                self.assertIn("Провод", page.get_text())
                self.assertNotIn("Цепь", page.get_text())
                self.assertEqual(e4.read_version(page, "E3", i == 1), "B")
        svg = ET.parse(self.folder/"E4-02.svg")
        self.assertEqual(svg.find(".//*[@data-from='XP1:13']").get("data-to"), "XS1:1")

    def test_all_fan_sizes(self):
        font = e4.Lettering()
        for n in range(1, e4.MAX_ROWS+1):
            with self.subTest(n=n):
                rows = [replace(w, kind="Жгут", values=(*w.values[:3], f"МГТФ 0,{i%2+1}", ""))
                        for i, w in enumerate(cable(n, n))]
                sheet = e4.Sheet(font)
                sheet.route(rows, None, 45, 1, 1, 1, {})
                slants = [(a, b) for a, b in sheet.segments
                          if a[0] != b[0] and abs(a[1]-b[1]) == 4]
                self.assertEqual(len(slants), 2*(n-n%2))
                joins = sorted(b[0] for _, b in slants)
                self.assertTrue(all(b-a >= 3 for a, b in zip(joins, joins[1:])))
                self.assertTrue(all(abs(a[0]-b[0]) == 4 for a, b in slants))

    def test_ambiguous_routes(self):
        first, second = cable(2, 2)
        for column, changed in [(1, "XP1:1"), (2, "XS2:1"), (0, "NET1"), (3, "МКШ 2×0,5")]:
            fields = list(second.values)
            fields[column] = changed
            with self.subTest(column=column), self.assertRaises(ValueError):
                e4.plan([first, replace(second, values=tuple(fields))])
        with self.assertRaisesRegex(ValueError, "указано жил"):
            e4.cable_usage(cable(3, 2))
        with self.assertRaisesRegex(ValueError, "номер группы"):
            e4.plan([replace(first, group="А")])

    def test_bad_inputs_leave_no_package(self):
        for code in ("ПРИМЕР ТЭ4", "ПРИМЕР Э5", "Э4"):
            with self.assertRaises(ValueError):
                e4.generate(SOURCE, self.folder, "Блок", code)
        bad = self.root/"error.csv"
        for old, new in (("XT2:1", "XT2:2"), ("Питание", "Ж"*100), ("EN,", "EN1,")):
            bad.write_text(SOURCE.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
            with self.assertRaises(ValueError):
                e4.generate(bad, self.folder, "Блок", "ПРИМЕР Э4", reference=REFERENCE)
            self.assertFalse(self.folder.exists())


if __name__ == "__main__":
    unittest.main()
