"""Read back single-line KiCad filled glyphs. No OCR or search-text trust.

A CAD location determines a small search window. Every glyph must have the
right metrics AND shape, and the final pixels must agree with the resulting
word. No number, PDF destination or nearby dark pixel selects a net.
"""
from functools import lru_cache
import json

import pymupdf as fitz

from outlineprofile import ASSET, density
from visualaudit import Label, MM, _union, printed_outlines


@lru_cache(maxsize=1)
def _profiles():
    return json.loads(ASSET.read_text(encoding='utf-8'))


def _shape(path, reference):
    """Compare area distributions, independent of path order and winding."""
    r = path['rect']
    def coords(p):
        return f'{(p.x-r.x0)*80/r.width:.3f} {(p.y-r.y0)*100/r.height:.3f}'

    prev, commands = None, []
    if not 3 <= len(path['items']) <= 1600:
        return False
    for item in path['items']:
        if item[0] != 'l':
            return False
        _, a, b = item
        if prev != a:
            commands.append('M' + coords(a))
        commands.append('L' + coords(b))
        prev = b
    observed = density(' '.join(commands), path.get('even_odd', False))
    sample = [(int(x, 16), int(y, 16)) for x, y in zip(reference, observed)]
    # At most 4 % normalized area distance. This is a conservative
    # recognition threshold for these faces, not a drafting dimension.
    return sum(abs(x-y) for x, y in sample) <= .04 * sum(x+y for x, y in sample)


def _template(mark):
    profile = _profiles().get(mark.face)
    if not profile or mark.angle not in (0, 180) or mark.unsupported:
        return None
    data = profile['chars']
    if (not 0 < len(mark.text) <= 160 or any(c not in data for c in mark.text)
            or not .55 <= mark.height <= 25 or not .55 <= mark.width <= 25):
        return None
    # KiCad outline fonts use 1.4 em per nominal text height. These
    # estimates locate the row only. Actual glyph boundaries drive clicks.
    dx = 1.4 * mark.width / (MM * profile['em'])
    dy = 1.4 * mark.height / (MM * profile['em'])
    width = sum(data[c][0] for c in mark.text) * dx
    h = mark.height / MM
    x = mark.x/MM - {'left': 0, 'center': .5, 'right': 1}[mark.align] * width
    y = mark.y/MM + {'bottom': -.332*h-.254*mark.scale/MM,
                     'center': .152*h, 'top': .636*h+.254*mark.scale/MM}[mark.vertical]
    if mark.kind in ('global_label', 'hierarchical_label'):
        x += (.375 if mark.align == 'left' else -.375) * h
        y += .335*h
    glyphs = []
    for c in mark.text:
        step, *shape = data[c]
        if shape:
            l, t, r, b, signature = shape
            glyphs.append((c, fitz.Rect(x+l*dx, y+t*dy, x+r*dx, y+b*dy), signature))
        x += step * dx
    return glyphs


def search_issue(row, trace):
    """Read hints by origins on a common baseline, never by Helvetica widths."""
    box = _union(row.glyphs)
    # A thin punctuation mark may have a large side bearing. Hidden runs
    # for neighbouring words can overlap in KiCad's replacement font.
    h = box.height
    fragments = []
    for span in trace:
        if span['type'] != 3 or not span['chars'] or span['dir'][0] < .999:
            continue
        x, y = span['chars'][0][2]
        if not (box.x0-.42*h <= x <= box.x1 and box.y0+.45*h <= y <= box.y1+.5*h):
            continue
        text = ''.join(chr(t[0]) if 0 <= t[0] <= 0x10ffff else '�' for t in span['chars'])
        fragments.append((x, y, text))
    if not fragments:
        return None
    fragments.sort()
    if any(abs(y-fragments[0][1]) > .12*h for _, y, _ in fragments):
        return dict(reason='search_mismatch', search='ambiguous')
    hint = ''.join(''.join(f[2].split()) for f in fragments)
    if hint != ''.join(row.text.split()):
        reason = 'search_encoding' if '�' in hint else 'search_mismatch'
        return dict(reason=reason, search=hint[:200])
    return None


class Reader:
    """One bounded page display list per call, even on sheets with many marks."""
    def __init__(self, page):
        self.area = page.rect
        self.display = page.get_displaylist(annots=True)
        self.trace = page.get_texttrace()
        self.fills = [p for p in page.get_drawings()
                      if p['type'] == 'f' and (p.get('fill_opacity') or 0) > .95
                      and not p['rect'].is_empty]

    def read(self, mark):
        """Return a proven Label plus an optional discrepancy, or a reason."""
        template = _template(mark)
        if not template:
            return None, dict(reason='unsupported_outline_style')
        h, w = mark.height / MM, mark.width / MM
        frame = _union([box for _, box, _ in template])
        region = frame + (-.6*w, -.45*h, .6*w, .45*h)
        if not self.area.intersects(region):
            return None, dict(reason='cropped')
        nearby = [p for p in self.fills if p['rect'].intersects(region)]
        paths = []
        correction = None
        for k, (char, expected, signature) in enumerate(template):
            issue = dict(glyph=char, glyph_index=k+1)
            candidates = []
            for p in nearby:
                r = p['rect']
                if abs(r.width-expected.width) > .021*w or abs(r.height-expected.height) > .021*h:
                    continue
                x, y = r.x0-expected.x0, r.y0-expected.y0
                if correction is None:
                    if abs(x) > (.28 if mark.align == 'left' else .55)*w or abs(y) > .36*h:
                        continue
                elif abs(x-correction[0]) > .13*w or abs(y-correction[1]) > .04*h:
                    continue
                if _shape(p, signature):
                    candidates.append(p)
            if len(candidates) != 1:
                return None, dict(reason='glyph_ambiguous' if candidates else 'glyph_unconfirmed', **issue)
            p = candidates[0]
            box = p['rect']
            if paths and box.x0 <= paths[-1]['rect'].x0:
                return None, dict(reason='glyph_order', **issue)
            # Pair kerning can accumulate over an entire italic name.
            correction = box.x0-expected.x0, (box.y0-expected.y0 if correction is None else correction[1])
            paths.append(p)
        failure = printed_outlines(self.display, self.area, paths, h)
        if failure:
            if 'glyph_index' in failure:
                failure['glyph'] = template[failure['glyph_index']-1][0]
            return None, failure
        boxes = [p['rect'] for p in paths]
        row = Label(mark.text, boxes, _union(boxes), paths[0]['seqno'], -1)
        return row, search_issue(row, self.trace)
