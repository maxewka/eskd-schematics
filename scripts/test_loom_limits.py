"""Boundary checks for individual lengths of an internal equipment harness."""
from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path
import tempfile
import unittest

import loom_limits as ll
import norms

EXAMPLES = Path(__file__).resolve().parents[1]/"examples"/"interconnect"
STOCK = EXAMPLES/"loom"
TASK = EXAMPLES/"limits.json"


def bundle(section=.35,count=4,outside=1.5):
    return [{"section_mm2":section,"outside_mm":outside,"count":count}]


def run(size=10,section=.35,shape="round",wires=None,**kw):
    size_key="diameter_mm" if shape=="round" else "thickness_mm"
    sample={"a":"A","b":"B","shape":shape,size_key:size,"wires":wires or bundle(section),**kw}
    return ll.audit({"designation":"Учебный","revision":"1","segments":[sample]})


def glue(*gaps,groove=False,auxiliary=True,seam=42):
    return dict(method="glue",groove=groove,auxiliary=auxiliary,seam_mm=seam,intervals_mm=list(gaps))


def clamp(*gaps,metal=True,protection="liner",overhang=1):
    return dict(method="clamp",metal=metal,protection=protection,overhang_mm=overhang,intervals_mm=list(gaps))


def bend(r,install=True,tied=False,protection="tube"):
    return dict(inner_mm=r,at_installation=install,tied_here=tied,protection=protection)


def outcome(rep,category="outside"):
    return {c["rule"] for s in rep["results"] for c in s["checks"] if c["status"]==category}


class MechanicalProfile(unittest.TestCase):
    def test_round_area_is_a_necessary_condition_only(self):
        for size in (3.4,4.499999,4.5):
            task=run(size,wires=bundle(count=9),overlap_pct=60)
            self.assertIn("Loom-DRef",outcome(task,"review"))
            self.assertIn("площадей",task["results"][0]["checks"][0]["detail"])
        self.assertNotIn("Loom-DRef",outcome(run(4.500001,wires=bundle(count=9),overlap_pct=60),"review"))
        mixed=bundle(count=3,outside=2)+bundle(count=4,outside=1)
        self.assertIn("Loom-DRef",outcome(run(4,wires=mixed,overlap_pct=60),"review"))

    def test_complete_branch_inventory(self):
        data=ll.load(TASK)
        original=deepcopy(data)
        out=ll.audit(data,STOCK)
        self.assertEqual(data,original)
        self.assertEqual([s["conductors"] for s in out["results"]],[4,2,2])
        self.assertEqual(out["totals"],{"within":8})
        self.assertEqual(out["results"][0]["estimated_diameter"]["min_mm"],3.6)
        self.assertEqual(len(out["loom_inputs"]),5)
        self.assertIn("Минимум 9.6 мм","\n".join(ll.report(out)))
        self.assertEqual(out["sources"]["Loom-Formula"]["print_pages"],"14")
        data["segments"][0]["wires"]=bundle()
        self.assertFalse(outcome(ll.audit(data,STOCK)))
        data["segments"][0]["wires"]=bundle(count=3)
        with self.assertRaisesRegex(ValueError,"Состав"):
            ll.audit(data,STOCK)

    def test_assembly_mismatch_and_partial_branch(self):
        data=ll.load(TASK)
        with self.assertRaisesRegex(ValueError,"версии"):
            ll.audit(dict(data,revision="2"),STOCK)
        with self.assertRaisesRegex(ValueError,"внутреннему жгуту"):
            ll.audit(data,EXAMPLES/"cable")
        data["segments"].pop()
        with self.assertRaisesRegex(ValueError,"все участки"):
            ll.audit(data,STOCK)
        data["segments"].append(dict(data["segments"][0],a="У1",b="XP1"))
        with self.assertRaisesRegex(ValueError,"Повтор"):
            ll.audit(data,STOCK)

    def test_estimate_counts_each_individual_wire(self):
        wires=ll.parse_wires(bundle(count=14,outside=4)+bundle(count=12,outside=3)+bundle(count=20,outside=2))
        d=ll.estimate(wires)
        self.assertEqual(d["count"],46)
        self.assertAlmostEqual(d["mean_wire_mm"],132/46)
        self.assertLess(d["min_mm"],25)
        self.assertGreater(d["max_mm"],25)
        row=run(4,wires=bundle(count=2),bend=bend(11))
        self.assertEqual(outcome(row),{"Loom-Round"})
        self.assertLess(row["results"][0]["estimated_diameter"]["max_mm"],3)
        self.assertIn("Loom-DRef",outcome(run(2.7,wires=bundle(count=2),bend=bend(12)),"review"))

    def test_whole_table_and_open_boundaries(self):
        for table,dia,low,high,closed in (
               (1,10,15,20,True),(1,10.01,20,30,False),(1,30,20,30,False),(1,31,30,40,False),
               (2,5,5,10,True),(2,5.01,10,12,False),(2,8,10,12,False),(2,8.01,12,18,False),
               (2,10,12,18,False),(2,10.01,25,30,True),
               (3,10,None,200,False),(3,10.01,None,250,False),(3,30,None,250,False),(3,30.01,None,300,False),
               (4,5,30,50,True),(4,5.01,50,80,False),(4,10,50,80,False),(4,10.01,80,100,False),
               (4,15,80,100,False),(4,15.01,100,150,False),(4,20,100,150,False),(4,25.01,150,200,False)):
            with self.subTest(table=table,d=dia):
                bound=ll.row(table,dia)
                self.assertEqual(bound,dict(min_mm=low,max_mm=high,include_min=closed))
                self.assertTrue(ll.inside(bound,high))
                self.assertFalse(ll.inside(bound,high+.01))
                if low is not None:
                    self.assertFalse(ll.inside(bound,low-.01))
                    self.assertTrue(ll.inside(bound,low+.01))
                    self.assertEqual(ll.inside(bound,low),closed)

    def test_no_interpolation_in_table4(self):
        for d in (20.000001,22,25):
            self.assertIsNone(ll.row(4,d))
            r=run(d,mount=glue(140))
            self.assertIn("Loom-Glue",outcome(r,"review"))
            self.assertEqual(outcome(r),set())
        self.assertEqual(outcome(run(10,mount=glue(50,80,80.1))),{"Loom-Glue"})
        c=run(10,mount=glue(50,80,80.1))["results"][0]["checks"][0]
        self.assertEqual(c["offending"],[1,3])

    def test_mount_is_not_lacing(self):
        a=run(10,binding=dict(straight_mm=20,curve_mm=10),mount=clamp(200))
        self.assertEqual(a["totals"],{"within":4})
        a=run(10,binding=dict(straight_mm=200,curve_mm=None),mount=clamp(20))
        self.assertEqual(outcome(a),{"Loom-PitchLarge"})
        self.assertEqual(outcome(run(10,.349,binding=dict(straight_mm=20,curve_mm=None))),{"Loom-PitchSmall"})
        mixed=run(10,wires=bundle(.2)+bundle(.5),binding=dict(straight_mm=20,curve_mm=None))
        self.assertIn("Loom-Pitch",outcome(mixed,"review"))
        for step,valid in ((9.9999,False),(10,True),(14,True),(14.0001,False)):
            self.assertEqual(not outcome(run(binding=dict(straight_mm=20,curve_mm=step))),valid)
        for pct,valid in ((49.99,False),(50,True),(70,True),(70.01,False)):
            self.assertEqual(not outcome(run(overlap_pct=pct)),valid)

    def test_minimum_seam_and_tie(self):
        self.assertEqual(outcome(run(10,mount=glue(80,seam=14))),set())
        self.assertEqual(outcome(run(10,mount=glue(80,seam=13.99,auxiliary=False))),{"Loom-Seam","Loom-Double"})
        self.assertEqual(outcome(run(10,mount=glue(80,seam=14,auxiliary=False,groove=True))),set())
        self.assertEqual(outcome(run(9.99,mount=glue(80,auxiliary=False))),set())
        self.assertFalse(outcome(run(10.01,mount=glue(90,seam=14.014))))

    def test_sharp_bend_and_prohibition(self):
        self.assertEqual(outcome(run(20,bend=bend(60))),set())
        self.assertEqual(outcome(run(20,bend=bend(59.999))),{"Loom-Round"})
        self.assertEqual(outcome(run(20.1,.2,bend=bend(150))),{"Loom-Prohibit"})
        self.assertEqual(outcome(run(20.1,.201,bend=bend(150)),"review"),{"Loom-Round"})
        self.assertEqual(outcome(run(20.1,.201,bend=bend(150))),set())
        self.assertEqual(outcome(run(bend=bend(30,tied=True))),{"Loom-NoBind"})
        self.assertEqual(outcome(run(bend=bend(30,protection="none"))),{"Loom-NoBind"})
        self.assertEqual(outcome(run(bend=bend(30,protection="tape")),"review"),{"Loom-BendTape"})
        self.assertEqual(outcome(run(10,shape="flat",bend=bend(29.99))),{"Loom-Flat"})
        self.assertEqual(outcome(run(21,shape="flat",bend=bend(70)),"review"),{"Loom-Flat"})

    def test_protrusions_and_moving_ends_are_separate(self):
        move=dict(motion="twist",fixed_start=True,fixed_end=True,start_mm=10,end_mm=11)
        self.assertEqual(outcome(run(moving=move,mount=clamp(190,overhang=3))),set())
        self.assertEqual(outcome(run(moving=move,mount=clamp(190,overhang=10))),{"Loom-Metal"})
        self.assertEqual(outcome(run(mount=clamp(190,overhang=None,protection="none"))),{"Loom-Metal"})
        self.assertEqual(outcome(run(mount=clamp(190,overhang=None,protection="tube"))),set())
        self.assertEqual(outcome(run(moving=dict(move,end_mm=9.9))),{"Loom-Travel"})
        self.assertEqual(outcome(run(moving=dict(move,fixed_start=False))),{"Loom-Travel"})
        self.assertEqual(outcome(run(shape="flat",moving=move)),{"Loom-Transition"})
        self.assertEqual(outcome(run(shape="flat",moving=move),"review"),{"Loom-Transition"})
        self.assertEqual(run(shape="flat",moving=dict(move,motion="flex"),bend=bend(31))["totals"],{"within":6})

    def test_tails_and_validation(self):
        for area,expected in ((.35,"outside"),(.351,"review")):
            r=run(section=area,tails=[dict(section_mm2=area,intervals_mm=[49.5,50,50.001])])
            self.assertEqual(outcome(r,expected),{"Loom-Tail"})
        for changes in (dict(tails=[dict(section_mm2=.5,intervals_mm=[1])]),
                        dict(wires=bundle(count=True)),dict(bend=bend(0)),dict(bend=bend(10,tied=1)),
                        dict(mount=clamp(False)),dict(mount=glue()),dict(mount=glue(10,groove=0)),
                        dict(overlap_pct=float("inf")),dict(overlap_pct=101),dict(shape="flat",mount=glue(1)),
                        dict(wires=bundle(section=D("1"))),dict(unlisted=3)):
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                run(**changes)
        self.assertTrue(outcome(run(),"review"))

    def test_sources_and_ranges(self):
        _,sources=norms.search_database()
        for start,end in (("4.1",5),("5.1",12),("6.1",5),("7.1",7),("8.1",6),("9.1",4),("10.1",10)):
            hits,missing=norms.clause_list(sources,"ГОСТ 23586-96, пп. "+start+"–"+str(end))
            self.assertFalse(missing)
            self.assertGreaterEqual(len(hits),end)
        for no,code in ll.TABLE.items():
            self.assertEqual(sources[code]["clause"],"табл."+str(no))
        self.assertEqual(sources["Loom-Formula"]["kind"],"~")
        self.assertEqual(sources["Loom-Formula"]["print_pages"],"14")
        self.assertIn("25 мм",sources["Loom-Glue"]["check"])
