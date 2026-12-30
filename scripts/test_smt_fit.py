from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path
import tempfile
import unittest

import smt_fit as smt

EXAMPLE = Path(__file__).resolve().parents[1]/"examples"
BOARD = EXAMPLE/"pcb/board.kicad_pcb"
FIT = EXAMPLE/"pcba/fit-smt.json"


def model(**opt):
    base=smt.load(FIT)["parts"][0]
    base.update(shift_x_mm=0,shift_y_mm=0,error_x_mm=0,error_y_mm=0)
    return dict(base,**opt)


def result(**opt):
    return smt.compare(model(**opt))


class FitTests(unittest.TestCase):
    def setUp(self):
        self.base=smt.load(FIT)

    def test_rotate_and_reverse(self):
        before=deepcopy(self.base)
        report=smt.audit(self.base,BOARD)
        self.assertEqual(self.base,before)
        self.assertEqual(report["board_sha256"],smt.digest(BOARD))
        self.assertEqual(report["sources"]["SM-ALength"]["clause"],"А.3.2")
        a,b=report["parts"]
        self.assertEqual((a["side"],b["side"]),("F","B"))
        self.assertEqual(a["min_width_mm"],.9375)
        self.assertEqual(a["min_length_mm"],.3)
        self.assertEqual(a["ends"][0]["width_mm"],1.175)
        self.assertEqual(b["ends"][1]["length_mm"],.5)
        self.assertIn("сверены с файлом","\n".join(smt.lines(report)))
        self.assertTrue(all(i["status"]=="within" for i in [a,b]))

    def test_overlap_function_against_independent_endpoints(self):
        for a,b in ((D(2),D(1)),(D(1),D(1)),(D(3),D(5))):
            for i in range(-55,56):
                dx=D(i)/10
                expected=max(0,min(a/2,dx+b/2)-max(-a/2,dx-b/2))
                self.assertEqual(smt.intersection(a,b,dx),expected)

    def test_fractional_edges_and_signs(self):
        for sign,pin in ((1,"1"),(-1,"2")):
            p=result(shift_x_mm=.4*sign)
            self.assertEqual(p["status"],"within")
            self.assertEqual(min(i["length_mm"] for i in p["ends"]),.3)
            q=result(shift_x_mm=.4*sign,error_x_mm=.000001)
            self.assertEqual(q["status"],"outside")
            self.assertEqual([i["pin"] for i in q["ends"] if not i["length_ok"]],[pin])
            self.assertEqual(result(shift_y_mm=.4375*sign)["status"],"within")
            self.assertEqual(result(shift_y_mm=.4375*sign,error_y_mm=.000001)["status"],"outside")

    def test_narrow_pad_requires_full_width(self):
        r=result(pad_width_mm=.75,shift_y_mm=.25)
        self.assertEqual(r["min_width_mm"],.75)
        self.assertEqual(r["status"],"within")
        self.assertEqual(result(pad_width_mm=.75,shift_y_mm=.250001)["status"],"outside")
        self.assertEqual(result(pad_width_mm=.9375,shift_y_mm=.15625)["status"],"within")
        self.assertEqual(result(pad_width_mm=.9375,shift_y_mm=.156251)["status"],"outside")

    def test_length_not_area(self):
        p=result(shift_x_mm=.5)
        self.assertEqual(p["ends"][0]["width_mm"],1.25)
        self.assertEqual(p["ends"][0]["length_mm"],.2)
        self.assertEqual(p["status"],"outside")
        self.assertEqual(result(shift_x_mm=30)["ends"][0]["length_mm"],0)
        self.assertEqual(result(shift_y_mm=-100)["ends"][0]["width_mm"],0)

    def test_gate_and_spacing_never_imply_solder_quality(self):
        for state in ("unknown","adequate"):
            self.assertEqual(result(process_control=state)["status"],"review")
            self.assertEqual(result(shift_y_mm=1,process_control=state)["status"],"review")
        self.assertEqual(result(clearance_worst_mm=None)["status"],"review")
        self.assertEqual(result(clearance_worst_mm=.2)["status"],"within")
        self.assertEqual(result(clearance_worst_mm=.199999,process_control="adequate")["status"],"outside")
        self.assertEqual(result(shift_x_mm=1,pads_exposed=False)["status"],"review")
        self.assertEqual(result(pads_exposed=False)["status"],"review")

    def test_reject_incomplete_or_inapplicable_tasks(self):
        for key,x in (("body_length_mm",.9),("contact_length_mm",1),("profile","MELF"),
                      ("process_control",True),("process_control",[]),("side","TOP"),("pad_width_mm",False),
                      ("pitch_mm",1.4),("error_x_mm",-.01),("source",""),("pads_exposed",0),
                      ("clearance_worst_mm",-1),("shift_y_mm",.1234567),("pad_length_mm",float("nan"))):
            with self.subTest(key=key,x=x), self.assertRaises(ValueError):
                result(**{key:x})
        for parts in ([],[model(),model()],[model(rotation=2)]):
            with self.assertRaises(ValueError):
                smt.audit(dict(self.base,parts=parts))

    def test_board_identity_side_and_all_dimensions(self):
        for updates in (dict(ref="R2"),dict(ref="U1"),dict(side="B"),dict(pad_width_mm=1.6),
                        dict(pad_length_mm=1.39),dict(pitch_mm=2.1),dict(ref="R8")):
            with self.assertRaises(ValueError):
                smt.audit(dict(self.base,parts=[model(**updates)]),BOARD)
        with self.assertRaises(ValueError):
            smt.audit(dict(self.base,board_revision="B"),BOARD)
        self.assertIsNone(smt.audit(self.base)["board_sha256"])

    def test_damaged_pad_sources(self):
        with tempfile.TemporaryDirectory() as d:
            target=Path(d)/"board.kicad_pcb"
            data=BOARD.read_text(encoding="utf-8")
            for old,new in (("smd rect","smd roundrect"),("at -1 0 90","at -1 0 75"),
                            ("at -1 0 90","at -1 0.1 90"),("1.4 1.5","1.5 1.4"),
                            ('"F.Paste" "F.Mask") (net 3','"F.Paste") (net 3'),
                            ("pad_to_mask_clearance 0","pad_to_mask_clearance -0.02"),
                            ('(at -1 0 90)','(at -1 0 90) (solder_mask_margin)'),
                            ('(at -1 0 90)','(at -1 0 90) (solder_mask_margin -0.1)')):
                self.assertIn(old,data)
                target.write_text(data.replace(old,new,1),encoding="utf-8")
                with self.subTest(new=new), self.assertRaises(ValueError):
                    smt.audit(self.base,target)


if __name__=="__main__":
    unittest.main()
