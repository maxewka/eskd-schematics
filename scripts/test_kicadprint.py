import tempfile
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

from kicadprint import prepare


def conversion(body):
    with tempfile.TemporaryDirectory() as work:
        source = Path(work)/"input.svg"
        output = Path(work)/"output.svg"
        source.write_text(f'<svg xmlns="http://www.w3.org/2000/svg">{body}</svg>', encoding="utf-8")
        prepare(source, output)
        return ET.parse(output).getroot()


TEXT = '<text opacity="0" stroke-opacity="0" font-size="4" x="5" y="6">Затвор</text>'
STROKES = '<g class="stroked-text"><desc>Затвор</desc><path d="M1 1L2 2"/></g>'


class PlotTests(unittest.TestCase):
    def test_rotated(self):
        svg = conversion('<g transform="rotate(90)">'+TEXT+'</g>'+STROKES+'<path d="M4 5L8 9"/>')
        self.assertEqual(svg[0].get("transform"), "rotate(90)")
        self.assertEqual(svg[0][0].text, "Затвор")
        self.assertNotIn("opacity",svg[0][0].attrib)
        self.assertEqual([p.get("d") for p in svg.findall(".//{*}path")],["M4 5L8 9"])

    def test_mismatch(self):
        for body in (TEXT, STROKES, STROKES+TEXT, TEXT+STROKES.replace("Затвор","3атвор"),
                     TEXT.replace('opacity="0"', 'opacity="1"')+STROKES):
            with self.assertRaises(ValueError):
                conversion(body)

    def test_frame(self):
        body=(TEXT+STROKES).replace("Затвор","N° докум.")
        self.assertEqual(conversion(body)[0].text, "№ докум.")
