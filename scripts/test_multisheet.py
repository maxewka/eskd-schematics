"""Cross-sheet netlist and PDF regression tests on disposable projects."""
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from circuit import Circuit
from multisheet import build, check, port, verify_package, _sources, _check_links, _caption_boxes, _review
from pe3pdf import FONTS

DEMO = Path(__file__).resolve().parents[1] / "examples" / "multisheet"


class MultisheetTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.project = shutil.copytree(DEMO, self.root / "source")

    def change(self, file, old, new):
        path = self.project / file
        data = path.read_text(encoding="utf-8")
        self.assertIn(old, data)
        path.write_text(data.replace(old, new), encoding="utf-8")

    def test_reference(self):
        result = check(self.project)
        self.assertEqual(result["counts"], dict(parts=9, pins=18, nets=6, transitions=2, sheets=2))
        self.assertEqual((result["pe3_code"], result["pe3_version"]), ("ПРИМЕР ПЭ3", "1"))
        self.assertEqual(result["values_checked"], 7)
        self.assertEqual(result["sheets"][1]["transitions"][1]["caption"], "ОБЩ (1)")

    def test_explicit_list_identity(self):
        path = self.project / "project.json"
        cfg = json.loads(path.read_bytes())
        cfg.update(code="АБВГ.468100.001-01Э3", pe3_code="АБВГ.468100.001-02ПЭ3")
        path.write_text(json.dumps(cfg), encoding="utf-8")
        result = check(self.project)
        self.assertEqual(result["pe3_code"], cfg["pe3_code"])
        self.assertEqual(result["pe3_version"], cfg["version"])
        for key, value in [("code", "ПРИМЕР Э3.1"), ("pe3_code", "ПРИМЕР ПЭ3.1"),
                           ("pe3_code", "ПЭ3"), ("pe3_code", "ПРИМЕР Э3"),
                           ("pe3_code", "ПРИМЕР ППЭ3"), ("pe3_code", "А\nБ ПЭ3"),
                           ("pe3_code", None), ("pe3_version", 1), ("pe3_version", "")]:
            with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, key):
                path.write_text(json.dumps({**cfg, key: value}), encoding="utf-8")
                check(self.project)
        path.write_text('{"pe3_code":"СТАРЫЙ ПЭ3",' + json.dumps(cfg)[1:], encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Повтор поля pe3_code"):
            check(self.project)

    def test_wrong_review_bookmark(self):
        import pymupdf as fitz
        report = check(self.project)
        report.update(pe3_code="ПРИМЕР-02 ПЭ3", pages_PE3=1)
        for name, count in (("E3.pdf", 2), ("PE3.pdf", 1)):
            with fitz.open() as doc:
                for _ in range(count):
                    doc.new_page()
                doc.save(self.root / name)
        original = fitz.Document.set_toc
        def incorrect(doc, toc):
            return original(doc, toc[:-1] + [[1, "ПРИМЕР ПЭ3", 3]])
        with patch.object(fitz.Document, "set_toc", incorrect), self.assertRaisesRegex(ValueError, "закладок"):
            _review(self.root, report)

    def test_editable_sources(self):
        fresh = self.root / "new"
        subprocess.run([sys.executable, "-B", DEMO / "redraw.py", fresh],
                       check=True, stdout=subprocess.PIPE)
        for file in ("01.svg", "02.svg"):
            self.assertEqual((fresh / file).read_bytes(), (DEMO / file).read_bytes())

    def test_through_three_sheets(self):
        meta = json.loads((self.project / "project.json").read_text(encoding="utf-8"))
        meta["sheets"].insert(1, {"name": "Переход", "svg": "middle.svg"})
        (self.project / "project.json").write_text(json.dumps(meta), encoding="utf-8")
        sheet = Circuit("A4")
        sheet.frame(meta["code"], meta["name"], 2, 3, meta["version"])
        for y, key, net in [(100, "supply", "ПИТ"), (180, "common", "ОБЩ")]:
            port(sheet, key, net, 1, 31, y, "left")
            sheet.wire((31, y), (194, y))
            port(sheet, key+"2", net, 3, 194, y, "right")
            self.change("02.svg", "@"+key, "@"+key+"2")
        sheet.write(self.project / "middle.svg")
        self.change("02.svg", 'data-to="1"', 'data-to="2"')
        self.change("02.svg", " (1)</text>", " (2)</text>")
        self.assertEqual(check(self.project)["counts"]["transitions"], 4)

    def test_orphan_port(self):
        self.change("02.svg", "@supply", "@alternate")
        with self.assertRaisesRegex(ValueError, "два конца"):
            check(self.project)

    def test_address(self):
        self.change("01.svg", 'data-to="2"', 'data-to="3"')
        self.change("01.svg", " (2)</text>", " (3)</text>")
        with self.assertRaisesRegex(ValueError, "встречные адреса"):
            check(self.project)

    def test_caption(self):
        self.change("02.svg", "ПИТ (1)", "ПИТ (7)")
        with self.assertRaisesRegex(ValueError, "надпись"):
            check(self.project)

    def test_moved_caption(self):
        self.change("02.svg", 'x="31" y="96.715"', 'x="31" y="176.715"')
        with self.assertRaisesRegex(ValueError, "привязку"):
            check(self.project)

    def test_hidden_caption(self):
        self.change("02.svg", 'x="31" y="96.715"', 'opacity="0" x="31" y="96.715"')
        with self.assertRaisesRegex(ValueError, "видимость"):
            check(self.project)

    def test_hidden_caption_style(self):
        self.change("02.svg", 'data-ref="@common"', 'data-ref="@common" style="display: none"')
        with self.assertRaisesRegex(ValueError, "видимость"):
            check(self.project)

    def test_wrong_side(self):
        self.change("01.svg", 'x="194" y="96.715" transform="rotate(0 194 95)" text-anchor="end"',
                    'x="194" y="96.715" transform="rotate(0 194 95)" text-anchor="start"')
        with self.assertRaisesRegex(ValueError, "привязку"):
            check(self.project)

    def test_swapped_pdf_links(self):
        import pymupdf as fitz
        transitions = [{"xy": (31, y), "caption": f"OUT ({target})", "to": target}
                       for y, target in [(60, 2), (90, 3)]]
        with fitz.open() as doc:
            for _ in range(3):
                doc.new_page()
            page = doc[0]
            for p in transitions:
                x, y = p["xy"]
                page.insert_text((x*72/25.4, (y-3)*72/25.4), p["caption"])
            for box, target in _caption_boxes(page, transitions):
                page.insert_link({"kind": fitz.LINK_GOTO, "from": box, "page": 3-target,
                                  "to": fitz.Point(0, 0)})
            with fitz.open(stream=doc.tobytes(), filetype="pdf") as saved:
                self.assertEqual(sorted(link["page"] for link in saved[0].get_links()), [1, 2])
                with self.assertRaisesRegex(ValueError, "PDF-ссылку"):
                    _check_links(saved[0], transitions)

    def test_pdf_caption_is_not_substring(self):
        import pymupdf as fitz
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((80, 160), "XOUT (2)")
            with self.assertRaisesRegex(ValueError, "печать адреса"):
                _caption_boxes(page, [{"xy": (31, 60), "caption": "OUT (2)", "to": 2}])

    def test_arrow(self):
        self.change("01.svg", 'x2="194"', 'marker-end="url(#arrow)" x2="194"')
        with self.assertRaisesRegex(ValueError, "стрелок"):
            check(self.project)

    def test_crossed_ports(self):
        for old, new in [("[31,100]", "[31,999]"), ("[31,180]", "[31,100]"), ("[31,999]", "[31,180]")]:
            self.change("02.svg", old, new)
        # Keep each label beside its swapped pin so the topology check runs.
        for old, new in [("96.715", "999.715"), ("176.715", "96.715"), ("999.715", "176.715")]:
            self.change("02.svg", f'x="31" y="{old}"', f'x="31" y="{new}"')
        with self.assertRaisesRegex(ValueError, "Обрыв|Объединены"):
            check(self.project)

    def test_both_labels_wrong(self):
        for page in ("01.svg", "02.svg"):
            self.change(page, "ПИТ", "ДРУГАЯ")
        with self.assertRaisesRegex(ValueError, "по эталону"):
            check(self.project)

    def test_reciprocal_zones(self):
        for file, a, b, target in [("01.svg", "1A", "2A", 2), ("02.svg", "2A", "1A", 1)]:
            self.change(file, 'data-zone="" data-target-zone=""',
                        f'data-zone="{a}" data-target-zone="{b}"')
            self.change(file, f" ({target})</text>", f" ({target}, {b})</text>")
        with self.assertRaisesRegex(ValueError, "графу"):
            check(self.project)
        listing = self.project / "PE3.csv"
        with listing.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.reader(stream))
        with listing.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["Зона", *rows[0]])
            for row in rows[1:]:
                zone = "1A" if row[0] in ("C1", "FU1", "VD1", "XS1") else "2A"
                writer.writerow([zone if row[0] else "", *row])
        self.assertTrue(check(self.project)["zones"])
        self.change("02.svg", 'data-zone="2A"', 'data-zone="4A"')
        with self.assertRaisesRegex(ValueError, "встречные адреса"):
            check(self.project)

    def test_dangling_wire(self):
        self.change("01.svg", 'x2="194"', 'x2="193"')
        with self.assertRaises(ValueError):
            check(self.project)

    def test_reused_position(self):
        self.change("02.svg", 'data-position="C2"', 'data-position="C1"')
        with self.assertRaisesRegex(ValueError, "Повтор"):
            check(self.project)

    def test_wrong_rating(self):
        self.change("PE3.csv", "10 мкФ", "100 мкФ")
        with self.assertRaisesRegex(ValueError, "Номинал"):
            check(self.project)

    def test_missing_position(self):
        self.change("PE3.csv", "L1,", "L2,")
        with self.assertRaisesRegex(ValueError, "нет позиции"):
            check(self.project)

    def test_source_reference(self):
        bad = self.root / "ref.csv"
        bad.write_text((DEMO / "pins.csv").read_text(encoding="utf-8").replace("C2,1,OUT", "C2,1,IN"),
                       encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Обрыв|Объединены"):
            check(self.project, bad)

    def test_external_reference_and_file_alias(self):
        external = self.root/"Имя не публикуется.csv"
        shutil.copyfile(self.project/"pins.csv",external)
        hashes = _sources(self.project,external)
        self.assertNotIn(external.name,str(hashes))
        self.assertEqual(len(hashes),5)
        self.change("project.json",'"02.svg"','"01.svg"')
        with self.assertRaisesRegex(ValueError,"отдельный SVG"):
            _sources(self.project, external)

    def test_bad_stamp(self):
        path = self.project/"project.json"
        config = json.loads(path.read_bytes())
        config["stamp"] = {"unknown": "Текст"}
        path.write_text(json.dumps(config), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "stamp.unknown"):
            check(self.project)

    @unittest.skipUnless(shutil.which("inkscape") and any(path.is_file() for path in FONTS),
                         "Нужны Inkscape и osifont")
    def test_unified_typeface_and_separate_versions(self):
        import pymupdf as fitz
        import hashlib
        path = self.project/"project.json"
        original = (self.project/"01.svg").read_bytes()
        cfg = json.loads(path.read_bytes())
        cfg.update(pe3_code="ПРИМЕР-02 ПЭ3", pe3_version="3",
                   stamp={"group":"Группа А", "developer":"Автор А."})
        path.write_text(json.dumps(cfg), encoding="utf-8")
        out = self.root/"docs"
        font = next(p for p in FONTS if p.is_file())
        data = build(self.project, out, font=font)
        self.assertEqual(data["print_font_sha256"], hashlib.sha256(font.read_bytes()).hexdigest())
        self.assertEqual(data["links_checked"], 4)
        self.assertEqual(data["xlsx_checked"]["positions_by_page"], [9])
        self.assertEqual(data["pdf_list_checked"]["separators"], 6)
        self.assertEqual(len(list(out.glob("E3-*-print.svg"))), 2)
        self.assertFalse(list(out.glob("*.ttf")))
        self.assertEqual(original, (self.project/"01.svg").read_bytes())
        from openpyxl import load_workbook
        from pdfcheck import read_version
        with fitz.open(out/"PE3.pdf") as listing:
            self.assertTrue(listing[0].search_for(cfg["pe3_code"]))
            self.assertEqual(read_version(listing[0], "PE3"), "3")
        book = load_workbook(out/"PE3.xlsx")
        self.addCleanup(book.close)
        self.assertIn(cfg["pe3_code"], [cell.value for cell in book.active[36]])
        with fitz.open(out/"Review.pdf") as doc:
            self.assertEqual(len(doc), 3)
            self.assertEqual([x[-1] for x in doc.get_toc()], [1,1,2,3])
            self.assertEqual(doc.get_toc()[0], [1, cfg["code"], 1])
            self.assertEqual(doc.get_toc()[-1], [1, cfg["pe3_code"], 3])
            self.assertEqual(read_version(doc[0], "E3"), cfg["version"])
            self.assertTrue(doc[2].search_for(cfg["pe3_code"]))
            self.assertTrue(all(doc[i].search_for("Автор А.") for i in [0,2]))
            self.assertFalse(doc[1].search_for("Автор А."))
        for filename, digest in data["sha256"].items():
            self.assertEqual(hashlib.sha256((out/filename).read_bytes()).hexdigest(), digest)
        self.assertEqual(verify_package(out),7)
        (out/"excess").write_bytes(b"extra")
        with self.assertRaisesRegex(ValueError,"excess"):
            verify_package(out)
        (out/"excess").unlink()
        (out/"Review.pdf").write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError,"Review.pdf"):
            verify_package(out)

    @unittest.skipUnless(shutil.which("inkscape") and any(path.is_file() for path in FONTS),
                         "Нужны Inkscape и osifont")
    def test_pdf_round_trip(self):
        import pymupdf as fitz
        out = self.root / "out"
        build(self.project, out)
        with fitz.open(out / "E3.pdf") as doc:
            self.assertEqual(len(doc), 2)
            self.assertEqual(len(doc.get_toc()), 2)
            for i, page in enumerate(doc):
                self.assertEqual([link["page"] for link in page.get_links()], [1-i, 1-i])
        with fitz.open(out / "PE3.pdf") as doc:
            self.assertEqual(len(doc), 1)
            self.assertTrue(doc[0].search_for("ПРИМЕР ПЭ3"))
            y = {w[4]: w[1]*25.4/72 for w in doc[0].get_text("words") if w[0]*25.4/72 < 40}
            self.assertAlmostEqual(y["C2"]-y["C1"], 8, delta=.25)
            for a, b in zip(("C2", "FU1", "HL1", "L1", "R1", "VD1"),
                            ("FU1", "HL1", "L1", "R1", "VD1", "XS1")):
                self.assertAlmostEqual(y[b]-y[a], 16, delta=.25)
        with self.assertRaises(FileExistsError):
            build(self.project, out)
        self.change("01.svg", ">Листов 2<", ">Листов 3<")
        with self.assertRaisesRegex(ValueError, "Листов"):
            build(self.project, self.root / "failed")
        self.assertFalse((self.root / "failed").exists())


if __name__ == "__main__":
    unittest.main()
