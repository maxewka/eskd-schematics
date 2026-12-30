from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

import tht


EXAMPLES=Path(__file__).resolve().parents[1]/"examples"
BOARD=EXAMPLES/"pcb/board.kicad_pcb"
PLAN=EXAMPLES/"pcba/assembly.json"
DEMO=EXAMPLES/"pcba/tht.json"


def record(category="B",**updates):
    return tht.check(dict(tht.load(DEMO)["joints"][0],**updates),category)


def criteria(row):
    return {i["criterion"]:i for i in row["checks"] if "criterion" in i}


class THLimits(unittest.TestCase):
    def test_strict_forming_boundaries(self):
        for d,r in [(.5,.5),(.799999,.799999),(.8,1.2),(1,1.5),(1.2,1.8),(1.200001,2.400002),(1.5,3)]:
            v=tht.forming(d)
            self.assertEqual(v["straight_min_mm"],max(d,.8))
            self.assertEqual(v["radius_min_mm"],r)
        for d in (0,-1,None,"1",float("inf"),False):
            with self.assertRaises(ValueError):
                tht.forming(d)

    def test_exact_table1_and_bounds(self):
        for cls,limits in (("A",[None,None,270,0,75]),("B",[180,75,270,0,75]),("C",[270,75,330,0,75])):
            keys=["exit_deg","fill_pct","feed_deg","exit_land_pct","feed_land_pct"]
            reference=dict(zip(keys,limits))
            r=record(cls,**reference)
            self.assertEqual(r["status"],"within")
            self.assertEqual([x["minimum"] for x in criteria(r).values()],limits)
            for k,letter,v in zip(keys,"ABCDE",limits):
                if v is None:
                    self.assertEqual(criteria(r)[letter]["status"],"unrated")
                elif v>0:
                    with self.subTest(cls=cls,k=k):
                        for data,expected in [(v-.001,"outside"),([v-.001,v],"review"),
                                               ([v,v+.001],"within"),(None,"review")]:
                            got=record(cls,**dict(reference,**{k:data}))
                            self.assertEqual(got["status"],expected)
                            self.assertEqual(criteria(got)[letter]["status"],expected)

    def test_sides_and_unknown_source(self):
        r=record(feed_side="F",exit_deg=200,feed_deg=300)
        self.assertEqual((r["feed_side"],r["exit_side"]),("F","B"))
        self.assertEqual(r["status"],"within")
        self.assertEqual(record(exit_deg=300,feed_deg=200)["status"],"outside")
        r=record(feed_side=None,feed_deg=250)
        self.assertEqual(r["status"],"review")
        self.assertEqual(criteria(r)["C"]["status"],"review")
        self.assertEqual(record(feed_side=None,fill_pct=50)["status"],"outside")
        self.assertEqual(record(record=None)["status"],"review")
        self.assertEqual(record(None)["status"],"review")
        self.assertEqual(record("B",exit_land_pct=None)["status"],"within")

    def test_protrusion_is_separate_from_wetting(self):
        for cls,maximum in (("A",2.5),("B",2.5),("C",1.5)):
            self.assertEqual(record(cls,exit_deg=280,projection_mm=maximum)["status"],"within")
            self.assertEqual(record(cls,exit_deg=280,projection_mm=maximum+.001)["status"],"outside")
            self.assertEqual(record(cls,exit_deg=280,projection_mm=[maximum,maximum+.001])["status"],"review")
        self.assertEqual(record(projection_mm=.25)["status"],"within")
        self.assertEqual(record(dimensional_basis="special",projection_mm=10)["status"],"review")
        self.assertEqual(record(visible=False)["status"],"outside")
        self.assertEqual(record(shape="bent",projection_mm=10)["status"],"review")
        self.assertEqual(record(shape="bent",visible=False)["status"],"outside")
        self.assertEqual(record(shape="bent",fill_pct=74)["status"],"outside")
        self.assertEqual(record(shape=None)["status"],"review")

    def test_refuse_malformed_input(self):
        for k,x in [("feed_side","L"),("shape","folded"),("visible",1),("dimensional_basis","loose"),
                    ("feed_deg",360.1),("exit_deg",-5),("feed_land_pct",101),("fill_pct",[76,72]),
                    ("fill_pct",[75]),("exit_land_pct","35"),("fill_pct",float("nan")),
                    ("projection_mm",True),("projection_mm",[.2,False]),("record","")]:
            with self.subTest(k=k,x=x),self.assertRaises(ValueError):
                record(**{k:x})
        for v in ("1","Б","В","С","",True):
            with self.assertRaises(ValueError):
                record(v)


class THPlan(unittest.TestCase):
    def test_binding_and_warnings(self):
        sample=tht.load(DEMO)
        old=deepcopy(sample)
        got=tht.audit(sample,BOARD,PLAN)
        self.assertEqual(sample,old)
        self.assertEqual(got["counts"],dict(within=4))
        self.assertEqual(got["status"],"within")
        self.assertEqual(got["sources"]["TH-Feed"]["clause"],"табл.1")
        self.assertIn("DNP","\n".join(tht.report(got)))
        self.assertIn("класс B","\n".join(tht.report(got)))
        self.assertTrue(any(x["code"]=="dnp_paste" for x in got["mounting_notes"]))
        sample["joints"].reverse()
        self.assertEqual(tht.audit(sample,BOARD,PLAN)["status"],"within")
        sample["joints"][0]["fill_pct"]=[71,72]
        got=tht.audit(sample,BOARD,PLAN)
        self.assertIn("≥ 75 %","\n".join(tht.report(got)))
        self.assertEqual(got["status"],"outside")

    def test_blank_never_reports_measured_values(self):
        template,_=tht.blank(BOARD,PLAN)
        for p in template["joints"]:
            for name in tht.READINGS.split():
                self.assertIsNone(p[name])
        got=tht.audit(template,BOARD,PLAN)
        self.assertEqual(got["status"],"review")
        self.assertEqual(got["counts"],{"review":4})
        self.assertEqual({(p["ref"],p["position"],p["process"]) for p in got["joints"]},
                         {("J1","XT1","THT"),("J2","XP1","THR")})
        for k in ("basis","product_class","sample"):
            self.assertEqual(tht.audit(dict(tht.load(DEMO),**{k:None}),BOARD,PLAN)["status"],"review")

    def test_identity_failures(self):
        for k,v in [("ref","J2"),("position","XT2"),("pin","2"),("net","GND"),("component_side","B"),
                    ("process","THR"),("misc","stray")]:
            data=tht.load(DEMO)
            data["joints"][0][k]=v
            with self.subTest(k=k),self.assertRaises(ValueError):
                tht.audit(data,BOARD,PLAN)
        for k in tht.IDENTITY.split():
            with self.assertRaises(ValueError):
                tht.audit(dict(tht.load(DEMO),**{k:"changed"}),BOARD,PLAN)
        data=tht.load(DEMO)
        data["joints"].pop()
        with self.assertRaises(ValueError):
            tht.audit(data,BOARD,PLAN)
        data["joints"].append(data["joints"][0])
        with self.assertRaises(ValueError):
            tht.audit(data,BOARD,PLAN)

    def test_revision_and_changed_hash(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"plan.json"
            original=PLAN.read_text(encoding="utf-8")
            p.write_text(original+"\n",encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"plan_sha256"):
                tht.audit(tht.load(DEMO),BOARD,p)
            for old,new in (('"board_revision": "A"','"board_revision": "B"'),('"THT"','"SMT"')):
                p.write_text(original.replace(old,new,1),encoding="utf-8")
                with self.assertRaises(ValueError):
                    tht.blank(BOARD,p)
            b=Path(d)/"board.kicad_pcb"
            original=BOARD.read_text(encoding="utf-8")
            for old,new in (('(pad "2" thru_hole','(pad "1" thru_hole'),
                            ('(drill 1.3)','(drill 0)'),('*.Cu" "*.Mask") (net 1','F.Cu" "*.Mask") (net 1')):
                self.assertIn(old,original)
                b.write_text(original.replace(old,new,1),encoding="utf-8")
                with self.subTest(new=new),self.assertRaises(ValueError):
                    tht.blank(b,PLAN)


if __name__=="__main__":
    unittest.main()
