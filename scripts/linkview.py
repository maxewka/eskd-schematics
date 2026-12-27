"""Inspect explicit local PDF destinations without following actions or opening other files."""
from dataclasses import dataclass
import math
import re
from typing import Optional

import pymupdf as fitz


@dataclass(frozen=True)
class View:
    mode: str
    # Page coordinates in PyMuPDF points, top-left origin. An XYZ origin
    # with a zoom does NOT specify the width or height of the user's viewport.
    box: tuple = ()
    zoom: Optional[float] = None

    def covers(self, anchors):
        """Return evidence about the requested view, never a viewer simulation."""
        if self.mode == "invalid":
            return "invalid"
        if self.mode == "page":
            return "page"
        if not anchors:
            return "no_anchor"
        if self.mode == "window":
            frame = fitz.Rect(self.box)
            if any(frame.contains(r) for r in anchors):
                return "matched"
            return "partial" if any(frame.intersects(r) for r in anchors) else "miss"
        if self.mode == "origin":
            x, y = self.box
            if all(r.x1 < x or r.y1 < y for r in anchors):
                return "origin_past_label"
        return "uncertain"


def _spec(doc, link):
    """Only direct internal destinations with an explicit page object."""
    ref = link.get("xref", 0)
    if ref <= 0 or doc.xref_get_key(ref, "AA")[0] != "null":
        return None
    direct = doc.xref_get_key(ref, "Dest")
    if doc.xref_get_key(ref, "A")[0] != "null":
        if direct[0] != "null" or doc.xref_get_key(ref, "A/S") != ("name", "/GoTo"):
            return None
        if doc.xref_get_key(ref, "A/Next")[0] != "null":
            return None
        direct = doc.xref_get_key(ref, "A/D")
    if direct[0] != "array":
        return None
    m = re.fullmatch(r"\[\s*(\d+)\s+\d+\s+R\s*/([A-Za-z]+)(.*?)\]", direct[1], re.S)
    if not m:
        return None
    return int(m[1]), m[2], m[3].split()


def checked_view(doc, action):
    """Zero-based destination and raw semantics survive a re-export."""
    i = action.get("page")
    if isinstance(i, str) and re.fullmatch(r"[1-9][0-9]*", i):
        i = int(i) - 1
    if type(i) is not int or i < 0 or i >= len(doc):
        raise ValueError("Не определена внутренняя страница")
    view = destination(doc, action, i + 1)
    if view is None or view.mode in ("invalid", "unsupported"):
        raise ValueError("Нужен проверяемый внутренний переход")
    _, mode, raw = _spec(doc, action)
    return i, mode, tuple(None if t == "null" else float(t) for t in raw)


def destination(doc, link, expected):
    """Confirm an explicit target independently of get_links()'s page numbering.

    Depending on the PyMuPDF version, /FitR can look like a named link
    whose page is a one-based string. Check the actual reference and action.
    Named destinations and external actions are intentionally outside scope.
    """
    if not 1 <= expected <= len(doc):
        return None
    spec = _spec(doc, link)
    if not spec or spec[0] != doc.page_xref(expected - 1):
        return None
    page = doc[expected - 1]
    _, mode, raw = spec
    try:
        args = [float(t) if t != "null" else None for t in raw]
    except ValueError:
        return View("invalid")
    if any(v is not None and not math.isfinite(v) for v in args):
        return View("invalid")
    if page.rotation:
        return View("unsupported")
    mat = page.transformation_matrix
    if mode == "FitR" and len(args) == 4 and None not in args:
        box = fitz.Rect(args)
        if box.is_empty or box.is_infinite:
            return View("invalid")
        # A tiny allowance for rounding of MediaBox / CropBox in PDF points.
        frame = box * mat
        if frame.is_empty or not (page.rect + (-.01, -.01, .01, .01)).contains(frame):
            return View("invalid")
        if (frame + (-.01, -.01, .01, .01)).contains(page.rect):
            return View("page")
        return View("window", tuple(frame))
    if mode == "XYZ" and len(args) == 3:
        x, y, zoom = args
        if zoom is not None and zoom < 0:
            return View("invalid")
        if x is None or y is None:
            return View("unspecified")
        pt = fitz.Point(x, y) * mat
        if not zoom and abs(pt.x) < .01 and abs(pt.y) < .01:
            return View("page")
        return View("origin", tuple(pt), zoom)
    if mode in ("Fit", "FitB") and not args:
        return View("page")
    if mode in ("FitH", "FitBH", "FitV", "FitBV") and len(args) == 1:
        return View("unspecified")
    return View("invalid")
