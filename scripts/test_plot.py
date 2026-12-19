"""Offline regression tests. Run python -B scripts/test_plot.py from the skill folder."""
import contextlib
import importlib.util
import io
import math
import random
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from plot import (Trace, axis_title, font_path, free_segments, graph_points, manual_scale,
                  minor_ticks, number, parser, plot, read_table, scale, tick_label, visible_runs)


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "plot.csv"


class PlotTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source.csv"
        self.traces = [Trace("t", "t", 1e6), Trace("V(a,b)", "u")]

    def read(self, text, encoding="utf-8-sig"):
        self.source.write_bytes(text.encode(encoding))
        return read_table(self.source, self.traces)

    def test_numeric(self):
        t = Trace("y", "y")
        self.assertAlmostEqual(number(" -0,15E+3 ", t), -150)
        for invalid in ("", "nan", "-inf", "1e987", "1e-500", "10k", "5 мВ", "1/2", "1.2,3", "=1+2"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                number(invalid, t)

    def test_formats(self):
        expected = [[0, 1000], [1.2, -2.5]]
        self.assertEqual(self.read("t;V(a,b)\n0;1,2\n1e-3;-2,5"), expected)
        self.assertEqual(self.read('t,"V(a,b)"\n0,1.2\n1e-3,-2.5'), expected)
        self.assertEqual(self.read("t\tV(a,b)\r\n0\t1.2\r\n1e-3\t-2.5\r\n", "utf-16"), expected)

    def test_invalid_tables(self):
        for invalid in ("", "t;t\n0;0\n1;1", "t;y\n0;1\n1;2", "t;V(a,b)\n",
                        "t;V(a,b)\n0;1", "t;V(a,b)\n0;1\n0;2", "t;V(a,b)\n1;2\n0;1",
                        "t;V(a,b)\n0;1\n1;", "t;V(a,b)\n0;1\n\n1;2",
                        "t;V(a,b)\n0;1\n1;2;3", "t;V(a,b)\n0;1\nStep Information: R=1\n1;2"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.read(invalid)

    def test_ac(self):
        self.source.write_text("f\tV(out)\n1\t(-2.2e-2dB,0.3°)\n2\t(-3,4dB,-45,3°)", encoding="cp1251")
        traces = [Trace("f", "f"), Trace("V(out)", "K", 1, "db"), Trace("V(out)", "φ", 1, "phase")]
        self.assertEqual(read_table(self.source, traces, "cp1251"), [[1, 2], [-.022, -3.4], [.3, -45.3]])
        self.source.write_text("f\tV(out)\n1\t(0dB,179°)\n2\t(0dB,-179°)", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "скачок фазы"):
            read_table(self.source, traces)
        with self.assertRaises(ValueError):
            number("(1.2,3)", traces[1])

    def test_angle_unit(self):
        self.assertEqual(axis_title("Фаза", True), ("Фаза", "°"))
        self.assertEqual(axis_title("Фаза, °", True), ("Фаза", "°"))
        self.assertEqual(axis_title("Коэффициент, дБ"), ("Коэффициент, дБ", ""))
        with self.assertRaises(ValueError):
            axis_title("Фаза, рад", True)

    def test_coincident_lines(self):
        self.assertEqual(list(free_segments(0, 10, [(2, 4), (5, 6), (0, 3), (6, 8)])), [(4, 5), (8, 10)])
        segments = list(visible_runs([0, 1, 2, 3], [0, 1, 2, 3], [[-1, 1, 2, 4]], False))
        self.assertEqual(segments, [[(0, 0), (1, 1)], [(2, 2), (3, 3)]])
        steps = list(visible_runs([0, 1, 2], [0, 0, 1], [[0, 0, 0]], True))
        self.assertEqual(steps, [[(2, 0), (2, 1)]])

    def test_scale_and_numbers(self):
        self.assertEqual(tick_label(-.25), "-0,25")
        self.assertEqual(tick_label(-0.0), "0")
        self.assertEqual(tick_label(10000), "10 000")
        self.assertEqual(tick_label(1e-6), "1·10⁻⁶")
        for a, b in ((0, 1), (-2, -1), (-1, 1)):
            with self.assertRaises(ValueError):
                scale(a, b, True)
        log = scale(10, 1000, True)
        self.assertAlmostEqual(log.position(100), .5)
        self.assertTrue(all(len(tick_label(v)) < 12 for v in scale(1e-6, 1e-5, True).major))

    def test_manual_scale(self):
        self.assertEqual(number("0.1", Trace("x", "x", 3)), .3)
        axis = manual_scale([-.2, .4, .1], -.2, .4, False)
        self.assertEqual(axis.major, [-.2, -.1, 0, .1, .2, .3, .4])
        for bad in ([0, .4, .1], [-.2, .1, .1], [-.2, .4, .11], [-1, 1, 0], [1, -1, 1]):
            with self.assertRaises(ValueError):
                manual_scale(bad, -.2, .4, False)
        with self.assertRaises(ValueError):
            manual_scale([1, 10, 1], 2, 9, True)

    def test_log_grid_spacing(self):
        axis = scale(1e-3, 1e3, True)
        for span in (50, 100, 150):
            minor = minor_ticks(axis, span)
            positions = [axis.position(t) * span for t in sorted(axis.major + minor)]
            self.assertTrue(all(b - a >= 1 for a, b in zip(positions, positions[1:])))

    def test_scale_roundtrip(self):
        random_source = random.Random(37)
        for _ in range(500):
            lo = 10 ** random_source.uniform(-18, 18)
            hi = lo * random_source.uniform(1, 10000)
            for a, b, log in [(lo, hi, True), (lo, hi, False), (-hi, -lo, False), (-lo, hi, False),
                              (lo, lo, True), (lo, lo, False), (0, 0, False)]:
                axis = scale(a, b, log, pad=True)
                self.assertLessEqual(axis.major[0], a)
                self.assertGreaterEqual(axis.major[-1], b)
                self.assertLessEqual(0, axis.position(a))
                self.assertLessEqual(axis.position(b), 1)
                ticks = sorted(axis.major + axis.minor)
                self.assertTrue(all(x < y for x, y in zip(ticks, ticks[1:])))

    def test_step_preserves_instants(self):
        self.assertEqual(list(graph_points([0, .1, 4], [1, 0, 1], True)),
                         [(0, 1), (.1, 1), (.1, 0), (4, 0), (4, 1)])
        self.assertEqual(list(graph_points([0, .1, 4], [1, 0, 1], False)), [(0, 1), (.1, 0), (4, 1)])

    def test_rc_example(self):
        traces = [Trace(x, x) for x in ("f_Hz", "C100_dB", "C220_dB")]
        xs, *series = read_table(EXAMPLE, traces)
        self.assertEqual((len(xs), xs[0], xs[-1]), (161, 10, 100000))
        for c, ys in zip((100e-9, 220e-9), series):
            for f, y in zip(xs, ys):
                self.assertAlmostEqual(y, -10 * math.log10(1 + (2 * math.pi * f * 1000 * c) ** 2), places=6)

    def build(self, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            plot(parser().parse_args([str(EXAMPLE), str(self.root / "test"), "--x", "f_Hz",
                                      "--xlabel", "Частота, Гц", "--y", "C100_dB", "R < C & C",
                                      "--ylabel", "Коэффициент передачи, дБ", *args]))

    def test_invalid_options(self):
        for args in (["--a4", "--width", "300"], ["--height", "nan"], ["--log-y"],
                     ["--xfactor", "-1"], ["--y2label", "y"], ["--y2factor", "10"],
                     ["--y", "C100_dB", "C"], ["--y", "C220_dB", "R < C & C"], ["--stroke", "0"]):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.build(*args)
        self.assertEqual(list(self.root.iterdir()), [])

    def check_backend(self):
        if not importlib.util.find_spec("reportlab"):
            self.skipTest("ReportLab не установлен")
        try:
            font_path(None)
        except ValueError:
            self.skipTest("нет подходящего шрифта")

    def test_phase_and_duplicate_legend(self):
        self.check_backend()
        pair = "(-2dB,-45°)"
        self.source.write_text(f"f;u;v\n1;{pair};{pair}\n2;{pair};{pair}", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            plot(parser().parse_args([str(self.source), str(self.root / "phase"), "--x", "f",
                                     "--xlabel", "Частота, Гц", "--y", "u", "A", "--y", "v", "B",
                                     "--ylabel", "φ, °", "--component", "phase"]))
        tree = ET.parse(self.root / "phase.svg")
        labels = tree.findall(".//{*}text")
        self.assertEqual(sum(e.text == "A, B" for e in labels), 1)
        self.assertTrue(any(e.text.endswith("°") for e in labels))
        phi = next(e for e in labels if e.text == "φ")
        self.assertNotIn("rotate", phi.get("transform"))
        self.assertEqual(len([g for g in tree.findall(".//{*}g") if g.get("id").startswith("curve-")]), 1)

    def test_synchronised_panels(self):
        self.check_backend()
        self.build("--log-x", "--a4", "--y2", "C220_dB", "C = 220 нФ", "--y2label", "K, дБ",
                   "--kind2", "steps", "--caption", "АЧХ")
        pdf = self.root / "test.pdf"
        svg = self.root / "test.svg"
        svg_tree = ET.parse(svg)
        self.assertEqual(svg_tree.getroot().get("width"), "210mm")
        texts = [e.text for e in svg_tree.findall(".//{*}text")]
        self.assertIn("R < C & C", texts)
        self.assertIn("АЧХ", texts)
        paths = [e.get("d") for e in svg_tree.findall(".//{*}path")]
        real = [path for path in paths if path.count("L") > 10]
        self.assertEqual([p.count("L") for p in real], [160, 320])
        self.assertEqual(real[0].split()[0], real[1].split()[0])
        self.assertTrue(pdf.read_bytes().startswith(b"%PDF-"))
        with self.assertRaises(ValueError):
            self.build("--log-x")
        if importlib.util.find_spec("fitz"):
            import fitz
            with fitz.open(pdf) as doc:
                page = doc[0]
                self.assertEqual(len(doc), 1)
                self.assertAlmostEqual(page.rect.width * 25.4 / 72, 210, places=2)
                self.assertAlmostEqual(page.rect.height * 25.4 / 72, 297, places=2)
                self.assertTrue(all(page.rect.contains(fitz.Rect(w[:4])) for w in page.get_text("words")))
                self.assertFalse(page.get_images())
                self.assertTrue(all(f[1] != "n/a" for f in page.get_fonts()))

    def test_single_zero_at_common_origin(self):
        self.check_backend()
        self.build("--x-ticks", "0", "100000", "20000",
                   "--y-ticks", "-50", "0", "5")
        svg = ET.parse(self.root / "test.svg")
        # For this strictly negative gain, upper left is not the common origin.
        self.assertEqual([e.text for e in svg.findall(".//{*}text")].count("0"), 2)
        with contextlib.redirect_stdout(io.StringIO()):
            plot(parser().parse_args([str(EXAMPLE), str(self.root / "positive"), "--x", "f_Hz",
                                      "--xlabel", "Частота, Гц", "--y", "f_Hz", "Частота",
                                      "--ylabel", "Частота, Гц", "--x-ticks", "0", "100000", "20000",
                                      "--y-ticks", "0", "100000", "20000"]))
        svg = ET.parse(self.root / "positive.svg")
        self.assertEqual([e.text for e in svg.findall(".//{*}text")].count("0"), 1)

    def test_points_and_overflow(self):
        self.check_backend()
        with self.assertRaises(ValueError):
            self.build("--caption", "Проверка " * 60)
        self.assertEqual(list(self.root.iterdir()), [])
        self.build("--kind", "points", "--log-x")
        svg = ET.parse(self.root / "test.svg")
        self.assertEqual(len(svg.findall(".//{*}circle")), 162)  # 161 samples + legend


if __name__ == "__main__":
    unittest.main()
