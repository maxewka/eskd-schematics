"""Drill-side reversals, rounded windows, stale sheets and physical print checks."""
from copy import deepcopy
import csv
from pathlib import Path
import tempfile
import unittest

import pymupdf as fitz

import panel_dxf
import panel_template as tpl
from shopdata import load, write_json

EX=Path(__file__).resolve().parents[1]/"examples"
SOURCE=EX/"installation"
CABLE=EX/"interconnect/cable"


class Contour(unittest.TestCase):
    def setUp(self):
        self.p=load(SOURCE/"panel.json")
        self.raw=panel_dxf.encode(self.p)

    def test_closed_quadrants_and_coordinates(self):
        got=panel_dxf.verify(self.raw,self.p)
        self.assertEqual(got["window_limits"],[32,30,118,78])
        self.assertEqual(got["radius"],2)
        self.assertEqual(got["holes"],[(23,22,2.5),(127,22,2.5),(23,86,2.5),(127,86,2.5)])
        self.assertAlmostEqual(got["area_cutouts_mm2"],4203.106187)
        self.assertNotIn(b"TEXT",self.raw)

    def test_dxf_arcs_units_closure_and_extra_objects(self):
        for a,b in [(b" 42\r\n0.414",b" 42\r\n-0.414"),(b" 42\r\n0.414",b" 42\r\n0.114"),
                    (b" 90\r\n8\r\n 70\r\n1",b" 90\r\n8\r\n 70\r\n0"),
                    (b" 40\r\n2.5",b" 40\r\n2.4"),(b"$INSUNITS\r\n 70\r\n4",b"$INSUNITS\r\n 70\r\n1"),
                    (b" 10\r\n23",b" 10\r\n127"),(b"WINDOW",b"0"),(b"EOF",b"EOF\r\n  0\r\nCIRCLE")]:
            with self.subTest(a=a,b=b):
                self.assertIn(a,self.raw)
                with self.assertRaises(ValueError):
                    panel_dxf.verify(self.raw.replace(a,b,1),self.p)

    def test_never_mirror_or_rescale(self):
        self.p["datum"]="сзади"
        with self.assertRaisesRegex(ValueError,"спереди"):
            panel_dxf.encode(self.p)
        import panel_paper
        self.p["size"][0][0]=200
        with self.assertRaisesRegex(ValueError,"формат"):
            panel_paper.draw(self.p,{},None)

    def test_optional_independent_reader(self):
        try:
            import ezdxf
        except ImportError:
            self.skipTest("Дополнительная сверка ezdxf")
        with tempfile.TemporaryDirectory() as root:
            file=Path(root)/"part.dxf"
            file.write_bytes(self.raw)
            doc=ezdxf.readfile(file)
            self.assertEqual(doc.units,4)
            self.assertEqual((len(doc.modelspace()),len(doc.modelspace().query("CIRCLE"))),(5,4))
            poly,=doc.modelspace().query("LWPOLYLINE")
            self.assertTrue(poly.closed)
            self.assertEqual(sorted(e.dxftype() for e in poly.virtual_entities()),["ARC"]*4+["LINE"]*4)
            check=doc.audit()
            self.assertFalse(check.fixes or check.errors)


class PrintCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root=Path(tmp.name)
        cls.base=cls.root/"issue"
        cls.v=tpl.build(SOURCE,cls.base,cable=CABLE,draft_osifont=True)
        cls.blank=load(cls.base/"print-check.json")
        cls.filled=dict(cls.blank,record="Тест на синтетических данных",basis="Контрольный пример",
                        limit_mm=.25,uncertainty_mm=.05,measured_mm=dict(X=99.8,Y=100.15,XY=141.42))

    def test_intervals_skew_and_missing_values(self):
        self.assertTrue(tpl.compare(self.filled,self.blank)["ok"])
        for axis,value in (("X",100.201),("Y",99.799),("XY",141.2)):
            row=deepcopy(self.filled)
            row["measured_mm"][axis]=value
            res=tpl.compare(row,self.blank)
            self.assertFalse(res["ok"])
            self.assertEqual([x["axis"] for x in res["checks"] if not x["ok"]],[axis])
        for k,bad in (("source_id",""),("pdf_sha256","x"),("record",""),("basis",""),("limit_mm",True),
                      ("measured_mm",dict(X=100,Y=100)),("uncertainty_mm",-1)):
            with self.subTest(k=k),self.assertRaises(ValueError):
                tpl.compare(dict(self.filled,**{k:bad}),self.blank)
        with self.assertRaises(ValueError):
            tpl.compare(self.blank,self.blank)

    def test_reopen_form_and_reject_failed_copy(self):
        self.assertIsNone(self.v["paper"])
        self.assertEqual(self.v["print"]["arc_checks"],244)
        with (self.base/"coordinates.csv").open(encoding="utf-8-sig") as src:
            rows=list(csv.reader(src))
        self.assertEqual(len(rows),21)
        self.assertEqual(rows[9][3:],["Отверстие 1","X","23","0,1","22,9","23,1"])
        for n in (100,96):
            rec=deepcopy(self.filled)
            rec["measured_mm"]["X"]=n
            path=self.root/f"{n}.json"
            write_json(path,rec)
            v=tpl.build(SOURCE,self.root/f"review-{n}",cable=CABLE,verify=self.base,reading=path,
                        draft_osifont=True)
            self.assertEqual(v["ok"],n==100)
            self.assertEqual(v["paper"]["ok"],n==100)
            self.assertNotIn("panel.dxf",v["sha256"])

    def test_direct_ink_audit(self):
        from panel_paper import draw,verify
        font,setting=tpl.print_settings(None,True)
        p=load(SOURCE/"panel.json")
        ref=draw(p,self.v,font)
        with fitz.open(self.base/"overlay.pdf") as doc:
            # Conceal only the right edge of a hole. All text is still there.
            a,b=ref[2]
            k=72/25.4
            doc[0].draw_rect(fitz.Rect(*[i*k for i in [a+25,b-23,a+26,b-21]]),
                             fill=(1,1,1),color=None,overlay=True)
            with self.assertRaises(ValueError):
                verify(doc.tobytes(),p,ref,font,setting)

    def test_wrong_form_and_overwrite_never_commit(self):
        with self.assertRaisesRegex(ValueError,"новый каталог"):
            tpl.build(SOURCE,self.base,cable=CABLE,draft_osifont=True)
        dest=self.root/"no-result"
        with self.assertRaises(ValueError):
            tpl.build(SOURCE,dest,cable=CABLE,draft_osifont=True,reading=self.base/"print-check.json")
        self.assertFalse(dest.exists())
