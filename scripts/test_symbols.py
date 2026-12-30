"""Offline UGO regression checks. Run python -B scripts/test_symbols.py."""
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from symbols import CHECKS, STATUS, Symbol, atlas, catalog, chip, connector, document, export


ROOT = Path(__file__).resolve().parents[1] / "assets" / "symbols"
SVG = "{http://www.w3.org/2000/svg}"


def texts(svg):
    return [t.text for t in ET.fromstring(svg).iter(SVG + "text")]


class SymbolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = catalog()

    def test_electrolytic_plates_on_the_correct_terminals(self):
        # A plus on the drawing of the nonpolar version is insufficient.
        for key, outlines in (("c", 0), ("c_pol", 0), ("c_el", 1), ("c_el_np", 2)):
            sym = self.library[key]
            with self.subTest(key=key):
                group = ET.fromstring(sym.svg()).find(SVG+"g")
                plates = group.findall(SVG+"rect")
                self.assertEqual(len(plates), outlines)
                self.assertEqual("M-6.5 -5.5 H-3.5" in sym.body, key in ("c_pol", "c_el"))
                if key == "c_el":
                    plate = plates[0]
                    self.assertEqual(float(plate.get("x")), sym.leads["P"][2])
                    self.assertAlmostEqual(float(plate.get("width")), 1.5)
                    self.assertAlmostEqual(sym.leads["N"][2] - float(plate.get("x")) -
                                           float(plate.get("width")), 1.5)
                    self.assertIn("M1.5 -4 V4", sym.body)
                    for angle, p in ((0, (-12, 0)), (90, (0, -12)),
                                     (180, (12, 0)), (270, (0, 12))):
                        pins = sym.place("C1", angle=angle).pins
                        self.assertEqual(pins["P"], p)
                        self.assertEqual(pins["N"], (-p[0], -p[1]))

    def test_lamp_diameter_and_contacts(self):
        symbol = self.library["lamp"]
        g = ET.fromstring(symbol.svg()).find(SVG+"g")
        radius = float(g.find(SVG+"circle").get("r"))
        self.assertTrue(6 <= radius*2 <= 8)
        self.assertEqual(symbol.leads, {"A": (-12, 0, -radius, 0), "B": (12, 0, radius, 0)})
        coords = list(map(float, re.findall(r"-?\d+(?:\.\d+)?", symbol.body.split(' d="')[1])))
        self.assertEqual(len(coords), 8)
        for x, y in zip(coords[::2], coords[1::2]):
            self.assertAlmostEqual(math.hypot(x, y), radius, delta=.001)

    def test_published_assets(self):
        # Catches stale coordinates or manual changes made only in an exported SVG.
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work) / "assets"
            export(folder, draft=True)
            with self.assertRaises(FileExistsError):
                export(folder, draft=True)
            for path in folder.rglob("*"):
                if not path.is_file():
                    continue
                published = ROOT / path.relative_to(folder)
                self.assertEqual(published.read_text(encoding="utf-8"), path.read_text(encoding="utf-8"),
                                 path.name)
        self.assertEqual({p.stem for p in (ROOT / "svg").glob("*.svg")}, self.library.keys())

    def test_release_rejects_substitution(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work) / "assets"
            bad = Path(work) / "bad.ttf"
            bad.write_bytes(b"not GOST")
            if all(importlib.util.find_spec(m) for m in ("pymupdf", "fontTools")):
                with self.assertRaisesRegex(ValueError, "TTF"):
                    export(folder, font=bad)
            with self.assertRaisesRegex(ValueError, "draft"):
                export(folder, font=bad, draft=True)
            with patch.dict(os.environ, ESKD_GOST_FONT=""), patch("ensure_gost.ensure", side_effect=OSError("offline")):
                if all(importlib.util.find_spec(m) for m in ("pymupdf", "fontTools")):
                    with self.assertRaisesRegex(OSError, "offline"):
                        export(folder)
                self.assertFalse(folder.exists())
                export(folder, draft=True)

    def test_release_atlas(self):
        from ensure_gost import ensure
        try:
            font = ensure(offline=True)
        except (ValueError, OSError) as error:
            self.skipTest(str(error))
        if not all(importlib.util.find_spec(m) for m in ("pymupdf", "fontTools")):
            self.skipTest("Для проверки PDF нужны fontTools и PyMuPDF")
        if not all(shutil.which(exe) for exe in ("inkscape", "pdfunite")):
            self.skipTest("Для сборки PDF нужны Inkscape и pdfunite")
        from gostcheck import audit, describe, height_audit
        import pymupdf as fitz
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work) / "release"
            export(folder, pdf=True, font=font)
            pdf = folder / "atlas.pdf"
            self.assertEqual(list(audit(pdf, describe(font))), [])
            self.assertEqual(list(height_audit(pdf, font)), [])
            with fitz.open(pdf) as doc:
                self.assertEqual(len(doc), 7)
                for page in doc:
                    self.assertAlmostEqual(page.rect.width * 25.4/72, 420, delta=.1)
                    self.assertAlmostEqual(page.rect.height * 25.4/72, 297, delta=.1)
            for svg in folder.rglob("*.svg"):
                labels = ET.parse(svg).findall(".//{*}text")
                for e in labels:
                    self.assertEqual(e.get("font-family"), "GOST 2.304-81", svg.name)
                    self.assertEqual(e.get("font-style"), "italic", svg.name)
                self.assertEqual(texts(svg.read_bytes()), texts((ROOT / svg.relative_to(folder)).read_bytes()))
            self.assertEqual((folder / "manifest.json").read_bytes(), (ROOT / "manifest.json").read_bytes())

    def test_metadata(self):
        manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual((manifest["unit"], manifest["origin"], manifest["y"]), ("mm", "center", "down"))
        self.assertEqual(manifest["symbols"].keys(), self.library.keys())
        self.assertEqual(CHECKS.keys(), self.library.keys())
        for key, entry in manifest["symbols"].items():
            with self.subTest(key=key):
                self.assertEqual(entry["geometry"], STATUS)
                self.assertTrue(entry["check"])
                root = ET.parse(ROOT / entry["file"]).getroot()
                self.assertEqual(root.tag, SVG + "svg")
                self.assertEqual(root.find(SVG + "desc").text, STATUS)
                g = root.find(SVG + "g")
                self.assertEqual(g.get("data-symbol"), key)
                self.assertEqual(g.get("data-status"), "draft")
                self.assertEqual(json.loads(g.get("data-pins-mm")), entry["pins_mm"])
                self.assertFalse(any(t.tag in (SVG+"script", SVG+"image", SVG+"use") for t in root.iter()))

    def test_anchor_transform(self):
        for key, symbol in self.library.items():
            for angle in symbol.metadata()["angles_deg"]:
                with self.subTest(key=key, angle=angle):
                    shape = ET.fromstring(symbol.svg(angle))
                    _, _, w, h = map(float, shape.get("viewBox").split())
                    self.assertEqual((w, h), symbol.size[::-1] if angle % 180 else symbol.size)
                    item = symbol.place("VT1.1", 50, 80, angle)
                    group = ET.fromstring(item.svg)
                    self.assertEqual(group.get("transform"), f"translate(50 80) rotate({angle})")
                    encoded = json.loads(group.get("data-pins-mm"))
                    paths = group.findall('./path[@data-port]')
                    self.assertEqual(len(paths), len(symbol.leads))
                    self.assertEqual({p.get("data-port") for p in paths}, item.pins.keys())
                    for p in paths:
                        role = p.get("data-port")
                        # Parse the visible line itself, independent of stored coordinates.
                        x, y = map(float, p.get("d").split(" L")[0][1:].split())
                        c, s = round(math.cos(math.radians(angle))), round(math.sin(math.radians(angle)))
                        dx, dy = c*x-s*y, s*x+c*y
                        self.assertLess(abs(dx), w/2)
                        self.assertLess(abs(dy), h/2)
                        self.assertEqual((50+dx, 80+dy), item.pins[role])
                        self.assertEqual(list(item.pins[role]), encoded[role])

    def test_rotation_polarity(self):
        self.assertEqual(self.library["diode"].place("VD1", 20, 40, 90).pins,
                         {"A": (20, 28), "K": (20, 52)})
        self.assertEqual(self.library["c_pol"].place("C1", 20, 40, 270).pins["P"], (20, 52))
        self.assertEqual(self.library["cell"].place("G1").pins["P"], (12, 0))

    def test_invalid_placement(self):
        for key, angle in [("r", 45), ("r", -90), ("r", True), ("conn", 90), ("sn74lvc125ad", 180)]:
            with self.assertRaises(ValueError):
                self.library[key].place("A1", angle=angle)
        for instance, x in [("VT1", math.nan), ("VT1", math.inf), ('a" x="0', 0)]:
            with self.assertRaises(ValueError):
                self.library["npn"].place(instance, x)

    def test_invalid_geometry(self):
        for leads in [{}, {"A": (0, 0, 0, 0)}, {"A": (20, 0, 0, 0)},
                      {"A": (2, 0, 0, 0), "B": (2, 0, 1, 0)}, {"A": (math.nan, 0, 0, 0)}]:
            with self.assertRaises(ValueError):
                Symbol("bad", "Проба", "", leads, "")
        with self.assertRaises(ValueError):
            Symbol("bad", "Проба", "", {"A": (1, 2, 0, 2)}, "", (("A", "B"),))

    def test_inner_end_and_anchor_bounds(self):
        for size, line in [((32,32),(0,0,500,0)), ((32,16),(2,0,2,8)),
                           ((16,32),(0,0,-8,1)), ((0,32),(0,0,1,1)),
                           ((32,),(0,0,1,1)), ((math.inf,32),(0,0,1,1))]:
            with self.subTest(size=size, line=line), self.assertRaises(ValueError):
                Symbol("bad", "Проба", "", {"G":line}, "", size=size)
        for group in [("A", "A", "B"), "AB"]:
            with self.assertRaises(ValueError):
                Symbol("bad", "Проба", "", {"A":(0,0,1,1), "B":(0,2,1,2)}, "", joins=(group,))

    def test_malformed_pin_maps(self):
        for numbers in ("12", ["1","1"], ["1,2"], [1], [True], ["1 "], [[]]):
            with self.subTest(numbers=numbers), self.assertRaises(ValueError):
                Symbol("bad", "Проба", "", {"A":(-12,0,-3,0)}, "", pin_numbers={"A":numbers})
        for row in [("A",), ("A",1,2), ("A",True), "A1", 1]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                chip("bad", "Проба", "F", [row], [], "", "", "")

    def test_dimensions(self):
        for key in ["r", "pot", "trim", "shunt4", "fuse", "ptc", "ntc", "varistor", "photo_r"]:
            rect = ET.fromstring(self.library[key].svg()).find(".//" + SVG + "rect")
            self.assertEqual((rect.get("width"), rect.get("height")), ("10", "4"))
        self.assertIn("M-.75 -4 V4 M.75 -4 V4", self.library["c"].body)
        self.assertIn('width="12" height="6"', self.library["coil"].body)
        self.assertIn('r="5"', self.library["ammeter"].body)

    def test_connections(self):
        expected = {"cross": (("L", "R"), ("T", "B")), "tee": (("L", "R", "B"),),
                    "no": (), "nc": (("COM", "NC"),), "spdt": (("COM", "NC"),),
                    "diode": (), "opto_npn": (), "xfmr": (), "shunt4": (), "sir570dp": ()}
        for key, connections in expected.items():
            self.assertEqual(self.library[key].joins, connections, key)

    def test_connector(self):
        data = [("A1", 'SDA & SCL'), ("Б2", '<V>"')]
        a, b = [connector(data, side) for side in (True, False)]
        self.assertEqual(texts(a.svg()), ["Конт.", "Цепь", "A1", data[0][1], "Б2", data[1][1]])
        self.assertEqual(a.single_pins(), {"A1": "A1", "Б2": "Б2"})
        for key, (x, y) in a.place("XS1").pins.items():
            self.assertEqual(b.place("XP1").pins[key], (-x, y))
        for bad in [[], [("1", "A"), ("1", "B")], [(1, "A")], [("1", "bad\x00")], [("1,2", "GND")]]:
            with self.assertRaises(ValueError):
                connector(bad)

    def test_package_numbers(self):
        layouts = {"ucc27211d": "VDD HB HO HS HI LI VSS LO", "ry8310": "BS GND FB EN IN SW",
                   "sn74lvc125ad": "1OE 1A 1Y 2OE 2A 2Y GND 3Y 3A 3OE 4Y 4A 4OE VCC",
                   "sir570dp": "S S S G D D D D"}
        for key, sequence in layouts.items():
            part = self.library[key]
            self.assertTrue(part.source and part.package)
            expected = {}
            for number, role in enumerate(sequence.split(), 1):
                expected.setdefault(role, []).append(str(number))
            self.assertEqual(part.pin_numbers, expected)
            if key != "sir570dp":
                self.assertEqual(part.single_pins(), {k: v[0] for k, v in expected.items()})
        for key in ["sir570dp", "npn", "r", "opamp"]:
            with self.assertRaises(ValueError):
                self.library[key].single_pins()

    def test_inversion_and_marks(self):
        buffer = self.library["sn74lvc125ad"]
        self.assertEqual(texts(buffer.svg()).count("EN"), 4)
        self.assertEqual(buffer.body.count("<circle"), 4)
        self.assertEqual(buffer.body.count("h2 l-1 2 Z"), 4)
        self.assertIn("(HI)", texts(self.library["ucc27211d"].svg()))
        self.assertIn("(SW)", texts(self.library["ry8310"].svg()))

    def test_custom_chip(self):
        def sample(left, right, **options):
            return chip("demo", "Пример", "BUF", left, right, "test", "", "2.743-91", **options)
        block = sample([("GND1", "A101"), ("GND2", 2)], [("OUT", 3)],
                       marks={"GND1": "GND", "GND2": "GND"})
        self.assertEqual(texts(block.svg()).count("GND"), 2)
        self.assertEqual(block.single_pins(), {"GND1": "A101", "GND2": "2", "OUT": "3"})
        for a, b, options in [
            ([], [], {}), ([("I", 1)], [("I", 2)], {}), ([("I", 1)], [("Y", "1")], {}),
            ([("I", 1)], [], {"inverse": ["NO"]}), ([("I", 1)], [], {"tristate": ["I"]}),
            ([("I", 1)], [], {"cuts": [1]}), ([("I", 1)], [], {"nonlogical": ["I"], "inverse": ["I"]}),
        ]:
            with self.assertRaises(ValueError):
                sample(a, b, **options)

    # Variants with the same electrical interface can carry different meanings.
    def test_instrument_types(self):
        for key, unit in zip("microamp milliamp millivolt ohmmeter megohm frequency rec_a rec_v rec_mv".split(),
                             ("μA", "mA", "mV", "Ω", "MΩ", "Hz", "A", "V", "mV")):
            with self.subTest(key=key):
                item = self.library[key]
                self.assertEqual(texts(item.svg()), [unit])
                shape = "rect" if key.startswith("rec_") else "circle"
                self.assertIsNotNone(ET.fromstring(item.svg()).find(".//" + SVG + shape))
                with self.assertRaises(ValueError):
                    item.place("P1", angle=90)

    def test_tap_positions(self):
        for key, taps in {"r_center": [(0, 12)], "r_offset": [(-2.5, 12)],
                          "r_taps": [(-3, 12), (3, 12)], "r_opposite": [(-3, 12), (3, -12)]}.items():
            item = self.library[key]
            self.assertEqual(item.place("R1").pins,
                             dict(A=(-12, 0), B=(12, 0), **{f"T{i}": t for i, t in enumerate(taps, 1)}))
            self.assertFalse(item.joins)

    def test_tap_dimensions(self):
        for key in ("r_center", "r_offset", "r_taps", "r_opposite"):
            item = self.library[key]
            half = item.leads["B"][2]
            scale = 2 * half / 10
            x = item.leads["T1"][0]
            if "T2" in item.leads:
                gap = abs(item.leads["T2"][0] - x) / scale
                self.assertTrue(3 <= gap <= 6)
            else:
                self.assertGreaterEqual((half - abs(x)) / scale, 2)

    def test_power_marks(self):
        for suffix, watts, command, count in [
            ("050mw", "0,05", "l", 3), ("125mw", "0,125", "l", 2),
            ("250mw", "0,25", "l", 1), ("500mw", "0,5", "H", 1),
            ("1w", "1", "V", 1), ("2w", "2", "V", 2), ("5w", "5", "L", 2),
        ]:
            item = self.library["r_" + suffix]
            self.assertEqual(item.title, f"Резистор {watts} Вт")
            mark = ET.fromstring(item.svg()).find(f"./{SVG}g/{SVG}path[@stroke-width]")
            self.assertEqual(mark.get("d").count(command), count)
            self.assertEqual(item.place("R1").pins, self.library["r"].place("R1").pins)

    def test_atlas_coverage(self):
        pages = atlas(self.library)
        self.assertEqual(len(pages), 7)
        shown = []
        for page in pages:
            root = ET.fromstring(page)
            self.assertEqual(root.get("viewBox"), "0 0 420 297")
            for g in root.findall(f"./{SVG}g[@data-symbol]"):
                shown.append(g.get("data-symbol"))
                for x, y in json.loads(g.get("data-pins-mm")).values():
                    self.assertTrue(18 < x < 402 and 44 < y < 265)
        self.assertEqual(shown, list(self.library))

    def test_device_port_roles_and_direct_connections(self):
        for key, roles in {
            "handset":"T1 T2 M1 M2","tube_direct":"A F1 F2","tube_diode":"A K H1 H2",
            "tube_triode":"A K H1 H2 G","link_gain":"IN OUT","link_gain_alt":"IN OUT",
            "link_mod":"A B C","stator_star":"U V W","stator_delta":"U V W",
        }.items():
            with self.subTest(key=key):
                symbol=self.library[key]
                self.assertEqual(list(symbol.leads),roles.split())
                self.assertFalse(symbol.joins)
                self.assertFalse(symbol.pin_numbers)
        for key in ("stator_star","stator_delta"):
            for x,y,a,b in self.library[key].leads.values():
                self.assertAlmostEqual(math.hypot(a,b),6,places=5)
        self.assertNotEqual(self.library["stator_star"].body,self.library["stator_delta"].body)

    def test_forbidden_rotation_is_rejected(self):
        for key in ("tele_tx","tele_rx","furnace"):
            symbol=self.library[key]
            self.assertEqual(symbol.metadata()["angles_deg"],[0])
            for angle in (90,180,270):
                with self.assertRaisesRegex(ValueError,"поворот"):
                    symbol.place("A1",angle=angle)
        self.assertNotEqual(self.library["tele_tx"].body,self.library["tele_rx"].body)


def raster_gaps(library, px_per_mm=24):
    """Estimate white gaps between disconnected ink components. Excludes all text."""
    import pymupdf as fitz
    import numpy as np
    from scipy import ndimage
    from scipy.spatial import cKDTree

    step = max(max(s.size) for s in library.values()) + 10
    cols = math.ceil(math.sqrt(len(library)))
    centers = {key: (((i % cols)+.5)*step, ((i // cols)+.5)*step)
               for i, key in enumerate(library)}
    shapes = []
    for key, symbol in library.items():
        placement = symbol.place(key, *centers[key])
        shapes.append(re.sub(r"<text .*?</text>", "", placement.svg))
    width = step * cols
    sheet = document(width, width, "\n".join(shapes), "Измерение просветов")
    points_per_mm = 72/25.4
    zoom = px_per_mm/points_per_mm
    with tempfile.TemporaryDirectory() as work:
        source, pdf = Path(work)/"scan.svg", Path(work)/"scan.pdf"
        source.write_text(sheet, encoding="utf-8")
        subprocess.run(["inkscape", str(source), f"--export-filename={pdf}"], check=True)
        with fitz.open(str(pdf)) as doc:
            for key, (x, y) in centers.items():
                w, h = library[key].size
                clip = fitz.Rect(*[v*points_per_mm for v in (x-w/2, y-h/2, x+w/2, y+h/2)])
                image = doc[0].get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip,
                                          colorspace=fitz.csGRAY)
                ink = np.frombuffer(image.samples, np.uint8).reshape((image.height, image.width)) < 128
                groups, count = ndimage.label(ink, np.ones((3, 3)))
                if not count:
                    raise RuntimeError(f"Нет графики {key}")
                for group in range(1, count):
                    # Search one cluster against the remaining clusters only.
                    a, b = np.argwhere(groups == group), np.argwhere(groups > group)
                    distances, nearest = cKDTree(a).query(b)
                    j = distances.argmin()
                    gap = (distances[j] - 1) / px_per_mm
                    p = (a[nearest[j]][::-1] - np.array([image.width, image.height])/2) / px_per_mm
                    yield key, gap, p


def check_clearance():
    library = catalog()
    # Synthetic pair of 0.35 mm strokes on a 1 mm pitch should fail at 0.65 mm.
    library["gauge"] = Symbol("gauge", "Калибровка", "", {"A": (-4, 0, 4, 0), "B": (-4, 1, 4, 1)}, "")
    gauge, failures = None, []
    for key, gap, (x, y) in raster_gaps(library):
        if key == "gauge":
            gauge = gap
        elif gap < 1:
            failures.append(f"{key} около ({x:.2f}, {y:.2f}) мм, просвет ≈ {gap:.2f} мм")
    if gauge is None or abs(gauge-.65) > .1:
        raise RuntimeError("Не пройдена калибровка измерения просветов")
    if failures:
        raise SystemExit("\n".join(failures))
    print("Раздельные фрагменты УГО без текста проверены при 24 пикселях/мм.")


if __name__ == "__main__":
    if "--clearance" in sys.argv:
        sys.argv.remove("--clearance")
        check_clearance()
    unittest.main()
