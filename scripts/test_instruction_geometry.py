"""Cross-check intervals, both connector directions and impossible joint observations."""
from itertools import product
from math import hypot, pi
import unittest

from fitroute import geometry
from instruction_geometry import fit


def centered(z,half):
    return z-half,z+half


class MeasuredRouteTests(unittest.TestCase):
    def test_equal_bends_reduce_to_the_design_equations(self):
        for length,drop,offset,radius,top,bottom in product((498.5,501.5),(339.3,340.7),(0,.5),
                                                          (39,41),(87.1,88.9),(81.2,82.8)):
            span=hypot(drop,offset)
            z,x,y,_=geometry(length,span,radius,top,bottom)
            values=dict(straight1=(x,x),straight2=(y,y),axis1=(z,z),axis2=(z,z),
                        radius1=(radius,radius),radius2=(radius,radius),length=(length,length),
                        drop=(drop,drop),offset=(offset,offset))
            check=fit(values,[(top,top),(bottom,bottom)])
            self.assertTrue(check["compatible"])
            self.assertAlmostEqual(check["needed_mm"][0],length)
            self.assertAlmostEqual(check["needed_mm"][1],length)

    def test_unequal_bends_and_tilted_centreline(self):
        # Direct sum of two straight ends, two arcs and the remaining segment.
        a,b,z=39.3,40.5,182
        x,y=z-a-88,z-b-82
        length=x+y+pi*a/2+pi*b/2+hypot(340,.4)-a-b
        values=dict(straight1=(x,x),straight2=(y,y),axis1=(z,z),axis2=(z,z),radius1=(a,a),
                    radius2=(b,b),length=(length,length),drop=(340,340),offset=(.4,.4))
        planes=[(88,88),(82,82)]
        self.assertTrue(fit(values,planes)["compatible"])
        values["offset"]=(0,0)
        self.assertFalse(fit(values,planes)["compatible"])
        values["offset"]=(-.02,.41)
        self.assertTrue(fit(values,planes)["compatible"])

    def test_shared_depth_changes_each_feasible_tangent(self):
        # The two radii are free to vary. Without a common z the unconstrained
        # minimum of both tangents would imply a length too short for this spine.
        values=dict(straight1=(53,56),straight2=(59,62),axis1=(181,183),axis2=(182,184),
                    radius1=(39,41),radius2=(39,41),drop=(340,340),offset=(0,0),length=(500,500))
        planes=[(88,88),(82,82)]
        check=fit(values,planes)
        self.assertEqual(check["axis_mm"],(182,183))
        lo,hi=check["needed_mm"]
        self.assertAlmostEqual(lo,53+59+340+(pi/2-1)*82)
        self.assertAlmostEqual(hi,56+62+340+(pi/2-1)*78)
        for length,expected in ((lo,True),(hi,True),(lo-.00001,False),(hi+.00001,False)):
            values["length"]=(length,length)
            self.assertEqual(fit(values,planes)["compatible"],expected)
        values["axis1"]=centered(181,.04)
        self.assertIsNone(fit(values,planes)["axis_mm"])


if __name__=="__main__":
    unittest.main()
