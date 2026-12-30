"""By design, an untouched drawing does not prove a panel has passed inspection."""
import csv
from itertools import product
from math import hypot, pi
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import pymupdf as fitz

from cable_checks import set_id
from drawing_print import print_settings
from electromount_inputs import FILES
from electromount_path import cover, length_window, offset_range, trace
from electromount_print import PanelSheet
from electromount_shop import analyse, build, inputs
from shopdata import load, tolerance, write_json
from shopproof import Lettering, MM

SOURCE = Path(__file__).resolve().parents[1]/"examples/electromount/shop"


class PanelCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src, self.out = self.root/"sources", self.root/"test"
        shutil.copytree(SOURCE,self.src)

    def update(self, name, change):
        path = self.src/(name+".json")
        d = load(path)
        change(d)
        path.unlink()
        write_json(path,d)

    def test_examples(self):
        r,p,_,paths = analyse(*inputs(SOURCE))
        self.assertEqual(len(r["capacity"]),250)
        self.assertEqual(r["issues"],[])
        self.assertEqual([w["mark"] for w in r["wires"]],["11","12","13","14"])
        self.assertEqual(r["spares"],["XT1:3","XT2:3"])
        self.assertEqual(len(p.entries),8)
        self.assertEqual(len(p.pins),10)
        for w in r["wires"]:
            points = paths[w["mark"]]
            self.assertEqual(points[0],p.pins[w["a"]])
            self.assertEqual(points[-1],p.pins[w["b"]])
            self.assertAlmostEqual(w["rise"],27.3672587713)
            # Polyline chords are only the depiction. Path length uses true arcs.
            chords = sum(hypot(a-c,b-d) for (a,b),(c,d) in zip(points,points[1:]))
            self.assertTrue(0<w["outside"]-chords<.02)
        self.assertEqual(sum(r["planned"].values()),127)
        self.assertIsNone(r["records"])

    def test_fingerprints_and_baseline(self):
        d = inputs(self.src)
        current = analyse(*d)[0]["identity"]
        self.update("e4",lambda d:None)
        self.assertEqual(analyse(*inputs(self.src))[0]["identity"],current)
        self.update("mechanical",lambda d:d["plate"].update(boss_dev=.32))
        self.update("control",lambda c:c["approved"].update(
            {"mechanical.json":set_id(load(self.src/"mechanical.json"))}))
        local = analyse(*inputs(self.src))[0]
        self.assertNotEqual(local["identity"],current)
        self.assertTrue(local["ok"])
        result = build(self.src,self.out,baseline=SOURCE/"control.json")
        self.assertEqual([(i["code"],i["at"]) for i in result["issues"]],[("CONTROL","mechanical.json")])
        self.assertEqual(set(result["sha256"]),{"REVIEW.md","margins.csv"})

    def test_revision_and_execution(self):
        self.update("mechanical",lambda d:d.update(revision="4"))
        r = build(self.src,self.out,check_only=True)
        self.assertEqual({i["code"] for i in r["issues"]},{"CONTROL","VERSION"})
        self.update("mechanical",lambda d:d.update(designation="ПРИМЕР.030-02СБ"))
        with self.assertRaisesRegex(ValueError,"исполнение"):
            analyse(*inputs(self.src))

    def test_mismatch_and_spares(self):
        edits = [
            ("job",lambda d:d.update(option="Б")),
            ("mechanical",lambda d:d.update(view="со стороны оператора")),
            ("mechanical",lambda d:d["blocks"][1].update(pins=[1,2,3,4,5])),
            ("mechanical",lambda d:d["blocks"][1].update(rotation=90)),
            ("mechanical",lambda d:d["guide"]["slots"][0].update(id="Б")),
            ("e3",lambda d:d["connectors"]["XT1"]["nets"].update({"1":"204","5":"201"})),
            ("e4",lambda d:d["connections"][0].update(b="XT2:3")),
            ("e4",lambda d:d["connections"][0].update(mark="13")),
            ("job",lambda d:d["wires"][1].update(pos=True)),
            ("job",lambda d:d["wires"][1].update(b="XT2:2")),
            ("job",lambda d:d["wires"][1].update(pos=3)),
            ("job",lambda d:d["wires"][1].update(slot="А")),
            ("spec",lambda d:d["sections"][-1]["items"][0].update(note="См. лист 2")),
            ("spec",lambda d:d["sections"][-1]["items"][0].update(unit="м")),
            ("spec",lambda d:d["sections"][-1]["items"][0].update(count=629)),
            ("spec",lambda d:d["sections"][0]["items"].pop()),
            ("spec",lambda d:d["sections"][2]["items"][0].update(refs=["XT1","XT3"])),
            ("catalog",lambda d:d["terminal"].update(method="обжим"))
        ]
        for key,edit in edits:
            with self.subTest(source=key,case=edit):
                files,stamp,data,control = inputs(SOURCE)
                edit(data[key+".json"])
                with self.assertRaises(ValueError):
                    analyse(files,stamp,data,control)

    def test_publication_is_atomic(self):
        def modify(*args,**kwargs):
            self.update("job",lambda d:d.update(revision="7"))
        with patch("electromount_shop.print_documents",side_effect=modify),self.assertRaisesRegex(ValueError,"изменились"):
            build(self.src,self.out)
        self.assertFalse(self.out.exists())
        self.out.mkdir()
        with self.assertRaisesRegex(ValueError,"новый каталог"):
            build(SOURCE,self.out,check_only=True)
        for k in ("verify","font_path","print_svg"):
            with self.assertRaises(ValueError):
                build(SOURCE,self.out,check_only=True,**{k:True})

    def test_duplicate_json_and_different_document_types(self):
        f = self.src/FILES[0]
        f.write_text('{"option":"В","option":"Б"}')
        with self.assertRaisesRegex(ValueError,"Повтор"):
            build(self.src,self.out)
        self.assertFalse(self.out.exists())

    def test_print_and_visible_ink(self):
        r = build(self.src,self.out,print_svg=True)
        printed = r["printing"]
        self.assertEqual(printed["me"]["wire_segments"],340)
        self.assertEqual(printed["spec"][0]["positions"],[1,2,3,4])
        self.assertTrue({"SP.pdf","SP.csv","ME.pdf","ME.svg","ME-print.svg"}<=r["sha256"].keys())
        self.assertTrue(build(SOURCE,self.root/"verified",verify=self.out)["ok"])
        with (self.out/"connections.csv").open(encoding="utf-8-sig") as src:
            rows = list(csv.reader(src))[1:]
        self.assertEqual(rows[1],["12","3","XT1:5","XT2:1","","Пазы Г"])
        self.assertFalse(any(row[4] for row in rows))
        _,p,_,paths = analyse(*inputs(SOURCE))
        sheet = PanelSheet(p,r["wires"],paths,Lettering(print_settings()[0]))
        for rect in ((175,38,195,43),(91,62,107,67),(283,252,366,273),(119,253,161,261)):
            with self.subTest(rect=rect),fitz.open(self.out/"ME.pdf") as doc:
                page = doc[0]
                page.draw_rect(fitz.Rect(rect)*(1/MM),color=None,fill=(1,1,1))
                with self.assertRaises(ValueError):
                    sheet.verify_ink(page)


class Engineering(unittest.TestCase):
    def test_interval_against_independent_corner_enumeration(self):
        # The four bends and both depth stops may attain different extremes.
        heights = []
        for vals in product((-1,1),repeat=11):
            a,b,c,d,cut,left,right,*radii = vals
            dx = 258+.15*(c-a)
            dy = .15*(d-b)
            arc_correction = (pi/2-2)*sum(8+.2*r for r in radii)
            rise = (315+.7*cut-16-.1*(left+right)-dx-arc_correction)/2
            heights.extend([rise+dy/2,rise-dy/2])
        args = 258,.15,(7.9,8.1),(7.8,8.2)
        lo,hi = offset_range((314.3,315.7),*args)
        self.assertAlmostEqual(lo,min(heights))
        self.assertAlmostEqual(hi,max(heights))
        check = length_window((lo,hi),*args)
        self.assertAlmostEqual(check[0],314.3)
        self.assertAlmostEqual(check[1],315.7)

    def test_curves_enclosed_between_samples(self):
        for s in (-1,1):
            levels = sorted((42+s*26,42+s*29))
            boxes = cover((36,42),(294,42),(70,260),levels,(7.8,8.2),s,.15,.1)
            for radius in (7.8,7.99,8.2):
                points = trace((36.15,41.85),(293.85,42.15),(69.9,260.1),42+s*27,radius,s,steps=80)
                for x,y in points:
                    self.assertTrue(any(x1-1e-8<=x<=x2+1e-8 and y1-1e-8<=y<=y2+1e-8
                                        for x1,y1,x2,y2 in boxes))

    def test_losses_of_capacity(self):
        edits = [
            ("job",lambda d:d.update(strip=[6.5,.4]),"STRIP_MIN"),
            ("job",lambda d:d.update(strip=[7,.3]),"SEAT_MIN"),
            ("job",lambda d:d.update(cut=[315,4]),"EXCESS"),
            ("job",lambda d:d.update(cut=[315,4]),"REACH"),
            ("job",lambda d:d.update(bend_axis=[7.6,.2]),"BEND"),
            ("job",lambda d:d["tool"].update(diameter=30),"BUTTON"),
            ("job",lambda d:d["tool"].update(free_height=65),"ACCESS_Z"),
            ("job",lambda d:d["tool"].update(key="Ошибка"),"TOOL"),
            ("mechanical",lambda d:d["guide"].update(opening=[2.33,.05]),"GUIDE_GAP"),
            ("mechanical",lambda d:d["guide"]["slots"][0].update(y=33),"GUIDE_ENTRY"),
            ("mechanical",lambda d:d["guide"]["slots"][0].update(y=24),"GUIDE_EXIT"),
            ("mechanical",lambda d:d["guide"]["slots"][0].update(x=[48,260]),"INLET"),
            ("mechanical",lambda d:d["guide"]["slots"][0].update(x=[120,210]),"WIRE_PAIR"),
            ("mechanical",lambda d:d["plate"].update(boss=[126,30,78,62]),"WIRE_PART"),
            ("mechanical",lambda d:d["plate"].update(boss=[126,1,78,62]),"PART_EDGE"),
            ("catalog",lambda d:d["wires"][0].update(section=1),"SECTION_MAX"),
            ("catalog",lambda d:d["terminal"].update(od_max=1.77),"ENTRY_OD")
        ]
        for key,change,code in edits:
            with self.subTest(rule=code):
                f,h,d,c = inputs(SOURCE)
                change(d[key+".json"])
                c["approved"][key+".json"] = set_id(d[key+".json"])
                report = analyse(f,h,d,c)[0]
                self.assertIn(code,[e["code"] for e in report["issues"]])
                self.assertFalse(report["ok"])


if __name__=="__main__":
    unittest.main()
