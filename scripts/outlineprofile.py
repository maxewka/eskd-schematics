"""Independent shape measurements, not fonts or samples from user drawings.

Regenerate the small reference table from local, explicitly supplied TrueType
files. No CAD project, PDF under test, OS font resolution or download is used.
One descriptor = 8 x 10 estimates of fractional coverage in a tight ink box.
Position, aspect, scale and actual print visibility are checked separately.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import string

import pymupdf as fitz


ASSET = Path(__file__).resolve().parents[1] / 'assets' / 'outline-metrics.json'
# OpenGOST 0.7 by N. Volchenkov / L. Melikyan, and Metrolog v0.7.6.
# See references/multisheet.md for the source releases and faces.
FACES = {
    'OpenGOST type A': 'f77d96f832b7c902d42fc391fddf15b622c1eadeb263dd31b926888d72e0773a',
    'OpenGOST type B': '8307a636e921a3be10d36034581caafd8cf36cb85909b8add21d22f71fcde1f8',
    'GOST 2.304-81': 'e83689021a988a15736a70799aa166345499de548664079c58435d54d7cd973e',
}


def density(commands, even_odd=False):
    """Integrate ink in a fixed grid. Only numeric path data made locally."""
    rule = 'evenodd' if even_odd else 'nonzero'
    svg = (f'<svg width="80" height="100" xmlns="http://www.w3.org/2000/svg">'
           f'<path fill="black" fill-rule="{rule}" d="{commands}"/></svg>')
    with fitz.open('svg', svg.encode('ascii')) as doc:
        pix = doc[0].get_pixmap(colorspace=fitz.csGRAY)
        if (pix.width, pix.height) != (80, 100):
            raise ValueError('Неверный размер контрольной сетки')
        pixels = pix.samples_mv
        cells = []
        for y in range(0, 100, 10):
            for x in range(0, 80, 10):
                white = sum(sum(pixels[j:j+10]) for j in range(80*y+x, 80*(y+10)+x, 80))
                cells.append(format(round(15 - white / 1700), 'x'))
        return ''.join(cells)


def measure(path):
    from fontTools.pens.boundsPen import BoundsPen
    from fontTools.pens.svgPathPen import SVGPathPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.ttLib import TTFont

    digest = sha256(path.read_bytes()).hexdigest()
    faces = [key for key, value in FACES.items() if value == digest]
    if not faces:
        raise ValueError(f'Неизвестный контрольный шрифт {path}')
    with TTFont(path) as font:
        letters = font.getBestCmap()
        index = font.getGlyphSet()
        units = font['head'].unitsPerEm
        metrics = {}
        for char in string.printable[:95] + ''.join(chr(i) for i in range(1040, 1104)) + 'Ёё№':
            name = letters.get(ord(char))
            if not name:
                continue
            glyph = index[name]
            bounds = BoundsPen(index)
            glyph.draw(bounds)
            if char == ' ':
                metrics[char] = [glyph.width]
            elif bounds.bounds:
                x, y, w, h = bounds.bounds
                pen = SVGPathPen(index)
                sx, sy = 80 / (w-x), 100 / (h-y)
                glyph.draw(TransformPen(pen, (sx, 0, 0, -sy, -sx*x, sy*h)))
                metrics[char] = [glyph.width, x, -h, w, -y, density(pen.getCommands())]
        return faces[0], {'em': units, 'chars': metrics}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fonts', nargs=3, type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    profiles = dict(measure(path) for path in args.fonts)
    if profiles.keys() != FACES.keys():
        parser.error('Нужны три разных шрифта')
    # One row per glyph for small, inspectable diffs.
    lines = []
    for name in sorted(profiles):
        data = profiles[name]
        rows = [json.dumps(ch, ensure_ascii=False) + ':' + json.dumps(row, separators=(',', ':'))
                for ch, row in sorted(data['chars'].items())]
        lines.append('"' + name + '":{"em":' + str(data['em']) + ',"chars":{\n' + ',\n'.join(rows) + '}}')
    args.output.write_text('{\n' + ',\n'.join(lines) + '\n}\n', encoding='utf-8')


if __name__ == '__main__':
    main()
