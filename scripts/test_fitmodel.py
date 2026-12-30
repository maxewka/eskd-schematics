"""Fit at tolerance limits, field evidence, and a complete connector stroke."""
from copy import deepcopy
from math import hypot, pi
from pathlib import Path
import random
import unittest

from fitfield import best_position, common_position, intersections, observations
from fitmodel import Audit, rect_clearance
from fitroute import geometry, box_distance, boxes
from installation import inputs, assess
from shopdata import load

EX=Path(__file__).resolve().parents[1]/"examples"
ROOT=EX/"installation"
CABLE=EX/"interconnect/cable"


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src=inputs(ROOT,CABLE)

    def setUp(self):
        self.items=deepcopy(self.src)
        self.d,self.f,self.p,self.r,self.c,self.ctrl,self.parts=self.items[2:-1]
        self.m=load(ROOT/"observations.json")

    def codes(self):
        return {x["code"] for x in assess(*self.items)["issues"]}

    def field(self):
        a=Audit()
        result=observations(self.m,self.d,self.f,self.p,self.c,a)
        return a.issues,result


class Fit(Fixture):
    def test_base(self):
        r=assess(*self.items)
        self.assertEqual(r["issues"],[])
        self.assertAlmostEqual(r["installation"]["holes"][0]["radial_margin"],.46-hypot(.14,.14)-.05,6)
        self.assertEqual(r["installation"]["stack_mm"],[5.75,6.25])
        self.assertEqual(r["installation"]["overhang_mm"],[5.55,6.45])
        self.assertEqual(r["installation"]["engagement_mm"],[4.7,5.3])
        self.assertEqual(r["checked_spec"]["positions"],8)
        self.assertIsNone(r["observations"])

    def test_both_coordinate_errors_reduce_radial_margin(self):
        self.f["stud_radial"]=.3
        self.assertGreater(.46-.14-.3,0)
        self.assertIn("STUD_PASS",self.codes())
        self.f["stud_radial"]=.46-hypot(.14,.14)
        self.assertIn("STUD_PASS",self.codes())

    def test_rounding_and_offset(self):
        self.assertAlmostEqual(rect_clearance(1,1,3),3-hypot(2,2))
        self.assertAlmostEqual(rect_clearance(9,8,2),8)
        self.assertAlmostEqual(rect_clearance(-1,4,0),-1)
        self.p["window"]["corner"]=[6.5,.1]
        self.assertIn("CORNER_CASE",self.codes())
        self.assertNotIn("WINDOW_CASE",self.codes())
        self.p["window"]["left"][0]+=2
        self.assertIn("WINDOW_CASE",self.codes())

    def test_stack_and_thread_boundaries(self):
        for key,bad,reason in (
            ("stud_length_dev",5,"STUD_END"),("plain_shank_max",2.7,"THREAD_START"),
            ("end_chamfer_max",5.6,"THREAD_END"),("blind_thread_dev",2,"BOTTOM_M3"),
            ("screw_length_dev",1,"THREAD_M3"),("nut_radial",.7,"WASHER_FLAT"),
            ("washer_dev",[.6,.1,.05],"WASHER_EXTENT"),("washer_dev",[.15,.4,.05],"WASHER_BORE"),
            ("min_cover",19,"FLANGE_COVER"),("min_ring",2,"RING")):
            with self.subTest(key=key):
                original=self.f[key]
                self.f[key]=bad
                self.assertIn(reason,self.codes())
                self.f[key]=original
        self.f["nut_thread"]="М4×0,5-6H"
        with self.assertRaisesRegex(ValueError,"резьбовая"):
            self.codes()

    def test_access_and_tool_obstacles(self):
        self.p["obstacles"].append(dict(code="Буртик",x=[-60,-49],down=[29,31],z=[24,25]))
        self.f["tool"]["socket_depth"]=9
        self.f["tool"]["diameter"]=34
        self.p["front_access_min"]=40
        self.assertTrue({"SOCKET_DEPTH","TOOL_CASE","BODY_OBSTACLE","FRONT_ACCESS"}<=self.codes())
        self.f["tool"]["flats"]=[7,7.1]
        self.assertIn("TOOL_S_MIN",self.codes())

    def test_indices_orientation_and_edition(self):
        for key,value in (("datum","сзади"),("orientation","сверху"),("unit_revision","2")):
            old=self.p[key]
            self.p[key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):
                self.codes()
            self.p[key]=old
        self.p["holes"].reverse()
        with self.assertRaisesRegex(ValueError,"Порядок отверстий"):
            self.codes()

    def test_fixed_receiver_and_terminal_order(self):
        e=self.r["ends"][0]
        e["face"][0].reverse()
        e["shield"]="корпус"
        e["compatible"]="РЭ-5"
        e["nets"]["4"]="PE"
        e["key"]="низ"
        self.assertTrue({"MATE","MATE_FACE","MATE_KEY","MATE_SCREEN","MATE_NET"}<=self.codes())

    def test_multiple_poses(self):
        z,top,bot,run=geometry(500,340,40,88,82)
        self.assertAlmostEqual(top+bot+run+40*pi,500)
        self.assertAlmostEqual(z,88+40+top)
        self.assertAlmostEqual(z,82+40+bot)
        self.p["rear_wall"]=[200,0]
        result=assess(*self.items)
        self.assertEqual([(i["code"],i["at"]) for i in result["issues"]],
                         [("REAR_WALL","Снятие сверху"),("REAR_WALL","Снятие снизу")])
        self.assertAlmostEqual(result["issues"][-1]["margin"],-1.7473506,6)
        self.p["rear_wall"]=[201,0]
        self.assertEqual([x["at"] for x in assess(*self.items)["issues"]],["Снятие снизу"])

    def test_stroke_radius_diameter_and_guides(self):
        self.r["radius"]=[38,1]
        self.assertEqual(self.codes(),{"HANDLING_RADIUS"})
        self.r["static_basis"]="внутренняя поверхность"
        self.r["diameter_dev"]=1
        self.p["guides"]=[[51,1],[202,3]]
        self.r["ends"][0]["withdrawal"]=56
        self.p["guide_adjustment"]=[180,181]
        self.assertTrue({"STATIC_RADIUS","OUTLET","ENTRY_D_MAX","GUIDE_D_MAX","GUIDE_START",
                         "GUIDE_FAR","GUIDE_NEAR"}<=self.codes())

    def test_blocked_arc_and_off_axis_obstacle(self):
        location=dict(code="Петля",x=[-1,2],down=[11,11.3],z=[170,171])
        self.p["obstacles"].append(location)
        self.assertIn("OBSTACLE",self.codes())
        location["x"]=[20,21]
        self.assertFalse(self.codes())
        self.assertAlmostEqual(box_distance([(0,2),(4,6),(0,5)],[(5,7),(10,11),(4,8)]),5)

    def test_whole_stroke_with_random_assemblies(self):
        # Independent length relation, random interior samples, both extremes.
        w=assess(*self.items)["routing"]
        rng=random.Random(13)
        for k,phase in enumerate(w["phases"]):
            env=list(boxes(self.p,self.r,k,w["plug_planes_mm"],w["exit_planes_mm"],phase["spine_mm"],5.8))
            for _ in range(90):
                L=rng.uniform(498,502)
                r=rng.uniform(39,41)
                a=rng.uniform(87.1,88.9)+(rng.uniform(0,16) if k==1 else 0)
                b=rng.uniform(81.2,82.8)+(rng.uniform(0,18) if k==2 else 0)
                h=rng.uniform(339.2,340.8)
                x=rng.uniform(-.5,.5)
                D=hypot(h,x)
                straight=D-2*r
                extensions=L-straight-pi*r
                top=(extensions-a+b)/2
                bot=extensions-top
                z=top+r+a
                for key,val in zip(("spine_mm","upper_mm","lower_mm","straight_mm"),(z,top,bot,straight)):
                    lo,hi=phase[key]
                    self.assertTrue(lo<=val<=hi)
                from math import cos,sin
                u=rng.uniform(0,pi/2)
                down=r*(1-cos(u))
                for t in (down,D-down):
                    point=(t*x/D,t*h/D,z-r+r*sin(u))
                    self.assertTrue(any(all(lo<=pos<=hi for (lo,hi),pos in zip(box,point)) for _,box in env))

    def test_motion_and_mixed_revisions(self):
        for key,value in (("motion","петля двери"),("revision","1"),("catalog_revision","A"),
                          ("revision_sensor","2"),("static_basis","?")):
            old=self.r[key]
            self.r[key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):
                self.codes()
            self.r[key]=old


class Field(Fixture):
    def test_observations(self):
        issues,obs=self.field()
        self.assertEqual(issues,[])
        self.assertEqual(len(obs["dimensions"]),24)
        self.assertAlmostEqual(obs["dimensions"][3]["value"],32.02)
        self.assertAlmostEqual(obs["dimensions"][3]["uncertainty"],.03)
        self.assertAlmostEqual(obs["best_residual_mm"],.3997255,6)
        self.m["view"]="спереди"
        self.assertTrue(self.field()[0])

    def test_incomplete_measurement_is_not_evidence(self):
        self.m["size"][2]=[2.09,.02]
        self.m["length_between_glands"]=[504,.1]
        self.assertEqual([i["code"] for i in self.field()[0]],["FIELD_UNCERTAIN","FIELD_DIM"])
        self.m["holes"][1]["number"]=self.m["holes"][0]["number"]
        with self.assertRaisesRegex(ValueError,"Повтор"):
            self.field()

    def test_disagreeing_translations(self):
        # A separate adjustment could fit either disk, yet no rigid location fits the pair.
        a=[(-.3,0,.2),(.3,0,.2)]
        self.assertTrue(all(common_position([disc],(.5,.2)) for disc in a))
        self.assertIsNone(common_position(a,(.5,.2)))
        self.assertAlmostEqual(best_position(a,(.5,.2))[2],-.1,6)
        # Three pairwise intersections need not create a common one.
        trial=[(0,0,1),(1.9,0,1),(.95,1.64545,1)]
        for x,y in ((0,1),(1,2),(0,2)):
            self.assertTrue(list(intersections(trial[x],trial[y])))
        self.assertIsNone(common_position(trial,(2,2)))
        self.assertIsNone(common_position([(3,0,.25)],(1,1)))
        self.assertTrue(common_position([(1.2,0,.25)],(1,1)))
        self.assertEqual(common_position([(0,0,.5),(0,0,.01)],(1,1)),(0,0))
        self.assertTrue(common_position([(1,1,.5)],(1,1)))
        self.assertAlmostEqual(best_position([(1,1,.5)],(0,0))[2],.5-hypot(1,1))


if __name__=="__main__":
    unittest.main()
