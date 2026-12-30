"""Quantity and unit must be legible on the printed form, including draft lettering."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pymupdf as fitz
from reportlab.lib.units import mm

from drawing_print import print_settings
from fontpaths import osifont_paths
from pe3pdf import Lettering
from shopdata import load
from specmodel import validate
from specprint import X, dimensions, quantity_spacing, render, verify

ROOT=Path(__file__).resolve().parents[1]/"examples"
SAMPLES=("interconnect/cable","interconnect/loom","electromount/shop")


def ink_columns(page,y):
    # Clip between horizontal rules. Occupied columns include both vertical
    # rules, the numeral and the unit. This measures actual rendered pixels.
    scale=600/72
    clip=fitz.Rect(172,y-3,184,y+3)*mm
    pix=page.get_pixmap(clip=clip,matrix=fitz.Matrix(scale,scale),colorspace=fitz.csGRAY,alpha=False)
    span=pix.samples
    points=[]
    for col in range(pix.width):
        if min(span[col::pix.width])<128:
            points.append((pix.x+col+.5)/(mm*scale))
    return points


class PrintedQuantity(unittest.TestCase):
    def test_standard_references_keep_default_typesetting(self):
        face,settings=print_settings()
        if settings["print_font"]["postscript"]!="GOST2.304-81TypeA":
            self.skipTest("Контрольный образец относится к штатному шрифту ГОСТ")
        self.assertEqual(X,(20,26,32,40,110,173,183,205))
        for source in SAMPLES:
            data=load(ROOT/source/"spec.json")
            entries=validate(data)
            with self.subTest(source=source):
                expected=render(data,entries,face)[0]
                with patch("specprint.quantity_spacing",return_value=0):
                    unadjusted=render(data,entries,face)[0]
                self.assertEqual(expected,unadjusted)

    @unittest.skipUnless(any(p.is_file() for p in osifont_paths()),"Для проверки черновика нужна OSIFont")
    def test_draft_amounts_do_not_touch_rules_or_units(self):
        with self.assertWarns(UserWarning):
            face,settings=print_settings(draft_osifont=True)
        font=Lettering(face)
        self.assertEqual(quantity_spacing(font,"42"),0)
        self.assertLess(quantity_spacing(font,"630 мм"),0)
        with self.assertRaisesRegex(ValueError,"Количеству"):
            quantity_spacing(font,"1092 мм")
        covered=set()
        for source in SAMPLES:
            data=load(ROOT/source/"spec.json")
            entries=validate(data)
            with self.subTest(source=source),tempfile.TemporaryDirectory() as tmp:
                raw,expected=render(data,entries,face)
                path=Path(tmp)/"SP.pdf"
                path.write_bytes(raw)
                self.assertEqual(len(verify(path,data,entries,face,settings)),len(expected))
                with fitz.open(path) as doc:
                    for page,page_rows in zip(doc,expected):
                        step=dimensions(page.number+1)[2]
                        for index,(row,_) in enumerate(page_rows):
                            if not row[5].endswith(" мм"):
                                continue
                            covered.add(row[5])
                            y=20+step*(index+.5)
                            self.assertIn(row[5],page.get_textbox(fitz.Rect(172,y-3,184,y+3)*mm))
                            points=ink_columns(page,y)
                            self.assertAlmostEqual(points[0],172.7,delta=.06)
                            self.assertAlmostEqual(points[-1],183.3,delta=.06)
                            field=[x for x in points if 173.36<x<182.64]
                            self.assertTrue(field)
                            self.assertGreater(field[0],173.42)
                            self.assertLess(field[-1],182.58)
                            # At least 0.70 mm of visible separation before the unit.
                            self.assertGreater(max(b-a for a,b in zip(field,field[1:])),.70)
        self.assertEqual(covered,{"630 мм","546 мм","506 мм","360 мм","560 мм"})


if __name__=="__main__":
    unittest.main()
